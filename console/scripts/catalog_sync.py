#!/usr/bin/env python3
"""Keep the installed agent catalogs current with VoltAgent's repositories, without touching anybody's edits.

  catalog_sync.py check [--json]                  what upstream has that this install does not
  catalog_sync.py sync --commit REPO=SHA ... [--if-due HOURS] [--json]
                                                  install the files of exactly these commits, then rebuild the personas

These files are instructions our staff and reviewers follow, so `sync` installs only what somebody reviewed: it needs
the full 40-character commit SHA for every repository below whose tool is installed here, and it refuses to run without
them. The commit must be part of the history of upstream's default branch. What is newest upstream never matters to
`sync`; `check` is the command that looks at it.

  claude-code  VoltAgent/awesome-claude-code-subagents, categories/**/*.md    -> $HEARTBEAT_AGENT_CATALOG, else
               ~/.claude/agents (company.py's rule)
  codex        VoltAgent/awesome-codex-subagents, categories/**/*.toml        -> $CODEX_AGENTS_DIR, else
               $CODEX_HOME/agents, else ~/.codex/agents

A tool that is not installed here (no ~/.codex, say) is skipped. Each repository is kept as a clone without a checkout
under $HEARTBEAT_CATALOG_CACHE (default ~/.cache/heartbeat/voltagent), and the last synced commit is in
$HEARTBEAT_CATALOG_SYNC_STATE (default ~/.config/heartbeat-console/catalog_sync.json).

An installed file is replaced only when nobody edited it: it is byte for byte the file of the last synced commit, or the
one that stayed because upstream's was too large or came in two versions (the state file remembers it). Before the first
sync, or when that commit is gone, any version upstream once shipped counts. Anything else, an older version put back by
hand too, is a local change: reported, never overwritten. To take upstream's version, move your copy away and sync again.
Files upstream dropped are reported and kept. Nothing is ever deleted.

A file whose name is not plain lowercase letters, digits, dots and hyphens is never installed. Such names are counted,
not repeated, because agents read this report. A file over MAX_BYTES is named and not installed.

After new or changed Claude files, `company.py build` rewrites the persona files, and the answer names the staff they
belong to. The roster (org.json), including each person's model, is not changed.

Exit codes: 0 fine (local changes included), 1 a repository, file or rebuild failed, 2 usage. Stdlib only, plus git.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, NamedTuple

GIT_TIMEOUT = 300.0
COMMIT_RE = re.compile(r"[0-9a-f]{40}")
NAME_RE = re.compile(r"[a-z0-9][a-z0-9.-]{0,79}")  # with the suffix; always used with fullmatch
MAX_BYTES = 64 * 1024  # of one agent file
# set by a git hook or another worktree, these would point our git commands at the wrong repository
GIT_ENV = ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR", "GIT_OBJECT_DIRECTORY", "GIT_NAMESPACE", "GIT_PREFIX")


class SyncError(Exception):
    pass


class Repo(NamedTuple):
    key: str
    folder: str  # of the clone, in the cache
    url: str
    suffix: str


REPOS = (
    Repo("claude-code", "awesome-claude-code-subagents", "https://github.com/VoltAgent/awesome-claude-code-subagents.git", ".md"),
    Repo("codex", "awesome-codex-subagents", "https://github.com/VoltAgent/awesome-codex-subagents.git", ".toml"),
)


def _script(name: str) -> Any:
    """A sibling script as a module (dispatch.py loads company.py the same way)."""
    path = Path(__file__).resolve().with_name(f"{name}.py")
    spec = importlib.util.spec_from_file_location(f"heartbeat_{name}", path)
    if spec is None or spec.loader is None:
        raise SyncError(f"cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


company = _script("company")


# --------------------------------------------------------------------------- places and state


def install_dir(repo: Repo) -> Path:
    if repo.key == "claude-code":
        return company.catalog_dir()
    home = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")
    return Path(os.environ.get("CODEX_AGENTS_DIR") or home / "agents").expanduser()


def installed_here(repo: Repo) -> bool:
    return install_dir(repo).parent.is_dir()


def cache_dir() -> Path:
    base = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache")
    return Path(os.environ.get("HEARTBEAT_CATALOG_CACHE") or base / "heartbeat" / "voltagent").expanduser()


def state_file() -> Path:
    return Path(os.environ.get("HEARTBEAT_CATALOG_SYNC_STATE")
                or Path.home() / ".config" / "heartbeat-console" / "catalog_sync.json").expanduser()


def load_state() -> dict[str, Any]:
    """The state file; an unreadable one counts as none, and then the stricter look at upstream's history decides."""
    try:
        state = json.loads(state_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"repos": {}}
    return state if isinstance(state, dict) and isinstance(state.get("repos"), dict) else {"repos": {}}


