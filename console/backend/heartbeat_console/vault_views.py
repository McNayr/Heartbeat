"""GET /api/obsidian/*: draws the vault's live views (Bases, TaskNotes, Tasks, Dataview) and its images. Read-only.

No Obsidian plugin and no code from a note is run: filters and formulas go through ``vault_expr``.

Paths, ignore rules and secret masking are the vault module's (``vault.py``): every note is read through the
function behind its ``/note`` route (``read_note``), so a value here is masked exactly as on the note page, and
filters only ever see masked values (a view cannot confirm a guessed secret). Every string in an answer is masked once
more before it is sent, in case a formula put one together.

A view that could not be worked out in full says so (``complete: false``) and names what is missing.

No note may freeze the server: the text patterns here run in linear time (those that read a query's own text are
bounded by MAX_BLOCK instead), YAML is read without aliases, and every loop is linear in what it reads or spends from
the request's one budget (``vault_expr.Budget``: time, values, characters).
"""

from __future__ import annotations

import hashlib
import logging
import os
import re
import threading
import time
from collections import ChainMap
from datetime import date, datetime
from pathlib import Path
from typing import Any

import yaml
from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.responses import JSONResponse

from . import vault as vault_api
from . import vault_expr as ex
from .vault import _unread_text

logger = logging.getLogger(__name__)


def _not_cross_site(request: Request) -> None:
    """Another website can make the browser ask for these (an ``<img>``, say) without sending an Origin, which the
    guard lets through for reads. A request with an Origin has been checked there."""
    if request.headers.get("sec-fetch-site") == "cross-site" and "origin" not in request.headers:
        raise HTTPException(403, "The Console does not answer other websites.")


router = APIRouter(prefix="/api/obsidian", dependencies=[Depends(_not_cross_site)])

MAX_FILES = 10_000  # files indexed
MAX_ROWS = 500
MAX_TASK_ROWS = 2_000
MAX_EVENTS = 2_000
MAX_BASE_BYTES = 200_000
MAX_IMAGE_BYTES = 15_000_000
IMAGE_UNREAD = "Unknown: this image, or the folder it is in, could not be read."
INDEX_SECONDS = 10.0  # reading changed notes, per walk; what was read stays, so a reload carries on
EVAL_SECONDS = 3.0  # of the request's own time; vault_expr.MAX_WAIT_SECONDS bounds it by the clock
MAX_COLUMNS = 50
MAX_GROUP_ORDER = 300  # names of a view's groupOrder; each can add an empty column
MAX_YAML_DEPTH = 60
MAX_PROPERTY_YAML = 20_000  # characters of one property read as YAML: the index is locked meanwhile
MAX_YAML_NUMBER = 100  # characters; a longer whole number stays text ("1:1:1:…" is one, and costs its length squared)
MAX_TAG = 200
MAX_BLOCK = 8_000  # characters of a block in a note that is run
OUTPUT_VALUE, OUTPUT_CHAR = 20, 10  # what goes out is masked again, so it costs more of the budget
SENT_VALUE = 10  # each value of the answer, each time it is sent: the server converts it on its main loop

IMAGES = {
    "png": ("image/png", lambda b: b.startswith(b"\x89PNG")),
    "jpg": ("image/jpeg", lambda b: b.startswith(b"\xff\xd8")),
    "jpeg": ("image/jpeg", lambda b: b.startswith(b"\xff\xd8")),
    "gif": ("image/gif", lambda b: b.startswith(b"GIF8")),
    "webp": ("image/webp", lambda b: b[:4] == b"RIFF" and b[8:12] == b"WEBP"),
    "bmp": ("image/bmp", lambda b: b.startswith(b"BM")),
    "avif": ("image/avif", lambda b: b[4:12] == b"ftypavif"),
}

WIKILINK = re.compile(r"!?\[\[([^\[\]\n]+)\]\]")
MD_LINK = re.compile(r"\]\(<?([^()<>\n]+?\.md)>?\)")
TAG = re.compile(r"(?<!\S)#([\w/-]+)")
TASK_LINE = re.compile(r"^[ \t]*(?:[-*+]|\d{1,9}[.)])[ \t]+\[(.)\](?:[ \t]+(.*))?$")
HEADING = re.compile(r"^#{1,6}[ \t]+(.*)$")  # closing marks are trimmed in code: a pattern for them is cubic
INLINE_FIELD = re.compile(r"^[ \t]*(?:[-*+][ \t]+)?\*{0,2}([\w -]{1,40}?)\*{0,2}::|[\[(]([\w -]{1,40}?)::")
# possessive repeats: nothing is tried again, so a long run of spaces costs one pass
FENCE_OPEN = re.compile(r"^(?P<lead>[ \t]*+(?:>[ \t]?+)*+)[ \t]*+(?P<fence>`{3,}+|~{3,}+)(?P<info>[^`]*+)$")
QUOTE = re.compile(r"[ \t]*+>[ \t]?+")  # one quote mark, matched at a position
QUOTES = re.compile(r"(?:[ \t]*+>[ \t]?+)*+")  # all of them
PLAIN_NUMBER = re.compile(r"-?(?:0|[1-9]\d{0,14})(?:\.\d{1,15})?")  # up to what JavaScript shows exactly
LONE_LINK = re.compile(r"\[\[[^\[\]]+\]\]")
COMMENTED = re.compile(r"""(?:"(?:[^"\\]|\\.)*+"|'(?:[^']|'')*+')[ \t]+#""")  # a quoted value, then a comment


def scan(body: str):
    """("line", text) for each line outside code fences (quote marks removed), ("block", (language, source)) for
    each fenced block, also inside callouts and quotes."""
    lines = body.split("\n")
    i = 0
    while i < len(lines):
        opened = FENCE_OPEN.match(lines[i])
        if not opened:
            yield "line", lines[i][QUOTES.match(lines[i]).end():]
            i += 1
            continue
        depth, fence = opened["lead"].count(">"), opened["fence"]

        def unquote(line: str) -> str | None:
            at = 0
            for _ in range(depth):
                found = QUOTE.match(line, at)
                if not found:
                    return None
                at = found.end()
            return line[at:]

        first = unquote(lines[i]) or ""
        indent = len(first) - len(first.lstrip())
        content: list[str] = []
        i += 1
        while i < len(lines):
            line = unquote(lines[i])
            if line is None:
                break
            closing = line.strip()
            if closing.startswith(fence) and not closing.strip(fence[0]):
                i += 1
                break
            content.append(line[min(indent, len(line) - len(line.lstrip())):])
            i += 1
        words = opened["info"].split()
        yield "block", (words[0].lower() if words else "", "\n".join(content))


def _normal(source: str) -> str:
    """A block's source as it is run and hashed; the frontend's ``blockHash`` does the same."""
    return "\n".join(line.rstrip(" \t\r") for line in source.split("\n")).strip("\n")


# ---------------------------------------------------------------- one file


class _Lost(dict):
    """The properties of a note that could not be read: asking for one is Unknown, not "missing"."""

    def __init__(self, reason: str) -> None:
        super().__init__()
        self.reason = reason

    def get(self, key: Any, default: Any = None) -> Any:
        raise ex.Unknown(self.reason)


class Note:
    def __init__(self, path: str, stat: os.stat_result) -> None:
        self.path = path
        self.folder, _, self.name = path.rpartition("/")
        stem, dot, ext = self.name.rpartition(".")
        self.basename, self.ext = (stem, ext) if dot else (self.name, "")
        self.size = stat.st_size
        self.mtime = _stamp(stat.st_mtime)
        self.ctime = _stamp(getattr(stat, "st_birthtime", stat.st_ctime))
        self.born = hasattr(stat, "st_birthtime")  # whether ctime really is when the file was made
        self.properties: dict[str, Any] = {}
        self.tags: list[str] = []
        self.targets: list[str] = []
        self.tasks: list[dict[str, Any]] = []
        self.inline: set[str] = set()
        self.error: str | None = None

    def lost(self, reason: str) -> None:
        self.error, self.properties = reason, _Lost(reason)

    def _content(self) -> None:
        if self.error:
            raise ex.Unknown(self.error)

    def file_field(self, name: str, ctx: ex.Context) -> Any:
        if name == "name":
            return self.basename if ctx.dataview else self.name
        if name == "ctime" and not self.born:
            ex.remark("file.ctime is the file's last change on disk here, not when the note was made, so an old note "
                      "that was synced or edited can look new.")
        if name in ("basename", "folder", "ext", "path", "size", "mtime", "ctime"):
            return {"basename": self.basename, "folder": self.folder, "ext": self.ext, "path": self.path,
                    "size": self.size, "mtime": self.mtime, "ctime": self.ctime}[name]
        if name in ("tags", "links", "properties", "tasks", "file"):
            if name == "file":
                return self
            self._content()
            if name == "tags":
                return _dataview_tags(self.tags) if ctx.dataview else list(self.tags)
            if name == "links":
                ex.spend(len(self.targets))
                return [ctx.resolve(target) for target in self.targets]
            return self.properties if name == "properties" else self.tasks
        raise ex.Unsupported(f"file.{name}")

    def file_method(self, name: str, args: list[Any], ctx: ex.Context) -> Any:
        if name == "asLink":
            return ex.Link(self.path, ex.text_of(args[0]) if args else self.basename, self.path)
        if not args:
            raise ex.Unsupported(f"file.{name}() with no arguments")
        if name == "inFolder":
            folder = ex.text_of(args[0]).strip("/")
            return not folder or self.folder == folder or self.folder.startswith(folder + "/")
        self._content()
        if name == "hasProperty":
            return ex.text_of(args[0]) in self.properties
        if name == "hasTag":
            wanted = [ex.text_of(a).lstrip("#").lower() for a in args]
            ex.spend(1 + len(self.tags) * len(wanted))
            exact, under = set(wanted), tuple(w + "/" for w in wanted)  # made once, not once per tag
            return any(t in exact or t.startswith(under) for t in (tag.lower() for tag in self.tags))
        other = args[0]
        if other is None:
            return False
        if isinstance(other, str):
            other = ctx.resolve(other)
        wanted_path = getattr(other, "path", None)
        ex.spend(1 + len(self.targets))
        return bool(wanted_path) and any(ctx.resolve(t).path == wanted_path for t in self.targets)


