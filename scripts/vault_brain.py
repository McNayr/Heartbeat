#!/usr/bin/env python3
"""Heartbeat's local brain: use the Vault Obsidian vault from a lane.

Read:
  status               what the vault offers now (Obsidian, REST API, Smart Connections, TaskNotes)
  search QUERY         best-matching sections across every note (BM25), --related N adds
                       notes Smart Connections rates closest in meaning to the top hits
  related PATH         notes (or --blocks: sections) closest in meaning to PATH
  tasks                TaskNotes tasks; --status open|done|all, --context, --lane, --project
Write (vault-only notes, never a synced project doc):
  task-add TITLE       a TaskNotes task, e.g. an operator action item (--context operator)
  task-set TASK        change a task's status, priority, due or scheduled date (TASK = path or id:<id>)
  task-note TASK TEXT  add a dated "> Hermes (...)" remark to a task, e.g. what Hermes verified
  ask QUESTION         a question for the operator on his vault Home (Hermes/Questions/), answered
                       from his phone or laptop in the note's 'answer' property
  questions            his questions: waiting, answered (for Hermes to pick up) or closed
  answer Q [TEXT]      save the operator's own answer (--slot Q2 in a set; --text-file for several lines);
                       without TEXT show what is there and the note's version, which --replace needs
  question-set Q       a question's project, lane, priority or due date (Q = path or id:<id>)
  question-close Q     after recording his answer: status resolved plus a dated "> Hermes" remark
  log TEXT             one line under "# Hermes log" in today's daily note (--dry-run previews)

Works with Obsidian closed: notes are read from disk and Smart Connections'
embeddings from <vault>/.smart-env. Synced project docs print as repo paths
(~/Projects/<name>/...), the files lanes edit; vault-only notes
print as vault:<path>. With Obsidian open and its REST API serving the vault,
edits to existing notes (task-set, log) go through the API with a version
check, so they never overwrite what the operator just typed; --no-api forces
a guarded file write. Paths with '..', symlinks or dot-folders, and paths
outside the vault and the projects folder, are refused (exit 1). Folders that
cannot be read are counted on stderr; when the vault itself cannot, exit 1.
Guide: integrations/obsidian/BRAIN.md; handling Obsidian:
integrations/obsidian/RUNBOOK.md.

Exit codes: 0 ok, 1 error, 2 usage, 3 target exists or changed during the edit.
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import math
import os
import posixpath
import re
import socket
import stat
import subprocess
import sys
import tempfile
import textwrap
import unicodedata
import uuid
from array import array
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from operator import mul
from pathlib import Path, PurePosixPath
from urllib.parse import unquote

HERE = Path(__file__).resolve().parent
DEFAULT_CONFIG = HERE.parent / "integrations" / "obsidian" / "vault_sync.json"
HOLD_LIST = HERE.parent / "integrations" / "obsidian" / "vault_write.json"   # no flag or variable moves it
SYNC_SCRIPT = HERE / "vault_sync.py"         # its HOLD_PATTERNS are the tokens check_writable looks for
API_HELPER = Path(os.environ.get(
    "OBSIDIAN_API_HELPER",
    str(HERE.parent / "integrations" / "obsidian" / "obsidian_api.py")))
LOG_HEADING = "# Hermes log"
SKIP_TOP = {"_mdbase", "Templates"}          # vault-root folders search and tasks skip
HEADING = re.compile(r"^(#{1,6})[ \t]+(.*)$")    # heading_title() drops the closing #s; here they make it slow
FENCE = re.compile(r"^[ \t]*(```|~~~)")
TOKEN = re.compile(r"[^\W_]+")
FM_KEY = re.compile(r"^([^\s:#-][^:]*?):(?:[ \t]+(.*))?$")
OLD_COPY = re.compile(r"(^|/)(backups?|archives?|archived|templates?)/", re.I)   # ranked at half weight
FORMAT_MAX = 200                             # longest date format read; a long run of '[' or '{{date:' is slow
K1, B = 1.2, 0.75
STOP = frozenset("""
a an and are as at be but by can do does did for from had has have he her his how i if in into is it
its may more most no not of on or our out over she so some such than that the their them then there
these they this those to too up was we were what when where which who why will with would you your
de del el la las los lo un una unos unas y o en que por para con sin se su sus al es son como mas pero
""".split())


class BrainError(Exception):
    """A problem reported on one line (exit 1)."""


class Exists(BrainError):
    """The target exists, or changed while we edited it (exit 3)."""


# ---------------------------------------------------------------- vault paths

def vault_path(vault: Path, rel, dot: str = "") -> Path:
    """The one way from a vault-relative path to a file: every read and write goes through it.

    Refuses absolute paths, '..', dot-folders and dot-files (.obsidian, .smart-env, .git, .trash)
    and a symlink at any step below the vault root, so the result is always inside the vault.
    dot names the one top-level dot-folder this tool itself reads (plugin settings, embeddings);
    never pass it for a path that came from a caller. The vault folder itself may be a symlink."""
    p = PurePosixPath(rel)
    if p.is_absolute():
        raise BrainError(f"refused {str(rel)!r}: absolute path where a vault-relative one is needed")
    if ".." in p.parts:
        raise BrainError(f"refused {str(rel)!r}: '..' is not allowed in a vault path")
    for part in p.parts[1:] if dot and p.parts[:1] == (dot,) else p.parts:
        if part.startswith("."):
            raise BrainError(f"refused {str(rel)!r}: {part!r} is a dot-folder or dot-file, off limits in the vault")
    here = vault
    for part in p.parts:
        here = here / part
        if here.is_symlink():
            raise BrainError(f"refused {str(rel)!r}: {here.relative_to(vault).as_posix()!r} is a symlink")
    return here


@dataclass
class Brain:
    vault: Path
    projects_root: Path
    subdir: str = "Projects"
    # folders iter_notes could not list, over all walks of this Brain. Not in repr: a name may hold a secret
    unread: set = field(default_factory=set, repr=False, compare=False)

    @classmethod
    def from_config(cls, config: Path, vault: str | None = None) -> "Brain":
        cfg = {}
        if config.exists():
            cfg = json.loads(config.read_text(encoding="utf-8"))
        v = vault or cfg.get("vault")
        if not v:
            raise BrainError(f"no vault: set 'vault' in {config} or pass --vault")
        root = cfg.get("projects_root") or str(Path.home() / "Projects")
        brain = cls(Path(v).expanduser(), Path(root).expanduser(), cfg.get("vault_subdir", "Projects"))
        if not brain.vault.is_dir():
            raise BrainError(f"vault folder missing: {brain.vault}")
        return brain

    def show(self, rel: str) -> str:
        """Repo path for a synced project doc (the file lanes edit), else vault:<rel>."""
        parts = rel.split("/")
        if len(parts) >= 3 and parts[0] == self.subdir and (self.projects_root / parts[1]).is_dir():
            return str(self.projects_root.joinpath(*parts[1:]))
        return "vault:" + rel

    def path(self, rel, dot: str = "") -> Path:
        """The file or folder at a vault-relative path; refuses what vault_path refuses."""
        return vault_path(self.vault, rel, dot)

    def rel(self, arg: str) -> str:
        """Checked vault-relative path from a vault path, a repo path, vault:<rel> or a relative path."""
        if arg.startswith("vault:"):
            found = arg[6:].lstrip("/")
        else:
            p = Path(arg).expanduser()
            found = self._from_absolute(p) if p.is_absolute() else p.as_posix()
        return self.path(found).relative_to(self.vault).as_posix()

    def _from_absolute(self, p: Path) -> str:
        # Compared as written, not resolved: resolving would follow a symlink before path() can refuse it.
        for base, prefix in ((self.vault, ""), (self.projects_root, self.subdir)):
            for root in (base, base.resolve()):
                if p.is_relative_to(root):
                    return PurePosixPath(prefix, p.relative_to(root)).as_posix()
        raise BrainError(f"{p} is outside the vault and {self.projects_root}")

    @staticmethod
    def has_folder(path: Path) -> bool:
        """Whether path is a folder; raises OSError when that cannot be told (is_dir() would say no)."""
        try:
            return stat.S_ISDIR(path.stat().st_mode)
        except (FileNotFoundError, NotADirectoryError):
            return False

    def iter_notes(self, prefix: str = ""):
        """(rel, path) for every Markdown note, skipping dot-folders, _mdbase and Templates.

        Raises OSError when the folder it starts from cannot be listed. A folder below that cannot be
        listed is left out and its vault-relative path added to self.unread: look there once the loop
        is done. The skipped folders, and one deleted during the walk, are never in it."""
        base = self.path(self.rel(prefix)) if prefix else self.vault
        if not self.has_folder(base):
            raise BrainError(f"no folder {prefix!r} in the vault")

        def not_listed(exc: OSError) -> None:
            folder = Path(exc.filename)
            if folder == base:
                raise exc
            if not isinstance(exc, (FileNotFoundError, NotADirectoryError)):
                self.unread.add(folder.relative_to(self.vault).as_posix())
        for root, dirs, files in os.walk(base, onerror=not_listed):
            rel_root = Path(root).relative_to(self.vault).as_posix()
            rel_root = "" if rel_root == "." else rel_root
            dirs[:] = sorted(d for d in dirs if not d.startswith(".")
                             and not (rel_root == "" and d in SKIP_TOP)
                             and not os.path.islink(os.path.join(root, d)))
            for fn in sorted(files):
                if fn.endswith(".md") and not fn.startswith("."):
                    p = Path(root) / fn
                    if not p.is_symlink():
                        yield (f"{rel_root}/{fn}" if rel_root else fn), p

    def plugin_data(self, plugin_id: str) -> dict:
        p = self.path(f".obsidian/plugins/{plugin_id}/data.json", dot=".obsidian")
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return data if isinstance(data, dict) else {}


def tokens(text: str) -> list:
    return TOKEN.findall(text.lower())


def write_new(path: Path, content: str) -> None:
    """Create path with content; never overwrites (FileExistsError if present)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".brain-", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(content)
        umask = os.umask(0)
        os.umask(umask)
        os.chmod(tmp, 0o666 & ~umask)
        os.link(tmp, path)
    finally:
        os.unlink(tmp)


