"""Every agent run in one list (Heartbeat Next §2 B2), for GET /api/runs.

`build_runs` joins five doors into rows of one shape. It reads only and starts nothing but `hc get` (to find which
Hermes session a pane runs).

Row: ``id, source, who, what, state, since, last_activity_at, terminal, drilldown{kind, target}, plain_title``, and
``project`` on a staff member's dispatch job only. ``plain_title`` (titles.py) is a readable name or null.
``activity_tracked: false`` is on session jobs, one-shot claude and agy jobs and hc panes only: their time does not
move during work.

============ =============================================== ================================================
source       id                                              comes from
============ =============================================== ================================================
dispatch     ``dispatch:<job name>``                         the dispatch job folders (ask, edit, session)
kanban       ``kanban:<board>:<task id>``                    every board, joined to the worker profile's session
delegation   ``delegation:<profile>:<delegation id>:<n>``    every profile's ``async_delegations`` (one per goal)
             ``delegation:chat:<run id>:<step id>``          a chat run's helper that the database does not hold
chat         ``chat:<run id>``                               the Console's run hub
herdr        ``herdr:<terminal>``                            live agent panes no dispatch job explains
============ =============================================== ================================================

``state``: working | blocked | idle | done | error | unknown. ``since`` and ``last_activity_at`` are ISO-8601 or
null. ``drilldown.kind``: herdr (target: terminal), watch (``<profile>/<session id>``), board (task id), activity
(session id), chat (session id), report (job name).

Which rows show: everything running; what ended within the company's ``done_hours``; and every staff job without a
verdict, however old (except one that never got a terminal and was closed).

``sources`` says per source whether it was read in full (``{source, available, error}``). What could not be read is
named there, and the rows that could be read are still listed. A source that was never set up on this machine has
nothing to read: it gives no rows and stays ``available`` (the "never set up" rules below).
"""

from __future__ import annotations

import json
import logging
import os
import re
import shutil
import sqlite3
import time
from contextlib import closing
from pathlib import Path
from typing import Any, Callable, Iterable, Literal, NotRequired, TypedDict

from . import background_agents, office, titles, util
from .sources.hermes import HermesSource, _sqlite_reason, log_error, masked, note_bad_text

logger = logging.getLogger(__name__)

SOURCES = ("dispatch", "company", "kanban", "delegation", "chat", "herdr")
DEFAULT_DONE_HOURS = 12.0
WHAT_MAX = 200
CHIEF_PROFILE = office.CHIEF_PROFILE
PROFILE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")
KANBAN_OUTCOMES = {  # any other ended outcome is an error
    "completed": "done", "blocked": "blocked",
    "review_requested": "done", "changes_requested": "done", "scheduled": "done",  # normal handoffs
}
SESSION_SLACK_S = 60.0  # a worker's session may be stamped a little before or after its run row
_STATE_ORDER = {"blocked": 0, "working": 1}
HERDR_PROGRAMS = ("hc", "herdr", "herdr-app")
HERDR_ENV = ("HC_SOCKET_PATH", "HC_SESSION", "HERDR_SOCKET_PATH", "HERDR_SESSION", "HERDR_APP_BIN")

State = Literal["working", "blocked", "idle", "done", "error", "unknown"]


class Drilldown(TypedDict):
    kind: str
    target: str


class Run(TypedDict):
    id: str
    source: str
    who: str
    what: str
    state: State
    since: str | None
    last_activity_at: str | None
    terminal: str | None
    drilldown: Drilldown
    plain_title: str | None
    project: NotRequired[str | None]  # staff dispatch jobs only
    activity_tracked: NotRequired[bool]  # only when False: last_activity_at does not move during work


class SourceStatus(TypedDict):
    source: str
    available: bool
    error: str | None


class RunsDocument(TypedDict):
    generated_at: str | None
    runs: list[Run]
    sources: list[SourceStatus]


# --------------------------------------------------------------------------- never set up
# A source is "never set up" only on positive evidence that nothing of it is here. In doubt it was set up, and not
# reading it is a failure.

def absent(path: Path) -> bool:
    """Nothing is at `path`, and that could be checked: no dangling link on the way, no folder that refuses to be
    looked into, no file where a folder belongs."""
    for step in (path, *path.parents):
        try:
            os.lstat(step)
        except FileNotFoundError:
            continue
        except OSError:
            return False
        return step != path and step.is_dir()
    return False