def _stamp(seconds: float) -> ex.Date:
    return ex.Date(datetime.fromtimestamp(seconds))


def _dataview_tags(tags: list[str]) -> list[str]:
    """As Dataview's ``file.tags``: with "#", and each parent of a nested tag."""
    found: dict[str, None] = {}
    for tag in tags:
        parts = tag.split("/")
        for end in range(1, len(parts) + 1):
            prefix = "#" + "/".join(parts[:end])
            ex.spend(1, len(prefix))
            found[prefix] = None
    return list(found)


class _Yaml(yaml.SafeLoader):
    """No aliases and no deep nesting: a few hundred characters of aliases can stand for billions of values."""

    nesting = 0

    def compose_node(self, parent: Any, index: Any) -> Any:
        if self.check_event(yaml.AliasEvent) or self.nesting >= MAX_YAML_DEPTH:
            raise yaml.YAMLError("aliases and very deep nesting are not read")
        self.nesting += 1
        try:
            return super().compose_node(parent, index)
        finally:
            self.nesting -= 1

    def construct_yaml_int(self, node: Any) -> Any:
        if len(node.value) > MAX_YAML_NUMBER:
            return self.construct_scalar(node)
        return super().construct_yaml_int(node)


_Yaml.add_constructor("tag:yaml.org,2002:int", _Yaml.construct_yaml_int)


def _yaml(text: str) -> Any:
    return yaml.load(text, Loader=_Yaml)  # noqa: S506 - a SafeLoader


def _plain_text(value: Any) -> str | None:
    """Where text is expected: a single value as text, None for a list, a map or nothing."""
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value) if isinstance(value, (str, int, float, date)) else None


def _plain(value: Any, clean, budget: list[int], depth: int = 0) -> Any:
    """YAML data as expression values, masked again after decoding; bounded, so shared aliases cannot blow up."""
    budget[0] -= 1
    if budget[0] < 0 or depth > 6:
        raise ValueError("too large")
    if isinstance(value, dict):
        return {clean(str(k)): _plain(v, clean, budget, depth + 1) for k, v in value.items()}
    if isinstance(value, list):
        return [_plain(v, clean, budget, depth + 1) for v in value]
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if value is None or isinstance(value, (bool, int, float)):
        return value
    return clean(str(value))


def _property(vault: vault_api.Vault, key: str, value: Any) -> Any:
    """A value from the ``/note`` route. Where that route shows raw lines (a block value or nested map), they are
    read as YAML here; if that fails the property is Unreadable, never silently empty.

    A one-line value it could not parse comes as "key: value", or as the value alone: then a nested list, or a quoted
    value with a comment, is read here, and anything that is not one stays text."""
    if not isinstance(value, str):
        return value
    if not value.startswith(f"{key}:"):
        nested = (value.startswith("[") and not LONE_LINK.fullmatch(value)
                  and ("[" in value[1:] or "{" in value or " #" in value))
        if "\n" in value or len(value) > MAX_PROPERTY_YAML or not (nested or COMMENTED.match(value)):
            return value
        try:
            loaded = _yaml(value.replace("‹masked:", "‹masked\ue000"))
            if not isinstance(loaded, list if nested else str):
                return value
            return _plain(loaded, lambda text: vault.mask(text.replace("\ue000", ":"))[0], [2_000])
        except Exception:  # noqa: BLE001 - not YAML after all, such as "[TODO] see [x]"
            return value
    if "\n" not in value and value[len(key) + 1:].lstrip()[:1] not in ('"', "'", "[", "{", "|", ">"):
        return value
    if len(value) > MAX_PROPERTY_YAML:
        return ex.Unreadable(key)

    def clean(text: str) -> str:
        return vault.mask(text.replace("\ue000", ":"))[0]

    try:
        # a mask's own colon would read as the end of a YAML key
        loaded = _yaml(value.replace("‹masked:", "‹masked\ue000"))
        return _plain(next(iter(loaded.values())), clean, [2_000])
    except Exception:  # noqa: BLE001 - any failure means the same: this property cannot be used
        return ex.Unreadable(key)


def _typed(value: Any) -> Any:
    """The ``/note`` route gives numbers as text and a bare ``key:`` as an empty list; Obsidian has a number and
    nothing. (A quoted number cannot be told apart here, so it becomes a number too.)"""
    if value == []:
        return None
    if isinstance(value, str) and PLAIN_NUMBER.fullmatch(value):
        return float(value) if "." in value else int(value)
    return value


def _fill(note: Note, vault: vault_api.Vault, frontmatter: dict[str, Any], body: str) -> None:
    for key, value in frontmatter.items():
        found = _property(vault, key, value)
        note.properties[key] = found if key in ("tags", "tag") else _typed(found)
    tags: list[str] = []
    for key in ("tags", "tag"):
        value = note.properties.get(key)
        if isinstance(value, ex.Unreadable):
            note.error = f"property {key!r} could not be read"
        for item in value if isinstance(value, list) else re.split(r"[,\s]+", value) if isinstance(value, str) else []:
            if isinstance(item, str) and item.lstrip("#"):
                tags.append(item.lstrip("#"))
    targets = [m for v in frontmatter.values() for item in (v if isinstance(v, list) else [v])
               if isinstance(item, str) for m in WIKILINK.findall(item)]
    heading = ""
    for kind, line in scan(body):
        if kind != "line":
            continue
        found = HEADING.match(line)
        if found:
            heading = found[1].rstrip(" \t").rstrip("#").rstrip(" \t")
        text = re.sub(r"`[^`\n]*`", "", line)
        targets += WIKILINK.findall(text) + MD_LINK.findall(text)
        tags += [t for t in TAG.findall(WIKILINK.sub("", text)) if not t.replace("/", "").isdigit()]
        note.inline |= {(a or b).strip() for a, b in INLINE_FIELD.findall(text)}
        task = TASK_LINE.match(line)
        if task:
            status, said = task[1], (task[2] or "").strip()
            note.tasks.append({
                "text": said, "status": status, "completed": status in "xX", "checked": status != " ",
                "fullyCompleted": status in "xX", "heading": heading,
            })
    note.tags = list(dict.fromkeys(tag for tag in tags if len(tag) <= MAX_TAG))
    note.targets = list(dict.fromkeys(t.split("|")[0].split("#")[0].rstrip("\\").strip() for t in targets))


# ---------------------------------------------------------------- the index


def _files(vault: vault_api.Vault):
    """(rel, path) of every file the vault module would show: its note listing, plus other files under the same
    rules (no dot-files, dot-folders, symlinks or skipped top folders, and no name that looks like a secret).

    Last, (folder, None) for each folder under those rules that could not be read: what is in it is unknown, its notes
    too, as the note listing passes over such a folder without a word. A folder whose name looks like a secret is not
    among them: what is in it is left out anyway. Raises OSError when the vault itself cannot be read."""
    for rel, file in vault.brain.iter_notes():
        yield rel, file
    root_dir = vault.brain.vault
    skip = getattr(vault.vb, "SKIP_TOP", set())
    unread: list[str] = []

    def failed(exc: OSError) -> None:
        folder = Path(exc.filename or root_dir)
        if folder == root_dir:
            raise exc
        if not isinstance(exc, (FileNotFoundError, NotADirectoryError)):  # else it was deleted since it was listed
            unread.append(folder.relative_to(root_dir).as_posix())

    for folder, dirs, files in os.walk(root_dir, onerror=failed):
        here = Path(folder).relative_to(root_dir).as_posix()
        here = "" if here == "." else here
        dirs[:] = sorted(d for d in dirs if not d.startswith(".") and not (not here and d in skip)
                         and not os.path.islink(os.path.join(folder, d)))
        for name in sorted(files):
            path = Path(folder) / name
            if not name.endswith(".md") and not name.startswith(".") and not path.is_symlink():
                yield (f"{here}/{name}" if here else name), path
    for rel in unread:
        if vault.listable(rel):
            yield rel, None