def replace_guarded(path: Path, content: str, stat0: os.stat_result) -> None:
    """Swap in new content only if nobody wrote the file since stat0 was taken."""
    fd, tmp = tempfile.mkstemp(prefix=".brain-", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(content)
        os.chmod(tmp, stat0.st_mode & 0o777)
        now = path.stat()
        if (now.st_mtime_ns, now.st_size) != (stat0.st_mtime_ns, stat0.st_size):
            raise Exists(f"{path} changed while editing; re-run to apply the change to the new version")
        os.replace(tmp, path)
        tmp = None
    finally:
        if tmp:
            os.unlink(tmp)


# ---------------------------------------------------------------- search (BM25 over sections)

def heading_title(m: re.Match) -> str:
    """The title of a HEADING match, without closing #s ('# C#' gives 'C')."""
    return m.group(2).rstrip(" \t").rstrip("#").strip()


def split_sections(text: str) -> list:
    """[(heading, first line number, lines)], frontmatter kept in the first section."""
    lines = text.split("\n")
    out, head, start, buf, i0 = [], "", 1, [], 0
    if lines and lines[0].strip() == "---":
        for j in range(1, len(lines)):
            if lines[j].strip() in ("---", "..."):
                buf, i0 = lines[: j + 1], j + 1
                break
    fence = False
    for idx in range(i0, len(lines)):
        line = lines[idx]
        if FENCE.match(line):
            fence = not fence
        m = None if fence else HEADING.match(line)
        if m:
            if buf:
                out.append((head, start, buf))
            head, start, buf = heading_title(m), idx + 1, [line]
        else:
            buf.append(line)
    if buf:
        out.append((head, start, buf))
    return out


def search(brain: Brain, query: str, limit: int = 10, prefix: str = "", per_file: int = 2) -> list:
    words = list(dict.fromkeys(tokens(query)))
    terms = [t for t in words if t not in STOP] or words
    if not terms:
        raise BrainError("empty query")
    phrase = " ".join(tokens(query))
    n_secs, total, df, cands = 0, 0, Counter(), []
    for rel, path in brain.iter_notes(prefix):
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        if rel.endswith(".excalidraw.md"):
            text = text.split("\n## Drawing", 1)[0]
        name_t = set(tokens(Path(rel).name[:-3]))
        for head, start, lines in split_sections(text):
            toks = tokens("\n".join(lines))
            if not toks:
                continue
            n_secs += 1
            total += len(toks)
            tf = {t: toks.count(t) for t in terms}
            head_t = set(tokens(head))
            if any(tf.values()) or head_t & set(terms) or name_t & set(terms):
                for t in terms:
                    if tf[t]:
                        df[t] += 1
                cands.append((rel, head, start, lines, tf, len(toks), head_t, name_t, " ".join(toks)))
    if not n_secs:
        return []
    avgdl = total / n_secs
    idf = {t: math.log(1 + (n_secs - df[t] + 0.5) / (df[t] + 0.5)) for t in terms}
    scored = []
    for rel, head, start, lines, tf, n, head_t, name_t, joined in cands:
        s = 0.0
        for t in terms:
            f = tf[t]
            if f:
                s += idf[t] * f * (K1 + 1) / (f + K1 * (1 - B + B * n / avgdl))
            if t in head_t:
                s += idf[t] * 0.6
            if t in name_t:
                s += idf[t] * 0.4
        cover = sum(1 for t in terms if tf[t] or t in head_t or t in name_t) / len(terms)
        s *= 0.35 + 0.65 * cover
        if len(terms) > 1 and phrase in joined:
            s += 2.0
        old = bool(OLD_COPY.search(rel))
        if old:
            s *= 0.5
        best, best_n = 0, -1
        for i, line in enumerate(lines):
            hits = len(set(tokens(line)) & set(terms))
            if hits > best_n:
                best, best_n = i, hits
        snippet = re.sub(r"\s+", " ", lines[best]).strip()
        scored.append({"score": round(s, 2), "rel": rel, "path": brain.show(rel), "line": start + best,
                       "heading": head, "snippet": snippet[:200], "old": old})
    scored.sort(key=lambda h: -float(h["score"]))
    out, per = [], Counter()
    for h in scored:
        if per[h["rel"]] < per_file:
            per[h["rel"]] += 1
            out.append(h)
        if len(out) >= limit:
            break
    return out


# ---------------------------------------------------------------- Smart Connections index

def read_ajson(path: Path, prefix: str = "") -> dict:
    """Smart Environment .ajson: one '"key": value,' per line; later lines win; null deletes."""
    out = {}
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            line = line.strip().rstrip(",")
            if not line:
                continue
            try:
                obj = json.loads("{" + line + "}")
            except json.JSONDecodeError:
                continue
            for key, value in obj.items():
                if prefix and not key.startswith(prefix):
                    continue
                key = key[len(prefix):]
                if value is None:
                    out.pop(key, None)
                else:
                    out[key] = value
    return out


def _emb_ref(rec: dict):
    """('file', name, index) for vectors in a binary mf_* file, ('inline', vec) for older records."""
    emb = (rec.get("embedding") or {}).get("default") or {}
    for name, ref in emb.items():
        if isinstance(ref, dict) and "file_i" in ref:
            return ("file", ref.get("file") or name, int(ref["file_i"]), ref.get("read_hash"))
    for model in (rec.get("embeddings") or {}).values():
        if isinstance(model, dict) and isinstance(model.get("vec"), list):
            return ("inline", model["vec"], None, None)
    return None


@dataclass
class SmartIndex:
    vault: Path
    dims: int = 384
    model: str = "?"
    sources: dict = field(default_factory=dict)   # rel -> (ref, stale)
    blocks: list = field(default_factory=list)    # (rel, block key, first line, ref, stale)
    _files: dict = field(default_factory=dict)

    def file(self, *parts: str) -> Path:
        """A file of the index; names read from the index are checked like any other path."""
        return vault_path(self.vault, PurePosixPath(".smart-env", *parts), dot=".smart-env")

    def available(self) -> bool:
        return self.file("smart_sources", "smart_sources.ajson").is_file()

    def load(self, blocks: bool = False) -> "SmartIndex":
        if not self.available():
            raise BrainError("no Smart Connections index in the vault yet (.smart-env); it builds while Obsidian runs")
        models_file = self.file("embedding_models", "embedding_models.ajson")
        if models_file.is_file():
            for rec in read_ajson(models_file).values():
                self.dims = int(rec.get("dims") or self.dims)
                self.model = rec.get("model_key") or self.model
        for rel, rec in read_ajson(self.file("smart_sources", "smart_sources.ajson"), "smart_sources:").items():
            ref = _emb_ref(rec)
            if not ref:
                continue
            try:
                mtime_ms = vault_path(self.vault, rel).stat().st_mtime * 1000
            except (OSError, BrainError):
                continue                                  # note deleted since, or a path we refuse
            imp = rec.get("last_import") or {}
            stale = mtime_ms > float(imp.get("mtime") or 0) + 2000 or bool(
                ref[3] and imp.get("hash") and ref[3] != imp.get("hash"))
            self.sources[rel] = (ref, stale)
            if blocks:
                for key, blk in (rec.get("blocks_data") or {}).items():
                    bref = _emb_ref(blk) if isinstance(blk, dict) else None
                    if bref:
                        first = (blk.get("lines") or [0])[0]
                        self.blocks.append((rel, key, first, bref, stale))
        return self

    def vector(self, kind: str, ref):
        if ref[0] == "inline":
            return ref[1]
        name, i = ref[1], ref[2]
        if (kind, name) not in self._files:
            arr = array("f")
            with open(self.file(kind, name), "rb") as fh:
                arr.frombytes(fh.read())
            if sys.byteorder == "big":
                arr.byteswap()
            self._files[(kind, name)] = arr
        arr, d = self._files[(kind, name)], self.dims
        if (i + 1) * d > len(arr):
            return None
        return arr[i * d:(i + 1) * d]

    def block_count(self) -> int:
        folder = self.file("smart_blocks")
        total = sum(p.lstat().st_size for p in folder.glob("mf_*")) if folder.is_dir() else 0
        return total // (4 * self.dims)


def _norm(v) -> float:
    return math.sqrt(sum(map(mul, v, v))) or 1.0


def nearest(idx: SmartIndex, query, exclude: set, limit: int, blocks: bool, brain: Brain) -> list:
    qn = _norm(query)
    out = []
    if blocks:
        for rel, key, first, ref, stale in idx.blocks:
            if rel in exclude:
                continue
            v = idx.vector("smart_blocks", ref)
            if v is not None:
                score = sum(map(mul, query, v)) / (qn * _norm(v))
                heading = " › ".join(p for p in key.split("#") if p)
                out.append({"score": round(score, 3), "rel": rel, "path": brain.show(rel), "line": first,
                            "heading": heading, "stale": stale, "old": bool(OLD_COPY.search(rel))})
    else:
        for rel, (ref, stale) in idx.sources.items():
            if rel in exclude:
                continue
            v = idx.vector("smart_sources", ref)
            if v is not None:
                score = sum(map(mul, query, v)) / (qn * _norm(v))
                out.append({"score": round(score, 3), "rel": rel, "path": brain.show(rel), "stale": stale,
                            "old": bool(OLD_COPY.search(rel))})
    out.sort(key=lambda h: -float(h["score"]) * (0.5 if h["old"] else 1.0))
    return out[:limit]


def related(brain: Brain, target: str, limit: int = 10, blocks: bool = False) -> list:
    rel = brain.rel(target)
    idx = SmartIndex(brain.vault).load(blocks=blocks)
    if rel not in idx.sources:
        if not brain.path(rel).exists():
            raise BrainError(f"no note {rel} in the vault")
        raise BrainError(f"{rel} has no embedding yet; Smart Connections adds it the next time Obsidian runs")
    query = idx.vector("smart_sources", idx.sources[rel][0])
    if query is None:
        raise BrainError(f"the embedding of {rel} is missing from the index file")
    return nearest(idx, query, {rel}, limit, blocks, brain)


def related_to_hits(brain: Brain, hits: list, limit: int) -> list:
    """Notes nearest in meaning to the centroid of the top three hit notes."""
    idx = SmartIndex(brain.vault)
    if not idx.available() or not hits:
        return []
    idx.load()
    seeds = [h["rel"] for h in hits if h["rel"] in idx.sources]
    seeds = list(dict.fromkeys(seeds))[:3]
    vecs = [v for v in (idx.vector("smart_sources", idx.sources[r][0]) for r in seeds) if v is not None]
    if not vecs:
        return []
    centroid = [sum(col) / len(vecs) for col in zip(*vecs)]
    return nearest(idx, centroid, {h["rel"] for h in hits}, limit, False, brain)


# ---------------------------------------------------------------- frontmatter (YAML subset)

def _scalar(raw: str):
    s = raw.strip()
    if not s:
        return ""
    if s[0] == '"':
        try:
            return json.loads(s)
        except ValueError:
            return s.strip('"')
    if s[0] == "'" and s.endswith("'") and len(s) > 1:
        return s[1:-1].replace("''", "'")
    if " #" in s:
        s = s.split(" #", 1)[0].rstrip()
    low = s.lower()
    if low in ("true", "false"):
        return low == "true"
    if low in ("null", "~"):
        return None
    return s


def _flow_items(inner: str) -> list:
    items, start, quote = [], 0, ""
    for i, ch in enumerate(inner):
        if quote:
            if ch == quote:
                quote = ""
        elif ch in "\"'":
            quote = ch
        elif ch == ",":
            items.append(inner[start:i])
            start = i + 1
    if inner[start:].strip():
        items.append(inner[start:])
    return [_scalar(x) for x in items]


def frontmatter_span(text: str):
    """(frontmatter lines, index of the line after the closing ---) or ([], 0)."""
    lines = text.split("\n")
    if not lines or lines[0].strip() != "---":
        return [], 0
    for j in range(1, len(lines)):
        if lines[j].strip() in ("---", "..."):
            return lines[1:j], j + 1
    return [], 0


def parse_frontmatter(text: str) -> dict:
    """Top-level scalars and lists; nested mappings are skipped."""
    fm, _ = frontmatter_span(text)
    data, key = {}, None
    for line in fm:
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        stripped = line.strip()
        if stripped.startswith("- ") or stripped == "-":
            if key is not None and isinstance(data.get(key), list):
                data[key].append(_scalar(stripped[1:]))
            continue
        if line[0] in " \t":
            if key is not None and data.get(key) == []:
                data[key] = {}                            # nested mapping: not parsed
            continue
        m = FM_KEY.match(line)
        if not m:
            key = None
            continue
        key, val = m.group(1).strip(), (m.group(2) or "").strip()
        if not val:
            data[key] = []
        elif val.startswith("[") and val.endswith("]"):
            data[key] = _flow_items(val[1:-1])
        else:
            data[key] = _scalar(val)
    return data


def yq(value: str) -> str:
    """A YAML scalar: plain when safe, else double-quoted (JSON escaping is valid YAML)."""
    if re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9 _./+()-]*", value) and value.lower() not in (
            "true", "false", "null", "yes", "no", "on", "off") and not value.endswith(" "):
        return value
    return json.dumps(value, ensure_ascii=False)