def installed(program: str, which: Callable[[str], str | None] | None = None) -> bool:
    """On PATH, or where per-user installs go (a service's PATH often leaves those out). sources/usage.py asks too."""
    return (which or shutil.which)(program) is not None or any(
        not absent(Path.home() / folder / program) for folder in (".local/bin", ".cargo/bin"))


def herdr_never_set_up() -> bool:
    """Herdr: no hc, herdr or herdr-app program, none of HERDR_ENV set, and no config or runtime folder of theirs."""
    if any(os.environ.get(key) for key in HERDR_ENV) or any(installed(name) for name in HERDR_PROGRAMS):
        return False
    configs = {Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config"), Path.home() / ".config"}
    runtime = Path(os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}")
    folders = [base / name for base in configs for name in ("herdr", "herdr-core", "herdr-app")]
    return all(absent(folder) for folder in (*folders, runtime / "herdr-core"))


def hermes_never_set_up(home: Path) -> bool:
    """Hermes (kanban and delegation): no hermes program, HERMES_HOME unset, and the default home is not there or
    holds nothing but ``cache`` (where dispatch.py keeps its job folders, with or without Hermes)."""
    if os.environ.get("HERMES_HOME") or home != Path.home() / ".hermes" or installed("hermes"):
        return False
    if absent(home):
        return True
    try:
        return all(entry.name == "cache" for entry in home.iterdir())
    except OSError:
        return False


def dispatch_never_used(root: Path, company_dir: Path) -> bool:
    """Dispatch jobs: HEARTBEAT_DISPATCH_DIR unset, the default job folder not there, and no line of the company's
    ledger names a job."""
    if os.environ.get("HEARTBEAT_DISPATCH_DIR") or root != Path.home() / ".hermes" / "cache" / "dispatch":
        return False
    if not absent(root):
        return False
    ledger = company_dir / "ledger.jsonl"
    try:
        return b'"job"' not in ledger.read_bytes()
    except FileNotFoundError:
        return absent(ledger)
    except OSError:
        return False


class _Context:
    """What every collector needs: the clock, the window, the names, the Herdr rows and the problems found."""

    def __init__(self, now: float) -> None:
        self.now = now
        self.window_s = DEFAULT_DONE_HOURS * 3600
        self.names: dict[str, str] = {}
        self.chief = "Chief of Staff"
        self.problems: dict[str, list[str]] = {name: [] for name in SOURCES}
        self.panes: list[dict[str, Any]] = []
        self.herdr_ok = False
        self.claimed: set[str] = set()  # terminals that belong to a dispatch row
        self.pane_sessions: dict[tuple[Path, str], str] = {}  # (home, session id) -> terminal
        self.background: dict[str, int] = {}  # terminal -> running delegated tasks
        self.at_work_only = False  # dispatch rows of jobs not at work get no title or activity time

    def fail(self, source: str, message: str) -> None:
        if message not in self.problems[source]:
            self.problems[source].append(message)

    def recent(self, ts: float | None) -> bool:
        return ts is not None and self.now - ts <= self.window_s

    def profile_name(self, profile: str) -> str:
        return self.chief if profile == CHIEF_PROFILE else profile


@office.read_once
def build_runs(company_dir: Path, dispatch_dir: Path, hermes_home: Path, agents: dict[str, Any],
               chat_runs: list[dict[str, Any]] | None = None, *, now: float | None = None,
               pid_of: Callable[[str], int | None] = background_agents.hc_pid,
               tty_of: Callable[[int], str | None] = background_agents.tty_of_pid,
               at_work_only: bool = False) -> RunsDocument:
    """The runs document. `agents` is the GET /api/agents snapshot (only its ``herdr`` block is read); `chat_runs`
    are the run hub's ChatRuns, each optionally with its ``steps`` (ChatRunDetail), and None when the hub could not
    be asked. `at_work_only` is for a page that words only what is working or blocked (today.py): every row is still
    listed, but a dispatch job in any other state has an empty ``what``, no ``plain_title`` and no
    ``last_activity_at``, which saves reading and masking them."""
    ctx = _Context(time.time() if now is None else now)
    ctx.at_work_only = at_work_only
    try:
        verdicts = _read_company(ctx, Path(company_dir))
    except Exception as exc:  # noqa: BLE001 - a broken roster costs the names, not the runs
        log_error(logger, "runs: the company source could not be read", exc)
        ctx.fail("company", util.safe_reason(exc))
        verdicts = set()
    _read_herdr(ctx, agents)
    home = Path(hermes_home)
    _map_pane_sessions(ctx, home, pid_of, tty_of)

    rows: list[Run] = []
    if not dispatch_never_used(Path(dispatch_dir), Path(company_dir)):
        rows += _guarded(ctx, "dispatch", lambda: _dispatch_rows(ctx, Path(dispatch_dir), verdicts))
    rows += _guarded(ctx, "kanban", lambda: _kanban_rows(ctx, home))
    delegations = _guarded(ctx, "delegation", lambda: _delegation_rows(ctx, home))
    rows += delegations
    if chat_runs is None:
        ctx.fail("chat", "the Console's chat runs were not read")
    else:
        rows += _guarded(ctx, "chat", lambda: _chat_rows(ctx, chat_runs))
        rows += _guarded(ctx, "delegation", lambda: _chat_helper_rows(ctx, chat_runs, delegations))
    for row in rows:  # only now: a chat helper is matched to its database row by the goal as written
        row["what"], row["plain_title"] = masked(row["what"]), office._shown(row["plain_title"])
    rows += _guarded(ctx, "herdr", lambda: _pane_rows(ctx))  # these mask their own status line

    unique = list({row["id"]: row for row in rows}.values())
    unique.sort(key=lambda r: r["id"])
    unique.sort(key=lambda r: _epoch(r["since"]) or 0.0, reverse=True)
    unique.sort(key=lambda r: _STATE_ORDER.get(r["state"], 2))
    sources: list[SourceStatus] = [
        {"source": name, "available": not found, "error": "; ".join(found) or None} for name, found in ctx.problems.items()
    ]
    return {"generated_at": util.epoch_to_iso(ctx.now), "runs": unique, "sources": sources}


# --------------------------------------------------------------------------- shared helpers

def _guarded(ctx: _Context, source: str, collect: Callable[[], list[Run]]) -> list[Run]:
    """A collector's rows; a bug or an unforeseen record costs that source only, and is reported."""
    try:
        return collect()
    except Exception as exc:  # noqa: BLE001 - one broken source must not hide the others
        log_error(logger, f"runs: the {source} source could not be read", exc)
        ctx.fail(source, util.safe_reason(exc))
        return []


def _epoch(value: Any) -> float | None:
    """Seconds since the epoch from a number or an ISO-8601 string, else None."""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value)
    parsed = util.parse_iso(value)
    return parsed.timestamp() if parsed else None