PATTERNS_CHANGED = "The secret patterns changed while the vault was read. Reload to continue."


def _patterns_changed(vault: vault_api.Vault) -> bool:
    """Whether vault_sync.py is no longer the file `vault` took its patterns from."""
    sync, mtime = vault.pattern_stamp
    try:
        return sync.stat().st_mtime_ns != mtime
    except OSError:
        return True


class _Index:
    """Parsed notes kept in memory until a note or the masking changes.

    Requests that wait while the vault is walked share the next walk. A request only takes a walk that began after it
    asked, so what it gets is never older than its own walk would have been."""

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.entries: dict[Path, tuple[tuple[Any, ...], Note]] = {}
        self.walks = 0  # walks begun
        # the last whole walk: its number, what it was read with, and its notes
        self.last: tuple[int, tuple[Any, ...], dict[str, Note]] | None = None
        # whether each file name may be shown, and the patterns that said so
        self.names: tuple[Any, dict[str, bool]] = (None, {})

    def read(self, request: Request, vault: vault_api.Vault) -> tuple[dict[str, Note], str | None]:
        """Every file by path, and why the set is partial (None when it is whole).

        A walk that ends with other secret patterns than it began with gives no files: they were masked with the old
        ones."""
        asked = self.walks  # read before waiting: any walk numbered higher began after this
        read_with = (vault.brain.vault, vault.pattern_stamp, vault.vb)
        notes: dict[str, Note] = {}
        pending = 0
        with self.lock:
            if self.last and self.last[0] > asked and self.last[1] == read_with:
                return dict(self.last[2]), None
            deadline = time.monotonic() + INDEX_SECONDS  # from here: waiting for another walk is not reading
            self.walks += 1
            known = self.names[1] if self.names[0] == vault.pattern_stamp else {}
            names: dict[str, bool] = {}
            seen: set[Path] = set()
            unread: list[str] = []
            for rel, file in _files(vault):
                if file is None:
                    unread.append(rel)
                    continue
                if len(notes) >= MAX_FILES:
                    if _patterns_changed(vault):
                        return {}, PATTERNS_CHANGED
                    return notes, f"The vault has more than {MAX_FILES} files; the rest were not read."
                shown = known.get(rel)
                if shown is None:
                    shown = vault.listable(rel)
                names[rel] = shown
                if not shown:
                    continue
                try:
                    stat = file.stat()
                except (FileNotFoundError, NotADirectoryError):  # deleted since it was listed
                    continue
                except OSError:  # its folder gives names but opens nothing
                    folder = rel.rpartition("/")[0]
                    if not folder:
                        raise
                    unread.append(folder)
                    continue
                seen.add(file)
                stamp = (stat.st_mtime_ns, stat.st_size, stat.st_ctime_ns, vault.pattern_stamp)
                held = self.entries.get(file)
                if held and held[0] == stamp:
                    notes[rel] = held[1]
                    continue
                note = Note(rel, stat)
                if note.ext == "md":
                    if time.monotonic() > deadline:
                        pending += 1
                        continue
                    found = vault_api.read_note(vault, rel)
                    if isinstance(found, dict):
                        _fill(note, vault, found["frontmatter"], found["body"])
                    else:
                        note.lost("the note could not be read (too large or unreadable)")
                        if found.status_code == 503:  # it may open next time with the same time and size: not kept
                            notes[rel] = note
                            continue
                self.entries[file] = (stamp, note)
                notes[rel] = note
            if _patterns_changed(vault):  # before the walk is kept, so no waiting request takes it
                return {}, PATTERNS_CHANGED
            root = vault.brain.vault
            for gone in [f for f in self.entries if f not in seen and f.is_relative_to(root) and not pending]:
                del self.entries[gone]
            self.names = (vault.pattern_stamp, names)
            if not pending and not unread:
                self.last = (self.walks, read_with, dict(notes))
        partial = _unread_text(vault, unread)
        if pending:
            reading = f"Still reading the vault: {pending} notes to go. Reload to continue."
            return notes, f"{reading} {partial}" if partial else reading
        return notes, partial


_index = _Index()


class Env:
    """One request: the vault, its files, and link resolution over them."""

    def __init__(self, request: Request, vault: vault_api.Vault) -> None:
        self.vault = vault
        self.notes, self.partial = _index.read(request, vault)
        self.now = datetime.now()
        ex.start_clock(EVAL_SECONDS)  # from here: reading the notes has its own limit
        skipped = sorted(d for d in getattr(vault.vb, "SKIP_TOP", ()) if (vault.brain.vault / d).is_dir())
        if skipped:
            ex.remark(f"Notes in {' and '.join(d + '/' for d in skipped)} are left out here; Obsidian includes them.")
        self.by_name: dict[str, list[str]] = {}
        for path in self.notes:
            name = path.rsplit("/", 1)[-1].lower()
            self.by_name.setdefault(name, []).append(path)

    def resolve(self, target: str, source: str = "") -> ex.Link:
        """As links.ts: exact path, then the linking note's folder, then the shallowest."""
        inner = target.strip()
        if inner.startswith("[[") and inner.endswith("]]"):
            inner = inner[2:-2]
        name, _, alias = inner.partition("|")
        name = name.split("#")[0].rstrip("\\").strip()
        label = alias.strip() or name.rsplit("/", 1)[-1].removesuffix(".md")
        path = self.find(name, source) if name else None
        return ex.Link(path, label, name)

    def find(self, name: str, source: str = "") -> str | None:
        if ".." in name.split("/"):
            return None
        want = name.lower().strip("/")
        for suffix in ("", ".md"):
            full = want + suffix
            under = "/" + full  # made once: a long name times many files of one name adds up
            named = self.by_name.get(full.rsplit("/", 1)[-1], ())
            ex.spend(1 + len(named), len(full))
            matches = [p for p in named
                       if p.lower() == full or p.lower().endswith(under)]
            if matches:
                folder = source.rpartition("/")[0]
                return min(matches, key=lambda p: (p.lower() != full, p.rpartition("/")[0] != folder,
                                                   p.count("/"), p))
        return None

    def file_of(self, value: Any) -> Note | None:
        if isinstance(value, Note):
            return value
        if value is None:
            return None
        path = value.path if isinstance(value, ex.Link) else self.resolve(ex.text_of(value)).path
        return self.notes.get(path) if path else None

    def context(self, note: Note, *, properties: Any = None, **extra: Any) -> ex.Context:
        return ex.Context(
            note=note, properties=note.properties if properties is None else properties,
            resolve=lambda target: self.resolve(target, note.path), file_of=self.file_of,
            now=self.now, **extra)

    def cell(self, value: Any, source: str = "", depth: int = 0) -> Any:
        ex.spend(OUTPUT_VALUE, OUTPUT_CHAR * len(value) if isinstance(value, str) else 0)
        if isinstance(value, (list, dict)) and depth >= ex.MAX_NEST:
            return {"error": "nested too deeply"}
        if value is None or isinstance(value, bool):
            return value
        if isinstance(value, int):
            return value if abs(value) < 1e18 else None
        if isinstance(value, float):
            return (int(value) if value.is_integer() else round(value, 6)) if abs(value) < 1e18 else None
        if isinstance(value, ex.Date):
            return value.text()
        if isinstance(value, ex.Link):
            return {"link": value.path, "label": value.label}
        if isinstance(value, Note):
            return {"link": value.path, "label": value.basename}
        if isinstance(value, ex.Unreadable):
            return {"error": "could not be read"}
        if isinstance(value, list):
            return [self.cell(item, source, depth + 1) for item in value]
        if isinstance(value, dict) and "uid" in value:  # a TaskNotes "blockedBy" entry: the task it names
            return self.cell(value["uid"], source, depth + 1)
        if isinstance(value, str):
            if "[[" not in value:
                return value
            parts: list[Any] = []
            at = 0
            for match in WIKILINK.finditer(value):
                ex.spend(OUTPUT_VALUE)
                parts.append(value[at:match.start()])
                link = self.resolve(match[1], source)
                parts.append({"link": link.path, "label": link.label})
                at = match.end()
            parts.append(value[at:])
            return {"parts": [p for p in parts if p != ""]}
        return {"error": "nested value"}


def _result(layout: str, name: str = "", **more: Any) -> dict[str, Any]:
    return {"available": True, "reason": None, "layout": layout, "name": name, "views": [], "columns": [],
            "groups": [], "events": [], "total": 0, "complete": True, "problems": [], **more}