# ---------------------------------------------------------------- TaskNotes

@dataclass
class TaskCfg:
    folder: str = "TaskNotes/Tasks"
    tag: str = "task"
    method: str = "tag"
    prop_name: str = ""
    prop_value: str = ""
    title_in_filename: bool = True
    default_status: str = "open"
    default_priority: str = "normal"
    statuses: list = field(default_factory=lambda: ["none", "open", "in-progress", "done"])
    done: set = field(default_factory=lambda: {"done"})
    priorities: dict = field(default_factory=lambda: {"none": 0, "low": 1, "normal": 2, "high": 3})
    keys: dict = field(default_factory=dict)

    def k(self, canonical: str) -> str:
        return self.keys.get(canonical) or canonical


def task_cfg(brain: Brain) -> TaskCfg:
    d = brain.plugin_data("tasknotes")
    cfg = TaskCfg()
    cfg.folder = (d.get("tasksFolder") or cfg.folder).strip("/")
    cfg.tag = (d.get("taskTag") or cfg.tag).lstrip("#")
    cfg.method = d.get("taskIdentificationMethod") or cfg.method
    cfg.prop_name = d.get("taskPropertyName") or ""
    cfg.prop_value = str(d.get("taskPropertyValue") or "")
    cfg.title_in_filename = bool(d.get("storeTitleInFilename", True))
    cfg.default_status = d.get("defaultTaskStatus") or cfg.default_status
    cfg.default_priority = d.get("defaultTaskPriority") or cfg.default_priority
    if d.get("customStatuses"):
        cfg.statuses = [s["value"] for s in d["customStatuses"] if s.get("value")]
        cfg.done = {s["value"] for s in d["customStatuses"] if s.get("isCompleted")}
    if d.get("customPriorities"):
        cfg.priorities = {p["value"]: int(p.get("weight") or 0) for p in d["customPriorities"] if p.get("value")}
    cfg.keys = {k: v for k, v in (d.get("fieldMapping") or {}).items() if isinstance(v, str) and v}
    return cfg


def _as_list(value) -> list:
    if value in (None, "", {}):
        return []
    return [str(x) for x in value] if isinstance(value, list) else [str(value)]


def is_task(data: dict, cfg: TaskCfg) -> bool:
    if cfg.method == "property" and cfg.prop_name:
        return str(data.get(cfg.prop_name, "")).strip() == cfg.prop_value
    return cfg.tag in [t.lstrip("#") for t in _as_list(data.get("tags"))]


def _link_text(value: str) -> str:
    m = re.fullmatch(r"\[\[([^\]|]+)(?:\|([^\]]+))?\]\]", value.strip())
    return (m.group(2) or m.group(1).rsplit("/", 1)[-1]) if m else value


def list_tasks(brain: Brain, status: str = "open", context: str | None = None,
               lane: str | None = None, project: str | None = None) -> list:
    cfg = task_cfg(brain)
    out = []
    for rel, path in brain.iter_notes():
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        if not text.startswith("---"):
            continue
        data = parse_frontmatter(text)
        if not is_task(data, cfg):
            continue
        st = str(data.get(cfg.k("status")) or cfg.default_status)
        done = st in cfg.done
        if (status == "open" and done) or (status == "done" and not done):
            continue
        contexts = _as_list(data.get(cfg.k("contexts")))
        projects = _as_list(data.get(cfg.k("projects")))
        task_lane = str(data.get("hermes_lane") or "")
        if context and context.lstrip("@") not in contexts:
            continue
        if lane and task_lane != lane:
            continue
        if project and not any(project.lower() in p.lower() for p in projects):
            continue
        title = Path(rel).name[:-3] if cfg.title_in_filename else str(data.get(cfg.k("title")) or Path(rel).name[:-3])
        out.append({"title": title, "id": str(data.get(cfg.k("id")) or ""), "status": st, "done": done,
                    "priority": str(data.get(cfg.k("priority")) or cfg.default_priority),
                    "due": str(data.get(cfg.k("due")) or ""), "scheduled": str(data.get(cfg.k("scheduled")) or ""),
                    "completed": str(data.get(cfg.k("completedDate")) or ""),
                    "modified": str(data.get(cfg.k("dateModified")) or ""),
                    "contexts": contexts, "projects": [_link_text(p) for p in projects],
                    "lane": task_lane, "rel": rel, "path": brain.show(rel)})
    out.sort(key=lambda t: (bool(t["done"]), str(t["due"] or "9999"),
                         -cfg.priorities.get(str(t["priority"]), 0), str(t["title"]).lower()))
    return out


def _check_date(value: str | None, flag: str) -> str | None:
    if not value:
        return None
    try:
        date.fromisoformat(value)
    except ValueError:
        raise BrainError(f"{flag} wants YYYY-MM-DD, got {value!r}") from None
    return value


def safe_filename(title: str) -> str:
    name = re.sub(r'[\\/:*?"<>|#^\[\]]', " ", title)
    name = re.sub(r"\s+", " ", name).strip(" .")
    if not name:
        raise BrainError("the title has no usable characters for a file name")
    return name[:120].rstrip(" .")


def project_link(brain: Brain, value: str) -> str:
    """[[...]] link: a Heartbeat project brief when one matches, else the note or name given."""
    if value.startswith("[["):
        return value
    briefs = brain.path(PurePosixPath(brain.subdir, "Heartbeat", "projects"))
    if "/" not in value and briefs.is_dir():
        for p in briefs.glob("*.md"):
            if p.stem.lower() == value.lower():
                return f"[[{brain.subdir}/Heartbeat/projects/{p.stem}|{p.stem}]]"
    rel = brain.rel(value) if ("/" in value or value.startswith("vault:")) else value
    rel = rel[:-3] if rel.endswith(".md") else rel
    return f"[[{rel}|{rel.rsplit('/', 1)[-1]}]]" if "/" in rel else f"[[{rel}]]"


def task_add(brain: Brain, title: str, priority: str | None = None, due: str | None = None,
             scheduled: str | None = None, contexts=(), projects=(), lane: str | None = None,
             body: str = "", if_absent: bool = False, dry_run: bool = False, now: datetime | None = None,
             task_id: str | None = None) -> dict:
    """{'result': created|exists|dry-run, 'rel', 'id'[, 'content']}; never overwrites."""
    cfg = task_cfg(brain)
    now = now or datetime.now().astimezone()
    priority = priority or cfg.default_priority
    if priority not in cfg.priorities:
        raise BrainError(f"priority {priority!r} is not one of {', '.join(cfg.priorities)}")
    due, scheduled = _check_date(due, "--due"), _check_date(scheduled, "--scheduled")
    name = safe_filename(title) if cfg.title_in_filename else now.strftime("%y%m%d%H%M%S")
    rel = f"{cfg.folder}/{name}.md"
    path = brain.path(rel)

    def existing() -> dict:
        found = parse_frontmatter(path.read_text(encoding="utf-8", errors="replace"))
        return {"result": "exists", "rel": rel, "id": str(found.get(cfg.k("id")) or "")}
    if path.exists():
        if if_absent:
            return existing()
        raise Exists(f"a task already exists: {brain.show(rel)}")
    task_id = task_id or str(uuid.uuid4())
    iso = now.isoformat(timespec="seconds")
    fm = [f"{cfg.k('id')}: {yq(task_id)}"]
    if not cfg.title_in_filename:
        fm.append(f"{cfg.k('title')}: {yq(title)}")
    fm += [f"{cfg.k('status')}: {cfg.default_status}", f"{cfg.k('priority')}: {priority}"]
    if due:
        fm.append(f"{cfg.k('due')}: {due}")
    if scheduled:
        fm.append(f"{cfg.k('scheduled')}: {scheduled}")
    if contexts:
        fm.append(f"{cfg.k('contexts')}:")
        fm += [f"  - {yq(c.lstrip('@'))}" for c in contexts]
    if projects:
        fm.append(f"{cfg.k('projects')}:")
        fm += [f"  - {yq(project_link(brain, p))}" for p in projects]
    fm += [f"{cfg.k('dateCreated')}: {iso}", f"{cfg.k('dateModified')}: {iso}", "tags:", f"  - {cfg.tag}"]
    if lane:
        fm.append(f"hermes_lane: {yq(lane)}")
    content = "---\n" + "\n".join(fm) + "\n---\n"
    if body.strip():
        content += "\n" + body.strip() + "\n"
    if dry_run:
        return {"result": "dry-run", "rel": rel, "id": task_id, "content": content}
    try:
        write_new(path, content)
    except FileExistsError:
        if if_absent:
            return existing()
        raise Exists(f"a task already exists: {brain.show(rel)}") from None
    return {"result": "created", "rel": rel, "id": task_id}