def _latest(*values: Any) -> str | None:
    stamps = [ts for ts in (_epoch(v) for v in values) if ts is not None]
    return util.epoch_to_iso(max(stamps)) if stamps else None


def _one_line(text: Any) -> str:
    line = " ".join(text.split()) if isinstance(text, str) else ""
    return util.truncate(line, WHAT_MAX) or ""


def _row(run_id: str, source: str, who: str, what: str, state: State, since: Any, last: Any,
         terminal: str | None, kind: str, target: str, title: str | None = None) -> Run:
    return {"id": run_id, "source": source, "who": who, "what": what, "state": state, "since": _latest(since),
            "last_activity_at": _latest(last), "terminal": terminal, "drilldown": {"kind": kind, "target": target},
            "plain_title": title}


def _connect(path: Path) -> sqlite3.Connection:
    return HermesSource._connect(path)  # read-only (mode=ro)


def _has_table(con: sqlite3.Connection, table: str) -> bool:
    return con.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (table,)).fetchone() is not None


# --------------------------------------------------------------------------- the company and Herdr

def _read_company(ctx: _Context, company_dir: Path) -> set[str]:
    """Names and the window from the roster; returns the jobs that have a verdict."""
    co = office.company()
    try:
        org = co.load_org(company_dir)
        # beside a ledger, the roster is gone: a company that does not exist yet has neither
        if org is None and not absent(company_dir / "ledger.jsonl"):
            ctx.fail("company", "the roster cannot be read: org.json is not there")
    except co.Problem as exc:
        ctx.fail("company", exc.message)
        org = None
    if org is not None:
        ctx.window_s = float(org["rules"].get("done_hours", DEFAULT_DONE_HOURS)) * 3600
        for person in [*org["alumni"], *(s.get("holder") for s in org["seats"] if isinstance(s, dict))]:
            if isinstance(person, dict) and person.get("slug"):
                ctx.names[str(person["slug"])] = str(person.get("name") or person["slug"])
        roster = co.roster(org)["staff"]
        chief = office._chief(roster)
        if chief:
            ctx.chief = ctx.names.get(chief, chief)
    try:
        co.ledger_bytes(company_dir / "ledger.jsonl")
    except FileNotFoundError:
        pass
    except OSError as exc:
        ctx.fail("company", f"the ledger cannot be read, so verdicts are unknown: {exc.strerror or exc}")
    try:
        events = co.read_ledger(company_dir)
    except UnicodeDecodeError as exc:
        log_error(logger, "runs: ledger.jsonl is not valid UTF-8", exc)
        ctx.fail("company", "ledger.jsonl is not valid UTF-8, so verdicts are unknown")
        return set()
    return set(co.reviews_by_job(events))


