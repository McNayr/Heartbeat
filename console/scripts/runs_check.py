#!/usr/bin/env python3
"""Fail when something is running that the Console's runs list does not show (Heartbeat Next, PLAN §2 B2).

  runs_check.py [--url URL | --rows FILE] [--json]

It finds what is running by itself, without the code that builds the list, so a bug there cannot hide a run:

  dispatch jobs   folders of the dispatch dir: not closed, no exit code, and hc still has the job's terminal live
  kanban cards    status "running" on the default board and every board that is not archived
  delegations     async_delegations batches not finished, in the state.db of the default home and every profile

Then it reads the list (GET <url>/api/runs, or a saved answer with --rows, "-" for stdin): {"runs": [row, ...]},
{"rows": [...]} or a bare list. A run has a row when its own key (job name, card id, delegation id) is the row's
`id` or `drilldown.target`, or one whole part of either (parts are split by : / # | and spaces). A dispatch job also
has one when the row's `terminal` is the job's terminal. A batch of delegated tasks needs at least one row.

A run that looks missing is looked up a second time, so one that ended between the two reads is not reported.

Exit codes: 0 every running run has a row · 1 runs are missing (named) · 3 cannot tell (a store or the list could
not be read). 2 is a bad command line. As a standing check, list 3 under `unknown_exit`.

Not seen: a delegation Hermes does not record in async_delegations (one the parent waits for), chat runs, and the
operator's own panes.

Paths: HERMES_HOME (a profile home counts as its root), else ~/.hermes; HEARTBEAT_DISPATCH_DIR, else
<~/.hermes>/cache/dispatch; HC_BIN, else hc on PATH, else ~/.local/bin/hc; HEARTBEAT_CONSOLE_URL, else
http://127.0.0.1:8787. Read-only. Stdlib only.
"""

from __future__ import annotations

import argparse
import contextlib
import importlib.util
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import urllib.request
from pathlib import Path
from typing import Any, Callable, NamedTuple, TextIO

EXIT_OK = 0
EXIT_MISSING = 1
EXIT_UNKNOWN = 3

DEFAULT_URL = "http://127.0.0.1:8787"
HTTP_TIMEOUT = 20.0
HC_TIMEOUT = 10.0
# async_delegations rows in these states are over, whatever completed_at says.
FINISHED_STATES = frozenset({"completed", "failed", "cancelled", "canceled", "error", "interrupted", "orphaned",
                             "abandoned", "timed_out", "timeout", "stopped", "superseded"})
SEPARATORS = r"[:/#|\s]"
AT_SIGN = r"@|%(?:25)*40"  # urllib decodes the host, so an encoded one ends a login too, however often it was encoded
# all that may be shown after a login. Anything else there may be a piece of it, as with login and host swapped
PLAIN_END = r"(?:[A-Za-z0-9._-]+|\[[0-9A-Fa-f:.]+\])(?::[0-9]{1,5})?/api/runs"


def _load_company() -> Any:
    """scripts/company.py beside this one, for its reader of job folders, which never waits on a pipe."""
    spec = importlib.util.spec_from_file_location("runs_check_company", Path(__file__).resolve().with_name("company.py"))
    assert spec is not None and spec.loader is not None, "company.py"
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


company = _load_company()


class CannotTell(Exception):
    pass


class Run(NamedTuple):
    kind: str  # "dispatch job" | "kanban card" | "delegation"
    key: str  # what a row must name
    what: str
    terminal: str | None = None
    meta_name: str | None = None  # dispatch jobs: liveness is asked of hc only when no row is found


# --------------------------------------------------------------------------- where things are


def hermes_root() -> Path:
    home = Path(os.environ.get("HERMES_HOME") or Path.home() / ".hermes").expanduser()
    return home.parent.parent if home.parent.name == "profiles" else home


def dispatch_root() -> Path:
    return Path(os.environ.get("HEARTBEAT_DISPATCH_DIR") or hermes_root() / "cache" / "dispatch").expanduser()


def _dead_link(path: Path) -> Path | None:
    """The first of the folders above `path`, and `path` itself, that is a link whose target cannot be reached."""
    for part in (*reversed(path.parents), path):
        if os.path.islink(part) and not os.path.exists(part):
            return part
    return None


def _shown(what: str) -> str:
    """Text from elsewhere with what looks like a secret hidden. Only what this returns may be printed or cut."""
    try:
        return company.trust.shown_output(what)
    except Exception:  # noqa: BLE001 - what could not be masked is not shown
        return "[hidden: could not be masked]"


