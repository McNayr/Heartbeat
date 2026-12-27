"""The Office view's data (GET /api/office) and the CEO's staff buttons.

Read side: `build_office` joins the company's roster and ledger (written only by scripts/company.py), the
dispatch job folders (a staff job's meta.json names its `employee`) and the live agents snapshot into one
document. It writes nothing.

One company from every door: the Office shows the work wherever it started.

* The Chief of Staff (the `chief-of-staff` seat, else the holder running the orchestrator profile) is every
  Hermes the CEO talks to: each Hermes pane he opened in Herdr and each active Console chat run is one of her
  `conversations`, and her desk is busy (one works) or needs him (one waits on him) from them.
* A pane's room: its Herdr space resolves to a lane the way the Lanes page does it (`pane_places` on the lanes
  join: pins first, then names), the lane gives the project, and the project gives the room whose `projects`
  list holds it (`room_for`). Staff and dispatch jobs keep their own `project`.
* Every live agent no staff job explains is still a visitor (the old fields keep their meaning), now with
  `started_by` (you | chief_of_staff | agent), its app, project, room, space and tab, and `conversation_of`
  (her slug for her Hermes panes, which the page draws on her card instead of the lobby).
* A staff job opened as a Herdr tab (dispatch.py records `tab` and the tab's terminal in `address`) is found by
  that terminal, so it stays at its person's desk.

Action side: POST /api/office/staff/{slug}/fire|pause|resume and POST /api/office/jobs/{name}/review run
`scripts/company.py ... --json` in a worker thread, the way approvals run approve.py. The script makes every
change; this module passes the request on and maps the script's exit code to a status. POST
/api/office/show/{terminal} ("Show in Herdr") runs `scripts/lanes.py focus <terminal> --json` the same way;
the Console never moves Herdr's focus unless the CEO clicks that button.
"""

from __future__ import annotations

import importlib.util
import json
import logging
import os
import re
import subprocess
import sys
import time
import unicodedata
from datetime import datetime
from pathlib import Path
from types import ModuleType
from typing import Any, Callable

from fastapi import APIRouter, Depends, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse
from pydantic import BaseModel

logger = logging.getLogger(__name__)

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "company.py"
LANES_SCRIPT = SCRIPT.with_name("lanes.py")
TIMEOUT_S = 30.0
LANES_TIMEOUT_S = 20.0  # lanes.py: 4 s for herdr-app ls + 15 s for the do call
TERMINAL_RE = re.compile(r"^(?:[A-Za-z0-9_-]{1,32}/)?[A-Za-z0-9_-]{1,40}$")  # t1f, or machine/t1f (lanes.py's rule)
LANES_STATUS_BY_EXIT = {0: 200, 2: 404, 5: 503, 64: 400, 1: 502}
CHIEF_SEAT = "chief-of-staff"
CHIEF_PROFILE = "orchestrator"
CHAT_ACTIVE = ("starting", "running", "waiting_for_approval", "stopping")  # chat_runs.py's ACTIVE_STATUSES
HERMES = "hermes"
ACTIONS = ("fire", "pause", "resume")
VERDICTS = ("accept", "rework", "override")
SLUG_RE = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,46}[a-z0-9])?$")
JOB_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,31}$")
MAX_REASON = 500
STATUS_BY_EXIT = {0: 200, 2: 400, 3: 404, 4: 409}
GRACE_S = 30.0  # a one-shot job's terminal may not be listed yet in its first seconds
SETUP_HINT = "No company yet. Name your business to open your Office."
MAX_NAME = 60  # company.py's rule too: 1 to 60 characters after trimming, no control characters
NAME_HINT = f"Give your business a name of 1 to {MAX_NAME} characters."
EVENT_TEXT = {
    "fired": "{name} was let go: {reason}",
    "hired": "{name} joined as {title}",
    "paused": "{name} was paused",
    "resumed": "{name} is back at work",
}
VERDICT_TEXT = {"accept": "{name}'s job was accepted", "rework": "{name}'s job was sent back for rework",
                "override": "{name} was overruled on a job"}

_company: ModuleType | None = None


def company() -> ModuleType:
    """scripts/company.py as a module: the roster, ledger, job and scorecard readers live there, once."""
    global _company
    if _company is None:
        spec = importlib.util.spec_from_file_location("heartbeat_company", SCRIPT)
        assert spec is not None and spec.loader is not None, SCRIPT
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        _company = module
    return _company