def _set_fm_keys(fm: list, updates: dict, remove: set) -> list:
    """Replace or append top-level keys in frontmatter lines; drop keys in remove."""
    out, skip, done = [], False, set()
    for line in fm:
        m = FM_KEY.match(line) if line and line[0] not in " \t-" else None
        if m:
            key = m.group(1).strip()
            skip = False
            if key in remove:
                skip = True
                continue
            if key in updates:
                out.append(f"{key}: {updates[key]}")
                done.add(key)
                skip = True                                # drop the old value's list lines
                continue
        elif skip and (not line.strip() or line[0] in " \t" or line.lstrip().startswith("- ")):
            continue
        else:
            skip = False
        out.append(line)
    out += [f"{k}: {v}" for k, v in updates.items() if k not in done]
    return out


def find_task(brain: Brain, target: str) -> str:
    """Vault-relative path of a task given as id:<id>, a repo/vault path or vault:<path>."""
    if target.startswith("id:"):
        want = target[3:].strip()
        for t in list_tasks(brain, status="all"):
            if t["id"] == want:
                return str(t["rel"])
        raise BrainError(f"no task with id {want}")
    return brain.rel(target)


def task_set(brain: Brain, target: str, status: str | None = None, priority: str | None = None,
             due: str | None = None, scheduled: str | None = None, now: datetime | None = None,
             use_api: bool = True) -> str:
    cfg = task_cfg(brain)
    rel = find_task(brain, target)
    path = brain.path(rel)
    if not path.is_file():
        raise BrainError(f"no note {rel} in the vault")
    now = now or datetime.now().astimezone()
    updates, remove = {}, set()
    if status:
        if status not in cfg.statuses:
            raise BrainError(f"status {status!r} is not one of {', '.join(cfg.statuses)}")
        updates[cfg.k("status")] = status
        if status in cfg.done:
            updates[cfg.k("completedDate")] = now.date().isoformat()
        else:
            remove.add(cfg.k("completedDate"))
    if priority:
        if priority not in cfg.priorities:
            raise BrainError(f"priority {priority!r} is not one of {', '.join(cfg.priorities)}")
        updates[cfg.k("priority")] = priority
    if due:
        updates[cfg.k("due")] = _check_date(due, "--due")
    if scheduled:
        updates[cfg.k("scheduled")] = _check_date(scheduled, "--scheduled")
    if not updates:
        raise BrainError("nothing to change: pass --status, --priority, --due or --scheduled")
    updates[cfg.k("dateModified")] = now.isoformat(timespec="seconds")

    def change(text: str) -> str:
        if not is_task(parse_frontmatter(text), cfg):
            raise BrainError(f"{rel} is not a TaskNotes task (no '{cfg.tag}' tag)")
        fm, body_at = frontmatter_span(text)
        lines = text.split("\n")
        return "\n".join(["---"] + _set_fm_keys(fm, updates, remove) + ["---"] + lines[body_at:])
    if api_ready(brain, use_api) and rest_rewrite(brain, rel, change) is not None:
        return rel
    stat0 = path.stat()
    replace_guarded(path, change(path.read_text(encoding="utf-8")), stat0)
    return rel


def task_note(brain: Brain, target: str, text: str, now: datetime | None = None, use_api: bool = True) -> str:
    """Append one dated '> Hermes (...)' remark to a task's body, e.g. what Hermes verified."""
    cfg = task_cfg(brain)
    rel = find_task(brain, target)
    if not brain.path(rel).is_file():
        raise BrainError(f"no note {rel} in the vault")
    text = re.sub(r"\s+", " ", text).strip()
    if not text:
        raise BrainError("empty remark")
    now = now or datetime.now().astimezone()
    stamp = f"> Hermes ({now:%Y-%m-%d %H:%M}): "

    def change(current: str):
        if not is_task(parse_frontmatter(current), cfg):
            raise BrainError(f"{rel} is not a TaskNotes task (no '{cfg.tag}' tag)")
        if any(line.startswith("> Hermes (") and line.endswith(f"): {text}") for line in current.split("\n")):
            return None
        return current.rstrip("\n") + "\n\n" + stamp + text + "\n"
    path = brain.path(rel)
    if api_ready(brain, use_api) and rest_rewrite(brain, rel, change) is not None:
        return rel
    stat0 = path.stat()
    new = change(path.read_text(encoding="utf-8"))
    if new is not None:
        replace_guarded(path, new, stat0)
    return rel


# ---------------------------------------------------------------- operator questions

QUESTIONS = "Hermes/Questions"      # one note per question (ask), or a topic folder of question notes
QUESTION_HEAD = re.compile(r"Q\d+\b")
ANSWER_SLOT = re.compile(r"^\*\*Answer:?\*\*:?[ \t]*(.*)$")
LINK_TARGET = re.compile(r"\[\[([^\[\]|#\n]+)|\]\(<?([^()<>#\n]+)")    # [[target or ](target
Q_PRIORITIES = ("high", "normal", "low")
Q_CLOSED = {"resolved", "closed", "done"}


def answer_slots(text: str) -> list:
    """(heading, answer) for each '## Qn' section above '## Resolved' in a question note.

    The answer is what follows the section's **Answer:** line up to the next heading of level 1
    or 2, without '> Hermes' remarks: the obsidian-operator-qa format lanes use for longer sets."""
    _, body_at = frontmatter_span(text)
    out, cur, slot, fence = [], None, None, False
    for line in text.split("\n")[body_at:]:
        if FENCE.match(line):
            fence = not fence
        m = None if fence else HEADING.match(line)
        if m and len(m.group(1)) <= 2:
            if cur is not None:
                out.append((cur, "\n".join(slot or []).strip()))
            cur, slot = None, None
            title = heading_title(m)
            if len(m.group(1)) == 2 and title.lower().startswith("resolved"):
                break
            if len(m.group(1)) == 2 and QUESTION_HEAD.match(title):
                cur = title
            continue
        if cur is None:
            continue
        if slot is None:
            found = ANSWER_SLOT.match(line.strip())
            if found:
                slot = [found.group(1)]
        elif not line.lstrip().startswith("> Hermes"):
            slot.append(line)
    if cur is not None:
        out.append((cur, "\n".join(slot or []).strip()))
    return out


def _question(brain: Brain, rel: str, text: str) -> dict | None:
    data = parse_frontmatter(text)
    single = str(data.get("type") or "").lower() == "question"
    slots = answer_slots(text)
    if not single and not slots:
        return None                                       # an index such as "00 Start here"
    st = str(data.get("status") or "open").strip().lower()
    answer = data.get("answer")
    answer = "" if answer in (None, [], {}) else str(answer).strip()
    answered = sum(1 for _, a in slots if a) + (1 if answer else 0)
    state = "closed" if st in Q_CLOSED else "answered" if (st == "answered" or answered) else "waiting"
    project = data.get("project") or ""
    if isinstance(project, list):
        project = project[0] if project else ""
    return {"title": Path(rel).name[:-3], "id": str(data.get("id") or ""), "state": state, "status": st,
            "priority": str(data.get("priority") or "normal").lower(), "due": str(data.get("due") or ""),
            "project": _link_text(str(project)) if project else "",
            "lane": str(data.get("lane") or data.get("hermes_lane") or ""), "answer": answer,
            "questions": len(slots) or 1, "answered": answered, "kind": "question" if single else "set",
            "rel": rel, "path": brain.show(rel)}


def list_questions(brain: Brain, status: str = "open", lane: str | None = None,
                   project: str | None = None) -> list:
    """Question notes under Hermes/Questions with a state: waiting (no answer yet), answered (he
    answered and Hermes has not closed it) or closed. status: open (waiting and answered),
    waiting, answered, closed or all. Answered come first, then pressing (priority high)."""
    if not brain.has_folder(brain.path(QUESTIONS)):
        return []
    out = []
    for rel, path in brain.iter_notes(QUESTIONS):
        try:
            q = _question(brain, rel, path.read_text(encoding="utf-8", errors="replace"))
        except OSError:
            continue
        if q is None or (status == "open" and q["state"] == "closed"):
            continue
        if status in ("waiting", "answered", "closed") and q["state"] != status:
            continue
        if (lane and q["lane"] != lane) or (project and project.lower() not in q["project"].lower()):
            continue
        out.append(q)
    order, rank = {"answered": 0, "waiting": 1, "closed": 2}, {"high": 0, "normal": 1, "low": 2}
    out.sort(key=lambda q: (order[q["state"]], rank.get(q["priority"], 1), q["due"] or "9999", q["rel"].lower()))
    return out


def questions_brief(qs: list) -> str:
    """One line for preflight: answered and waiting questions, by lane."""
    def by_lane(items) -> str:
        count = {}
        for q in items:
            key = q["lane"] or q["project"] or "no lane"
            count[key] = count.get(key, 0) + 1
        return ", ".join(f"{k} {v}" for k, v in sorted(count.items()))
    ans = [q for q in qs if q["state"] == "answered"]
    wait = [q for q in qs if q["state"] == "waiting"]
    hot = sum(1 for q in wait if q["priority"] == "high")
    line = f"Questions: {len(ans)} answered" + (f" ({by_lane(ans)})" if ans else "")
    line += f", {len(wait)} waiting on him"
    if wait:
        line += f" ({hot} pressing; {by_lane(wait)})" if hot else f" ({by_lane(wait)})"
    return line + ". List: vault_brain.py questions"


def ask(brain: Brain, question: str, title: str | None = None, options=(), suggest: str | None = None,
        until: str | None = None, context: str = "", priority: str = "normal", due: str | None = None,
        project: str | None = None, lane: str | None = None, if_absent: bool = False,
        dry_run: bool = False, now: datetime | None = None, qid: str | None = None) -> dict:
    """One question as Hermes/Questions/<title>.md, answered in its 'answer' property (a number
    from the options or his own words). {'result': created|exists|dry-run, 'rel', 'id'[, 'content']}."""
    question = re.sub(r"\s+", " ", question).strip()
    if not question:
        raise BrainError("empty question")
    if priority not in Q_PRIORITIES:
        raise BrainError(f"priority {priority!r} is not one of {', '.join(Q_PRIORITIES)}")
    due = _check_date(due, "--due")
    now = now or datetime.now().astimezone()
    name = safe_filename(title or question.rstrip("?").strip())
    if len(name) > 80:
        name = name[:80].rsplit(" ", 1)[0].rstrip(" .,;:")
    rel = f"{QUESTIONS}/{name}.md"
    path = brain.path(rel)

    def existing() -> dict:
        found = parse_frontmatter(path.read_text(encoding="utf-8", errors="replace"))
        return {"result": "exists", "rel": rel, "id": str(found.get("id") or "")}
    if path.exists():
        if if_absent:
            return existing()
        raise Exists(f"a question already exists: {brain.show(rel)}")
    qid = qid or str(uuid.uuid4())
    fm = ["type: question", "status: open", f"priority: {priority}"] + ([f"due: {due}"] if due else [])
    fm += [f"project: {yq(project_link(brain, project))}"] if project else []
    fm += [f"lane: {yq(lane)}"] if lane else []
    fm += [f"asked: {now.isoformat(timespec='seconds')}", f"id: {yq(qid)}", 'answer: ""', "tags:", "  - question"]
    body = [question] + (["", context.strip()] if context.strip() else [])
    if options:
        body += ["", "**Options:** type the number, or your own words, in `answer` at the top.", ""]
        body += [f"{n}. {' '.join(str(o).split())}" for n, o in enumerate(options, 1)]
    else:
        body += ["", "**Answer** in `answer` at the top: a few words are enough."]
    body += ["", f"**Hermes suggests:** {' '.join(suggest.split())}"] if suggest else []
    body += ["", f"**Until you answer:** {' '.join(until.split())}"] if until else []
    content = "---\n" + "\n".join(fm) + "\n---\n\n" + "\n".join(body) + "\n"
    if dry_run:
        return {"result": "dry-run", "rel": rel, "id": qid, "content": content}
    try:
        write_new(path, content)
    except FileExistsError:
        if if_absent:
            return existing()
        raise Exists(f"a question already exists: {brain.show(rel)}") from None
    return {"result": "created", "rel": rel, "id": qid}


