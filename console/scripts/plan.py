#!/usr/bin/env python3
"""Keep a plan folder and its progress.json (what GET /api/progress shows).

  plan.py new NAME --project P --title T (--words TEXT | --words-file FILE|-) [--phase ID=NAME ...] [--repo PATH]
  plan.py set FOLDER --item TEXT [--phase ID] [--add] [--state S] [--job J] [--commit SHA] [--repo PATH]

Plan folders are <workspace>/plans/<date>-<name>/; the workspace is $HEARTBEAT_WORKSPACE, as for company.py.
docs/PLANS.md has the rules. Exit codes: 0 done · 5 refused (nothing written) · 2 usage. Stdlib only.
"""

from __future__ import annotations

import argparse
import fcntl
import importlib.util
import json
import os
import re
import stat
import subprocess
import sys
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any

_spec = importlib.util.spec_from_file_location("plan_company", Path(__file__).resolve().with_name("company.py"))
assert _spec is not None and _spec.loader is not None
company = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = company
_spec.loader.exec_module(company)

STATES = ("merged", "in_review", "building", "not_started")  # progress.py counts these; a test holds the two together
MAIN_REF = "refs/heads/main"
PROGRESS_FILE = "progress.json"
WORDS_FILE = "DIRECTIVE.md"
PROGRESS_CAP = 256 * 1024  # progress.py does not read a larger file
NAME_RE = re.compile(r"[a-z0-9][a-z0-9-]{0,99}")
SHA_RE = re.compile(r"[0-9a-f]{7,64}")
DATED_RE = re.compile(r"\d{4}-\d{2}-\d{2}-")
EXIT_OK, EXIT_REFUSED = 0, 5


class Refused(Exception):
    """Nothing is written, for the reason given."""


def plans_dir() -> Path:
    workspace = os.environ.get("HEARTBEAT_WORKSPACE")
    return (Path(workspace).expanduser() if workspace else company.DEFAULT_WORKSPACE) / "plans"


def text(value: str, what: str) -> str:
    if not value.strip():
        raise Refused(f"{what} is blank")
    return value


def now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def encode(document: dict[str, Any]) -> bytes:
    try:
        data = (json.dumps(document, indent=2, ensure_ascii=False, allow_nan=False) + "\n").encode("utf-8")
    except ValueError as exc:  # also UnicodeError: an argument that was not UTF-8
        raise Refused(f"{PROGRESS_FILE} cannot be written: {exc}") from None
    if len(data) > PROGRESS_CAP:
        raise Refused(f"{PROGRESS_FILE} would be larger than {PROGRESS_CAP // 1024} KiB")
    return data


def write_atomic(path: Path, data: bytes, mode: int) -> None:
    """Replace `path` in one step, so a reader never sees half a file."""
    fd, temporary = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    try:
        with os.fdopen(fd, "wb") as fh:
            os.fchmod(fh.fileno(), mode)
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)


def read_words(args: argparse.Namespace) -> bytes:
    """The words as given, byte for byte."""
    try:
        if args.words is not None:
            data = args.words.encode("utf-8")
        elif args.words_file == "-":
            data = sys.stdin.buffer.read()
        else:
            data = Path(args.words_file).read_bytes()
        text(data.decode("utf-8"), "the words")
    except (OSError, UnicodeError) as exc:
        raise Refused(f"the words cannot be read as UTF-8: {exc}") from None
    return data


def new(args: argparse.Namespace) -> str:
    if not NAME_RE.fullmatch(args.name):
        raise Refused("the name may hold only a-z, 0-9 and '-'")
    name = args.name if DATED_RE.match(args.name) else f"{datetime.now():%Y-%m-%d}-{args.name}"
    title = text(args.title, "the title")
    phases: dict[str, str] = {}
    for given in args.phase or [f"1={title}"]:
        phase_id, found, label = (part.strip() for part in given.partition("="))
        if not (phase_id and found and label) or phase_id in phases:
            raise Refused(f"--phase {given!r} is not a new ID=NAME")
        phases[phase_id] = label
    document: dict[str, Any] = {
        "project": text(args.project, "the project"), "title": title, "updated_at": now(),
        "phases": [{"id": key, "name": value} for key, value in phases.items()], "items": [],
    }
    if args.repo:
        document["repo"] = str(Path(args.repo).expanduser().resolve())
    words, data = read_words(args), encode(document)  # every check before anything is made

    plans = plans_dir()
    folder = plans / name
    if not plans.parent.is_dir():
        raise Refused(f"there is no workspace at {plans.parent} (set HEARTBEAT_WORKSPACE)")
    plans.mkdir(exist_ok=True)
    try:
        folder.mkdir()  # fails on anything already there, a link included
    except FileExistsError:
        raise Refused(f"{folder} already exists; it is not overwritten") from None
    with open(folder / WORDS_FILE, "xb") as fh:
        fh.write(words)
    write_atomic(folder / PROGRESS_FILE, data, 0o644)
    return f"made {folder}"