# --------------------------------------------------------------------------- read side

def _iso(ts: float) -> str:
    return datetime.fromtimestamp(ts).astimezone().isoformat(timespec="seconds")


def _empty(generated: str, hint: str, *, can_start: bool) -> dict[str, Any]:
    """No company to show. `can_start`: the Office may offer "Start my company" (no org.json at all)."""
    return {"configured": False, "generated_at": generated, "setup_hint": hint, "can_start": can_start, "company": None,
            "rules": {"judge_after": 10, "done_hours": 12}, "rooms": [], "staff": [], "vacancies": [], "alumni": [],
            "visitors": [], "events": [], "chief_of_staff": None}


def _herdr_rows(agents: dict[str, Any]) -> list[dict[str, Any]]:
    block = agents.get("herdr") if isinstance(agents, dict) else None
    rows = block.get("agents") if isinstance(block, dict) else None
    return [r for r in rows if isinstance(r, dict) and r.get("id")] if isinstance(rows, list) else []


def _live(row: dict[str, Any] | None) -> dict[str, Any] | None:
    return row if row is not None and row.get("lifecycle") != "finished" else None


def _first_line(path: Path, limit: int = 160) -> str | None:
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            for line in fh.read(8192).splitlines():
                if line.strip():
                    text = line.strip().lstrip("#").strip()
                    return text[:limit] + ("…" if len(text) > limit else "")
    except OSError:
        return None
    return None


def _task_title(job: dict[str, Any]) -> str:
    title = job.get("task")
    if isinstance(title, str) and title.strip():
        return title.strip()[:200]
    return (_first_line(Path(job.get("dir", "")) / "task.md", 200) or "") if job.get("dir") else ""


def _open_job(mine: list[dict[str, Any]], verdicts: dict[str, list[str]], rows: dict[str, dict[str, Any]],
              done_hours: float, now: float) -> dict[str, Any] | None:
    """The newest job that still shows: not closed, not reviewed, and not finished (or lost) too long ago."""
    co = company()
    for job in reversed(mine):  # list_jobs is oldest first
        if job.get("closed_at") or job["name"] in verdicts:
            continue
        if job.get("exit") is not None:
            ended = co.parse_iso(job.get("finished_at"))
            if ended is not None and now - ended > done_hours * 3600:
                continue
            return job
        started = co.parse_iso(job.get("started_at"))
        if _live(rows.get(job["name"])) is None and started is not None and now - started > done_hours * 3600:
            continue
        return job
    return None


def _job_view(job: dict[str, Any], rows: dict[str, dict[str, Any]], now: float) -> tuple[dict[str, Any], dict[str, Any] | None]:
    live = _live(rows.get(job["name"]))
    if job.get("exit") is not None:
        state = "done" if job["exit"] == 0 else "error"
    elif live is not None:
        word = live.get("state")
        state = {"working": "working", "blocked": "blocked", "error": "error", "unknown": "working"}.get(str(word), "")
        if not state:  # idle or done: a session's turn is over; a one-shot run idles only while it starts
            state = "done" if job.get("mode") == "session" else "working"
    else:
        started = company().parse_iso(job.get("started_at"))
        state = "working" if started is not None and now - started < GRACE_S else "error"
    finished = job.get("finished_at") if (job.get("exit") is not None or job.get("closed_at")) else None
    view = {"name": job["name"], "runtime": job.get("runtime"), "mode": job.get("mode"), "project": job.get("project"),
            "lane": job.get("lane"), "task": _task_title(job), "started_at": job.get("started_at"), "finished_at": finished,
            "state": state, "agent_id": live["id"] if live else None, "terminal": live["id"] if live else None}
    return view, live


def _activity(job: dict[str, Any], view: dict[str, Any], live: dict[str, Any] | None) -> str | None:
    state = view["state"]
    if state in ("working", "blocked") and live is not None:
        lines = live.get("last_output") or []
        return live.get("activity") or live.get("status") or (lines[-1] if lines else None)
    if state == "done":
        folder = Path(job.get("dir", ""))
        first = _first_line(folder / "report.md") or _first_line(folder / "last.md")
        return f"Finished: {first}" if first else "Finished; the report is in the job folder"
    if state == "error":
        if job.get("exit") is not None:
            return f"Stopped with exit code {job['exit']}"
        return "Its terminal is gone without an exit code; the job folder keeps what it wrote"
    return None