def _read_herdr(ctx: _Context, agents: dict[str, Any]) -> None:
    block = agents.get("herdr") if isinstance(agents, dict) else None
    if not isinstance(block, dict):
        ctx.fail("herdr", "the Herdr snapshot was not read")
        return
    ctx.herdr_ok = bool(block.get("available"))
    if not ctx.herdr_ok and not herdr_never_set_up():
        ctx.fail("herdr", str(block.get("error") or "Herdr is not available"))
    hc = (block.get("backends") or {}).get("hc")
    if ctx.herdr_ok and isinstance(hc, dict) and not hc.get("available"):
        ctx.fail("herdr", f"herdr-core (hc) was not read: {hc.get('error')}")
        ctx.herdr_ok = False  # staff terminals live in hc: their absence proves nothing
    ctx.panes = [r for r in block.get("agents") or [] if isinstance(r, dict) and r.get("id")]


def _program(pane: dict[str, Any]) -> str:
    return str(pane.get("program") or pane.get("kind") or "agent")


def _map_pane_sessions(ctx: _Context, home: Path, pid_of: Callable[[str], int | None],
                       tty_of: Callable[[int], str | None]) -> None:
    """Which Hermes session each live Hermes pane runs (background_agents' join); a hint, so failures are quiet."""
    try:
        homes = background_agents.hermes_homes(home)
        for pane in ctx.panes:
            if _program(pane) != office.HERMES or pane.get("lifecycle") == "finished":
                continue
            pid = pid_of(str(pane["id"]))
            tty = tty_of(pid) if pid else None
            found = background_agents.session_of_tty(tty, homes) if tty else None
            if found:
                ctx.pane_sessions[found] = str(pane["id"])
    except (OSError, ValueError, TypeError):
        return


# --------------------------------------------------------------------------- dispatch jobs

def _dispatch_jobs(ctx: _Context, root: Path) -> Iterable[tuple[Path, dict[str, Any]]]:
    """(folder, meta) of every job; a meta.json that cannot be read or does not name its folder is reported."""
    try:
        entries = sorted(root.iterdir())
    except OSError as exc:
        ctx.fail("dispatch", f"{root}: {exc.strerror or exc}")
        return
    for folder in entries:
        meta_file = folder / "meta.json"
        if folder.is_symlink() or not folder.is_dir() or not os.path.lexists(meta_file):
            continue  # not a job, or one that is still being written
        text = _record(meta_file, office.META_CAP)
        try:
            meta = json.loads(text) if text is not None else None
        except (ValueError, RecursionError):  # RecursionError: nested too deep
            meta = None
        if not isinstance(meta, dict) or meta.get("name") != folder.name:
            ctx.fail("dispatch", f"job {folder.name}: its meta.json cannot be read")
            continue
        yield folder, meta


def _stat_mtime(path: Path) -> float | None:
    try:
        return path.stat(follow_symlinks=False).st_mtime
    except OSError:
        return None


def _exit_code(folder: Path) -> tuple[int | None, bool]:
    """(the exit code, whether an ``exit`` file is there and was not read)."""
    there = os.path.lexists(folder / "exit")  # before the read: one written in between is not a failure
    text = _record(folder / "exit", 64)
    if text is None:
        return None, there
    try:
        return int(text.strip()), False
    except ValueError:
        return None, False