def _children(folder: Path) -> list[Path]:
    """The folder's entries; none when it does not exist."""
    if os.path.islink(folder) and not os.path.exists(folder):  # a dead link would read as an empty folder
        raise CannotTell(f"cannot read {folder}: the link's target cannot be reached")
    try:
        return sorted(folder.iterdir())
    except FileNotFoundError:
        if link := _dead_link(folder):  # higher up, and everything under it would read as not there
            raise CannotTell(f"cannot read {link}: the link's target cannot be reached") from None
        return []
    except OSError as exc:
        raise CannotTell(f"cannot list {folder}: {exc.strerror or exc}") from exc


# --------------------------------------------------------------------------- dispatch jobs


def open_jobs(root: Path) -> tuple[list[Run], list[str]]:
    """Jobs that may be running: a terminal, not closed, no exit code. hc has the last word (job_is_running)."""
    runs: list[Run] = []
    problems: list[str] = []
    for job in _children(root):
        try:
            text = company.read_text(job / "meta.json")
        except (FileNotFoundError, NotADirectoryError):
            if link := _dead_link(job / "meta.json"):  # the job folder or its record: not the same as no record
                problems.append(f"cannot read {link}: the link's target cannot be reached")
            continue
        except (OSError, UnicodeDecodeError) as exc:
            problems.append(f"cannot read {job / 'meta.json'}: {exc}")
            continue
        exited = False
        with contextlib.suppress(OSError, ValueError):
            int(company.read_text(job / "exit").strip())
            exited = True
        try:
            meta = json.loads(text)
        except ValueError as exc:
            if not exited:
                problems.append(f"{job / 'meta.json'} is not JSON: {exc}")
            continue
        if not isinstance(meta, dict) or meta.get("name") != job.name or meta.get("closed_at"):
            continue
        address = meta.get("address")
        if not isinstance(address, str) or not address or (exited and meta.get("mode") != "session"):
            continue
        what = str(meta.get("task") or meta.get("employee") or "")
        runs.append(Run("dispatch job", job.name, what, terminal=address, meta_name=job.name))
    return runs, problems


def hc_get(address: str) -> dict[str, Any] | None:
    """hc's facts about a terminal, None when hc says there is no such terminal, CannotTell otherwise."""
    binary = os.environ.get("HC_BIN") or shutil.which("hc") or os.path.expanduser("~/.local/bin/hc")
    try:
        done = subprocess.run([binary, "get", address, "--json"], capture_output=True, text=True,
                              timeout=HC_TIMEOUT, stdin=subprocess.DEVNULL, check=False)
    except (OSError, subprocess.SubprocessError) as exc:
        raise CannotTell(f"hc get {address} did not run: {exc}") from exc
    if done.returncode != 0:
        kind = None
        with contextlib.suppress(ValueError, AttributeError):
            kind = json.loads(done.stderr)["error"]["kind"] if done.stderr.strip() else None
        if kind == "not_found":
            return None
        said = _shown(done.stderr.strip())  # hidden before it is cut
        raise CannotTell(f"hc get {address} exited {done.returncode}: {said[:200]}")
    try:
        facts = json.loads(done.stdout)
    except ValueError as exc:
        raise CannotTell(f"hc get {address} printed no JSON") from exc
    if not isinstance(facts, dict):
        raise CannotTell(f"hc get {address} printed no terminal")
    return facts


def job_is_running(run: Run, lookup: Callable[[str], dict[str, Any] | None]) -> bool:
    facts = lookup(run.terminal or "")
    if facts is None or facts.get("state") == "finished":
        return False
    labels = facts.get("labels")  # hc reuses addresses: the terminal must still be this job's (dispatch.py is_ours)
    if not isinstance(labels, dict) or labels.get("by") != "orchestrator":
        return False
    return run.meta_name in (facts.get("name"), labels.get("job"))


# --------------------------------------------------------------------------- kanban cards and delegations


def _select(db: Path, table: str, sql: str) -> list[tuple] | None:
    """The rows of one read-only query, None when the database has no such table."""
    try:
        con = sqlite3.connect(f"{db.resolve().as_uri()}?mode=ro", uri=True, timeout=2.0)
        try:
            if not con.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (table,)).fetchone():
                return None
            return con.execute(sql).fetchall()
        finally:
            con.close()
    except (sqlite3.Error, OSError) as exc:
        raise CannotTell(f"cannot read {db}: {_shown(str(exc))}") from exc  # SQLite's text can quote a cell


def _absent(db: Path) -> bool:
    """No database is there. A link, or any other trouble, keeps the path, so that reading it says why. Not exists():
    it answers False for a folder that may not be entered."""
    try:
        db.stat()
    except (FileNotFoundError, NotADirectoryError):
        return not os.path.islink(db)
    except OSError:
        return False
    return False


def _default_board(home: Path) -> list[Path]:
    return [] if _absent(home / "kanban.db") else [home / "kanban.db"]