def pane_places(lanes_payload: Any) -> dict[str, dict[str, str | None]]:
    """Terminal address -> {project, lane} from the lanes join (GET /api/lanes' payload): a terminal in a lane's
    space (pinned, or named like the project) gets that lane and its project; a terminal in a space no lane owns
    gets none. Terminals the join does not list are left out (their place is unknown)."""
    places: dict[str, dict[str, str | None]] = {}
    if not isinstance(lanes_payload, dict):
        return places
    rows = lanes_payload.get("lanes")
    for row in rows if isinstance(rows, list) else []:
        if not isinstance(row, dict):
            continue
        for terminal in row.get("terminals") or []:
            address = terminal.get("address") if isinstance(terminal, dict) else None
            if isinstance(address, str) and address and address not in places:
                places[address] = {"project": row.get("project") or None, "lane": row.get("lane") or None}
    unmatched = lanes_payload.get("spaces_unmatched")
    for space in unmatched if isinstance(unmatched, list) else []:
        for terminal in (space.get("terminals") if isinstance(space, dict) else None) or []:
            address = terminal.get("address") if isinstance(terminal, dict) else None
            if isinstance(address, str) and address:
                places.setdefault(address, {"project": None, "lane": None})
    return places


def room_for(rooms: list[dict[str, Any]], project: str | None) -> str | None:
    """The room whose `projects` list holds the project (any case), first in the roster's order; else None."""
    if not project:
        return None
    key = str(project).casefold()
    for room in rooms:
        if isinstance(room, dict) and any(str(p).casefold() == key for p in room.get("projects") or []):
            return room.get("id")
    return None


def _chief(staff: list[dict[str, Any]]) -> str | None:
    """The Chief of Staff's slug: the chief-of-staff seat's holder, else whoever runs the orchestrator profile."""
    seat = next((p for p in staff if p.get("seat") == CHIEF_SEAT), None)
    if seat is None:
        seat = next((p for p in staff if p.get("agent_kind") == "profile" and p.get("agent_file") == CHIEF_PROFILE), None)
    return seat["slug"] if seat else None


def _where(space: str | None, tab: str | None) -> str:
    return f"{space} / {tab or 'main'}" if space else "Herdr"


def _chat_conversation(run: dict[str, Any]) -> dict[str, Any]:
    return {"kind": "chat", "label": "Console chat", "state": "blocked" if run.get("status") == "waiting_for_approval" else "working",
            "activity": run.get("current") or None, "blocked_kind": None, "terminal": None, "run_id": run.get("run_id"),
            "session_id": run.get("session_id"), "project": None, "room": None, "space": None, "tab": None}


def _pane_conversation(visitor: dict[str, Any]) -> dict[str, Any]:
    return {"kind": "herdr", "label": f"Hermes in {_where(visitor['space'], visitor['tab'])}", "state": visitor["state"],
            "activity": visitor["activity"], "blocked_kind": visitor["blocked_kind"], "terminal": visitor["terminal"], "run_id": None,
            "session_id": None, "project": visitor["project"], "room": visitor["room"], "space": visitor["space"], "tab": visitor["tab"]}


def _chief_desk(conversations: list[dict[str, Any]], busy: bool) -> tuple[str, str | None, dict[str, Any] | None] | None:
    """(status, activity, approval) from her conversations: one waiting on the CEO needs him, else one at work keeps
    her busy (the first in order: chat runs, then panes); the old busy flag still means at work. None: at rest."""
    waiting = next((c for c in conversations if c["state"] == "blocked"), None)
    if waiting is not None:
        if waiting["kind"] == "chat":
            return "blocked", "Waiting for your OK in the Console chat", None
        approval = None
        if waiting["blocked_kind"]:
            approval = {"terminal": waiting["terminal"], "kind": waiting["blocked_kind"], "description": waiting["activity"], "command": None}
        return "blocked", waiting["activity"] or f"Waiting for you in {_where(waiting['space'], waiting['tab'])}", approval
    working = next((c for c in conversations if c["state"] == "working"), None)
    if working is not None:
        if working["kind"] == "chat":
            return "working", working["activity"] or "Turning the CEO's words into work", None
        return "working", working["activity"] or f"Working in {_where(working['space'], working['tab'])}", None
    if busy:
        return "working", "Turning the CEO's words into work", None
    return None