def _refused(problem: str, name: str = "", views: list[str] | None = None) -> dict[str, Any]:
    return _result("unsupported", name, views=views or [], complete=False, problems=[problem])


class _Problems:
    """What is missing, each said once. `incomplete` when rows may be missing."""

    def __init__(self) -> None:
        self.text: dict[str, None] = {}
        self.complete = True
        self.unknown: dict[str, str] = {}  # path -> reason, for notes a filter could not decide

    def add(self, problem: str, incomplete: bool = False) -> None:
        if len(self.text) < 20:
            self.text[problem] = None
        self.complete = self.complete and not incomplete

    def finish(self, result: dict[str, Any]) -> dict[str, Any]:
        if self.unknown:
            path, reason = next(iter(self.unknown.items()))
            count = len(self.unknown)
            self.add(f"{count} {'note' if count == 1 else 'notes'} could not be checked and may be missing "
                     f"(for example {path}: {reason}).", True)
        result["problems"] = list(self.text)
        result["complete"] = self.complete
        return result


# ---------------------------------------------------------------- Bases


def _compile_filter(spec: Any, depth: int = 0) -> tuple:
    ex.spend()
    if depth > 20:
        raise ex.Unsupported("filters nested this deeply")
    if isinstance(spec, str):
        return ("expr", ex.parse(spec))
    if isinstance(spec, dict) and len(spec) == 1:
        (key, items), = spec.items()
        if key in ("and", "or", "not"):
            items = items if isinstance(items, list) else [items]
            return (key, [_compile_filter(item, depth + 1) for item in items])
    raise ex.Unsupported("a filter that is neither text nor and/or/not")


def _test(tree: tuple, ctx: ex.Context) -> bool | None:
    """True, False, or None when this note cannot be decided. "and" with one False is False whatever else is
    unknown, and likewise "or" with one True. Unsupported parts raise."""
    ex.spend()
    if tree[0] == "expr":
        try:
            return ex.truthy(ex.evaluate(tree[1], ctx))
        except ex.Unknown as exc:
            ctx.why = str(exc)
        except (TypeError, ValueError, OverflowError, KeyError, IndexError, AttributeError, RecursionError):
            ctx.why = "a value of an unexpected kind"
        return None
    decisive = tree[0] != "and"  # "or" and "not" stop at a True, "and" at a False
    unknown = False
    for child in tree[1]:
        found = _test(child, ctx)
        if found is None:
            unknown = True
        elif found is decisive:
            return decisive if tree[0] != "not" else False
    if unknown:
        return None
    return not decisive if tree[0] != "not" else True


def _value(ctx: ex.Context, prop: str) -> Any:
    space, dot, name = prop.partition(".")
    if dot and space == "file":
        return ctx.note.file_field(name, ctx)
    if dot and space == "formula":
        if name not in ctx.formulas:
            raise ex.Unsupported(f"the missing formula {name!r}")
        return ctx.formula(name)
    return ex.prop(ctx.properties, name if dot and space == "note" else prop)


_EVAL_ERRORS = (ex.Unknown, ex.Unsupported, TypeError, ValueError, OverflowError, KeyError, IndexError,
                AttributeError, RecursionError)


def _safe_value(ctx: ex.Context, prop: str, problems: _Problems, label: str, incomplete: bool = False) -> Any:
    ex.spend()
    try:
        value = _value(ctx, prop)
        if isinstance(value, ex.Unreadable):
            problems.add(f"{label} {prop!r} is not drawn for every row: it could not be read.", incomplete)
        return value
    except _EVAL_ERRORS as exc:
        why = str(exc) if isinstance(exc, (ex.Unknown, ex.Unsupported)) else "a value of an unexpected kind"
        problems.add(f"{label} {prop!r} is not drawn for every row: {why}.", incomplete)
        return ex.Unreadable(prop)


def _ordered(rows: list, keys: list[tuple[str, bool]], blank_low: bool = False) -> list:
    """Multi-key sort, applied from the last key to the first; blank values go last in both directions, except that
    with `blank_low` (Dataview) they go first when ascending. A value that could not be read is not blank: it stays
    last."""
    for prop, descending in reversed(keys):
        ex.spend(len(rows))
        filled = [r for r in rows if not ex.is_blank(r[1][prop])]
        blank = [r for r in rows if ex.is_blank(r[1][prop])]
        filled.sort(key=lambda r: ex.sort_key(r[1][prop]), reverse=descending)
        low = []
        if blank_low and not descending:
            low = [r for r in blank if not isinstance(r[1][prop], ex.Unreadable)]
            blank = [r for r in blank if isinstance(r[1][prop], ex.Unreadable)]
        rows = low + filled + blank
    return rows


DEFAULT_STATUSES = [
    {"value": "none", "label": "None", "isCompleted": False, "order": 0},
    {"value": "open", "label": "Open", "isCompleted": False, "order": 1},
    {"value": "in-progress", "label": "In progress", "isCompleted": False, "order": 2},
    {"value": "done", "label": "Done", "isCompleted": True, "order": 3},
]
TASKNOTES_LAYOUTS = {"tasknotesTaskList": "list", "tasknotesKanban": "kanban", "tasknotesCalendar": "calendar"}
BASE_LAYOUTS = {"table": "table", "list": "list", "cards": "cards"}


def _tasknotes_settings(env: Env) -> dict[str, Any]:
    try:
        data = env.vault.brain.plugin_data("tasknotes")
    except Exception:  # noqa: BLE001 - no settings means the defaults
        data = {}
    statuses = [s for s in data.get("customStatuses") or [] if isinstance(s, dict) and "value" in s]
    statuses = sorted(statuses or DEFAULT_STATUSES, key=lambda s: s.get("order", 0))
    return {"statuses": statuses, "done": {str(s["value"]) for s in statuses if s.get("isCompleted")},
            "default": str(data.get("defaultTaskStatus") or "open")}


def _listed(value: Any) -> list[Any]:
    return value if isinstance(value, list) else [] if value in (None, "") else [value]


def _task(env: Env, note: Note, settings: dict[str, Any]) -> dict[str, Any]:
    ex.spend(1 + len(note.tasks))

    def get(key: str) -> Any:
        try:
            value = note.properties.get(key)
        except ex.Unknown:
            return None
        return None if isinstance(value, ex.Unreadable) or value in ("", []) else value

    status = get("status")
    return {
        "status": None if status is None else ex.text_of(status),
        "priority": None if get("priority") is None else ex.text_of(get("priority")),
        "done": status is not None and ex.text_of(status) in settings["done"],
        "due": None if get("due") is None else ex.text_of(get("due")),
        "scheduled": None if get("scheduled") is None else ex.text_of(get("scheduled")),
        "contexts": env.cell(_listed(get("contexts")), note.path),
        "projects": env.cell(_listed(get("projects")), note.path),
        "repeats": get("recurrence") is not None,
        "checklist": [sum(t["completed"] for t in note.tasks), len(note.tasks)] if note.tasks else None,
    }