def find_question(brain: Brain, target: str) -> str:
    """Vault-relative path of a question given as id:<id>, a vault path or vault:<path>."""
    if target.startswith("id:"):
        want = target[3:].strip()
        for q in list_questions(brain, status="all"):
            if q["id"] == want:
                return str(q["rel"])
        raise BrainError(f"no question with id {want}")
    rel = brain.rel(target)
    if brain.path(QUESTIONS) not in brain.path(rel).parents:
        raise BrainError(f"{rel} is not under {QUESTIONS}/")
    return rel


def question_update(brain: Brain, target: str, updates: dict, remark: str = "",
                    now: datetime | None = None, use_api: bool = True) -> str:
    """Set frontmatter keys on a question note (his text untouched), plus an optional dated remark."""
    rel = find_question(brain, target)
    path = brain.path(rel)
    if not path.is_file():
        raise BrainError(f"no note {rel} in the vault")
    now = now or datetime.now().astimezone()
    remark = " ".join(remark.split())
    stamp = f"> Hermes ({now:%Y-%m-%d %H:%M}): "

    def change(current: str):
        fm, body_at = frontmatter_span(current)
        lines = current.split("\n")
        head = ["---"] + _set_fm_keys(fm, updates, set()) + ["---"]
        new = "\n".join(head + lines[body_at:]) if body_at else "\n".join(head + [""] + lines)
        if remark and not any(x.startswith("> Hermes (") and x.endswith(f"): {remark}") for x in lines):
            new = new.rstrip("\n") + "\n\n" + stamp + remark + "\n"
        return None if new == current else new
    if api_ready(brain, use_api) and rest_rewrite(brain, rel, change) is not None:
        return rel
    stat0 = path.stat()
    new = change(path.read_text(encoding="utf-8"))
    if new is not None:
        replace_guarded(path, new, stat0)
    return rel


def question_set(brain: Brain, target: str, project: str | None = None, lane: str | None = None,
                 priority: str | None = None, due: str | None = None, use_api: bool = True) -> str:
    updates = {}
    if project:
        updates["project"] = yq(project_link(brain, project))
    if lane:
        updates["lane"] = yq(lane)
    if priority:
        if priority not in Q_PRIORITIES:
            raise BrainError(f"priority {priority!r} is not one of {', '.join(Q_PRIORITIES)}")
        updates["priority"] = priority
    if due:
        updates["due"] = _check_date(due, "--due")
    if not updates:
        raise BrainError("nothing to change: pass --project, --lane, --priority or --due")
    return question_update(brain, target, updates, use_api=use_api)


def question_close(brain: Brain, target: str, note: str, now: datetime | None = None,
                   use_api: bool = True) -> str:
    """After his answer is recorded in the project docs: status resolved and what Hermes did."""
    if not note.strip():
        raise BrainError("say what Hermes did with the answer (--note)")
    now = now or datetime.now().astimezone()
    return question_update(brain, target, {"status": "resolved", "resolved": now.date().isoformat()},
                           note, now, use_api)


# ---------------------------------------------------------------- records hold, and his answer to a question

def _fold(text: str) -> str:
    """Case and accents removed, for comparing words and paths."""
    return "".join(c for c in unicodedata.normalize("NFKD", text.casefold()) if not unicodedata.combining(c))


def _words(text: str) -> str:
    """The words of text, one space around each, so that ' lease ' is not found in 'release'."""
    return f" {' '.join(tokens(_fold(text)))} "


def _load_holds(path: Path) -> list:
    """[(folded path rules, word rules)] of the hold list; raises on anything but a complete list.

    {"holds": [{"id": "...", "source": "...", "paths": ["Folder/**", "Note.md"], "words": ["..."]}]}"""
    data = json.loads(path.read_text(encoding="utf-8"))
    if set(data) != {"holds"} or not isinstance(data["holds"], list) or not data["holds"]:
        raise ValueError("hold list")
    out = []
    for hold in data["holds"]:
        if set(hold) != {"id", "source", "paths", "words"}:
            raise ValueError("hold fields")
        for value in (hold["paths"], hold["words"]):
            if not isinstance(value, list) or not value:
                raise ValueError("hold without paths or words")
        if not all(isinstance(v, str) and v.strip() for v in (hold["id"], hold["source"], *hold["paths"], *hold["words"])):
            raise ValueError("empty hold value")
        paths, words = [_fold(p) for p in hold["paths"]], [_words(w) for w in hold["words"]]
        bases = [p.removesuffix("/**") for p in paths]
        if any(re.search(r"^/|[*?\[]", b) or posixpath.normpath(b) != b for b in bases) or not all(
                w.strip() for w in words):
            raise ValueError("hold rule that matches nothing")
        out.append((paths, words))
    return out