def _visitor(row: dict[str, Any], job: dict[str, Any] | None, places: dict[str, dict[str, Any]], rooms: list[dict[str, Any]],
             chief: str | None) -> dict[str, Any]:
    """A live agent no staff job explains: who started it, and where it belongs."""
    app = row.get("program") or row.get("kind") or None
    if job is not None:
        started_by, project = "chief_of_staff", job.get("project") or None
    else:
        started_by = "agent" if row.get("parent") else "you"
        project = (places.get(row["id"]) or {}).get("project")
    space, tab = row.get("workspace") or None, (row.get("tab") or None) if row.get("workspace") else None
    where = f" in {row['workspace']} / {row.get('tab') or 'main'}" if row.get("workspace") else ""
    conversation = started_by == "you" and app == HERMES and chief is not None
    return {"id": row["id"], "source": "herdr", "label": f"{row.get('program') or row.get('kind') or row.get('name') or 'agent'}{where}",
            "state": row.get("state") or "unknown", "activity": row.get("activity"), "blocked_kind": row.get("blocked_kind"),
            "terminal": row["id"], "app": app, "started_by": started_by, "project": project, "room": room_for(rooms, project),
            "space": space, "tab": tab, "conversation_of": chief if conversation else None}


def _events(ledger: list[dict[str, Any]], staff_jobs: list[dict[str, Any]], names: dict[str, str], limit: int = 20) -> list[dict[str, Any]]:
    co = company()
    events: list[tuple[float, dict[str, Any]]] = []
    for e in ledger:
        kind, name = e.get("event"), e.get("name") or names.get(str(e.get("slug")), e.get("slug") or "Someone")
        if kind == "renamed":
            text = f"The company was renamed from {e.get('old_name') or 'its old name'} to {e.get('new_name') or 'a new name'}"
            events.append((co.parse_iso(e.get("at")) or 0.0, {"at": e.get("at"), "text": text, "slug": None}))
            continue
        if kind == "reviewed":
            template = VERDICT_TEXT.get(str(e.get("verdict")))
        else:
            template = EVENT_TEXT.get(str(kind))
        if not template:
            continue
        text = template.format(name=name, reason=e.get("reason") or "no reason given", title=e.get("title") or "staff")
        events.append((co.parse_iso(e.get("at")) or 0.0, {"at": e.get("at"), "text": text, "slug": e.get("slug")}))
    for job in staff_jobs:
        name = names.get(str(job.get("employee")), str(job.get("employee")))
        where = job.get("project") or "a job"
        if job.get("started_at"):
            events.append((co.parse_iso(job["started_at"]) or 0.0,
                           {"at": job["started_at"], "text": f"{name} started a job on {where}", "slug": job.get("employee")}))
        if job.get("exit") is not None and job.get("finished_at"):
            text = f"{name} finished a job on {where}" if job["exit"] == 0 else f"{name}'s job on {where} stopped with an error"
            events.append((co.parse_iso(job["finished_at"]) or 0.0, {"at": job["finished_at"], "text": text, "slug": job.get("employee")}))
    events.sort(key=lambda pair: pair[0], reverse=True)
    return [e for _ts, e in events[:limit]]