def run_base(env: Env, source: str, view_name: str | None, this: Note | None) -> dict[str, Any]:
    try:
        spec = _yaml(source)
    except (yaml.YAMLError, RecursionError, ValueError):
        return _refused("The Bases YAML could not be read (aliases and very deep nesting are not read).")
    if not isinstance(spec, dict) or not isinstance(spec.get("views"), list) or not spec["views"]:
        return _refused("This base has no views to draw.")
    views = [v for v in spec["views"] if isinstance(v, dict)]
    names = [_plain_text(v.get("name")) or f"View {i + 1}" for i, v in enumerate(views)]
    if not views or (view_name is not None and view_name not in names):
        return _refused(f"There is no view named {view_name!r} in this base.", views=names)
    index = names.index(view_name) if view_name is not None else 0
    view, name = views[index], names[index]
    kind = _plain_text(view.get("type")) or ""
    layout = TASKNOTES_LAYOUTS.get(kind) or BASE_LAYOUTS.get(kind)
    if layout is None:
        return _refused(f"The view type {kind!r} is not drawn.", name, names)
    if env.partial:
        return _refused(env.partial, name, names)

    problems = _Problems()
    formulas: dict[str, tuple] = {}
    for key, text in (spec.get("formulas") or {}).items() if isinstance(spec.get("formulas") or {}, dict) else ():
        ex.spend()
        try:
            source_text = _plain_text(text)
            if source_text is None:
                raise ex.Unsupported("a value that is not text")
            formulas[str(key)] = ex.parse(source_text)
        except ex.Unsupported as exc:
            formulas[str(key)] = ("broken", f"{exc} in formula {key!r}")
    try:
        filters = [_compile_filter(f) for f in (spec.get("filters"), view.get("filters")) if f is not None]
    except ex.Unsupported as exc:
        return _refused(f"The filter uses {exc}, so no rows are shown.", name, names)

    labels = {}
    properties = spec.get("properties")
    for key, value in properties.items() if isinstance(properties, dict) else ():
        if isinstance(value, dict) and _plain_text(value.get("displayName")):
            labels[str(key).removeprefix("note.")] = _plain_text(value["displayName"])
    listed = view.get("order") if isinstance(view.get("order"), list) else []
    order = [text for text in map(_plain_text, listed[:MAX_COLUMNS]) if text is not None] or ["file.name"]
    if len(listed) > MAX_COLUMNS:
        problems.add(f"Only the first {MAX_COLUMNS} columns are drawn.")
    if any(_plain_text(p) is None for p in listed[:MAX_COLUMNS]):
        problems.add("A column that is not a property name is not drawn.")
    columns = [{"id": p, "label": labels.get(p.removeprefix("note."))
                or ("name" if p == "file.name" else p.split(".", 1)[-1] if "." in p else p)} for p in order]
    if view.get("summaries"):
        problems.add("Column summaries are not drawn.")
    if view.get("image"):
        problems.add("Card cover images are not drawn.")

    asked = [s for s in view.get("sort") or [] if isinstance(s, dict) and s.get("property")]
    sorts = [(_plain_text(s["property"]), (_plain_text(s.get("direction")) or "ASC").upper() == "DESC")
             for s in asked if _plain_text(s["property"]) is not None]
    if len(sorts) < len(asked):
        if view.get("limit") is not None:
            return _refused("A sort is not a property name, so the first rows cannot be picked.", name, names)
        problems.add("A sort that is not a property name is ignored.")
    limit = view.get("limit") if isinstance(view.get("limit"), int) and view.get("limit") >= 0 else None
    if view.get("limit") is not None and limit is None:
        problems.add("The view's limit could not be read, so all rows are shown.")
    group = view.get("groupBy")
    group = group if isinstance(group, dict) and group.get("property") else None
    if group and _plain_text(group["property"]) is None:
        problems.add("The grouping is not a property name, so rows are not grouped.")
        group = None
    settings = _tasknotes_settings(env) if kind in TASKNOTES_LAYOUTS else None

    host = this
    rows: list[tuple[ex.Context, dict[str, Any]]] = []
    try:
        for path in sorted(env.notes, key=lambda p: ex.natural(p.rsplit("/", 1)[-1])):
            ex.spend()
            note = env.notes[path]
            ctx = env.context(note, formulas=formulas, this=host)
            ctx.why = ""
            verdicts = [_test(f, ctx) for f in filters]
            if False in verdicts:
                continue
            if None in verdicts:
                problems.unknown[path] = ctx.why
                continue
            rows.append((ctx, {}))
        # the sort is worked out for every match before the limit picks rows
        for ctx, keys in rows:
            for prop, _ in sorts:
                keys[prop] = _safe_value(ctx, prop, problems, "Sorting by", incomplete=limit is not None)
        if limit is not None and not problems.complete:  # only the sort can have marked it so far
            return _refused(next(iter(problems.text)) + " The first rows cannot be picked without it.", name, names)
        rows = _ordered(rows, sorts)
        if limit is not None:
            rows = rows[:limit]

        result = _result(layout, name, views=names, columns=columns, total=len(rows))
        if layout == "calendar":
            return problems.finish(_calendar(env, result, view, rows, settings, problems))
        if len(rows) > MAX_ROWS:
            problems.add(f"Only the first {MAX_ROWS} of {len(rows)} rows are shown.", True)
            rows = rows[:MAX_ROWS]

        groups: dict[str | None, list[dict[str, Any]]] = {}
        placed = 0  # a row stands in each of its groups, so the cards are capped, not only the rows
        for ctx, _ in rows:
            note = ctx.note
            cells = []
            for prop in order:
                if prop == "file.name":
                    cells.append({"link": note.path, "label": note.basename if note.ext == "md" else note.name})
                else:
                    cells.append(env.cell(_safe_value(ctx, prop, problems, "Column"), note.path))
            row: dict[str, Any] = {"path": note.path, "cells": cells}
            if settings:
                row["title"] = _title(note)
                row["task"] = _task(env, note, settings)
            keys_for_row: list[str | None] = [None]
            if group:
                found = _safe_value(ctx, str(group["property"]), problems, "Grouping by")
                each = _listed(found) if kind == "tasknotesKanban" else [found]
                keys_for_row = [None if ex.is_blank(v) else ex.text_of(v) for v in each] or [None]
                # TaskNotes counts a task with no status as its default one; an unreadable status is not "none"
                if (settings and str(group["property"]).removeprefix("note.") == "status"
                        and not isinstance(found, ex.Unreadable)):
                    keys_for_row = [settings["default"] if k is None else k for k in keys_for_row]
            ex.spend(len(keys_for_row))
            keys = list(dict.fromkeys(keys_for_row))
            if placed + len(keys) > MAX_TASK_ROWS:
                problems.add(f"Only the first {MAX_TASK_ROWS} cards are shown.", True)
                keys = keys[:MAX_TASK_ROWS - placed]
            placed += len(keys)
            for key in keys:
                groups.setdefault(key, []).append(row)
        result["groups"] = _arrange(groups, view, group, settings, problems)
        return problems.finish(result)
    except ex.Unsupported as exc:
        return _refused(f"The filter uses {exc}, so no rows are shown.", name, names)
    except ex.OverBudget as exc:
        return _refused(f"{exc}, so no rows are shown.", name, names)


def _title(note: Note) -> str:
    try:
        title = note.properties.get("title")
    except ex.Unknown:
        title = None
    if isinstance(title, (int, float)) and not isinstance(title, bool):
        title = ex.text_of(title)
    return title if isinstance(title, str) and title else note.basename


def _arrange(
    groups: dict, view: dict, group: dict | None, settings: dict[str, Any] | None, problems: _Problems,
) -> list[dict[str, Any]]:
    if not group:
        return [{"key": None, "label": None, "rows": groups.get(None, [])}] if groups else []
    descending = str(group.get("direction", "ASC")).upper() == "DESC"
    labels: dict[str | None, str] = {}
    keys = sorted((k for k in groups if k is not None), key=ex.sort_key, reverse=descending)
    by_status = settings and str(group["property"]).removeprefix("note.") == "status"
    if by_status:
        board = view.get("type") == "tasknotesKanban"
        defined = [str(s["value"]) for s in settings["statuses"]]
        labels = {str(s["value"]): str(s.get("label") or s["value"]) for s in settings["statuses"]}
        if board and not view.get("hideEmptyColumns"):
            groups = {**{k: [] for k in defined}, **groups}
        others = [k for k in keys if k not in defined]
        known = [k for k in defined if k in groups]
        # a status TaskNotes does not define follows the columns of a board, and leads the other views
        keys = known + others if board else others + known
    if None in groups:
        keys.append(None)
    chosen = view.get("groupOrder")
    if isinstance(chosen, list):
        if len(chosen) > MAX_GROUP_ORDER:
            problems.add(f"Only the first {MAX_GROUP_ORDER} names of the group order are used.")
            chosen = chosen[:MAX_GROUP_ORDER]
        first = dict.fromkeys(_plain_text(k) for k in chosen if k is None or _plain_text(k) is not None)
        # a group the order does not name still holds rows, so it follows the named ones
        keys = [*first, *(k for k in keys if k not in first and groups.get(k))]
    return [{"key": k, "label": labels.get(k, k), "rows": groups.get(k, [])} for k in keys]


def _calendar(env: Env, result: dict, view: dict, rows: list, settings: dict, problems: _Problems) -> dict:
    events: list[dict[str, Any]] = []
    sources = [("due", "due", view.get("showDue", True)), ("scheduled", "scheduled", view.get("showScheduled", True))]
    start = view.get("startDateProperty")
    if _plain_text(start) and view.get("showPropertyBasedEvents", True):
        sources.append((_plain_text(start), _plain_text(start), True))
    for ctx, _ in rows:
        ex.spend(len(sources))
        note = ctx.note
        task = _task(env, note, settings)
        if task["repeats"] and view.get("showRecurring", True):
            problems.add("Repeating tasks show their own dates only; the repeats are not drawn.", True)
        if view.get("showTimeEntries") and not note.error and note.properties.get("timeEntries"):
            problems.add("Time entries are not drawn.", True)
        for kind, prop, wanted in sources:
            if not wanted:
                continue
            value = _safe_value(ctx, prop, problems, "The date", incomplete=True)
            if ex.is_blank(value):
                continue
            when = ex.as_date(value)
            if when is None:
                problems.add(f"{note.path} has a {prop} that is not a date, so it is not on the calendar.", True)
                continue
            events.append({"date": when.at.strftime("%Y-%m-%d"), "kind": kind, "path": note.path,
                           "time": when.at.strftime("%H:%M") if when.has_time else None,
                           "title": _title(note), "done": task["done"]})
    if view.get("showTimeblocks") and any("timeblocks" in n.properties for n in env.notes.values() if not n.error):
        problems.add("Timeblocks are not drawn.", True)
    events.sort(key=lambda e: (e["date"], e["time"] or "", e["title"].lower()))
    if len(events) > MAX_EVENTS:
        problems.add(f"Only the first {MAX_EVENTS} of {len(events)} events are shown.", True)
        events = events[:MAX_EVENTS]
    mode = _plain_text(view.get("calendarView")) or "dayGridMonth"
    if mode.startswith("timeGrid"):
        problems.add("Times are listed under each day, not placed on an hour grid.")
    first = view.get("firstDay", 1)
    result.update(events=events, total=len(events), calendar={
        "mode": mode, "firstDay": first if isinstance(first, int) and 0 <= first <= 6 else 1,
        "days": min(max(int(view.get("listDayCount") or 7), 1), 31) if mode.startswith("list")
        else min(max(int(view.get("customDayCount") or 3), 1), 31),
        "overdueOnToday": bool(view.get("showOverdueOnToday")),
    })
    return result