def _secret_patterns() -> list:
    """vault_sync's token patterns, read anew from the script beside this one (also when it is not importable)."""
    name = f"_vault_sync_{uuid.uuid4().hex}"
    spec = importlib.util.spec_from_file_location(name, SYNC_SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module                            # its dataclasses look their module up there
    try:
        spec.loader.exec_module(module)
    finally:
        sys.modules.pop(name, None)
    if not module.HOLD_PATTERNS:
        raise ValueError("no secret patterns")
    return [pattern for _, pattern in module.HOLD_PATTERNS]


def _held(rel: str, text: str, holds: list) -> bool:
    """Whether a hold names the note's path, a path it links to, or a word in its path or text."""
    places = [rel]
    for link in LINK_TARGET.finditer(text):
        target = unquote(link.group(1) or link.group(2)).strip().lstrip("/")
        places += [target, posixpath.join(posixpath.dirname(rel), target)]
    places = {_fold(posixpath.normpath(p)) for p in places}
    places |= {p + ".md" for p in places}
    words = _words(f"{rel}\n{text}")
    for paths, held_words in holds:
        for rule in paths:
            base = rule.removesuffix("/**")
            if base in places or (base != rule and any(p.startswith(base + "/") for p in places)):
                return True
        if any(w in words for w in held_words):
            return True
    return False


def check_writable(brain: Brain, rel: str, data: bytes) -> str:
    """Whether the note at rel, holding exactly these bytes, may be changed: 'ok', 'hold' (records hold),
    'secret' (a key or token in it) or 'hold_list' (the hold list or the token patterns cannot be read, so
    nothing may). Both are read anew each time. The Console calls this too: only 'ok' allows a write."""
    try:
        holds, patterns = _load_holds(HOLD_LIST), _secret_patterns()
    except Exception:                                     # whatever is wrong with them, nothing is written
        return "hold_list"
    text = data.decode("utf-8", errors="replace")
    if _held(rel, text, holds):
        return "hold"
    return "secret" if any(p.search(text) for p in patterns) else "ok"


NOT_WRITABLE = {
    "hold": "is under the records hold; its answer cannot be changed here",
    "secret": "holds what looks like a key or token; its answer cannot be changed here",
    "hold_list": "cannot be answered here: the hold list (integrations/obsidian/vault_write.json) "
                 "or the token patterns are missing or broken",
}


def _property_answer(text: str) -> str:
    """The 'answer' property with every line of a longer value, as Obsidian writes them ('answer: |-')."""
    fm, _ = frontmatter_span(text)
    found = [(i, m) for i, m in enumerate(map(FM_KEY.match, fm)) if m and m.group(1).strip().strip("\"'") == "answer"]
    if not found:
        return ""
    at, m = found[0]
    if len(found) > 1 or m.group(1).strip() != "answer":
        raise BrainError("the 'answer' property is there twice or in quotes; correct the note in Obsidian first")
    first, more = (m.group(2) or "").strip(), []
    for line in fm[at + 1:]:
        if line.strip() and line[0] not in " \t" and not line.startswith("- "):
            break
        more.append(line)
    rest = textwrap.dedent("\n".join(more)).strip("\n")
    if rest.strip():
        return (rest if re.fullmatch(r"[|>][0-9+-]*", first) else f"{first}\n{rest}").strip()
    value = _scalar(first)
    if value is None or first in ("[]", "{}"):
        return ""
    return value.strip() if isinstance(value, str) else first


def question_answers(text: str) -> dict:
    """{slot: answer}: '' for the 'answer' property of a single question, 'Q1', 'Q2', ... for a set's sections."""
    out = {}
    if str(parse_frontmatter(text).get("type") or "").lower() == "question":
        out[""] = _property_answer(text)
    for head, found in answer_slots(text):
        key = QUESTION_HEAD.match(head).group(0)
        if key in out:
            raise BrainError(f"the note has two {key} sections; number them apart first")
        out[key] = found
    if not out:
        raise BrainError("the note holds no question")
    return out


def _put_answer(text: str, slot: str, new: str) -> str:
    """text with one answer replaced; '> Hermes' remarks under a slot stay, below the answer."""
    lines = text.split("\n")
    fm, body_at = frontmatter_span(text)
    if not slot:
        return "\n".join(["---"] + _set_fm_keys(fm, {"answer": yq(new)}, set()) + ["---"] + lines[body_at:])
    at, end, inside, fence = None, len(lines), False, False
    for i in range(body_at, len(lines)):                  # the same walk as answer_slots
        if FENCE.match(lines[i]):
            fence = not fence
        m = None if fence else HEADING.match(lines[i])
        if m and len(m.group(1)) <= 2:
            if inside:
                end = i
                break
            q = QUESTION_HEAD.match(heading_title(m)) if len(m.group(1)) == 2 else None
            inside = bool(q and q.group(0) == slot)
        elif inside and at is None and ANSWER_SLOT.match(lines[i].strip()):
            at = i
    if at is None:
        raise BrainError(f"{slot} has no **Answer:** line to answer under")
    marker, inline = lines[at].rstrip(), ANSWER_SLOT.match(lines[at].strip()).group(1)
    marker = marker[:len(marker) - len(inline)].rstrip()
    block = [marker, "", *new.split("\n"), ""]
    for line in lines[at + 1:end]:
        if line.lstrip().startswith("> Hermes"):
            block += [line, ""]
    return "\n".join(lines[:at] + block + lines[end:])


def answer(brain: Brain, target: str, text: str | None = None, slot: str | None = None,
           version: str | None = None, replace: bool = False, use_api: bool = True) -> dict:
    """Show (no text) or save the operator's answer to one question, in the place he would type it himself.

    {'result': shown|saved|unchanged, 'rel', 'version', 'answers'[, 'before']}. version is the SHA-256 of the
    note's bytes; a given one that no longer fits is refused. An answer that is there is replaced only with
    replace and the version it was shown with. The note's status stays: an answer approves nothing by itself."""
    rel = find_question(brain, target)
    path = brain.path(rel)
    if not path.is_file():
        raise BrainError(f"no note {rel} in the vault")
    key = (slot or "").strip().upper()
    if text is not None:
        text = text.replace("\r\n", "\n").strip()
        if not text:
            raise BrainError("empty answer")
        if any(unicodedata.category(c) == "Cc" and c not in "\n\t" for c in text):
            raise BrainError("the answer holds a control character")
    if replace and not version:
        raise BrainError("to replace an answer, pass the version it was shown with (--version)")
    out = {"result": "shown", "rel": rel}

    def look(data: bytes) -> dict:
        """The answers in the note, once it may be changed and the slot is there."""
        verdict = check_writable(brain, rel, data)
        if verdict != "ok":
            raise BrainError(f"{rel} {NOT_WRITABLE[verdict]}")
        if b"\r" in data or data.startswith(b"\xef\xbb\xbf"):
            raise BrainError(f"{rel} has Windows line endings or a byte order mark; answer it in Obsidian")
        answers = question_answers(data.decode("utf-8"))
        if key not in answers and (key or text is not None):
            slots = ", ".join(k for k in answers if k)
            raise BrainError(f"{rel} has no {key}" + (f", only {slots}" if slots else "") if key
                             else f"{rel} is a question set; pass --slot ({slots})")
        out.update(version=hashlib.sha256(data).hexdigest(), answers=answers)
        return answers

    def change(current: str):
        answers = look(current.encode("utf-8"))
        before = answers[key]
        now = f"Its version is {out['version']}" + (f" and its answer:\n{before}" if before else ", without an answer")
        if version and version != out["version"]:
            raise Exists(f"{rel} changed since version {version}. {now}")
        if before == text:
            out["result"] = "unchanged"
            return None
        if str(parse_frontmatter(current).get("status") or "").strip().lower() in Q_CLOSED:
            raise BrainError(f"{rel} is closed; ask again instead")
        if before and not replace:
            raise Exists(f"{rel} is already answered. {now}")
        if any(p.search(text) for p in _secret_patterns()):
            raise BrainError("the answer holds what looks like a key or token; keep those out of the vault")
        new = _put_answer(current, key, text)
        if question_answers(new) != {**answers, key: text}:
            raise BrainError("this answer would not read back as written: a '# ' or '## ' heading, an open "
                             "code fence or a '> Hermes' line in it?")
        out.update(result="saved", version=hashlib.sha256(new.encode("utf-8")).hexdigest(),
                   answers={**answers, key: text}, before=before)
        return new
    look(path.read_bytes())                               # the REST API would hide line endings
    if text is None:
        return out
    if api_ready(brain, use_api) and rest_rewrite(brain, rel, change) is not None:
        return out
    stat0 = path.stat()
    new = change(path.read_bytes().decode("utf-8"))
    if new is not None:
        replace_guarded(path, new, stat0)
    return out


# ---------------------------------------------------------------- daily note log

def moment(fmt: str, d: date) -> str:
    """The subset of moment.js date formats daily notes use."""
    if len(fmt) > FORMAT_MAX:
        raise BrainError(f"daily note format is longer than {FORMAT_MAX} characters")
    out = []
    for m in re.finditer(r"\[([^\]]*)\]|YYYY|YY|MMMM|MMM|MM|M|DD|D|dddd|ddd|[^\[A-Za-z]+|.", fmt):
        tok = m.group(0)
        if m.group(1) is not None:
            out.append(m.group(1))
        elif tok == "YYYY":
            out.append(f"{d.year:04d}")
        elif tok == "YY":
            out.append(f"{d.year % 100:02d}")
        elif tok == "MMMM":
            out.append(d.strftime("%B"))
        elif tok == "MMM":
            out.append(d.strftime("%b"))
        elif tok == "MM":
            out.append(f"{d.month:02d}")
        elif tok == "M":
            out.append(str(d.month))
        elif tok == "DD":
            out.append(f"{d.day:02d}")
        elif tok == "D":
            out.append(str(d.day))
        elif tok == "dddd":
            out.append(d.strftime("%A"))
        elif tok == "ddd":
            out.append(d.strftime("%a"))
        elif not re.search(r"[A-Za-z]", tok):
            out.append(tok)
        else:
            raise BrainError(f"daily note format {fmt!r}: token {tok!r} is not supported here")
    return "".join(out)


def daily_cfg(brain: Brain) -> dict:
    p = brain.path(".obsidian/daily-notes.json", dot=".obsidian")
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        d = {}
    return {"folder": (d.get("folder") or "").strip("/"), "format": d.get("format") or "YYYY-MM-DD",
            "template": (d.get("template") or "").strip("/")}


def daily_rel(brain: Brain, d: date) -> str:
    cfg = daily_cfg(brain)
    name = moment(cfg["format"], d) + ".md"
    return f"{cfg['folder']}/{name}" if cfg["folder"] else name


def render_template(text: str, d: date, now: datetime, title: str) -> str:
    """Core Templates placeholders: {{title}}, {{date}}, {{time}}, {{date:FORMAT}}."""
    def rep(m):
        name, fmt = m.group(1), m.group(2)
        try:
            if name == "title":
                return title
            if name == "date":
                return moment(fmt or "YYYY-MM-DD", d)
            if name == "time" and not fmt:
                return now.strftime("%H:%M")
        except BrainError:
            pass
        return m.group(0)
    return re.sub(r"\{\{\s*(title|date|time)(?::([^}]{0,%d})|\s*)\}\}" % FORMAT_MAX, rep, text)


def insert_in_section(text: str, heading: str, entry: str) -> str:
    """Add entry as the last line of the heading's section, adding the heading at the end if missing."""
    lines = text.split("\n")
    level = len(heading) - len(heading.lstrip("#"))
    try:
        idx = next(i for i, line in enumerate(lines) if line.strip() == heading)
    except StopIteration:
        base = text.rstrip("\n")
        return (base + "\n\n" if base else "") + heading + "\n" + entry + "\n"
    j = idx + 1
    while j < len(lines):
        m = HEADING.match(lines[j])
        if m and len(m.group(1)) <= level:
            break
        j += 1
    k = j
    while k > idx + 1 and not lines[k - 1].strip():
        k -= 1
    lines.insert(k, entry)
    if k + 1 < len(lines) and lines[k + 1].strip() and HEADING.match(lines[k + 1]):
        lines.insert(k + 1, "")
    return "\n".join(lines)


def section_lines(text: str, heading: str) -> list:
    lines = text.split("\n")
    level = len(heading) - len(heading.lstrip("#"))
    out, inside = [], False
    for line in lines:
        m = HEADING.match(line)
        if inside and m and len(m.group(1)) <= level:
            break
        if inside:
            out.append(line)
        if line.strip() == heading:
            inside = True
    return out


def rest_port(brain: Brain) -> int | None:
    port = brain.plugin_data("obsidian-local-rest-api").get("port")
    try:
        return int(port) if port else None
    except (TypeError, ValueError):
        return None


def port_open(port: int) -> bool:
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=0.4):
            return True
    except OSError:
        return False


def api_ready(brain: Brain, use_api: bool = True) -> bool:
    """True when the vault's REST API port answers and the obsidian-control helper exists."""
    port = rest_port(brain) if use_api else None
    return bool(port and port_open(port) and API_HELPER.is_file())


def _api(brain: Brain, *args: str, stdin: str | None = None) -> subprocess.CompletedProcess:
    env = dict(os.environ, OBSIDIAN_VAULT_PATH=str(brain.vault), PYTHONIOENCODING="utf-8")
    return subprocess.run([sys.executable, str(API_HELPER), *args], env=env, input=stdin,
                          capture_output=True, text=True, encoding="utf-8", timeout=60)


def rest_rewrite(brain: Brain, rel: str, change, attempts: int = 3):
    """Rewrite a note through the running Obsidian, version-checked (read, change, write --if-match).

    change(text) returns the new text, or None to leave the note alone. Returns True
    (written), False (nothing to change) or None when the API could not read the note,
    so the caller falls back to a guarded file write. Raises Exists when the note
    changed under every attempt: someone is typing in it.
    """
    brain.path(rel)                                       # refuse a bad path before Obsidian sees it
    for _ in range(attempts):
        res = _api(brain, "read", rel)
        version = re.search(r"version=(\S+)", res.stderr or "")
        if res.returncode != 0 or not version:
            return None
        new = change(res.stdout)
        if new is None or new == res.stdout:
            return False
        res = _api(brain, "write", rel, "--if-match", version.group(1), "--file", "-", stdin=new)
        if res.returncode == 0:
            return True
        if res.returncode != 3:
            raise BrainError(f"REST write of {rel} failed: {(res.stderr or '').strip()[:200]}")
    raise Exists(f"{rel} kept changing during the edit (open and being typed in?); re-run later")


def tidy_log(text: str) -> str:
    """Drop blank lines between two list items inside the Hermes log section (a loose list)."""
    lines = text.split("\n")
    level = len(LOG_HEADING) - len(LOG_HEADING.lstrip("#"))
    try:
        start = next(i for i, line in enumerate(lines) if line.strip() == LOG_HEADING)
    except StopIteration:
        return text
    end = start + 1
    while end < len(lines):
        m = HEADING.match(lines[end])
        if m and len(m.group(1)) <= level:
            break
        end += 1
    out, blanks, after_item = [], [], False               # blanks wait for the next line with text
    for line in lines[start + 1:end]:
        if not line.strip():
            blanks.append(line)
            continue
        item = line.lstrip().startswith("- ")
        if not (after_item and item):
            out += blanks
        out.append(line)
        blanks, after_item = [], item
    return "\n".join(lines[:start + 1] + out + blanks + lines[end:])