def _record(path: Path, cap: int) -> str | None:
    """A job record through company.read_text, which reads it once per request; None when it is a link, not a regular
    file of UTF-8 text, larger than `cap` bytes, or cannot be read."""
    if path.is_symlink():
        return None
    try:
        text = office.company().read_text(path)
    except UnicodeDecodeError:
        return ""  # read, and no record: the caller's parse fails on it
    except OSError:
        return None
    return text if len(text.encode("utf-8")) <= cap else None


def _job_pane(ctx: _Context, meta: dict[str, Any], ended: bool) -> dict[str, Any] | None:
    """The job's terminal: by its name, else (a Herdr tab, whose terminal herdr-app named) by its address."""
    if meta.get("closed_at"):
        return None
    for pane in ctx.panes:
        if pane.get("name") == meta["name"]:
            return pane
    if ended or not isinstance(meta.get("tab"), dict):
        return None
    return next((p for p in ctx.panes if str(p["id"]) == meta.get("address")), None)


def _job_state(ctx: _Context, meta: dict[str, Any], code: int | None, pane: dict[str, Any] | None) -> State:
    session = meta.get("mode") == "session"
    if code is not None:
        return "done" if code == 0 else "error"
    if meta.get("closed_at"):
        return "error" if meta.get("error") else "done"
    if pane is not None:
        if pane.get("lifecycle") == "finished":
            return "done" if session else "error"
        word = pane.get("state")
        if word in ("blocked", "error"):
            return word
        return "done" if session and word in ("done", "idle") else "working"
    if not ctx.herdr_ok:
        return "unknown"
    started = _epoch(meta.get("started_at"))
    return "working" if started is not None and ctx.now - started < office.GRACE_S else "error"


def _what_of_job(folder: Path, meta: dict[str, Any]) -> str:
    title = _one_line(meta.get("task"))
    if title:
        return title
    return office._first_line(folder / "task.md", WHAT_MAX) or str(meta["name"])


def _dispatch_rows(ctx: _Context, root: Path, verdicts: set[str]) -> list[Run]:
    rows: list[Run] = []
    jobs = list(_dispatch_jobs(ctx, root))
    ctx.claimed |= office.viewer_terminals((meta for _, meta in jobs), ctx.panes)
    for folder, meta in jobs:
        name = str(meta["name"])
        code, exit_unread = _exit_code(folder)
        closed = bool(meta.get("closed_at"))
        running = code is None and not closed
        pane = _job_pane(ctx, meta, code is not None)
        live = pane is not None and pane.get("lifecycle") != "finished"
        state = _job_state(ctx, meta, code, pane)
        if exit_unread:  # how it ended is not known: neither "done" nor anything the terminal suggests
            ctx.fail("dispatch", f"job {name}: its exit file cannot be read")
            state = "unknown"
        exit_at = _stat_mtime(folder / "exit") if code is not None else None
        ended = exit_at or _epoch(meta.get("closed_at"))
        employee = meta.get("employee")
        unreviewed = bool(employee) and name not in verdicts and not (closed and not meta.get("address"))
        shows = (live or unreviewed or (running and name not in verdicts and state != "error")
                 or ctx.recent(ended or _epoch(meta.get("started_at"))))
        if not shows:
            continue
        terminal = str(pane["id"]) if pane is not None else None
        if terminal:
            ctx.claimed.add(terminal)
        who = ctx.names.get(str(employee), str(employee)) if employee else str(meta.get("runtime") or "agent")
        kind, target = ("herdr", terminal) if terminal and live else ("report", name)
        last, what, title = None, "", None
        if not ctx.at_work_only or state in ("working", "blocked"):
            last = _latest(exit_at, _stat_mtime(folder / "report.md"), _stat_mtime(folder / "stderr.log"),
                           pane.get("last_active_at") if pane else None)
            what = titles.shown_title(folder, meta, _what_of_job(folder, meta), ctx.names)
            title = titles.job_title(folder, meta, people=ctx.names.values())
        row = _row(f"dispatch:{name}", "dispatch", who, what, state, meta.get("started_at"), last, terminal, kind,
                   target, title)
        if employee:
            project = meta.get("project")
            row["project"] = project if isinstance(project, str) and project else None
        # A session job's time is hc's last status change and the job's files; one-shot claude and agy write at the end.
        # One-shot codex is treated as tracked: its stderr.log holds output, though growth mid-run was not observed.
        if meta.get("mode") == "session" or meta.get("runtime") in ("claude", "agy"):
            row["activity_tracked"] = False
        rows.append(row)
    return rows