def build_office(company_dir: Path, dispatch_dir: Path, agents: dict[str, Any], *, orchestrator_busy: bool = False,
                 chat_runs: list[dict[str, Any]] | None = None, places: dict[str, dict[str, Any]] | None = None,
                 now: float | None = None) -> dict[str, Any]:
    """The Office document. `chat_runs` = the Console's chat runs (chat_runs.py summaries; the active ones are her
    Console chats); `places` = `pane_places(<the lanes join>)`, where each Herdr pane belongs."""
    co = company()
    now = time.time() if now is None else now
    generated = _iso(now)
    try:
        org = co.load_org(company_dir)
    except co.Problem as exc:
        return _empty(generated, f"The company roster could not be read: {exc.message}", can_start=False)
    if org is None:
        return _empty(generated, SETUP_HINT, can_start=True)
    places = places or {}
    rules = {"judge_after": int(org["rules"].get("judge_after", 10)), "done_hours": float(org["rules"].get("done_hours", 12))}
    jobs = co.list_jobs(dispatch_dir)
    ledger = co.read_ledger(company_dir)
    verdicts = co.reviews_by_job(ledger)
    rows = _herdr_rows(agents)
    by_name = {str(r.get("name")): r for r in rows if r.get("name")}
    by_id = {str(r["id"]): r for r in rows}
    roster = co.roster(org)
    rooms_in = [r for r in org["rooms"] if isinstance(r, dict)]
    chief = _chief(roster["staff"])

    # every job's terminal: by its name (a background terminal), else, for a Herdr tab, by the tab's terminal
    job_rows: dict[str, dict[str, Any]] = {}
    job_of_terminal: dict[str, dict[str, Any]] = {}
    for job in jobs:
        row = by_name.get(str(job["name"]))
        if row is None and isinstance(job.get("tab"), dict) and job.get("address"):
            row = by_id.get(str(job["address"]))
        if row is not None:
            job_rows[job["name"]] = row
            job_of_terminal[str(row["id"])] = job
    staff_jobs = [j for j in jobs if j.get("employee")]
    job_by_name = {str(j["name"]): j for j in jobs}

    visitors = []
    for r in rows:
        job = job_of_terminal.get(str(r["id"])) or job_by_name.get(str(r.get("name")))
        if (job is not None and job.get("employee")) or r.get("role", "agent") != "agent" or _live(r) is None:
            continue
        visitors.append(_visitor(r, job, places, rooms_in, chief))
    conversations = [_chat_conversation(run) for run in chat_runs or []
                     if isinstance(run, dict) and (run.get("status") in CHAT_ACTIVE)]
    conversations += [_pane_conversation(v) for v in visitors if v["conversation_of"]]

    staff: list[dict[str, Any]] = []
    for person in roster["staff"]:
        slug = person["slug"]
        mine = [j for j in staff_jobs if j.get("employee") == slug]
        job = _open_job(mine, verdicts, job_rows, rules["done_hours"], now)
        view, live, activity, approval = None, None, None, None
        if job is not None:
            view, live = _job_view(job, job_rows, now)
            activity = _activity(job, view, live)
            if view["state"] == "blocked" and live is not None and live.get("blocked_kind"):
                approval = {"terminal": live["id"], "kind": live["blocked_kind"],
                            "description": live.get("activity") or live.get("status"), "command": None}
        status = view["state"] if view is not None else "idle"
        is_chief = slug == chief
        if view is None and (is_chief or (person.get("agent_kind") == "profile" and orchestrator_busy)):
            desk = _chief_desk(conversations if is_chief else [], orchestrator_busy)
            if desk is not None:
                status, activity, approval = desk
        if person.get("status") == "paused":
            status, activity = "paused", activity or "Paused by the CEO"
        card = co.scorecard(slug, jobs, ledger, rules["judge_after"])
        if view is not None and view["state"] == "blocked" and job is not None and not job.get("blocked_seen"):
            card["blocked"] += 1  # stuck right now counts, before dispatch.py has noticed it
            card["blocked_rate"] = round(card["blocked"] / card["jobs_started"], 2) if card["jobs_started"] else None
        staff.append({**person, "status": status, "activity": activity, "job": view, "approval": approval, "scorecard": card,
                      "conversations": conversations if is_chief else []})
    holders = {s["seat"]: s["slug"] for s in staff}
    rooms = [{"id": r.get("id"), "name": r.get("name"), "kind": r.get("kind"), "description": r.get("description") or "",
              "head": holders.get(r.get("head_seat") or ""), "head_seat": r.get("head_seat"),
              "projects": list(r.get("projects") or []), "serves_all": bool(r.get("serves_all"))} for r in rooms_in]
    alumni = [{"slug": a.get("slug"), "name": a.get("name"), "title": a.get("title"), "seat": a.get("seat"),
               "agent_file": a.get("agent"), "left_at": a.get("left_at"), "reason": a.get("reason"),
               "rehired_at": a.get("rehired_at")} for a in org["alumni"] if isinstance(a, dict)]
    names = {s["slug"]: s["name"] for s in staff} | {a["slug"]: a["name"] for a in alumni if a.get("slug")}
    return {"configured": True, "generated_at": generated, "setup_hint": None, "company": org.get("company"), "rules": rules,
            "rooms": rooms, "staff": staff, "vacancies": roster["vacancies"], "alumni": alumni, "visitors": visitors,
            "events": _events(ledger, staff_jobs, names), "chief_of_staff": chief}


# --------------------------------------------------------------------------- action side

Runner = Callable[[list[str], float, dict[str, str]], "subprocess.CompletedProcess[str]"]