def _boards(home: Path) -> list[Path]:
    boards = _default_board(home)
    kanban = home / "kanban"
    if os.path.islink(kanban) and not os.path.exists(kanban):  # _children sees only a dead link at boards itself
        raise CannotTell(f"cannot read {kanban}: the link's target cannot be reached")
    for child in _children(home / "kanban" / "boards"):
        if child.name.startswith(("_", ".")) or child.name == "default" or (  # a dead link is kept: its read fails
                _absent(child / "kanban.db") and not (child.is_symlink() and not child.exists())):
            continue
        archived = False
        with contextlib.suppress(OSError, ValueError, AttributeError):
            archived = bool(json.loads((child / "board.json").read_text(encoding="utf-8")).get("archived"))
        if not archived:
            boards.append(child / "kanban.db")
    return boards


def running_cards(home: Path) -> tuple[list[Run], list[str]]:
    runs: list[Run] = []
    problems: list[str] = []
    try:
        boards = _boards(home)
    except CannotTell as exc:  # the named boards are unknown; the default board is still looked at
        boards = _default_board(home)
        problems.append(str(exc))
    for db in boards:
        try:
            rows = _select(db, "tasks", "SELECT id, title FROM tasks WHERE status = 'running'")
        except CannotTell as exc:
            problems.append(str(exc))
            continue
        if rows is None:
            problems.append(f"{db} has no tasks table")
            continue
        runs += [Run("kanban card", str(card), str(title or "")) for card, title in rows]
    return runs, problems


def _alive(pid: object) -> bool:
    if not isinstance(pid, int) or pid <= 0:
        return True  # unknown owner: trust the row
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except (OSError, OverflowError):
        return True
    return True


def _goals(task_json: object) -> str:
    with contextlib.suppress(ValueError, TypeError):
        data = json.loads(task_json)  # type: ignore[arg-type]
        if isinstance(data, dict):
            data = data.get("tasks") or data.get("task_list") or [data]
        return "; ".join(str(t["goal"]) for t in data if isinstance(t, dict) and t.get("goal"))
    return ""


def running_delegations(home: Path) -> tuple[list[Run], list[str]]:
    runs: list[Run] = []
    problems: list[str] = []
    try:
        profiles = _children(home / "profiles")
    except CannotTell as exc:  # the profiles are unknown; the default home is still looked at
        profiles = []
        problems.append(str(exc))
    for base in (home, *profiles):
        db = base / "state.db"
        # not is_dir() or exists(): they answer False for a folder that may not be entered
        if _absent(db) and not (base.is_symlink() and not base.exists()):  # a dead link is kept: its read fails
            continue
        try:
            rows = _select(db, "async_delegations",
                           "SELECT delegation_id, state, owner_pid, task_json FROM async_delegations WHERE completed_at IS NULL")
        except CannotTell as exc:
            problems.append(str(exc))
            continue
        for delegation, state, pid, task_json in rows or []:
            if str(state or "").lower() not in FINISHED_STATES and _alive(pid):
                runs.append(Run("delegation", str(delegation), _goals(task_json)))
    return runs, problems


def discover() -> tuple[list[Run], list[str]]:
    """Everything that may be running, and why anything could not be looked at."""
    home = hermes_root()
    runs: list[Run] = []
    problems: list[str] = []
    if not home.is_dir():
        problems.append(f"no Hermes home at {home}")
    for find, root in ((open_jobs, dispatch_root()), (running_cards, home), (running_delegations, home)):
        try:
            found, trouble = find(root)
        except CannotTell as exc:
            found, trouble = [], [str(exc)]
        runs += found
        problems += trouble
    return runs, problems


# --------------------------------------------------------------------------- the runs list


def _address(url: str) -> str:
    """The Console's address as it may be shown: without a name or password, however it is written."""
    *before, after = re.split(AT_SIGN, url)
    if before:
        scheme, separator, _ = before[0].partition("://")
        kept = scheme + separator if separator and scheme.lower() in ("http", "https") else ""  # else part of a password
        # the cut can take away the label by which the masker knows the rest of a value. After "?" or "#" the "@" is
        # likely inside a value, and what follows it looks like a host
        plain = re.fullmatch(PLAIN_END, after) and not any(c in part for part in before for c in "?#")
        url = f"{kept}[hidden]@{after if plain and _shown(url).endswith(after) else '[hidden]'}"
    return _shown(url)