# ---------------------------------------------------------------- Tasks queries

_TASK_FIELDS = {"path": lambda n, t: n.path, "filename": lambda n, t: n.name, "folder": lambda n, t: n.folder + "/",
                "heading": lambda n, t: t["heading"], "description": lambda n, t: t["text"],
                "root": lambda n, t: n.path.split("/")[0] + "/" if "/" in n.path else "/"}
_TASK_DATES = {"due": "📅", "scheduled": "⏳", "done": "✅"}
_PRIORITIES = ("🔺", "⏫", "🔼", "", "🔽", "⏬")


def _task_date(text: str, kind: str) -> str | None:
    found = re.search(_TASK_DATES[kind] + "\ufe0f? ?(\\d{4}-\\d{2}-\\d{2})", text)
    return found[1] if found else None


def _tasks_line(line: str, today: str):
    """("filter", test) | ("group", field) | ("sort", (field, reverse)) | ("limit", n) | None to ignore."""
    low = line.lower()
    if low in ("done", "not done"):
        wanted = low == "done"
        return "filter", lambda n, t: (t["status"] in "xX-") is wanted
    found = re.fullmatch(r"(path|filename|folder|heading|description|root) (includes|does not include) (.+)", line, re.I)
    if found:
        field, negate, part = _TASK_FIELDS[found[1].lower()], "not" in found[2].lower(), found[3].lower()
        return "filter", lambda n, t: (part in field(n, t).lower()) is not negate
    found = re.fullmatch(r"tags? (includes?|does not include) (#?[\w/-]+)", line, re.I)
    if found:
        negate, tag = "not" in found[1].lower(), "#" + found[2].lstrip("#").lower()
        return "filter", lambda n, t: any(x.lower() == tag[1:] or x.lower().startswith(tag[1:] + "/")
                                          for x in TAG.findall(t["text"])) is not negate
    found = re.fullmatch(r"(has|no) (due|scheduled|done) date", low)
    if found:
        return "filter", lambda n, t: bool(_task_date(t["text"], found[2])) is (found[1] == "has")
    found = re.fullmatch(r"(due|scheduled|done) (?:(before|after|on) )?(today|\d{4}-\d{2}-\d{2})", low)
    if found:
        kind, op, when = found[1], found[2] or "on", today if found[3] == "today" else found[3]
        test = {"before": str.__lt__, "after": str.__gt__, "on": str.__eq__}[op]
        return "filter", lambda n, t: bool(_task_date(t["text"], kind)) and test(_task_date(t["text"], kind), when)
    found = re.fullmatch(r"group by (folder|filename|path|heading|root|status|due)", low)
    if found:
        return "group", found[1]
    found = re.fullmatch(r"sort by (path|due|description|filename|priority)( reverse)?", low)
    if found:
        return "sort", (found[1], bool(found[2]))
    found = re.fullmatch(r"limit(?: to)? (\d{1,6})(?: tasks?)?", low)
    if found:
        return "limit", int(found[1])
    if re.fullmatch(r"short(?: mode)?|full(?: mode)?|explain|(?:show|hide) [a-z ]+", low):
        return None
    raise ex.Unsupported(f"the line {line[:80]!r}")


def _task_field(field: str, note: Note, task: dict) -> str:
    if field == "status":
        return "Done" if task["status"] in "xX" else "Todo"
    if field == "due":
        return _task_date(task["text"], "due") or ""
    if field == "priority":
        return str(next((i for i, mark in enumerate(_PRIORITIES) if mark and mark in task["text"]), 3))
    return _TASK_FIELDS[field](note, task)


def _task_rows(env: Env, pairs: list[tuple[Note, dict]], group: str | None) -> list[dict[str, Any]]:
    groups: dict[str | None, list] = {}
    for note, task in pairs:
        ex.spend()
        key = _task_field(group, note, task) if group else None
        groups.setdefault(key, []).append({
            "path": note.path, "cells": [env.cell(task["text"], note.path)],
            "title": note.basename, "task": {"done": task["status"] in "xX-", "status": task["status"]},
        })
    return [{"key": k, "label": k, "rows": groups[k]} for k in sorted(groups, key=lambda k: ex.natural(k or ""))]


def _tasks_layout(env: Env, pairs: list, group: str | None, problems: _Problems) -> dict[str, Any]:
    unread = [n.path for n in env.notes.values() if n.ext == "md" and n.error]
    if unread:
        problems.add(f"{len(unread)} notes could not be read for tasks (for example {unread[0]}).", True)
    total = len(pairs)
    if total > MAX_TASK_ROWS:
        problems.add(f"Only the first {MAX_TASK_ROWS} of {total} tasks are shown.", True)
        pairs = pairs[:MAX_TASK_ROWS]
    return problems.finish(_result("tasks", total=total, groups=_task_rows(env, pairs, group)))


def run_tasks(env: Env, source: str) -> dict[str, Any]:
    if env.partial:
        return _refused(env.partial)
    filters, sorts, group, limit = [], [], None, None
    try:
        for line in (raw.strip() for raw in source.split("\n")):
            if not line or line.startswith("#"):
                continue
            found = _tasks_line(line, env.now.strftime("%Y-%m-%d"))
            if found is None:
                continue
            kind, value = found
            if kind == "filter":
                filters.append(value)
            elif kind == "sort":
                sorts.append(value)
            elif kind == "group" and group is None:
                group = value
            elif kind == "limit":
                limit = value
            else:
                raise ex.Unsupported("more than one group by")
    except ex.Unsupported as exc:
        return _refused(f"This Tasks query uses {exc}, which is not drawn, so no tasks are shown.")
    try:
        pairs = []
        for _, note in sorted(env.notes.items()):
            if note.ext != "md":
                continue
            for task in note.tasks:
                ex.spend(1 + len(filters), (len(task["text"]) + len(task["heading"])) * len(filters))
                if all(test(note, task) for test in filters):
                    pairs.append((note, task))
        for field, reverse in reversed(sorts or [("path", False)]):
            ex.spend(len(pairs))
            pairs.sort(key=lambda p: ex.natural(_task_field(field, *p)), reverse=reverse)
        problems = _Problems()
        if limit is not None and not sorts and len(pairs) > limit:
            problems.add("The limit picks by urgency in Obsidian, which is not worked out here, so these may be other "
                         "tasks.", True)
        return _tasks_layout(env, pairs if limit is None else pairs[:limit], group, problems)
    except ex.OverBudget as exc:
        return _refused(f"{exc}, so no tasks are shown.")


# ---------------------------------------------------------------- Dataview queries

_CLAUSE = re.compile(r""""(?:[^"\\]|\\.)*"|'(?:[^'\\]|\\.)*'|[()\[\],]|(?<![.\w#/-])(from|where|sort|limit|flatten|group\s+by|as)(?![\w(/-])""", re.I)


def _split(text: str, words: tuple[str, ...]) -> list[tuple[str, str]]:
    """(keyword, text after it) at the top level: not inside strings or brackets. The first keyword is ""."""
    found: list[tuple[str, str]] = []
    depth, last, keyword = 0, 0, ""
    for match in _CLAUSE.finditer(text):
        token = match[0]
        if token in "([":
            depth += 1
        elif token in ")]":
            depth -= 1
        word = " ".join(token.lower().split()) if match[1] else token
        if depth == 0 and word in words:
            found.append((keyword, text[last:match.start()].strip()))
            keyword, last = word, match.end()
    found.append((keyword, text[last:].strip()))
    return found


