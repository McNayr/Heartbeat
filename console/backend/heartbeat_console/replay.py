"""GET /api/replay?day=YYYY-MM-DD: who worked on what over one local day, from run and job records.

Read-only. The page loads a day once and moves through it itself. Only what a record shows is drawn: everything else
is unknown, never idle. Each segment has a ``kind``:

=========== ==================================================================================================
``ran``     a start and an end are on record
``running`` on record as started, with something that shows it still runs now
``open``    a session job's terminal, to its recorded end or close. Work at a given moment inside is not recorded
``no_end``  started, and no end on record. ``to`` is the last sign of work, often the start itself
=========== ==================================================================================================

``from`` and ``to`` are cut to the day (and to now); ``start`` and ``end`` are the record's own, so ``end`` is null
where none is recorded (``running``, ``no_end``, a session still open). All are epoch seconds. A session's recorded
end can be the time it was closed, and its terminal may have ended earlier.
The Console keeps a finished chat run for about two hours (at most the newest 100 runs), so older chats are missing.
Sources: the dispatch job folders, every board's kanban runs, every profile's delegations and the Console's chat runs.
``unread`` names those not read in full.
"""

from __future__ import annotations

import logging
import sqlite3
import time
from contextlib import closing
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Callable

from fastapi import APIRouter, Query
from fastapi.responses import JSONResponse

from . import background_agents, board_jobs, office, runs, titles, today, tool_calls, util
from .cache import TTLCache
from .config import Settings
from .sources.hermes import HermesSource

logger = logging.getLogger(__name__)

# a kanban run whose card still says running counts as running only with a sign of life this recent
HEARTBEAT_S = 3600.0


def _text(value: object) -> str:
    """Masked, then on one line and cut: in that order, so that no secret is cut in half and missed."""
    if not isinstance(value, str) or not value.strip():
        return ""
    return util.truncate(" ".join(tool_calls._mask(value).split()), runs.WHAT_MAX) or ""


class _Day:
    def __init__(self, start: float, end: float, now: float) -> None:
        self.start, self.end, self.now = start, end, now
        self.staff: dict[str, dict[str, Any]] = {}  # slug -> person
        self.active: list[str] = []  # slugs on the roster now
        self.profiles: dict[str, str] = {}  # Hermes profile -> slug
        self.chief: str | None = None
        self.people: dict[str, dict[str, Any]] = {}  # only those with a segment
        self.unread: list[str] = []

    def missed(self, source: str) -> None:
        if source not in self.unread:
            self.unread.append(source)

    def profile(self, name: str) -> dict[str, Any]:
        slug = self.profiles.get(name) or (self.chief if name == office.CHIEF_PROFILE else None)
        if slug in self.staff:
            return self.staff[slug]
        shown = today.MASTER_CONTROL if name == office.CHIEF_PROFILE else _text(name)
        return {"id": f"profile:{name}", "name": shown, "title": None}

    def add(self, person: dict[str, Any], segment_id: str, kind: str, start: float, end: float, what: str,
            source: str, link: str | None = None, *, recorded: bool = True, by_close: bool = False) -> None:
        """`end` is where the segment is drawn to; `recorded` says whether a record holds that time, and `by_close`
        that it is when the job was closed."""
        end = max(start, end)
        first, last = max(start, self.start), min(end, self.end, self.now)
        if start >= self.end or end < self.start or last < first:
            return
        row = self.people.setdefault(person["id"], {**person, "segments": []})
        row["segments"].append({"id": segment_id, "kind": kind, "from": first, "to": last, "start": start,
                                "end": end if recorded and kind in ("ran", "open") else None, "what": what or "n/a",
                                "source": source,
                                "open": link, **({"by_close": True} if by_close else {})})


def _roster(day: _Day, company_dir: Path) -> None:
    co = office.company()
    try:
        org = co.load_org(company_dir)
    except co.Problem:
        day.missed("roster")
        return
    if org is None:
        if not runs.absent(company_dir / "ledger.jsonl"):
            day.missed("roster")
        return
    day.chief = co.chief_slug(org)
    current = [seat["holder"] for seat in org["seats"] if isinstance(seat, dict) and seat.get("holder")]
    for holder in [*org["alumni"], *current]:
        if not (isinstance(holder, dict) and holder.get("slug")):
            continue
        slug = str(holder["slug"])
        name = today.MASTER_CONTROL if slug == day.chief else _text(holder.get("name")) or slug
        day.staff[slug] = {"id": slug, "name": name, "title": _text(holder.get("title")) or None}
        if holder.get("kind") == "profile" and holder.get("agent"):
            day.profiles[str(holder["agent"])] = slug
    for seat in org["seats"]:
        holder = seat.get("holder") if isinstance(seat, dict) else None
        if isinstance(holder, dict) and holder.get("slug"):
            slug = str(holder["slug"])
            day.staff[slug]["title"] = _text(seat.get("title")) or None
            day.active.append(slug)