class StaffRequest(BaseModel):
    reason: str | None = None
    stop_live: bool = False
    note: str | None = None


class ReviewRequest(BaseModel):
    verdict: str | None = None
    note: str | None = None


def run_company_script(args: list[str], timeout: float, env: dict[str, str]) -> "subprocess.CompletedProcess[str]":
    """``scripts/company.py <args>`` with this interpreter (stdlib only), output captured."""
    return subprocess.run([sys.executable, str(SCRIPT), *args], capture_output=True, text=True, timeout=timeout,
                          stdin=subprocess.DEVNULL, check=False, env=env)


def get_runner() -> Runner:
    return run_company_script


def run_lanes_script(args: list[str], timeout: float, env: dict[str, str]) -> "subprocess.CompletedProcess[str]":
    """``scripts/lanes.py <args>`` with this interpreter (stdlib only), output captured."""
    return subprocess.run([sys.executable, str(LANES_SCRIPT), *args], capture_output=True, text=True, timeout=timeout,
                          stdin=subprocess.DEVNULL, check=False, env=env)


def get_lanes_runner() -> Runner:
    """Dependency: how "Show in Herdr" runs lanes.py (tests override it)."""
    return run_lanes_script


def _answer(slug: str | None, action: str, message: str, reason: str, status: int) -> JSONResponse:
    return JSONResponse({"ok": False, "slug": slug, "action": action, "message": message, "error": message, "reason": reason},
                        status_code=status)


def _script_result(stdout: str) -> dict[str, Any] | None:
    for line in reversed([line for line in (stdout or "").splitlines() if line.strip()]):
        try:
            value = json.loads(line)
        except ValueError:
            continue
        return value if isinstance(value, dict) else None
    return None


async def _run(request: Request, args: list[str], slug: str | None, action: str, runner: Runner, *,
               force_action: bool = False) -> JSONResponse:
    settings = request.app.state.settings
    env = {**os.environ, "HEARTBEAT_COMPANY_DIR": str(settings.company_dir), "HEARTBEAT_DISPATCH_DIR": str(settings.dispatch_dir)}
    try:
        done = await run_in_threadpool(runner, args, TIMEOUT_S, env)
    except subprocess.TimeoutExpired:
        return _answer(slug, action, f"company.py did not finish within {TIMEOUT_S:g} s; check `company.py roster`", "timeout", 504)
    except OSError as exc:
        return _answer(slug, action, f"could not run company.py: {exc}", "script_error", 502)
    result = _script_result(done.stdout)
    if result is None:
        detail = (done.stderr or done.stdout or "").strip()[-300:] or "no output"
        return _answer(slug, action, f"company.py gave no result (exit {done.returncode}): {detail}", "script_error", 502)
    result.setdefault("slug", slug)
    if force_action:
        result["action"] = action  # the Office's own word for the button (company.py says init)
    result.setdefault("action", action)
    for key in ("ok", "message", "error", "reason"):
        result.setdefault(key, None)
    if not result.get("message"):
        result["message"] = result.get("error") or ("Done." if done.returncode == 0 else f"company.py stopped with exit code {done.returncode}.")
    return JSONResponse(result, status_code=STATUS_BY_EXIT.get(done.returncode, 502))


router = APIRouter()


class CompanyNameBody(BaseModel):
    name: Any = None


def business_name(raw: Any) -> str | None:
    """The name as company.py will keep it (spaces squeezed), or None when it is not 1 to 60 characters of text."""
    if not isinstance(raw, str) or any(unicodedata.category(ch) == "Cc" for ch in raw):
        return None
    name = " ".join(raw.split())
    return name if 0 < len(name) <= MAX_NAME else None


@router.post("/api/office/company")
async def start_company(request: Request, body: CompanyNameBody | None = None, runner: Runner = Depends(get_runner)) -> JSONResponse:
    """"Start my company": company.py init --name <name> (it refuses when a company exists)."""
    name = business_name((body or CompanyNameBody()).name)
    if name is None:
        return _answer(None, "start", NAME_HINT, "usage", 400)
    return await _run(request, ["init", f"--name={name}", "--json"], None, "start", runner, force_action=True)