@contextmanager
def locked(name: str) -> Iterator[Path]:
    """The plan folder `name`, held so that only one plan.py at a time reads and rewrites it."""
    if Path(name).name != name or name in (".", ".."):
        raise Refused("give the plan folder's name, not a path")
    folder = plans_dir() / name
    try:
        fd = os.open(folder, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    except OSError:
        raise Refused(f"there is no plan folder {folder}") from None
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield folder
    finally:
        os.close(fd)


def load(path: Path) -> tuple[dict[str, Any], int]:
    """The document and the file's permissions. A damaged file is refused, never rebuilt."""
    try:
        info = os.lstat(path)
        if not stat.S_ISREG(info.st_mode) or info.st_size > PROGRESS_CAP:
            raise Refused(f"{path} is a link, not a regular file, or too large")
        document = json.loads(path.read_bytes().decode("utf-8-sig"))
    except (OSError, ValueError, RecursionError) as exc:
        raise Refused(f"{path} cannot be read: {exc}") from None
    if not isinstance(document, dict) or not all(
            isinstance(rows := document.get(key), list) and all(isinstance(row, dict) for row in rows)
            for key in ("phases", "items")):
        raise Refused(f"{path} has no list of phases and of items")
    return document, stat.S_IMODE(info.st_mode)


def check_on_main(commit: str, repo: Path) -> None:
    env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}

    def run(*args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, env=env, timeout=60)

    found = run("rev-parse", "--verify", "--quiet", f"{commit}^{{commit}}")
    # startswith: a branch or tag that is spelled like a commit id is not that commit
    if found.returncode != 0 or not found.stdout.strip().startswith(commit):
        raise Refused(f"{commit} is not a commit in {repo}")
    if run("merge-base", "--is-ancestor", found.stdout.strip(), MAIN_REF).returncode != 0:
        raise Refused(f"{commit} is not on main in {repo}")


def update(args: argparse.Namespace) -> str:
    if args.state is not None and args.state not in STATES:
        raise Refused(f"state {args.state!r} is not one of {', '.join(STATES)}")
    if args.commit is not None and not SHA_RE.fullmatch(args.commit):
        raise Refused("--commit takes a commit id (7 or more hex digits), not a name")
    changes = {key: value for key in ("state", "job", "commit") if (value := getattr(args, key)) is not None}
    if "job" in changes:
        text(changes["job"], "the job")
    if not changes and not args.add:
        raise Refused("nothing to change: give --state, --job, --commit or --add")

    with locked(args.folder) as folder:
        path = folder / PROGRESS_FILE
        document, mode = load(path)
        matches = [row for row in document["items"]
                   if row.get("item") == args.item and args.phase in (None, row.get("phase"))]
        if args.add:
            if args.phase is None or args.phase not in [phase.get("id") for phase in document["phases"]]:
                raise Refused("--add needs --phase with the id of a listed phase")
            if matches:
                raise Refused(f"phase {args.phase} already has the item {args.item!r}")
            row = {"phase": args.phase, "item": text(args.item, "the item"), "state": "not_started",
                   "job": None, "commit": None}
            document["items"].append(row)
        else:
            if len(matches) != 1:
                raise Refused(f"{len(matches)} items are called {args.item!r}; need one (--add makes it, --phase picks it)")
            row = matches[0]
        row.update(changes)
        if row.get("state") == "merged" and ("state" in changes or "commit" in changes):
            commit = row.get("commit")
            if not isinstance(commit, str) or not SHA_RE.fullmatch(commit):
                raise Refused("merged needs --commit with a commit that is on main")
            repo = args.repo or document.get("repo") or "."
            check_on_main(commit, Path(str(repo)).expanduser())
        document["updated_at"] = now()
        write_atomic(path, encode(document), mode)
    return f"updated {path}"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="plan.py", description="Keep a plan folder and its progress.json.")
    commands = parser.add_subparsers(required=True)

    make = commands.add_parser("new", help="make a plan folder; an existing one is never touched")
    make.add_argument("name", help="a-z, 0-9 and '-'; today's date is put in front unless it starts with one")
    make.add_argument("--project", required=True)
    make.add_argument("--title", required=True)
    words = make.add_mutually_exclusive_group(required=True)
    words.add_argument("--words", help="the request, in the asker's exact words")
    words.add_argument("--words-file", help="a file with the words, '-' for stdin")
    make.add_argument("--phase", action="append", metavar="ID=NAME")
    make.add_argument("--repo", help="the repository whose main a merged commit must be on")
    make.set_defaults(run=new)

    change = commands.add_parser("set", help="change one item")
    change.add_argument("folder", help="the plan folder's name")
    change.add_argument("--item", required=True, help="the item's exact text")
    change.add_argument("--phase", help="the phase id")
    change.add_argument("--add", action="store_true", help="make the item")
    change.add_argument("--state", help=", ".join(STATES))
    change.add_argument("--job")
    change.add_argument("--commit")
    change.add_argument("--repo", help="default: the one given to new, else the current folder")
    change.set_defaults(run=update)

    args = parser.parse_args(argv)
    try:
        print(args.run(args))
    except Refused as exc:
        print(f"plan.py: refused: {exc}", file=sys.stderr)
        return EXIT_REFUSED
    except (OSError, subprocess.SubprocessError) as exc:
        print(f"plan.py: failed: {exc}", file=sys.stderr)
        return 1
    return EXIT_OK


if __name__ == "__main__":
    raise SystemExit(main())