def _jobs(day: _Day, settings: Settings, herdr: dict[str, Any]) -> None:
    root = settings.dispatch_dir
    if runs.dispatch_never_used(root, settings.company_dir):
        return
    if not root.is_dir() or board_jobs._unreadable_jobs(root):
        day.missed("jobs")  # the jobs that can be read are still shown
    terminals = runs._Context(day.now)
    runs._read_herdr(terminals, {"herdr": herdr})
    lost: list[Path] = []
    jobs = office.company().list_jobs(root, unread=lost)
    if lost:
        day.missed("jobs")
    people = [p["name"] for p in day.staff.values() if p["name"] != today.MASTER_CONTROL]
    for job in jobs:
        # no address: it never started
        if not (board_jobs._is_job(job) and job.get("address")):
            continue
        started = runs._epoch(job.get("started_at"))
        if started is None:
            day.missed("jobs")
            continue
        if started >= day.end:
            continue
        name, folder = str(job["name"]), Path(job["dir"])
        session = job.get("mode") == "session"
        closed = runs._epoch(job.get("closed_at"))
        ended = runs._epoch(job.get("finished_at")) if job.get("exit") is not None else None
        by_close = False
        if session:
            own = runs._epoch(job.get("ended_at"))
            by_close = own is None and closed is not None
            ended = own or closed or ended
        recorded = ended is not None  # a live terminal is drawn up to now, which is no recorded end
        if ended is not None:
            kind, end = ("open" if session else "ran"), ended
        else:
            pane = None if closed else runs._job_pane(terminals, job, False)
            if pane is not None and pane.get("lifecycle") != "finished":
                kind, end = ("open" if session else "running"), day.now
            else:
                if not closed and not terminals.herdr_ok:
                    day.missed("terminals")
                written = [runs._stat_mtime(folder / file) for file in ("report.md", "stderr.log")]
                kind, end = "no_end", max([started, *(at for at in written if at is not None)])
        if max(started, end) < day.start:
            continue
        employee = job.get("employee")
        if employee:
            who = day.staff.get(str(employee)) or {"id": str(employee), "name": _text(str(employee)), "title": None}
        else:
            runtime = str(job.get("runtime") or "agent")
            who = {"id": f"runtime:{runtime}", "name": f"Nobody on staff ({_text(runtime)})", "title": None}
        task = job.get("task")
        if not (isinstance(task, str) and task.strip()):
            task = office._first_line(folder / "task.md", titles.SOURCE_MAX)
        shown = _text(task)
        title = titles.job_title(folder, {**job, "task": shown}, people=people) if shown else None
        day.add(who, f"job:{name}", kind, started, end, _text(title) or shown or _text(name), "job",
                today._link("/office", job=name, report="1"), recorded=recorded, by_close=by_close)


def _kanban(day: _Day, hermes_home: Path) -> None:
    if runs.hermes_never_set_up(hermes_home):
        return
    if not hermes_home.is_dir():
        day.missed("kanban")
        return
    query = ("SELECT r.id AS run, r.task_id, r.profile, r.started_at, r.ended_at, r.last_heartbeat_at, t.title, "
             "t.assignee, t.status, (SELECT MAX(x.id) FROM task_runs x WHERE x.task_id = r.task_id) AS newest "
             "FROM task_runs r LEFT JOIN tasks t ON t.id = r.task_id "
             "WHERE r.started_at < ? AND (r.ended_at IS NULL OR r.ended_at >= ?)")
    for board in HermesSource(hermes_home)._boards():
        if board["reason"] is not None:
            day.missed("kanban")
            continue
        try:
            with closing(runs._connect(board["db"])) as con:
                if not runs._has_table(con, "task_runs"):
                    continue
                records = [dict(r) for r in con.execute(query, (day.end, day.start))]
        except sqlite3.Error as exc:  # its text can quote a card, so only its type is logged
            logger.warning("replay: a board cannot be read (%s)", type(exc).__name__)
            day.missed("kanban")
            continue
        for record in records:
            started = runs._epoch(record["started_at"])
            if started is None:
                day.missed("kanban")
                continue
            end = runs._epoch(record["ended_at"])
            kind = "ran"
            if end is None:
                sign = runs._epoch(record["last_heartbeat_at"]) or started
                live = record["status"] == "running" and record["run"] == record["newest"] and day.now - sign <= HEARTBEAT_S
                kind, end = ("running", day.now) if live else ("no_end", sign)
            profile = str(record["profile"] or record["assignee"] or "unassigned")
            day.add(day.profile(profile), f"kanban:{board['slug']}:{record['run']}", kind, started, end,
                    _text(record["title"]), "kanban")


