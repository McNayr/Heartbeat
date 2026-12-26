"""The Office view's data (GET /api/office) and the CEO's staff buttons.

Read side: `build_office` joins the company's roster and ledger (written only by scripts/company.py), the
dispatch job folders (a staff job's meta.json names its `employee`) and the live agents snapshot into one
document. It writes nothing.

Action side: POST /api/office/staff/{slug}/fire|pause|resume and POST /api/office/jobs/{name}/review run
`scripts/company.py ... --json` in a worker thread, the way approvals run approve.py. The script makes every
change; this module passes the request on and maps the script's exit code to a status.
"""

from __future__ import annotations

import importlib.util
import json
import os
import re
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path
from types import ModuleType
from typing import Any, Callable

from fastapi import APIRouter, Depends, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse
from pydantic import BaseModel

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "company.py"
TIMEOUT_S = 30.0
ACTIONS = ("fire", "pause", "resume")
VERDICTS = ("accept", "rework", "override")
SLUG_RE = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,46}[a-z0-9])?$")
JOB_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,31}$")
MAX_REASON = 500
STATUS_BY_EXIT = {0: 200, 2: 400, 3: 404, 4: 409}
GRACE_S = 30.0  # a one-shot job's terminal may not be listed yet in its first seconds
SETUP_HINT = (
    "No company yet. Ask Hermes to start one, or run `python3 scripts/company.py init --name \"Your Company\"` "
    "in the Console folder: it copies the example company (30 named staff) and gets everyone ready."
)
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


def _empty(generated: str, hint: str) -> dict[str, Any]:
    return {"configured": False, "generated_at": generated, "setup_hint": hint, "company": None,
            "rules": {"judge_after": 10, "done_hours": 12}, "rooms": [], "staff": [], "vacancies": [], "alumni": [],
            "visitors": [], "events": []}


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


def _events(ledger: list[dict[str, Any]], staff_jobs: list[dict[str, Any]], names: dict[str, str], limit: int = 20) -> list[dict[str, Any]]:
    co = company()
    events: list[tuple[float, dict[str, Any]]] = []
    for e in ledger:
        kind, name = e.get("event"), e.get("name") or names.get(str(e.get("slug")), e.get("slug") or "Someone")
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
                 now: float | None = None) -> dict[str, Any]:
    co = company()
    now = time.time() if now is None else now
    generated = _iso(now)
    try:
        org = co.load_org(company_dir)
    except co.Problem as exc:
        return _empty(generated, f"The company roster could not be read: {exc.message}")
    if org is None:
        return _empty(generated, SETUP_HINT)
    rules = {"judge_after": int(org["rules"].get("judge_after", 10)), "done_hours": float(org["rules"].get("done_hours", 12))}
    jobs = co.list_jobs(dispatch_dir)
    ledger = co.read_ledger(company_dir)
    verdicts = co.reviews_by_job(ledger)
    rows = _herdr_rows(agents)
    by_name = {str(r.get("name")): r for r in rows if r.get("name")}
    roster = co.roster(org)
    staff_jobs = [j for j in jobs if j.get("employee")]
    staff_job_names = {j["name"] for j in staff_jobs}
    staff: list[dict[str, Any]] = []
    for person in roster["staff"]:
        slug = person["slug"]
        mine = [j for j in staff_jobs if j.get("employee") == slug]
        job = _open_job(mine, verdicts, by_name, rules["done_hours"], now)
        view, live, activity, approval = None, None, None, None
        if job is not None:
            view, live = _job_view(job, by_name, now)
            activity = _activity(job, view, live)
            if view["state"] == "blocked" and live is not None and live.get("blocked_kind"):
                approval = {"terminal": live["id"], "kind": live["blocked_kind"],
                            "description": live.get("activity") or live.get("status"), "command": None}
        status = view["state"] if view is not None else "idle"
        if person.get("agent_kind") == "profile" and orchestrator_busy and view is None:
            status, activity = "working", "Turning the CEO's words into work"
        if person.get("status") == "paused":
            status, activity = "paused", activity or "Paused by the CEO"
        card = co.scorecard(slug, jobs, ledger, rules["judge_after"])
        if view is not None and view["state"] == "blocked" and job is not None and not job.get("blocked_seen"):
            card["blocked"] += 1  # stuck right now counts, before dispatch.py has noticed it
            card["blocked_rate"] = round(card["blocked"] / card["jobs_started"], 2) if card["jobs_started"] else None
        staff.append({**person, "status": status, "activity": activity, "job": view, "approval": approval, "scorecard": card})
    holders = {s["seat"]: s["slug"] for s in staff}
    rooms = [{"id": r.get("id"), "name": r.get("name"), "kind": r.get("kind"), "description": r.get("description") or "",
              "head": holders.get(r.get("head_seat") or ""), "head_seat": r.get("head_seat"),
              "projects": list(r.get("projects") or []), "serves_all": bool(r.get("serves_all"))} for r in org["rooms"]]
    alumni = [{"slug": a.get("slug"), "name": a.get("name"), "title": a.get("title"), "seat": a.get("seat"),
               "agent_file": a.get("agent"), "left_at": a.get("left_at"), "reason": a.get("reason"),
               "rehired_at": a.get("rehired_at")} for a in org["alumni"] if isinstance(a, dict)]
    visitors = []
    for r in rows:
        if str(r.get("name")) in staff_job_names or r.get("role", "agent") != "agent" or _live(r) is None:
            continue
        where = f" in {r['workspace']} / {r.get('tab') or 'main'}" if r.get("workspace") else ""
        visitors.append({"id": r["id"], "source": "herdr", "label": f"{r.get('program') or r.get('kind') or r.get('name') or 'agent'}{where}",
                         "state": r.get("state") or "unknown", "activity": r.get("activity"), "blocked_kind": r.get("blocked_kind"),
                         "terminal": r["id"]})
    names = {s["slug"]: s["name"] for s in staff} | {a["slug"]: a["name"] for a in alumni if a.get("slug")}
    return {"configured": True, "generated_at": generated, "setup_hint": None, "company": org.get("company"), "rules": rules,
            "rooms": rooms, "staff": staff, "vacancies": roster["vacancies"], "alumni": alumni, "visitors": visitors,
            "events": _events(ledger, staff_jobs, names)}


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


async def _run(request: Request, args: list[str], slug: str | None, action: str, runner: Runner) -> JSONResponse:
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
    result.setdefault("action", action)
    for key in ("ok", "message", "error", "reason"):
        result.setdefault(key, None)
    return JSONResponse(result, status_code=STATUS_BY_EXIT.get(done.returncode, 502))


router = APIRouter()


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