# --------------------------------------------------------------------------- kanban workers

def _board_cards(ctx: _Context, db: Path) -> list[tuple[dict[str, Any], dict[str, Any] | None]]:
    """(card, its newest run) for the running cards and the cards whose run ended within the window."""
    cutoff = ctx.now - ctx.window_s
    with closing(_connect(db)) as con:
        runs: dict[str, dict[str, Any]] = {}
        if _has_table(con, "task_runs"):
            sql = "SELECT * FROM task_runs WHERE ended_at IS NULL OR ended_at >= ? ORDER BY id"
            try:
                for record in con.execute(sql, (cutoff,)):
                    runs[str(record["task_id"])] = dict(record)
            except sqlite3.OperationalError as exc:
                note_bad_text(exc, db, "task_runs", key="task_id", where="ended_at IS NULL OR ended_at >= ?",
                              params=(cutoff,))
                raise
        try:
            cards = [dict(r) for r in con.execute("SELECT * FROM tasks")]
        except sqlite3.OperationalError as exc:
            note_bad_text(exc, db, "tasks")
            raise
    return [(card, runs.get(str(card["id"]))) for card in cards if card["status"] == "running" or str(card["id"]) in runs]


def _worker_session(ctx: _Context, home: Path, profile: str, card: dict[str, Any],
                    run: dict[str, Any] | None) -> dict[str, Any] | None:
    """The worker's Hermes session in its profile's state.db: the id the run recorded, else the ``kanban`` session
    started with this run that works in the card's workspace or carries the card's title. None rather than a guess."""
    if not PROFILE_RE.match(profile):
        return None
    profile_home = home if profile == "default" else home / "profiles" / profile
    db = profile_home / "state.db"
    if not db.is_file():
        return None
    try:
        metadata = json.loads((run or {}).get("metadata") or "{}")
    except (ValueError, RecursionError):  # RecursionError: nested too deep
        metadata = {}
    known = metadata.get("worker_session_id") if isinstance(metadata, dict) else None
    started = _epoch((run or {}).get("started_at") or card.get("started_at"))
    ended = _epoch((run or {}).get("ended_at"))
    columns = ("SELECT s.id, s.title, s.cwd, COALESCE(s.last_activity_at, (SELECT MAX(m.timestamp) FROM messages m "
               "WHERE m.session_id = s.id), s.started_at) AS last_active FROM sessions s ")
    try:
        with closing(_connect(db)) as con:
            if isinstance(known, str) and known:
                found = con.execute(columns + "WHERE s.id = ?", (known,)).fetchone()
                if found is not None:
                    return dict(found)
            if started is None:
                return None
            until = (ended if ended is not None else ctx.now) + SESSION_SLACK_S
            candidates = con.execute(
                columns + "WHERE s.source = 'kanban' AND s.started_at BETWEEN ? AND ? ORDER BY s.started_at DESC",
                (started - SESSION_SLACK_S, until)).fetchall()
    except sqlite3.Error as exc:
        log_error(logger, f"runs: the {masked(profile)} profile's sessions cannot be read", exc)
        ctx.fail("kanban", f"the {profile} profile's sessions cannot be read: {_sqlite_reason(exc)}")
        return None
    workspace = card.get("workspace_path")
    title = " ".join(str(card.get("title") or "").split())[:80]
    for found in candidates:
        if workspace and found["cwd"] == workspace:
            return dict(found)
    return next((dict(f) for f in candidates if title and str(f["title"] or "").startswith(title)), None)