@router.post("/api/office/company/rename")
async def rename_company(request: Request, body: CompanyNameBody | None = None, runner: Runner = Depends(get_runner)) -> JSONResponse:
    """"Rename": company.py rename --name <name>."""
    name = business_name((body or CompanyNameBody()).name)
    if name is None:
        return _answer(None, "rename", NAME_HINT, "usage", 400)
    return await _run(request, ["rename", f"--name={name}", "--json"], None, "rename", runner, force_action=True)


@router.post("/api/office/staff/{slug}/{action}")
async def staff_action(slug: str, action: str, request: Request, body: StaffRequest | None = None,
                       runner: Runner = Depends(get_runner)) -> JSONResponse:
    if action not in ACTIONS:
        return _answer(slug, action, f"there is no {action!r} button: use fire, pause or resume", "unknown", 404)
    if not SLUG_RE.match(slug):
        return _answer(slug, action, f"{slug!r} is not a staff name", "usage", 400)
    body = body or StaffRequest()
    if action == "fire":
        reason = " ".join((body.reason or "").split())
        if not reason or len(reason) > MAX_REASON:
            return _answer(slug, action, f"Say why, in 1 to {MAX_REASON} characters.", "usage", 400)
        args = ["fire", slug, f"--reason={reason}", *(["--stop-live"] if body.stop_live else []), "--json"]
    elif action == "pause":
        note = " ".join((body.note or "").split())[:MAX_REASON]
        args = ["pause", slug, *([f"--note={note}"] if note else []), "--json"]
    else:
        args = ["resume", slug, "--json"]
    return await _run(request, args, slug, action, runner)


def _show_answer(terminal: str, message: str, reason: str, status: int) -> JSONResponse:
    return JSONResponse({"ok": False, "terminal": terminal, "action": None, "message": message, "error": message, "reason": reason},
                        status_code=status)


# what the CEO reads when the helper behind "Show in Herdr" breaks (the details go to the Console's log)
SHOW_BROKEN = "Herdr could not be asked just now. Try again in a moment; if it keeps happening, restart the Console."


@router.post("/api/office/show/{terminal:path}")
async def show_in_herdr(terminal: str, request: Request, runner: Runner = Depends(get_lanes_runner)) -> JSONResponse:
    """"Show in Herdr": bring one terminal into view in the Herdr window (scripts/lanes.py focus). Only on a click."""
    if not TERMINAL_RE.match(terminal):
        return _show_answer(terminal, "That is not something Herdr can show.", "usage", 400)
    settings = request.app.state.settings
    env = dict(os.environ)
    if settings.herdr_app_bin:
        env["HERDR_APP_BIN"] = str(settings.herdr_app_bin)
    try:
        done = await run_in_threadpool(runner, ["focus", terminal, "--json"], LANES_TIMEOUT_S, env)
    except subprocess.TimeoutExpired:
        return _show_answer(terminal, f"Herdr did not answer within {LANES_TIMEOUT_S:g} seconds; look at the Herdr window.", "timeout", 504)
    except OSError as exc:
        logger.warning("office: could not run lanes.py focus %s: %s", terminal, exc)
        return _show_answer(terminal, SHOW_BROKEN, "script_error", 502)
    result = _script_result(done.stdout)
    if result is None:
        detail = (done.stderr or done.stdout or "").strip()[-300:] or "no output"
        logger.warning("office: lanes.py focus %s gave no result (exit %s): %s", terminal, done.returncode, detail)
        return _show_answer(terminal, SHOW_BROKEN, "script_error", 502)
    result.setdefault("terminal", terminal)
    for key in ("ok", "action", "message", "error", "reason"):
        result.setdefault(key, None)
    if not result.get("message"):
        result["message"] = result.get("error") or "Herdr did not say what happened."
    return JSONResponse(result, status_code=LANES_STATUS_BY_EXIT.get(done.returncode, 502))


@router.post("/api/office/jobs/{name}/review")
async def review_job(name: str, request: Request, body: ReviewRequest | None = None,
                     runner: Runner = Depends(get_runner)) -> JSONResponse:
    body = body or ReviewRequest()
    if not JOB_RE.match(name):
        return _answer(None, "review", f"{name!r} is not a job name", "usage", 400)
    if body.verdict not in VERDICTS:
        return _answer(None, "review", f"the verdict is one of {', '.join(VERDICTS)}", "usage", 400)
    note = " ".join((body.note or "").split())[:MAX_REASON]
    args = ["review", name, body.verdict, *([f"--note={note}"] if note else []), "--json"]
    return await _run(request, args, None, "review", runner)