def write_file(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    try:
        tmp.write_bytes(data)
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def save_state(state: dict[str, Any]) -> None:
    write_file(state_file(), (json.dumps(state, indent=2) + "\n").encode())


# --------------------------------------------------------------------------- upstream


def hidden_said(said: str) -> str:
    """trust.py's hidden_said. A trust.py that cannot do it loses no failure of git's, and shows none of its output."""
    try:
        return company.trust.hidden_said(said)
    except Exception as exc:  # noqa: BLE001 - never the output; git's failure must still be said
        return f"(output unknown, not shown: scripts/trust.py failed, {type(exc).__name__})"


def git(where: Path, *args: str) -> bytes:
    env = {k: v for k, v in os.environ.items() if k not in GIT_ENV}
    env["GIT_TERMINAL_PROMPT"] = "0"
    try:
        done = subprocess.run(["git", *args], cwd=where, env=env, capture_output=True, stdin=subprocess.DEVNULL,
                              timeout=GIT_TIMEOUT, check=False)
    except (OSError, subprocess.SubprocessError) as exc:
        raise SyncError(f"git {args[0]} did not run: {exc}") from exc
    if done.returncode != 0:
        said = hidden_said(done.stderr.decode("utf-8", "replace").strip())  # an address can hold a password
        raise SyncError(f"git {args[0]} failed: {said[:300]}")
    return done.stdout


def fetch(repo: Repo) -> tuple[Path, str]:
    """(the clone, upstream's newest commit). Never checked out: files are read straight from git."""
    clone = cache_dir() / repo.folder
    if not (clone / ".git").exists():
        clone.parent.mkdir(parents=True, exist_ok=True)
        git(clone.parent, "clone", "--quiet", "--no-checkout", "--", repo.url, str(clone))
    git(clone, "fetch", "--quiet", "--", repo.url, "HEAD")
    return clone, git(clone, "rev-parse", "FETCH_HEAD").decode().strip()


def require_commit(clone: Path, commit: str, head: str) -> None:
    """The pinned commit must be a commit in the history of upstream's default branch. The clone can also hold commits
    of side branches, which are not what upstream ships."""
    try:
        kind = git(clone, "cat-file", "-t", commit).decode().strip()
    except SyncError as exc:
        raise SyncError(f"upstream has no commit {commit}; nothing was changed") from exc
    if kind != "commit":
        raise SyncError(f"{commit} is a {kind}, not a commit; nothing was changed")
    try:
        git(clone, "merge-base", "--is-ancestor", commit, head)
    except SyncError as exc:
        raise SyncError(f"{commit} is not in the history of upstream's default branch; nothing was changed") from exc


class Listing(NamedTuple):
    files: dict[str, set[str]]  # file name -> blob ids (more than one id: two categories disagree)
    sizes: dict[str, int]  # blob id -> bytes
    bad_names: int


def agent_files(clone: Path, commit: str, suffix: str) -> Listing:
    """The agent files of one commit."""
    found = Listing({}, {}, 0)
    bad = 0
    for entry in git(clone, "ls-tree", "-r", "-l", "-z", "--full-tree", commit, "categories/").decode("utf-8", "replace").split("\0"):
        facts, tab, path = entry.partition("\t")
        name = path.rsplit("/", 1)[-1]
        if not tab or not facts.startswith("100") or not name.endswith(suffix) or name.startswith(".") or name.lower() == "readme.md":
            continue
        if not NAME_RE.fullmatch(name):
            bad += 1
            continue
        _mode, _kind, blob, size = facts.split()
        found.files.setdefault(name, set()).add(blob)
        found.sizes[blob] = int(size)
    return found._replace(bad_names=bad)


def blob_id(data: bytes) -> str:
    return hashlib.sha1(b"blob %d\0" % len(data) + data, usedforsecurity=False).hexdigest()


def installed_id(path: Path) -> str | None:
    """The git blob id of an installed file, None when there is none."""
    try:
        return blob_id(path.read_bytes())
    except FileNotFoundError:
        return "dangling link" if path.is_symlink() else None


# --------------------------------------------------------------------------- compare and install


def compare(repo: Repo, known: dict[str, Any], pin: str | None
            ) -> tuple[dict[str, Any], dict[str, tuple[str, str | None]], dict[str, str], Path]:
    """(the report, {name: (new blob id, installed blob id)} to install, {name: installed blob id} of the untouched files
    that stay because upstream's is too large or comes in two versions, the clone). `known` is what the state file holds on
    this repository. Without a pin (check only) the install is compared with upstream's newest commit."""
    dest = install_dir(repo)
    # "too_large" in the state file holds both kinds of skipped files; the name is from when it was only one
    synced, skipped_before = known.get("commit"), known.get("too_large") or {}
    clone, head = fetch(repo)
    if pin is not None:
        require_commit(clone, pin, head)
    commit = head if pin is None else pin
    upstream, sizes, bad_names = agent_files(clone, commit, repo.suffix)
    if not upstream:
        raise SyncError(f"{repo.url} has no *{repo.suffix} files under categories/ any more; nothing was changed")
    base: dict[str, set[str]] | None = None
    if synced:
        try:
            base = agent_files(clone, synced, repo.suffix).files
        except SyncError:
            base = None  # upstream rewrote its history: fall back to everything it ever shipped
    shipped: set[str] = set()
    if base is None:
        shipped = {line.split(" ", 1)[0] for line in git(clone, "rev-list", "--objects", head).decode("utf-8", "replace").splitlines()}

    def untouched(name: str, here: str) -> bool:
        """Nobody edited this installed file."""
        return here == skipped_before.get(name) or here in (shipped if base is None else base.get(name, set()))

    report: dict[str, Any] = {"commit": commit, "synced_commit": synced, "folder": str(dest), "same": 0, "new": [], "changed": [],
                              "local_changes": [], "removed_upstream": [], "ambiguous": [], "too_large": [], "bad_names": bad_names}
    todo: dict[str, tuple[str, str | None]] = {}
    skipped: dict[str, str] = {}
    for name, ids in sorted(upstream.items()):
        here = installed_id(dest / name)
        if here in ids:
            report["same"] += 1
        elif here is not None and ((dest / name).is_symlink() or not untouched(name, here)):
            report["local_changes"].append(name)
        elif len(ids) > 1:
            report["ambiguous"].append(name)
            if here is not None:
                skipped[name] = here
        elif sizes[next(iter(ids))] > MAX_BYTES:
            report["too_large"].append(name)
            if here is not None:
                skipped[name] = here
        else:
            report["new" if here is None else "changed"].append(name)
            todo[name] = (next(iter(ids)), here)
    report["removed_upstream"] = sorted(n for n in base or {} if n not in upstream and (dest / n).exists())
    return report, todo, skipped, clone


def install(repo: Repo, todo: dict[str, tuple[str, str | None]], clone: Path) -> None:
    dest = install_dir(repo)
    for name, (wanted, seen) in todo.items():
        data = git(clone, "cat-file", "blob", wanted)
        if installed_id(dest / name) != seen:
            raise SyncError(f"{dest / name} changed while syncing; it was left alone, sync again")
        write_file(dest / name, data)


# --------------------------------------------------------------------------- staff


def affected_staff(names: list[str], installed: bool) -> list[dict[str, Any]]:
    """Staff whose persona is one of these catalog files. After a sync, also where the file and the roster name
    different models: the roster's stands until somebody decides."""
    org = company.load_org()
    agents = {n.removesuffix(".md") for n in names}
    staff = []
    for seat in (org or {}).get("seats", []):
        holder = seat.get("holder") if isinstance(seat, dict) else None
        if not isinstance(holder, dict) or holder.get("kind") == "profile" or holder.get("agent") not in agents:
            continue
        person = {"slug": holder.get("slug"), "name": holder.get("name"), "agent": holder["agent"]}
        found = company.read_catalog(holder["agent"]) if installed else None
        if found and (found[0].get("model") or None) != (holder.get("model") or None):
            person["model_note"] = (f"the catalog now says {found[0].get('model') or 'no model'}, the roster says "
                                    f"{holder.get('model') or 'no model'}; not changed")
        staff.append(person)
    return staff


def rebuild_personas() -> int:
    """`company.py build`: the number of persona files written."""
    script = Path(__file__).resolve().with_name("company.py")
    try:
        done = subprocess.run([sys.executable, str(script), "build", "--json"], capture_output=True, text=True, timeout=120,
                              stdin=subprocess.DEVNULL, check=False)
        answer = json.loads(done.stdout.strip().splitlines()[-1])
    except (OSError, subprocess.SubprocessError, ValueError, IndexError) as exc:
        raise SyncError(f"company.py build did not answer: {exc}") from exc
    if not answer.get("ok"):
        raise SyncError(f"company.py build: {answer.get('message')}")
    return int(answer["written"])


# --------------------------------------------------------------------------- commands


def due(state: dict[str, Any], hours: float) -> bool:
    for repo in REPOS:
        if not installed_here(repo):
            continue
        last = company.parse_iso((state["repos"].get(repo.key) or {}).get("synced_at"))
        if last is None or not 0 <= time.time() - last < hours * 3600:
            return True
    return False


def read_pins(values: list[str]) -> dict[str, str]:
    """{repository: commit} from the --commit values. ValueError when one is malformed or an installed tool has none."""
    keys = [repo.key for repo in REPOS]
    pins: dict[str, str] = {}
    for value in values:
        key, _, sha = value.partition("=")
        if key not in keys:
            raise ValueError(f"--commit takes REPO=SHA, with REPO one of {', '.join(keys)}")
        if not COMMIT_RE.fullmatch(sha):
            raise ValueError(f"the commit for {key} must be the full SHA: 40 characters, 0-9 and a-f")
        if key in pins:
            raise ValueError(f"two commits for {key}; name one")
        pins[key] = sha
    missing = [f"--commit {repo.key}=<full commit SHA>" for repo in REPOS if repo.key not in pins and installed_here(repo)]
    if missing:
        raise ValueError(f"sync installs only a commit somebody reviewed; add {' '.join(missing)}")
    return pins


def work(pins: dict[str, str] | None, if_due: float | None) -> dict[str, Any]:
    """`check` without pins (None), `sync` with them."""
    sync = pins is not None
    state = load_state()
    answer: dict[str, Any] = {"ok": True, "action": "sync" if sync else "check", "skipped": False, "repos": {}, "staff": [],
                              "personas_rebuilt": None, "problems": []}
    if if_due is not None and not due(state, if_due):
        return {**answer, "skipped": True}
    problems = answer["problems"]
    for repo in REPOS:
        if not installed_here(repo):
            answer["repos"][repo.key] = {"skipped": f"not installed here: there is no {install_dir(repo).parent}"}
            continue
        try:
            pin = None if pins is None else pins.get(repo.key)
            if sync and pin is None:  # without this, a missing pin would mean upstream's newest
                raise SyncError("no reviewed commit was named; nothing was changed")
            report, todo, skipped, clone = compare(repo, state["repos"].get(repo.key) or {}, pin)
            if sync:
                if todo and repo.key == "claude-code":
                    state["rebuild_pending"] = True  # kept until a rebuild worked, even when this run breaks off
                    save_state(state)
                install(repo, todo, clone)
                state["repos"][repo.key] = {"commit": report["commit"], "synced_at": company.now_iso(), "too_large": skipped}
                save_state(state)
            answer["repos"][repo.key] = report
        except (SyncError, OSError) as exc:
            answer["repos"][repo.key] = {"error": str(exc)}
            problems.append(f"{repo.key}: {exc}")
    ours = answer["repos"].get("claude-code", {})
    try:
        answer["staff"] = affected_staff([*ours.get("new", []), *ours.get("changed", [])], installed=sync)
        if sync and state.get("rebuild_pending"):
            if (company.company_dir() / "org.json").exists():
                answer["personas_rebuilt"] = rebuild_personas()
            del state["rebuild_pending"]
            save_state(state)
    except (SyncError, OSError) as exc:
        problems.append(str(exc))
    except company.Problem as exc:
        problems.append(exc.message)
    answer["ok"] = not problems
    return answer


def text_lines(answer: dict[str, Any]) -> list[str]:
    if answer["skipped"]:
        return ["not due: the catalogs were synced recently"]
    done = answer["action"] == "sync"
    lines = []
    for key, r in answer["repos"].items():
        if "commit" not in r:
            lines.append(f"{key}: {r.get('skipped') or 'FAILED: ' + r['error']}")
            continue
        lines.append(f"{key} at {r['commit'][:12]}: {len(r['new'])} new, {len(r['changed'])} changed "
                     f"{'(installed)' if done else '(review, then sync that commit)'}, {r['same']} up to date")
        for field, label in (("new", "new"), ("changed", "changed"), ("local_changes", "your own version, kept"),
                             ("removed_upstream", "dropped upstream, kept here"), ("ambiguous", "two versions upstream, skipped"),
                             ("too_large", f"over {MAX_BYTES // 1024} KB, skipped")):
            if r[field]:
                lines.append(f"  {label}: {', '.join(r[field])}")
        if r["bad_names"]:
            lines.append(f"  {r['bad_names']} file name{'' if r['bad_names'] == 1 else 's'} upstream not allowed here, skipped")
    for person in answer["staff"]:
        note = f" ({person['model_note']})" if person.get("model_note") else ""
        lines.append(f"staff: {person['name']} works from {person['agent']}{note}")
    if answer["personas_rebuilt"] is not None:
        lines.append(f"rebuilt {answer['personas_rebuilt']} persona files")
    return lines + [f"problem: {p}" for p in answer["problems"]]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="catalog_sync.py", description="VoltAgent's agent catalogs, kept current.")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("check", help="report only").add_argument("--json", action="store_true")
    p = sub.add_parser("sync", help="install the files of the commits you name, rebuild the personas")
    p.add_argument("--commit", action="append", default=[], metavar="REPO=SHA",
                   help="the reviewed commit, as a full SHA; needed once per repository")
    p.add_argument("--if-due", type=float, metavar="HOURS", help="do nothing when the last sync is younger than this")
    p.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    if args.command == "sync":
        print("This release only reports newer agent files (catalog_sync.py check). Nothing was changed.")
        return 2
    pins = None
    answer = work(pins, getattr(args, "if_due", None))
    print(json.dumps(answer, ensure_ascii=False) if args.json else "\n".join(text_lines(answer)))
    return 0 if answer["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