def _delegations(day: _Day, hermes_home: Path) -> None:
    if runs.hermes_never_set_up(hermes_home) or not hermes_home.is_dir():
        return  # _kanban names a Hermes folder that is gone
    for folder in background_agents.hermes_homes(hermes_home):
        profile = "default" if folder == hermes_home else folder.name
        database = folder / "state.db"
        if not database.is_file():
            continue
        try:
            with closing(runs._connect(database)) as con:
                if not runs._has_table(con, "async_delegations"):
                    continue
                records = [dict(r) for r in con.execute(
                    "SELECT * FROM async_delegations WHERE dispatched_at < ? AND (completed_at IS NULL OR completed_at >= ?)",
                    (day.end, day.start))]
        except sqlite3.Error as exc:
            logger.warning("replay: a profile's delegations cannot be read (%s)", type(exc).__name__)
            day.missed("delegations")
            continue
        for record in records:
            started = runs._epoch(record.get("dispatched_at"))
            if started is None:
                day.missed("delegations")
                continue
            end = runs._epoch(record.get("completed_at"))
            kind = "ran"
            if end is None:
                finished = str(record.get("state") or "").lower() in background_agents.FINISHED_STATES
                owner = record.get("owner_pid")  # _pid_alive trusts a row without one; here that is no sign of life
                live = not finished and isinstance(owner, int) and owner > 0 and background_agents._pid_alive(owner)
                kind, end = ("running", day.now) if live else ("no_end", started)
            for index, goal in runs._goals(record.get("task_json")):
                day.add(day.profile(profile), f"delegation:{profile}:{record.get('delegation_id')}:{index}", kind,
                        started, end, _text(goal) or "Delegated task (no goal recorded)", "delegation")


def _chats(day: _Day, chats: list[dict[str, Any]] | None) -> None:
    if chats is None:
        day.missed("chats")
        return
    for run in chats:
        started = runs._epoch(run.get("started_at"))
        if started is None:
            continue
        end = runs._epoch(run.get("ended_at"))
        kind = "ran"
        if run.get("status") in office.CHAT_ACTIVE:
            kind, end = "running", day.now
        elif end is None:
            kind, end = "no_end", started
        day.add(day.profile(office.CHIEF_PROFILE), f"chat:{run.get('run_id')}", kind, started, end,
                _text(run.get("message")) or "Console chat", "chat")


def _midnight(day: date) -> float:
    return datetime(day.year, day.month, day.day).timestamp()  # local time, so a clock change gives 23 or 25 hours


def build_replay(settings: Settings, day: date, herdr: dict[str, Any], chats: list[dict[str, Any]] | None, *,
                 now: float | None = None) -> dict[str, Any]:
    """The document for one local day. `herdr` is the Herdr snapshot, `chats` the run hub's ChatRuns (None when it
    could not be asked). Raises tool_calls.RedactionUnavailable."""
    tool_calls._redactor()  # first: without it nothing may be shown
    now = time.time() if now is None else now
    found = _Day(_midnight(day), _midnight(day + timedelta(days=1)), now)
    for source, read in (("roster", lambda: _roster(found, settings.company_dir)),
                         ("jobs", lambda: _jobs(found, settings, herdr)),
                         ("kanban", lambda: _kanban(found, Path(settings.hermes_home))),
                         ("delegations", lambda: _delegations(found, Path(settings.hermes_home))),
                         ("chats", lambda: _chats(found, chats))):
        try:
            read()
        except tool_calls.RedactionUnavailable:
            raise
        except Exception as exc:  # noqa: BLE001 - one bad source must not blank the day
            today.log_unread(logger, f"replay: {source} could not be read", exc)
            found.missed(source)
    for row in found.people.values():
        row["segments"].sort(key=lambda s: (s["from"], s["id"]))
    people = sorted(found.people.values(), key=lambda p: (p["name"] != today.MASTER_CONTROL, p["name"].casefold()))
    return {
        "generated_at": now,
        "day": day.isoformat(),
        "today": datetime.fromtimestamp(now).date().isoformat(),
        "start": found.start,
        "end": found.end,
        "people": people,
        "no_record": sorted((found.staff[s]["name"] for s in found.active if s not in found.people), key=str.casefold),
        "unread": found.unread,
    }


def router(settings: Settings, cache: TTLCache, herdr: Callable[[], dict[str, Any]],
           chats: Callable[[], list[dict[str, Any]]]) -> APIRouter:
    """GET /api/replay."""
    api = APIRouter()

    @api.get("/api/replay")
    def replay_view(day: str | None = Query(None, max_length=10)):
        try:
            wanted = date.fromisoformat(day) if day else date.today()
            if not 2000 <= wanted.year < 9999:
                raise ValueError(day)
        except ValueError:
            return JSONResponse({"error": "day is not a date like 2027-01-31"}, status_code=400)

        def compute() -> dict[str, Any]:
            try:
                turns: list[dict[str, Any]] | None = chats()
            except Exception as exc:  # noqa: BLE001 - the day is served without the chats, and says so
                today.log_unread(logger, "replay: the chat runs could not be read", exc)
                turns = None
            return build_replay(settings, wanted, herdr(), turns)

        return tool_calls.without_gateway_key(cache.get_or_compute(f"replay:{wanted}", compute))

    return api