def read_rows(url: str, rows_file: str | None) -> list[dict[str, Any]]:
    source = rows_file or url.rstrip("/") + "/api/runs"
    shown = _shown(source) if rows_file else _address(source)
    try:
        if rows_file == "-":
            text = sys.stdin.read()
        elif rows_file:
            text = Path(rows_file).read_text(encoding="utf-8")
        else:
            opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))  # the Console is on this machine
            with opener.open(source, timeout=HTTP_TIMEOUT) as answer:
                text = answer.read().decode("utf-8")
        data = json.loads(text)
    except Exception as exc:  # noqa: BLE001 - whatever went wrong, the list was not read
        # with a login in the address, the error can quote a piece of it that no rule knows: only its kind is said
        said = type(exc).__name__ if not rows_file and re.search(AT_SIGN, source) else _shown(str(exc))
        raise CannotTell(f"cannot read the runs list from {shown}: {said}") from exc
    if isinstance(data, dict):
        data = data["runs"] if "runs" in data else data.get("rows")
    if not isinstance(data, list) or not all(isinstance(row, dict) for row in data):
        raise CannotTell(f"{shown} did not answer with a list of runs")
    return data


def has_row(run: Run, rows: list[dict[str, Any]]) -> bool:
    named = re.compile(f"(?:^|{SEPARATORS}){re.escape(run.key)}(?:$|{SEPARATORS})")
    for row in rows:
        drilldown = row.get("drilldown")
        target = drilldown.get("target") if isinstance(drilldown, dict) else None
        if any(isinstance(value, str) and named.search(value) for value in (row.get("id"), target)):
            return True
        if run.terminal and row.get("terminal") == run.terminal:
            return True
    return False


# --------------------------------------------------------------------------- the check


def look(url: str, rows_file: str | None, rows: list[dict[str, Any]] | None,
         lookup: Callable[[str], dict[str, Any] | None]) -> tuple[list[Run], list[str], int, list[dict[str, Any]]]:
    """One pass: (running runs without a row, problems, runs with a row, the rows read)."""
    runs, problems = discover()  # before the list is read, so a run that starts in between is not "missing"
    if rows is None:
        rows = read_rows(url, rows_file)
    missing: list[Run] = []
    listed = 0
    for run in runs:
        if has_row(run, rows):
            listed += 1
            continue
        if run.meta_name is not None:
            try:
                if not job_is_running(run, lookup):
                    continue
            except CannotTell as exc:
                problems.append(f"dispatch job {run.key} has no row, and whether it still runs is unknown: {exc}")
                continue
        missing.append(run)
    return missing, problems, listed, rows


def _line(text: str, limit: int = 100) -> str:
    clean = " ".join("".join(c if c.isprintable() else " " for c in text).split())
    return clean if len(clean) <= limit else clean[: limit - 1] + "…"


def main(argv: list[str] | None = None, out: TextIO = sys.stdout,
         lookup: Callable[[str], dict[str, Any] | None] = hc_get) -> int:
    parser = argparse.ArgumentParser(prog="runs_check.py", description="Fail when a running run has no row in the runs list.")
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--url", default=os.environ.get("HEARTBEAT_CONSOLE_URL") or DEFAULT_URL,
                        help=f"the Console (default: HEARTBEAT_CONSOLE_URL, else {DEFAULT_URL})")  # its value can hold a password
    source.add_argument("--rows", metavar="FILE", help='a saved /api/runs answer instead of asking the Console ("-": stdin)')
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    missing: list[Run] = []
    problems: list[str] = []
    listed = 0
    try:
        missing, problems, listed, rows = look(args.url, args.rows, None, lookup)
        if missing:  # look again: a run may have ended (or just appeared in the list) between the reads
            first = {(r.kind, r.key) for r in missing}
            again, problems, listed, _rows = look(args.url, args.rows, rows if args.rows else None, lookup)
            missing = [r for r in again if (r.kind, r.key) in first]
    except CannotTell as exc:
        problems = [*problems, str(exc)]
    except Exception as exc:  # noqa: BLE001 - a crash must never read as "runs are missing" (Python exits 1)
        missing, problems = [], [*problems, f"unexpected {type(exc).__name__}: {exc}"]
    code = EXIT_MISSING if missing else EXIT_UNKNOWN if problems else EXIT_OK
    if args.json:
        print(json.dumps({"ok": code == EXIT_OK, "listed": listed, "problems": problems,
                          "missing": [{"kind": r.kind, "key": r.key, "what": _shown(r.what)} for r in missing]}), file=out)
        return code
    for run in missing:
        print(f"missing: {run.kind} {_line(run.key)}" + (f" ({_line(_shown(run.what))})" if run.what else ""), file=out)
    for problem in problems:
        print(f"cannot tell: {_line(problem, 300)}", file=out)
    if code == EXIT_OK:
        print(f"ok: every running run found has a row ({listed} matched)", file=out)
    return code


if __name__ == "__main__":
    raise SystemExit(main())