def log_line(brain: Brain, text: str, lane: str = "", day: date | None = None,
             now: datetime | None = None, use_api: bool = True, dry_run: bool = False) -> tuple:
    """(result, rel, entry): one line under '# Hermes log' in the day's daily note."""
    now = now or datetime.now().astimezone()
    day = day or now.date()
    text = re.sub(r"\s+", " ", text).strip()
    if not text:
        raise BrainError("empty log text")
    who = f"{lane} " if lane else ""
    entry = f"- {who}({now:%H:%M}): {text}"
    rel = daily_rel(brain, day)
    path = brain.path(rel)
    if dry_run:
        return ("would append" if path.exists() else "would create"), rel, entry
    if not path.exists():
        cfg = daily_cfg(brain)
        content = ""
        if cfg["template"]:
            tpl = brain.path(cfg["template"] if cfg["template"].endswith(".md") else cfg["template"] + ".md")
            if tpl.is_file():
                content = render_template(tpl.read_text(encoding="utf-8"), day, now, path.name[:-3])
        try:
            write_new(path, insert_in_section(content, LOG_HEADING, entry))
            return "created", rel, entry
        except FileExistsError:
            pass                                          # someone made it just now: append below

    def change(current: str):
        for line in section_lines(current, LOG_HEADING):
            if line.startswith(f"- {who}(") and line.endswith(f"): {text}"):
                return None
        return tidy_log(insert_in_section(current, LOG_HEADING, entry))
    if api_ready(brain, use_api):
        done = rest_rewrite(brain, rel, change)
        if done is not None:
            return ("appended (REST API)" if done else "already logged"), rel, entry
    stat0 = path.stat()
    new = change(path.read_text(encoding="utf-8"))
    if new is None:
        return "already logged", rel, entry
    replace_guarded(path, new, stat0)
    return "appended", rel, entry


# ---------------------------------------------------------------- status

STARTUP_GRACE = 120         # seconds after launch in which Obsidian and plugins rewrite their own settings


PROC = Path("/proc")        # where it is missing (macOS), ps is asked instead
PS = ["ps", "-A", "-ww", "-o", "etime=", "-o", "args="]        # -ww: never cut a command short
PS_ROW = re.compile(r"\s*(?:(?:(\d+)-)?(\d+):)?(\d+):(\d\d)(?:\s+(.*))?")   # [[days-]hours:]minutes:seconds args


class ProcessesUnknown(BrainError):
    """The process list could not be read, so Obsidian may be open."""


def _operator_obsidian(cmd: str, flags: int = 0) -> bool:
    """True for the operator's Obsidian main process: not a helper (--type=) and not a
    scratch copy (headless render checks run with their own --user-data-dir)."""
    if "--type=" in cmd or "--user-data-dir=" in cmd or "--ozone-platform=headless" in cmd:
        return False
    return "obsidian/app.asar" in cmd or bool(re.search(r"(^|/)obsidian( |$)", cmd, flags))


def _started_by_ps() -> datetime | None:
    """obsidian_started() without /proc. The Mac's program is 'Obsidian', so case is ignored here."""
    try:
        res = subprocess.run(PS, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=10)
    except (OSError, subprocess.SubprocessError) as exc:
        raise ProcessesUnknown("ps could not be run") from exc
    rows = [PS_ROW.fullmatch(line.rstrip()) for line in res.stdout.split("\n") if line.strip()]
    if res.returncode != 0 or not rows:
        raise ProcessesUnknown("ps failed or listed nothing")
    ages = []
    for row in filter(None, rows):
        days, hours, minutes, seconds, cmd = row.groups()
        if _operator_obsidian(cmd or "", re.I):
            ages.append(timedelta(days=int(days or 0), hours=int(hours or 0), minutes=int(minutes),
                                  seconds=int(seconds)))
    if ages:
        return datetime.now().astimezone() - max(ages)
    if None in rows:                                      # an unread line may be Obsidian
        raise ProcessesUnknown("ps gave a line that cannot be read")
    return None


def obsidian_started() -> datetime | None:
    """Start time of the operator's Obsidian, None when it is closed.

    Without /proc, raises ProcessesUnknown when ps cannot tell."""
    if not PROC.is_dir():
        return _started_by_ps()
    try:
        btime = int(next(line.split()[1] for line in Path("/proc/stat").read_text().splitlines()
                         if line.startswith("btime ")))
        hz = os.sysconf("SC_CLK_TCK")
    except (OSError, StopIteration, ValueError):
        return None
    first = None
    for pid in os.listdir("/proc"):
        if not pid.isdigit():
            continue
        try:
            cmd = Path(f"/proc/{pid}/cmdline").read_bytes().replace(b"\0", b" ").decode("utf-8", "replace")
            if not _operator_obsidian(cmd):
                continue
            ticks = int(Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[19])
        except (OSError, ValueError, IndexError):
            continue
        t = btime + ticks / hz
        first = t if first is None else min(first, t)
    return datetime.fromtimestamp(first).astimezone() if first is not None else None


def obsidian_running() -> bool:
    """False only when Obsidian is known to be closed."""
    try:
        return obsidian_started() is not None
    except ProcessesUnknown:
        return True


def settings_changed_since(brain: Brain, started: datetime) -> list:
    """Settings files written after Obsidian's launch (its own startup writes excluded).

    One a tool wrote is not loaded yet: core files (daily-notes.json, templates.json, ...)
    load at the next start, a plugin's data.json at its next load unless the plugin reloads
    it itself. One the operator changed in Obsidian's settings is already live.
    """
    cut = started.timestamp() + STARTUP_GRACE
    conf = brain.path(".obsidian", dot=".obsidian")
    out = [p.name for p in sorted(conf.glob("*.json"))
           if not p.name.startswith("workspace") and p.lstat().st_mtime > cut]
    for p in sorted(conf.glob("plugins/*/data.json")):
        try:
            p = brain.path(p.relative_to(brain.vault), dot=".obsidian")
            main = brain.path(p.with_name("main.js").relative_to(brain.vault), dot=".obsidian")
        except BrainError:
            continue                                      # a symlinked plugin: not read
        if p.stat().st_mtime > cut:
            live = main.is_file() and "onExternalSettingsChange" in main.read_text(encoding="utf-8", errors="replace")
            out.append(f"plugins/{p.parent.name}/data.json" + (" (reloads itself)" if live else ""))
    return out


def status(brain: Brain) -> dict:
    try:
        started, known = obsidian_started(), True
    except ProcessesUnknown:
        started, known = None, False
    out = {"vault": str(brain.vault),
           "obsidian": f"running since {started:%Y-%m-%d %H:%M:%S}" if started else "closed"}
    if not known:
        out["obsidian"] = "not known (ps failed or could not be read): treat it as open"
        out["settings_written_since_start"] = "not known"
    elif started:
        out["settings_written_since_start"] = settings_changed_since(brain, started)
    port = rest_port(brain)
    out["rest_api"] = (f"port {port} " + ("listening" if port_open(port) else "not listening")) if port else "not set up"
    notes = [rel for rel, _ in brain.iter_notes()]
    out["notes"] = len(notes)
    idx = SmartIndex(brain.vault)
    if idx.available():
        idx.load()
        stale = sum(1 for _, s in idx.sources.values() if s)
        missing = sum(1 for rel in notes if rel not in idx.sources)
        out["smart_connections"] = {"model": idx.model, "dims": idx.dims, "notes_embedded": len(idx.sources),
                                    "sections_embedded": idx.block_count(), "changed_since_embedding": stale,
                                    "not_embedded": missing}
    else:
        out["smart_connections"] = "no index yet"
    tasks = list_tasks(brain, status="all")
    cfg = task_cfg(brain)
    out["tasknotes"] = {"folder": cfg.folder, "open": sum(1 for t in tasks if not t["done"]),
                        "open_for_operator": sum(1 for t in tasks if not t["done"] and "operator" in t["contexts"]),
                        "done": sum(1 for t in tasks if t["done"])}
    qs = list_questions(brain, status="open")
    out["questions"] = {"folder": QUESTIONS, "waiting": sum(1 for q in qs if q["state"] == "waiting"),
                        "answered": sum(1 for q in qs if q["state"] == "answered")}
    today = date.today()
    rel = daily_rel(brain, today)
    out["daily_note"] = {"today": rel, "exists": brain.path(rel).exists(), **daily_cfg(brain)}
    out["home"] = brain.path("Home.md").exists()
    return out


# ---------------------------------------------------------------- CLI