def _source_filter(text: str):
    """FROM "folder" / #tag, negated with - or !, joined by all "and" or all "or"."""
    parts = re.split(r"\s+(and|or)\s+(?=[-!\"#])", text, flags=re.I)
    joins = {j.lower() for j in parts[1::2]}
    if len(joins) > 1:
        raise ex.Unsupported("FROM mixing and with or")
    tests = []
    for term in parts[::2]:
        found = re.fullmatch(r"""([-!]?)(?:"([^"]*)"|#([\w/-]+))""", term.strip())
        if not found:
            raise ex.Unsupported(f"FROM {term.strip()[:60]!r}")
        negate, folder, tag = bool(found[1]), found[2], found[3]

        def test(note: Note, negate=negate, folder=folder, tag=tag) -> bool:
            ex.spend(1 + (len(note.tags) if tag else 0))  # per term: a query can name many
            if tag:
                note._content()
                wanted = tag.lower()
                under = wanted + "/"
                hit = any(t == wanted or t.startswith(under) for t in (x.lower() for x in note.tags))
            else:
                f = folder.strip("/")
                hit = not f or note.path == f or note.path == f + ".md" or note.path.startswith(f + "/")
            return hit is not negate

        tests.append(test)
    combine = any if joins == {"or"} else all
    return lambda note: combine(t(note) for t in tests)


def _fields(node: Any, bound: frozenset[str] = frozenset()) -> set[str]:
    """The note properties an expression reads by name."""
    if isinstance(node, list):
        return set().union(*(_fields(n, bound) for n in node)) if node else set()
    if not isinstance(node, tuple) or node[0] == "lit":
        return set()
    if node[0] == "name":
        return set() if node[1] in bound or node[1] in ("file", "this", "note", "formula") else {node[1]}
    if node[0] == "lambda":
        return _fields(node[2], bound | {node[1]})
    if node[0] == "member":
        return _fields(node[1], bound)
    if node[0] == "call":
        return _fields(node[2], bound)
    return set().union(*(_fields(n, bound) for n in node[1:] if isinstance(n, (tuple, list)))) if len(node) > 1 else set()


def run_dataview(env: Env, source: str, this: Note | None) -> dict[str, Any]:
    if env.partial:
        return _refused(env.partial)
    words = ("from", "where", "sort", "limit", "flatten", "group by")
    try:
        clauses = _split(source.strip(), words)
        head = clauses[0][1]
        found = re.match(r"(table|list|task|calendar)\b\s*(without\s+id\b)?\s*", head, re.I)
        if not found:
            raise ex.Unsupported("a query that does not start with TABLE, LIST or TASK")
        kind, without_id, rest = found[1].lower(), bool(found[2]), head[found.end():]
        if kind == "calendar":
            raise ex.Unsupported("CALENDAR")
        columns: list[tuple[str, tuple]] = []
        if rest:
            if kind == "task":
                raise ex.Unsupported("fields after TASK")
            items = _split(rest, (",",))
            if len(items) > MAX_COLUMNS:
                raise ex.Unsupported(f"more than {MAX_COLUMNS} columns")
            for _, item in items:
                pieces = _split(item, ("as",))
                label = pieces[1][1].strip("\"'") if len(pieces) > 1 else pieces[0][1]
                columns.append((label, ex.parse(pieces[0][1], dataview=True)))
        steps: list[tuple[str, Any]] = []
        for word, body in clauses[1:]:
            if word == "from":
                steps.insert(0, ("from", _source_filter(body)))
            elif word == "where":
                steps.append(("where", ex.parse(body, dataview=True)))
            elif word == "sort":
                keys = []
                for item in _split(body, (",",)):
                    text = (item[1]).strip()
                    way = re.search(r"\s+(asc|desc|ascending|descending)$", text, re.I)
                    keys.append((ex.parse(text[:way.start()] if way else text, dataview=True),
                                 bool(way) and way[1].lower().startswith("desc")))
                steps.append(("sort", keys))
            elif word == "limit":
                if not body.isdigit():
                    raise ex.Unsupported("a LIMIT that is not a number")
                steps.append(("limit", int(body)))
            else:
                raise ex.Unsupported(word.upper())
    except ex.Unsupported as exc:
        return _refused(f"This Dataview query uses {exc}, which is not drawn, so no rows are shown.")

    problems = _Problems()
    used = _fields([c[1] for c in columns] + [s[1] for s in steps if s[0] == "where"]
                   + [k for s in steps if s[0] == "sort" for k, _ in s[1]])

    def context(entry: tuple[Note, dict | None]) -> ex.Context:
        note, task = entry
        properties = note.properties if task is None else ChainMap(task, note.properties)
        return env.context(note, properties=properties, this=this, dataview=True)

    entries: list[tuple[Note, dict | None]] = [
        (note, None) for _, note in sorted(env.notes.items()) if note.ext == "md"]  # plain path order settles ties
    try:
        for word, value in steps:
            kept = []
            if word == "from":
                for entry in entries:
                    ex.spend(1 + len(entry[0].tags))
                    try:
                        if value(entry[0]):
                            kept.append(entry)
                    except ex.Unknown as exc:
                        problems.unknown[entry[0].path] = str(exc)
                entries = kept
        if kind == "task":
            ex.spend(sum(len(note.tasks) for note, _ in entries))
            entries = [(note, task) for note, _ in entries for task in note.tasks]
            for note in env.notes.values():
                if note.ext == "md" and note.error:
                    problems.unknown[note.path] = note.error
        for word, value in steps:
            ex.spend()
            if word == "where":
                kept = []
                for entry in entries:
                    ex.spend()
                    ctx = context(entry)
                    if entry[0].inline & used:  # Dataview's "key:: value" fields are not read here
                        problems.unknown[entry[0].path] = "it uses inline fields (key:: value)"
                        continue
                    ctx.why = ""
                    verdict = _test(("expr", value), ctx)
                    if verdict:
                        kept.append(entry)
                    elif verdict is None:
                        problems.unknown[entry[0].path] = ctx.why
                entries = kept
            elif word == "sort":
                for expression, descending in reversed(value):
                    keyed = []
                    for entry in entries:
                        ex.spend()
                        try:
                            key = ex.evaluate(expression, context(entry))
                        except ex.Unknown as exc:
                            problems.add(f"A sort value could not be worked out: {exc}.", True)
                            key = ex.Unreadable("sort")  # last: not "no value", which Dataview puts first
                        keyed.append((entry, {"k": key}))
                    entries = [entry for entry, _ in _ordered(keyed, [("k", descending)], blank_low=True)]
            elif word == "limit":
                entries = entries[:value]

        if kind == "task":
            return _tasks_layout(env, entries, "path", problems)
        shown = [{"id": label, "label": label} for label, _ in columns]
        if not without_id:
            shown.insert(0, {"id": "file.link", "label": "File"})
        total = len(entries)
        if total > MAX_ROWS:
            problems.add(f"Only the first {MAX_ROWS} of {total} rows are shown.", True)
        rows = []
        for entry in entries[:MAX_ROWS]:
            ex.spend()
            note = entry[0]
            cells: list[Any] = [] if without_id else [{"link": note.path, "label": note.basename}]
            for label, expression in columns:
                try:
                    cells.append(env.cell(ex.evaluate(expression, context(entry)), note.path))
                except ex.Unknown as exc:
                    problems.add(f"Column {label!r} is not drawn for every row: {exc}.")
                    cells.append({"error": "could not be worked out"})
            rows.append({"path": note.path, "cells": cells})
        return problems.finish(_result("table" if kind == "table" else "list", total=total, columns=shown,
                                       groups=[{"key": None, "label": None, "rows": rows}] if rows else []))
    except ex.Unsupported as exc:
        return _refused(f"This Dataview query uses {exc}, which is not drawn, so no rows are shown.")
    except ex.OverBudget as exc:
        return _refused(f"{exc}, so no rows are shown.")
    except (TypeError, ValueError, OverflowError, KeyError, IndexError, AttributeError, RecursionError) as exc:
        logger.warning("dataview query failed: %s", type(exc).__name__)
        return _refused("This Dataview query could not be worked out, so no rows are shown.")


# ---------------------------------------------------------------- routes


def _clean(vault: vault_api.Vault, value: Any, charge: bool) -> Any:
    """Every string that leaves, masked once more: a formula can join pieces into a secret.

    With `charge`, each copy is paid for, empty cells and numbers too: one row can stand in thousands of groups, and
    is sent in each. A refusal is not charged, as the budget may be what it reports."""
    if charge:
        ex.spend(SENT_VALUE, len(value) if isinstance(value, str) else 0)
    if isinstance(value, str):
        return vault.mask(value)[0]
    if isinstance(value, list):
        return [_clean(vault, v, charge) for v in value]
    if isinstance(value, dict):
        return {k: _clean(vault, v, charge) for k, v in value.items()}
    return value


def _unavailable(reason: str) -> dict[str, Any]:
    return {**_result("unsupported"), "available": False, "reason": reason, "complete": False}