def _kanban_rows(ctx: _Context, home: Path) -> list[Run]:
    if hermes_never_set_up(home):
        return []
    if not home.is_dir():
        ctx.fail("kanban", f"{home} is not there")
        return []
    rows: list[Run] = []
    for board in HermesSource(home)._boards():
        slug = board["slug"]
        if board["reason"] is not None:  # it could not even be looked at
            ctx.fail("kanban", f"board {slug} cannot be read: {board['reason']}")
            continue
        try:
            cards = _board_cards(ctx, board["db"])
        except sqlite3.Error as exc:  # never the error's own text: SQLite can quote a card's cell
            log_error(logger, f"runs: board {masked(slug)} cannot be read", exc)
            ctx.fail("kanban", f"board {slug} cannot be read: {_sqlite_reason(exc)}")
            continue
        for card, run in cards:
            running = card["status"] == "running"
            if running and run is not None and run.get("ended_at") is not None:
                run = None  # an earlier attempt: the card has been claimed again
            state: State = "working"
            if not running:
                if run is None or run.get("ended_at") is None:
                    continue
                state = KANBAN_OUTCOMES.get(str(run.get("outcome")), "error")  # type: ignore[assignment]
            task_id = str(card["id"])
            profile = str((run or {}).get("profile") or card.get("assignee") or "unassigned")
            session = _worker_session(ctx, home, profile, card, run)
            last = _latest(card.get("last_heartbeat_at"), (run or {}).get("last_heartbeat_at"),
                           (run or {}).get("ended_at"), session["last_active"] if session else None)
            kind, target = ("watch", f"{profile}/{session['id']}") if session else ("board", task_id)
            rows.append(_row(f"kanban:{slug}:{task_id}", "kanban", ctx.profile_name(profile), _one_line(card.get("title")),
                             state, (run or {}).get("started_at") or card.get("started_at"), last, None, kind, target,
                             titles.plain_title(card.get("title"), ids=(task_id,))))
    return rows


# --------------------------------------------------------------------------- delegations

def _goals(task_json: Any) -> list[tuple[int, Any]]:
    """(index, goal as recorded) of each task in a delegation's record. A split unit keeps only its
    ``task_indexes``."""
    try:
        data = json.loads(task_json) if isinstance(task_json, str) and task_json else None
    except (ValueError, RecursionError):  # RecursionError: nested too deep
        data = None
    listed: list[Any] = []
    if isinstance(data, list):
        listed = data
    elif isinstance(data, dict):
        listed = next((data[k] for k in ("goals", "tasks", "task_list") if isinstance(data.get(k), list) and data[k]), [])
        if not listed and data.get("goal"):
            listed = [data["goal"]]
    goals = [(i, g.get("goal") if isinstance(g, dict) else g) for i, g in enumerate(listed)]
    wanted = data.get("task_indexes") if isinstance(data, dict) else None
    if isinstance(wanted, list):
        goals = [(i, g) for i, g in goals if i in wanted]
    return goals or [(0, "")]


def _delegation_rows(ctx: _Context, home: Path) -> list[Run]:
    if hermes_never_set_up(home):
        return []
    if not (home / "state.db").is_file():
        ctx.fail("delegation", f"{home / 'state.db'} is not there")
    cutoff = ctx.now - ctx.window_s
    rows: list[Run] = []
    for profile_home in background_agents.hermes_homes(home):
        profile = "default" if profile_home == home else profile_home.name
        db = profile_home / "state.db"
        if not db.is_file():
            continue
        try:
            with closing(_connect(db)) as con:
                if not _has_table(con, "async_delegations"):
                    continue
                records = [dict(r) for r in con.execute(
                    "SELECT * FROM async_delegations WHERE completed_at IS NULL OR completed_at >= ?", (cutoff,))]
        except sqlite3.Error as exc:
            log_error(logger, f"runs: the {masked(profile)} profile's delegations cannot be read", exc)
            ctx.fail("delegation", f"the {profile} profile's delegations cannot be read: {_sqlite_reason(exc)}")
            continue
        for record in records:
            word = str(record.get("state") or "").lower()
            finished = record.get("completed_at") is not None or word in background_agents.FINISHED_STATES
            alive = background_agents._pid_alive(record.get("owner_pid"))
            if (finished or not alive) and not ctx.recent(_epoch(record.get("completed_at") or record.get("updated_at"))):
                continue
            state: State = "working"
            if finished:
                state = "done" if word == "completed" else "error"
            elif not alive:
                state = "error"
            parent = str(record.get("parent_session_id") or "")
            terminal = ctx.pane_sessions.get((profile_home, parent))
            goals = _goals(record.get("task_json"))
            if terminal and state == "working":
                ctx.background[terminal] = ctx.background.get(terminal, 0) + len(goals)
            kind, target = ("herdr", terminal) if terminal else ("activity", parent)
            for index, raw in goals:
                goal = _one_line(raw)
                rows.append(_row(f"delegation:{profile}:{record['delegation_id']}:{index}", "delegation",
                                 ctx.profile_name(profile), goal or "Delegated task (no goal recorded)", state,
                                 record.get("dispatched_at"), record.get("completed_at") or record.get("updated_at"),
                                 terminal, kind, target, titles.plain_title(raw, whole=True)))
    return rows