def _print_hits(hits: list, numbered: bool = True) -> None:
    for n, h in enumerate(hits, 1):
        where = f"{h['path']}:{h['line']}" if h.get("line") else h["path"]
        head = f"  › {h['heading']}" if h.get("heading") else ""
        mark = "  (changed since embedding)" if h.get("stale") else ""
        mark += "  (old copy or template)" if h.get("old") else ""
        print(f"{str(n) + '.' if numbered else ' '} {h['score']:>6}  {where}{head}{mark}")
        if h.get("snippet"):
            print(f"         {h['snippet']}")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0],
                                     formatter_class=argparse.RawDescriptionHelpFormatter,
                                     epilog=__doc__.split("\n\n", 1)[1])
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    parser.add_argument("--vault", help="vault folder (default: 'vault' in the sync config)")
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("status", help="what the vault offers now")
    p = sub.add_parser("search", help="best-matching sections across the vault")
    p.add_argument("query")
    p.add_argument("--limit", type=int, default=10)
    p.add_argument("--project", help="only Projects/<name>")
    p.add_argument("--path", default="", help="only this vault folder")
    p.add_argument("--per-file", type=int, default=2)
    p.add_argument("--related", type=int, default=0, metavar="N",
                   help="also N notes closest in meaning to the top hits (Smart Connections)")
    p = sub.add_parser("related", help="notes closest in meaning to a note (Smart Connections)")
    p.add_argument("note", help="repo path, vault path or vault:<path>")
    p.add_argument("--limit", type=int, default=10)
    p.add_argument("--blocks", action="store_true", help="rank sections instead of whole notes")
    p = sub.add_parser("tasks", help="TaskNotes tasks")
    p.add_argument("--status", choices=["open", "done", "all"], default="open")
    p.add_argument("--context")
    p.add_argument("--lane")
    p.add_argument("--project")
    p = sub.add_parser("task-add", help="create a TaskNotes task")
    p.add_argument("title")
    p.add_argument("--priority")
    p.add_argument("--due")
    p.add_argument("--scheduled")
    p.add_argument("--context", action="append", default=[])
    p.add_argument("--project", action="append", default=[])
    p.add_argument("--lane")
    p.add_argument("--body", default="")
    p.add_argument("--body-file", type=Path)
    p.add_argument("--if-absent", action="store_true", help="exit 0 when the task already exists")
    p.add_argument("--dry-run", action="store_true")
    p = sub.add_parser("task-set", help="change a task's fields")
    p.add_argument("note", help="repo path, vault path, vault:<path> or id:<task id>")
    p.add_argument("--status")
    p.add_argument("--priority")
    p.add_argument("--due")
    p.add_argument("--scheduled")
    p.add_argument("--no-api", action="store_true", help="write the file even when the REST API serves")
    p = sub.add_parser("task-note", help="append a dated '> Hermes:' remark to a task (what Hermes verified)")
    p.add_argument("note", help="repo path, vault path, vault:<path> or id:<task id>")
    p.add_argument("text")
    p.add_argument("--no-api", action="store_true", help="write the file even when the REST API serves")
    p = sub.add_parser("ask", help="a question for the operator on his vault Home (Hermes/Questions/)")
    p.add_argument("question", help="the question itself, one line")
    p.add_argument("--title", help="note name (default: the question)")
    p.add_argument("--option", action="append", default=[], help="a numbered choice; repeat")
    p.add_argument("--suggest", help="Hermes' pick and why")
    p.add_argument("--until", help="what the work does until he answers")
    p.add_argument("--context", default="", help="what he needs to know to answer")
    p.add_argument("--context-file", type=Path)
    p.add_argument("--priority", choices=Q_PRIORITIES, default="normal", help="high = pressing")
    p.add_argument("--due", help="YYYY-MM-DD, only for a real deadline")
    p.add_argument("--project", help="Heartbeat project (links its brief)")
    p.add_argument("--lane")
    p.add_argument("--if-absent", action="store_true", help="exit 0 when the question already exists")
    p.add_argument("--dry-run", action="store_true")
    p = sub.add_parser("questions", help="the operator's questions and their state")
    p.add_argument("--status", choices=["open", "waiting", "answered", "closed", "all"], default="open")
    p.add_argument("--lane")
    p.add_argument("--project")
    p.add_argument("--brief", action="store_true", help="one summary line (preflight)")
    p = sub.add_parser("answer", help="show or save the operator's answer to a question")
    p.add_argument("question", help="vault path, vault:<path> or id:<id>")
    p.add_argument("text", nargs="?", help="his answer; leave out to show the one there and the note's version")
    p.add_argument("--text-file", type=Path, help="read the answer from a file (several lines)")
    p.add_argument("--slot", help="which question of a set, e.g. Q2")
    p.add_argument("--version", help="save only if the note still has this version")
    p.add_argument("--replace", action="store_true", help="replace the answer shown with --version")
    p.add_argument("--no-api", action="store_true", help="write the file even when the REST API serves")
    p = sub.add_parser("question-set", help="change a question's project, lane, priority or due date")
    p.add_argument("question", help="vault path, vault:<path> or id:<id>")
    p.add_argument("--project")
    p.add_argument("--lane")
    p.add_argument("--priority", choices=Q_PRIORITIES)
    p.add_argument("--due")
    p.add_argument("--no-api", action="store_true", help="write the file even when the REST API serves")
    p = sub.add_parser("question-close", help="mark a question resolved after recording his answer")
    p.add_argument("question", help="vault path, vault:<path> or id:<id>")
    p.add_argument("--note", required=True, help="what Hermes did with the answer (he sees it)")
    p.add_argument("--no-api", action="store_true", help="write the file even when the REST API serves")
    p = sub.add_parser("log", help="one line under '# Hermes log' in today's daily note")
    p.add_argument("text")
    p.add_argument("--lane", default="")
    p.add_argument("--date", help="YYYY-MM-DD (default today)")
    p.add_argument("--no-api", action="store_true", help="write the file even when the REST API serves")
    p.add_argument("--dry-run", action="store_true", help="print the target note and line; write nothing")
    args = parser.parse_args(argv)
    brain = None
    try:
        brain = Brain.from_config(args.config, args.vault)
        if args.cmd == "status":
            st = status(brain)
            if args.json:
                print(json.dumps(st, indent=2))
            else:
                for key, value in st.items():
                    print(f"{key}: {json.dumps(value) if isinstance(value, (dict, list)) else value}")
        elif args.cmd == "search":
            prefix = args.path or (f"{brain.subdir}/{args.project}" if args.project else "")
            hits = search(brain, args.query, args.limit, prefix, args.per_file)
            rel_hits = related_to_hits(brain, hits, args.related) if args.related else []
            if args.json:
                print(json.dumps({"hits": hits, "related": rel_hits}, indent=2, ensure_ascii=False))
            else:
                if not hits:
                    print("no matches")
                _print_hits(hits)
                if rel_hits:
                    print("\nClosest in meaning to the top hits (Smart Connections):")
                    _print_hits(rel_hits, numbered=False)
        elif args.cmd == "related":
            hits = related(brain, args.note, args.limit, args.blocks)
            if args.json:
                print(json.dumps(hits, indent=2, ensure_ascii=False))
            else:
                _print_hits(hits)
        elif args.cmd == "tasks":
            tasks = list_tasks(brain, args.status, args.context, args.lane, args.project)
            if args.json:
                print(json.dumps(tasks, indent=2, ensure_ascii=False))
            elif not tasks:
                print("no tasks")
            for t in [] if args.json else tasks:
                bits = [t["status"], t["priority"]]
                bits += [f"due {t['due']}"] if t["due"] else []
                bits += [f"done {t['completed']}"] if t["completed"] else []
                extra = " ".join([f"@{c}" for c in t["contexts"]] + [f"+{p}" for p in t["projects"]]
                                 + ([f"lane:{t['lane']}"] if t["lane"] else []))
                print(f"{'  '.join(bits):34s} {t['title']}  [{t['path']}]  {extra}".rstrip())
        elif args.cmd == "task-add":
            body = args.body_file.read_text(encoding="utf-8") if args.body_file else args.body
            res = task_add(brain, args.title, args.priority, args.due, args.scheduled, args.context,
                           args.project, args.lane, body, args.if_absent, args.dry_run)
            if args.json:
                print(json.dumps({"result": res["result"], "path": brain.show(res["rel"]), "id": res["id"]}))
            else:
                print(f"{res['result']}: {brain.show(res['rel'])}" + (f"  id:{res['id']}" if res["id"] else ""))
                if res["result"] == "dry-run":
                    print(res["content"])
        elif args.cmd == "task-set":
            rel = task_set(brain, args.note, args.status, args.priority, args.due, args.scheduled,
                           use_api=not args.no_api)
            print(json.dumps({"result": "updated", "path": brain.show(rel)}) if args.json else f"updated: {brain.show(rel)}")
        elif args.cmd == "task-note":
            rel = task_note(brain, args.note, args.text, use_api=not args.no_api)
            print(json.dumps({"result": "noted", "path": brain.show(rel)}) if args.json else f"noted: {brain.show(rel)}")
        elif args.cmd == "ask":
            context = args.context_file.read_text(encoding="utf-8") if args.context_file else args.context
            res = ask(brain, args.question, args.title, args.option, args.suggest, args.until, context,
                      args.priority, args.due, args.project, args.lane, args.if_absent, args.dry_run)
            if args.json:
                print(json.dumps({"result": res["result"], "path": brain.show(res["rel"]), "id": res["id"]}))
            else:
                print(f"{res['result']}: {brain.show(res['rel'])}" + (f"  id:{res['id']}" if res["id"] else ""))
                if res["result"] == "dry-run":
                    print(res["content"])
        elif args.cmd == "questions":
            qs = list_questions(brain, args.status, args.lane, args.project)
            if args.brief:
                print(questions_brief(qs))
            elif args.json:
                print(json.dumps(qs, indent=2, ensure_ascii=False))
            elif not qs:
                print("no questions")
            for q in [] if (args.json or args.brief) else qs:
                bits = [q["state"], q["priority"]] + ([f"due {q['due']}"] if q["due"] else [])
                got = (f"{q['answered']}/{q['questions']} answered" if q["kind"] == "set"
                       else f"answer: {' '.join(q['answer'].split())[:80]}" if q["answer"] else "")
                extra = " ".join(([f"+{q['project']}"] if q["project"] else []) + ([f"lane:{q['lane']}"] if q["lane"] else [])
                                 + ([f"id:{q['id']}"] if q["id"] else []))
                parts = [f"{'  '.join(bits):28s}", q["title"]] + ([got] if got else []) + [f"[{q['path']}]"]
                print("  ".join(parts + ([extra] if extra else [])))
        elif args.cmd == "answer":
            if args.text is not None and args.text_file:
                raise BrainError("pass the answer as TEXT or --text-file, not both")
            text = args.text_file.read_text(encoding="utf-8") if args.text_file else args.text
            res = answer(brain, args.question, text, args.slot, args.version, args.replace, use_api=not args.no_api)
            if args.json:
                shown = {k: v for k, v in res.items() if k != "rel"}
                print(json.dumps({**shown, "path": brain.show(res["rel"])}, ensure_ascii=False))
            else:
                print(f"{res['result']}: {brain.show(res['rel'])}  version:{res['version']}")
                if res.get("before"):
                    print(f"it replaced:\n{res['before']}")
                for k, found in res["answers"].items() if res["result"] == "shown" else ():
                    print(f"{k or 'answer'}: {found or '(none)'}")
        elif args.cmd == "question-set":
            rel = question_set(brain, args.question, args.project, args.lane, args.priority, args.due,
                               use_api=not args.no_api)
            print(json.dumps({"result": "updated", "path": brain.show(rel)}) if args.json else f"updated: {brain.show(rel)}")
        elif args.cmd == "question-close":
            rel = question_close(brain, args.question, args.note, use_api=not args.no_api)
            print(json.dumps({"result": "resolved", "path": brain.show(rel)}) if args.json else f"resolved: {brain.show(rel)}")
        elif args.cmd == "log":
            day = date.fromisoformat(args.date) if args.date else None
            res = log_line(brain, args.text, args.lane, day, use_api=not args.no_api, dry_run=args.dry_run)
            if args.json:
                print(json.dumps({"result": res[0], "path": brain.show(res[1]), "line": res[2]}, ensure_ascii=False))
            else:
                print(f"{res[0]}: {brain.show(res[1])}" + (f"\n{res[2]}" if args.dry_run else ""))
    except Exists as exc:
        print(f"vault_brain: {exc}", file=sys.stderr)
        return 3
    except (BrainError, OSError, ValueError) as exc:
        print(f"vault_brain: {exc}", file=sys.stderr)
        return 1
    finally:
        if brain is not None and brain.unread:            # a count only: a folder's name may hold a secret
            n = len(brain.unread)
            print(f"vault_brain: {n} folder{'' if n == 1 else 's'} in the vault could not be read; "
                  f"any notes in {'it' if n == 1 else 'them'} were left out", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