def _listed_file(vault: vault_api.Vault, path: str, suffixes: tuple[str, ...]) -> Path | None:
    """The file at `path` if the vault module would show it; refused, hidden and missing all look the same.

    Raises OSError when a name that may be shown cannot be looked up."""
    try:
        file = vault.brain.path(path)
        rel = file.relative_to(vault.brain.vault).as_posix()
        top = rel.split("/")[0]
        if "/" in rel and top in getattr(vault.vb, "SKIP_TOP", set()):
            return None
        if not rel.lower().endswith(suffixes) or not vault.listable(rel):  # before the file is touched
            return None
    except (vault.vb.BrainError, OSError, ValueError):
        return None
    return file if vault_api.is_there(file) else None


def _answer(vault: vault_api.Vault, make) -> Any:
    with vault_api.warming_waits(), ex.budgeted() as budget:
        try:
            result = make()
            if result["layout"] != "unsupported":
                result["problems"] = [*result["problems"], *budget.remarks]
            return _clean(vault, result, result["layout"] != "unsupported")
        except OSError as exc:
            vault.log("vault view not read", exc)
            return _unavailable(vault_api.VAULT_UNREAD)
        except ex.OverBudget as exc:
            return _refused(f"{exc}, so no rows are shown.")
        except Exception as exc:  # noqa: BLE001 - an odd note or base is a reason to show, not a 500
            logger.warning("vault view failed: %s", type(exc).__name__)
            return _refused("This view could not be worked out.")


@router.get("/views")
def views(request: Request, response: Response) -> dict[str, Any]:
    """The ``.base`` files. `partial` says which folders could not be read, so more may exist; None when all were."""
    vault_api._private(response)
    files: list[str] = []
    unread: list[str] = []
    try:
        vault = vault_api._open(request)
    except vault_api.Unavailable as exc:
        return {"available": False, "reason": str(exc), "vault": None, "files": [], "partial": None}
    try:
        for rel, file in _files(vault):
            if file is None:
                unread.append(rel)
            elif rel.endswith(".base") and vault.listable(rel):
                files.append(rel)
        vault.brain.vault.stat()  # raises when the vault went away during the walk, which then only gives a short list
    except (OSError, vault.vb.BrainError) as exc:  # BrainError: it went away between opening it and the walk
        vault.log("vault views not listed", exc)
        return {"available": False, "reason": vault_api.VAULT_UNREAD, "vault": None, "files": [], "partial": None}
    return {"available": True, "reason": None, "vault": vault.brain.vault.name, "partial": _unread_text(vault, unread),
            "files": [{"path": rel, "name": rel.rsplit("/", 1)[-1].removesuffix(".base")} for rel in sorted(files)]}


@router.get("/base")
def base(
    request: Request, response: Response,
    path: str = Query(..., min_length=1, max_length=1000), view: str | None = Query(None, max_length=200),
    this: str | None = Query(None, max_length=1000),
):
    """A ``.base`` file. `path` may be a link target ("Operator queue.base"); `this` is the note embedding it."""
    vault_api._private(response)
    try:
        vault = vault_api._open(request)
    except vault_api.Unavailable as exc:
        return _unavailable(str(exc))

    def make() -> Any:
        env = Env(request, vault)
        found = path if path in env.notes else env.find(path, this or "")
        file = _listed_file(vault, found, (".base",)) if found else None
        if file is None:
            return _refused(env.partial or "There is no base with this name.")
        if file.stat().st_size > MAX_BASE_BYTES:
            return _refused("This base is too large to draw.")
        text = vault.mask(file.read_text(encoding="utf-8", errors="replace").removeprefix("\ufeff"))[0]
        host = env.notes.get(this) if this else None
        return {**run_base(env, text, view, host or env.notes.get(found)), "path": found}

    return _answer(vault, make)


@router.get("/block")
def block(
    request: Request, response: Response,
    path: str = Query(..., min_length=1, max_length=1000), lang: str = Query(..., max_length=20),
    sha256: str = Query(..., pattern="^[0-9a-f]{64}$"), view: str | None = Query(None, max_length=200),
):
    """A ``base``, ``dataview`` or ``tasks`` block. Only a block that is in the note is run: `sha256` (of its
    normalised source) says which, so a block's text is not in the address, and so not in the server's log."""
    vault_api._private(response)
    try:
        vault = vault_api._open(request)
    except vault_api.Unavailable as exc:
        return _unavailable(str(exc))
    found = vault_api.read_one_note(vault, path)
    if isinstance(found, JSONResponse):
        return found
    blocks = (_normal(b[1]) for kind, b in scan(found["body"]) if kind == "block" and b[0] == lang)
    wanted = next((text for text in blocks if hashlib.sha256(text.encode()).hexdigest() == sha256), None)
    if wanted is None:
        return JSONResponse({"error": "this note has no such block (it may have changed: reload)"}, status_code=404)

    def make() -> Any:
        if lang == "dataviewjs":
            return _refused("DataviewJS is JavaScript. The Console never runs it.")
        if lang not in ("base", "dataview", "tasks"):
            return _refused(f"{lang!r} blocks are not drawn.")
        if len(wanted) > MAX_BLOCK:
            return _refused("This block is too long to draw.")
        env = Env(request, vault)
        if env.partial == PATTERNS_CHANGED:  # before the block's view names or type can be echoed
            return _refused(env.partial)
        host = env.notes.get(found["path"])
        if lang == "base":
            return run_base(env, wanted, view, host)
        return run_dataview(env, wanted, host) if lang == "dataview" else run_tasks(env, wanted)

    return _answer(vault, make)


class _PartlyRead(Exception):
    """Nothing was found, but not every folder could be read; the text says which."""


def _find_image(vault: vault_api.Vault, target: str, source: str) -> str | None:
    """Raises _PartlyRead when there is no such image in the folders that could be read, and others could not."""
    name = target.split("|")[0].split("#")[0].strip()
    if not name or name.rsplit(".", 1)[-1].lower() not in IMAGES:
        return None
    folder = source.rpartition("/")[0]
    parts: list[str] = [] if name.startswith("/") else folder.split("/") if folder else []
    for part in name.split("/"):
        if part == "..":
            if not parts:
                return None
            parts.pop()
        elif part and part != ".":
            parts.append(part)
    relative, plain = "/".join(parts).lower(), name.lstrip("./").lower()
    found = list(_files(vault))
    matches = [rel for rel, file in found if file is not None and not rel.endswith(".md")
               and (rel.lower() in (relative, plain) or rel.lower().endswith("/" + plain))]
    matches = [rel for rel in matches if vault.listable(rel)]
    partial = _unread_text(vault, [rel for rel, file in found if file is None])
    if partial and not matches:
        raise _PartlyRead(partial)
    return min(matches, key=lambda r: (r.lower() != relative, r.lower() != plain, r.count("/"), r), default=None)


@router.get("/attachment")
def attachment(
    request: Request, response: Response,
    target: str = Query(..., min_length=1, max_length=1000), source: str = Query("", max_length=1000),
):
    """Where an embedded image is."""
    vault_api._private(response)
    try:
        vault = vault_api._open(request)
    except vault_api.Unavailable as exc:
        return JSONResponse({"error": str(exc)}, status_code=503)
    try:
        found = _find_image(vault, target, source)
        vault.brain.vault.stat()  # as in `views`: else an image that was not reached would be called missing
    except _PartlyRead as exc:
        return JSONResponse({"error": str(exc), "partial": True}, status_code=503)
    except (OSError, vault.vb.BrainError) as exc:
        vault.log("vault image not looked up", exc)
        return JSONResponse({"error": vault_api.VAULT_UNREAD}, status_code=503)
    if found is None:
        return JSONResponse({"error": "no such image"}, status_code=404)
    return {"path": found}


@router.get("/image")
def image(request: Request, path: str = Query(..., min_length=1, max_length=1000)):
    """The bytes of a raster image in the vault. No SVG (it can hold script)."""
    try:
        vault = vault_api._open(request)
    except vault_api.Unavailable as exc:
        return JSONResponse({"error": str(exc)}, status_code=503)
    try:
        file = _listed_file(vault, path, tuple(f".{ext}" for ext in IMAGES))
        if file is None or file.stat().st_size > MAX_IMAGE_BYTES:
            return JSONResponse({"error": "no such image"}, status_code=404)
        data = file.read_bytes()
    except (FileNotFoundError, NotADirectoryError):  # deleted since it was looked up
        return JSONResponse({"error": "no such image"}, status_code=404)
    except OSError as exc:  # answered without its own text, which holds the full path
        vault_api.log_kind("vault image not read", exc)
        return JSONResponse({"error": IMAGE_UNREAD}, status_code=503)
    media, looks_right = IMAGES[file.suffix[1:].lower()]
    if not looks_right(data):
        return JSONResponse({"error": "no such image"}, status_code=404)
    return Response(data, media_type=media, headers={
        "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff",
        "Content-Security-Policy": "default-src 'none'; sandbox",
    })