# --------------------------------------------------------------------------- the Console's chat runs

def _chat_state(status: str) -> State:
    if status == "waiting_for_approval":
        return "blocked"
    if status in office.CHAT_ACTIVE:
        return "working"
    return "done" if status in ("completed", "cancelled") else "error"


def _chat_rows(ctx: _Context, chat_runs: list[dict[str, Any]]) -> list[Run]:
    rows: list[Run] = []
    for run in chat_runs:
        status = str(run.get("status") or "")
        if status not in office.CHAT_ACTIVE and not ctx.recent(_epoch(run.get("ended_at"))):
            continue
        run_id = str(run["run_id"])
        rows.append(_row(f"chat:{run_id}", "chat", ctx.chief, _one_line(run.get("message")) or "Console chat",
                         _chat_state(status), run.get("started_at"), run.get("ended_at"), None,
                         "chat", str(run.get("session_id") or run_id)))
    return rows


def _chat_helper_rows(ctx: _Context, chat_runs: list[dict[str, Any]], delegations: list[Run]) -> list[Run]:
    """A chat run's running helpers that no profile's database holds. One database row answers for one helper with
    the same goal, so a helper never shows twice."""
    unmatched = [d["what"].rstrip("…") for d in delegations if d["state"] == "working"]
    rows: list[Run] = []
    for run in chat_runs:
        if run.get("status") not in office.CHAT_ACTIVE:
            continue
        for step in run.get("steps") or []:
            if step.get("kind") != "subagent" or step.get("status") != "running":
                continue
            goal = _one_line(step.get("label"))
            stem = goal.rstrip("…")
            same = next((i for i, other in enumerate(unmatched)
                         if stem and other and (other.startswith(stem) or stem.startswith(other))), None)
            if same is not None:
                del unmatched[same]
                continue
            run_id = str(run["run_id"])
            # no plain_title: the label is already one line, so a goal of several lines cannot be told from a short one
            rows.append(_row(f"delegation:chat:{run_id}:{step['id']}", "delegation", ctx.chief,
                             goal or "Delegated task (no goal recorded)", "working", step.get("started_at"), None, None,
                             "activity", str(run.get("session_id") or run_id)))
    return rows


# --------------------------------------------------------------------------- his own panes

def _pane_rows(ctx: _Context) -> list[Run]:
    """Live agent panes no dispatch row explains. A Hermes pane nobody else started is the Chief of Staff talking."""
    rows: list[Run] = []
    for pane in ctx.panes:
        terminal = str(pane["id"])
        if terminal in ctx.claimed or pane.get("role", "agent") != "agent" or pane.get("lifecycle") == "finished":
            continue
        program, parent = _program(pane), pane.get("parent")
        who = "Another agent" if parent else ctx.chief if program == office.HERMES else "You"
        word = str(pane.get("state") or "unknown")
        state: State = word if word in ("working", "blocked", "done", "idle", "error") else "unknown"  # type: ignore[assignment]
        what = _one_line(masked(pane.get("activity") or ""))  # a permission prompt too: nobody answers it from this list
        background = ctx.background.get(terminal, 0)
        if background and state in ("done", "idle", "unknown"):
            state, what = "working", background_agents.background_label(background)
        if not what:
            space = pane.get("workspace")
            what = f"{program} in {space} / {pane.get('tab') or 'main'}" if space else f"{program} in Herdr"
        row = _row(f"herdr:{terminal}", "herdr", who, what, state, pane.get("started_at"),
                   pane.get("last_active_at"), terminal, "herdr", terminal)
        if pane.get("backend") == "hc":  # hc stamps a status change, not work
            row["activity_tracked"] = False
        rows.append(row)
    return rows
