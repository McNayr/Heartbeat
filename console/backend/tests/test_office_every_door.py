"""One company from every door: the Office reflects what runs in Herdr, whichever door the work came through.

* The Chief of Staff's Hermes panes in Herdr are her conversations, each placed in a room through the Lanes join
  (a pinned space, a space named like a project, or no project at all), and her desk is busy or waits for the CEO
  from those panes and from the Console's chat runs.
* Agent panes the CEO opened himself sit in their project's room marked "started by you" (else in the lobby).
* A staff job opened as a Herdr tab is still that person's job (found by its terminal).
* "Show in Herdr" runs scripts/lanes.py focus on a click.

Everything is scratch data (Acme Repairs); nothing reaches the operator's company, terminals or Herdr window.
"""

from __future__ import annotations

import dataclasses
import json
import subprocess
import time
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from heartbeat_console import lanes, office
from heartbeat_console.app import create_app
from heartbeat_console.config import Settings
from heartbeat_console.sources.registry import build_sources

from .fixtures_hermes import hermes_home  # noqa: F401 (fixture)
from .test_api import settings  # noqa: F401 (fixture)

NOW = time.time()
CHIEF = "avery-fenwick"

ORG = {
    "schema": 1,
    "company": {"name": "Acme Repairs", "ceo": "You", "motto": "Loyal to Acme Repairs and its CEO."},
    "rules": {"judge_after": 10, "done_hours": 12},
    "rooms": [
        {"id": "ceo", "name": "Office of the CEO", "kind": "office", "head_seat": "chief-of-staff", "projects": [], "serves_all": True},
        {"id": "workshop", "name": "Workshop", "kind": "department", "head_seat": None, "projects": ["bike-shop", "repair-site"]},
        {"id": "front-desk", "name": "Front Desk", "kind": "department", "head_seat": None, "projects": ["Booking-App"]},
    ],
    "seats": [
        {"id": "chief-of-staff", "title": "Chief of Staff", "tier": "management", "room": "ceo", "reports_to": None,
         "holder": {"slug": CHIEF, "name": "Avery Fenwick", "kind": "profile", "agent": "orchestrator", "status": "active"}},
        {"id": "mechanic", "title": "Mechanic", "tier": "employee", "room": "workshop", "reports_to": None,
         "holder": {"slug": "robin-vale", "name": "Robin Vale", "kind": "catalog", "agent": "mechanic", "status": "active"}},
    ],
    "alumni": [],
}

PROJECTS = [
    {"slug": "bike-shop", "name": "Bike Shop", "priority": 1, "status": "active", "home": "/srv/acme/bike-shop"},
    {"slug": "repair-site", "name": "Repair Site", "priority": 2, "status": "active", "home": "/srv/acme/repair-site"},
    {"slug": "booking-app", "name": "Booking App", "priority": 3, "status": "active", "home": "/srv/acme/booking-app"},
]


def lane_term(address: str, app: str | None, state: str | None, tab: str = "1") -> dict:
    return {"address": address, "tab": tab, "tab_id": f"tb-{address}", "app": app, "state": state, "name": None,
            "activity": None, "last_active_at": None}


# Herdr's window: "Shop Floor" matches no project by name but is pinned to bike-shop; "Booking App" is named like a
# project; "Scratch" is nobody's.
SPACES: list[dict[str, Any]] = [
    {"id": "sp-floor", "name": "Shop Floor", "tabs": [{"id": "tb-1", "name": "1", "terminals": [lane_term("t1", "hermes", "working")]}]},
    {"id": "sp-booking", "name": "Booking App", "tabs": [{"id": "tb-2", "name": "1", "terminals": [
        lane_term("t2", "hermes", "blocked"), lane_term("t3", "claude", "working")]}]},
    {"id": "sp-scratch", "name": "Scratch", "tabs": [{"id": "tb-3", "name": "1", "terminals": [
        lane_term("t4", "hermes", "idle"), lane_term("t5", "codex", "idle")]}]},
]
PINS: dict[str, dict[str, Any]] = {"bike-shop": {"space_id": "sp-floor", "space_name": "Shop Floor", "pinned_at": "2026-12-26T10:00:00Z"}}


def lanes_payload(pins: dict | None = None) -> dict:
    return lanes.build_lanes(lanes.LaneInputs(projects=PROJECTS, spaces=json.loads(json.dumps(SPACES)), pins=PINS if pins is None else pins))


def row(rid: str, program: str, state: str, workspace: str, tab: str = "1", *, activity: str | None = None,
        blocked_kind: str | None = None, name: str | None = None, parent: str | None = None, lifecycle: str = "live") -> dict:
    """A Herdr source row (GET /api/agents' herdr agents), as sources/herdr.py maps an hc terminal."""
    where = f"{workspace} / {tab}" if workspace else None
    return {"id": rid, "name": name or where or rid, "kind": program, "state": state, "workspace": workspace, "tab": tab if workspace else "",
            "pane": rid, "cwd": "/srv/acme", "last_output": [], "role": "agent", "backend": "hc", "program": program,
            "status": state, "activity": activity, "blocked_kind": blocked_kind, "lifecycle": lifecycle, "where": where,
            "parent": parent, "children": [], "started_at": "2026-12-26T09:00:00-04:00", "last_active_at": None}


def snapshot(*rows: dict) -> dict:
    return {"herdr": {"available": True, "agents": list(rows)}, "hermes": {"available": True, "sessions": []},
            "claude_code": {"available": True, "sessions": []}, "codex": {"available": True, "sessions": []}}


PANES = (
    row("t1", "hermes", "idle", "Shop Floor"),
    row("t2", "hermes", "idle", "Booking App"),
    row("t3", "claude", "working", "Booking App", activity="Editing prices.json"),
    row("t4", "hermes", "idle", "Scratch"),
    row("t5", "codex", "idle", "Scratch"),
)


@pytest.fixture
def world(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict[str, Path]:
    cdir, jobs, cat = tmp_path / "company", tmp_path / "jobs", tmp_path / "catalog"
    for d in (cdir, jobs, cat):
        d.mkdir()
    (cdir / "org.json").write_text(json.dumps(ORG), encoding="utf-8")
    monkeypatch.setenv("HEARTBEAT_AGENT_CATALOG", str(cat))
    monkeypatch.setenv("HEARTBEAT_COMPANY_DIR", str(tmp_path / "not-this-one"))  # the backend passes its own folder
    return {"company": cdir, "jobs": jobs}


def build(world: dict[str, Path], *rows: dict, runs: list[dict] | None = None, busy: bool = False, places: dict | None = None) -> dict:
    return office.build_office(world["company"], world["jobs"], snapshot(*rows), orchestrator_busy=busy, chat_runs=runs,
                               places=office.pane_places(lanes_payload()) if places is None else places, now=NOW)


def person(view: dict, slug: str) -> dict:
    return next(s for s in view["staff"] if s["slug"] == slug)


def chat_run(status: str = "running", current: str | None = "terminal: npm test") -> dict:
    return {"run_id": "run_7f3a", "session_id": "console-20261226-acme", "status": status, "active": True,
            "message": "Check the booking site", "started_at": NOW - 30, "ended_at": None, "current": current,
            "step_count": 2, "error": None}


# --------------------------------------------------------------------------- pane to room


def test_a_pane_takes_its_project_from_the_lanes_join_pinned_named_or_none():
    places = office.pane_places(lanes_payload())
    assert places["t1"] == {"project": "bike-shop", "lane": "bike-shop"}  # the pin wins: "Shop Floor" names no project
    assert places["t2"] == places["t3"] == {"project": "booking-app", "lane": "booking-app"}  # named like the project
    assert places["t4"] == places["t5"] == {"project": None, "lane": None}  # a space nobody claims
    assert office.pane_places(lanes_payload(pins={}))["t1"] == {"project": None, "lane": None}  # unpinned: unknown
    assert office.pane_places({"lanes": "broken"}) == {}


def test_a_project_is_in_the_room_whose_project_list_holds_it():
    assert office.room_for(ORG["rooms"], "bike-shop") == "workshop"
    assert office.room_for(ORG["rooms"], "booking-app") == "front-desk"  # case does not matter
    assert office.room_for(ORG["rooms"], "nobodys-project") is None
    assert office.room_for(ORG["rooms"], None) is None


# --------------------------------------------------------------------------- the Chief of Staff's conversations


def test_her_hermes_panes_are_her_conversations_with_their_project_room_space_and_tab(world: dict[str, Path]):
    view = build(world, *PANES)
    assert view["chief_of_staff"] == CHIEF
    avery = person(view, CHIEF)
    got = [(c["kind"], c["terminal"], c["project"], c["room"], c["space"], c["tab"], c["state"]) for c in avery["conversations"]]
    assert got == [
        ("herdr", "t1", "bike-shop", "workshop", "Shop Floor", "1", "idle"),
        ("herdr", "t2", "booking-app", "front-desk", "Booking App", "1", "idle"),
        ("herdr", "t4", None, None, "Scratch", "1", "idle"),
    ]
    assert avery["conversations"][0]["label"] == "Hermes in Shop Floor / 1"
    assert person(view, "robin-vale")["conversations"] == []
    assert avery["status"] == "idle" and avery["job"] is None


def test_her_desk_is_busy_while_any_hermes_pane_works(world: dict[str, Path]):
    working = row("t1", "hermes", "working", "Shop Floor", activity="Reading the price list")
    avery = person(build(world, working, *PANES[1:]), CHIEF)
    assert avery["status"] == "working" and avery["activity"] == "Reading the price list"
    quiet = row("t1", "hermes", "working", "Shop Floor")
    assert person(build(world, quiet), CHIEF)["activity"] == "Working in Shop Floor / 1"


def test_her_desk_needs_you_while_a_hermes_pane_waits_on_you(world: dict[str, Path]):
    waiting = row("t2", "hermes", "blocked", "Booking App", activity="Run git push?", blocked_kind="permission")
    working = row("t1", "hermes", "working", "Shop Floor")
    avery = person(build(world, working, waiting), CHIEF)
    assert avery["status"] == "blocked" and avery["activity"] == "Run git push?"
    assert avery["approval"] == {"terminal": "t2", "kind": "permission", "description": "Run git push?", "command": None}
    unsaid = row("t2", "hermes", "blocked", "Booking App")
    avery = person(build(world, unsaid), CHIEF)
    assert avery["status"] == "blocked" and avery["approval"] is None and avery["activity"] == "Waiting for you in Booking App / 1"


def test_a_console_chat_run_is_a_conversation_and_keeps_her_busy(world: dict[str, Path]):
    avery = person(build(world, runs=[chat_run()]), CHIEF)
    assert avery["status"] == "working" and avery["activity"] == "terminal: npm test"
    [chat] = avery["conversations"]
    assert chat["kind"] == "chat" and chat["label"] == "Console chat" and chat["state"] == "working"
    assert chat["terminal"] is None and chat["run_id"] == "run_7f3a" and chat["session_id"] == "console-20261226-acme"
    assert person(build(world, runs=[chat_run(current=None)]), CHIEF)["activity"] == "Turning the CEO's words into work"


def test_a_chat_run_waiting_for_his_approval_means_she_needs_you(world: dict[str, Path]):
    avery = person(build(world, *PANES, runs=[chat_run("waiting_for_approval")]), CHIEF)
    assert avery["status"] == "blocked" and avery["approval"] is None
    assert avery["activity"] == "Waiting for your OK in the Console chat"
    assert avery["conversations"][0]["kind"] == "chat" and avery["conversations"][0]["state"] == "blocked"


def test_the_old_busy_flag_still_puts_her_to_work_and_paused_still_wins(world: dict[str, Path]):
    assert person(build(world, busy=True), CHIEF)["status"] == "working"
    org = json.loads(json.dumps(ORG))
    org["seats"][0]["holder"]["status"] = "paused"
    (world["company"] / "org.json").write_text(json.dumps(org), encoding="utf-8")
    avery = person(build(world, row("t1", "hermes", "working", "Shop Floor")), CHIEF)
    assert avery["status"] == "paused" and len(avery["conversations"]) == 1


def test_the_chief_is_the_chief_of_staff_seat_else_the_orchestrator_profile(world: dict[str, Path]):
    org = json.loads(json.dumps(ORG))
    org["seats"][0]["id"] = "right-hand"
    org["rooms"][0]["head_seat"] = "right-hand"
    (world["company"] / "org.json").write_text(json.dumps(org), encoding="utf-8")
    assert build(world)["chief_of_staff"] == CHIEF
    org["seats"][0]["holder"] = None
    (world["company"] / "org.json").write_text(json.dumps(org), encoding="utf-8")
    view = build(world, *PANES)
    assert view["chief_of_staff"] is None
    assert [v["conversation_of"] for v in view["visitors"] if v["app"] == "hermes"] == [None, None, None]


# --------------------------------------------------------------------------- panes he started himself


def test_agent_panes_he_started_sit_in_their_projects_room_marked_started_by_you(world: dict[str, Path]):
    view = build(world, *PANES)
    by_id = {v["id"]: v for v in view["visitors"]}
    claude = by_id["t3"]
    assert claude["started_by"] == "you" and claude["app"] == "claude" and claude["state"] == "working"
    assert claude["project"] == "booking-app" and claude["room"] == "front-desk"
    assert claude["space"] == "Booking App" and claude["tab"] == "1" and claude["conversation_of"] is None
    codex = by_id["t5"]
    assert codex["started_by"] == "you" and codex["project"] is None and codex["room"] is None  # unknown project: the lobby
    # the old fields keep their meaning: every live agent no staff job explains, Hermes panes included
    assert claude["label"] == "claude in Booking App / 1" and claude["source"] == "herdr" and claude["terminal"] == "t3"
    assert sorted(by_id) == ["t1", "t2", "t3", "t4", "t5"]
    assert {v["id"]: v["conversation_of"] for v in view["visitors"] if v["conversation_of"]} == {"t1": CHIEF, "t2": CHIEF, "t4": CHIEF}


def test_panes_started_by_a_job_or_by_another_agent_are_not_started_by_you(world: dict[str, Path]):
    job_dir = world["jobs"] / "codex-review-1a2b"
    job_dir.mkdir()
    (job_dir / "meta.json").write_text(json.dumps({"name": "codex-review-1a2b", "runtime": "codex", "mode": "ask", "project": "bike-shop",
                                                   "started_at": "2026-12-26T09:00:00-04:00", "employee": None}), encoding="utf-8")
    view = build(world,
                 row("t6", "codex", "working", "", name="codex-review-1a2b"),
                 row("t7", "hermes", "working", "Booking App", parent="t2"),
                 row("t8", "claude", "done", "Scratch", lifecycle="finished"))
    by_id = {v["id"]: v for v in view["visitors"]}
    assert by_id["t6"]["started_by"] == "chief_of_staff" and by_id["t6"]["project"] == "bike-shop" and by_id["t6"]["room"] == "workshop"
    assert by_id["t7"]["started_by"] == "agent" and by_id["t7"]["conversation_of"] is None  # a helper, not a conversation
    assert "t8" not in by_id
    assert person(view, CHIEF)["conversations"] == []


# --------------------------------------------------------------------------- staff jobs opened as Herdr tabs


def test_a_staff_job_opened_as_a_herdr_tab_is_still_that_persons_job(world: dict[str, Path]):
    job_dir = world["jobs"] / "claude-bike-shop-77d1"
    job_dir.mkdir()
    started = time.strftime("%Y-%m-%dT%H:%M:%S%z", time.localtime(NOW - 120))
    meta = {"name": "claude-bike-shop-77d1", "runtime": "claude", "mode": "edit", "cwd": "/srv/acme/bike-shop", "project": "bike-shop",
            "lane": None, "address": "t9", "started_at": started[:-2] + ":" + started[-2:], "closed_at": None, "employee": "robin-vale",
            "task": "Oil the chain", "tab": {"space_id": "sp-floor", "space_name": "Shop Floor", "tab_id": "tb-9", "name": "Robin · Oil the chain",
                                           "placement": "project_space"}}
    (job_dir / "meta.json").write_text(json.dumps(meta), encoding="utf-8")
    tab_row = row("t9", "claude", "working", "Shop Floor", "Robin · Oil the chain", activity="Checking the chain")
    view = build(world, tab_row)
    robin = person(view, "robin-vale")
    assert robin["status"] == "working" and robin["activity"] == "Checking the chain"
    assert robin["job"]["terminal"] == "t9" and robin["job"]["name"] == "claude-bike-shop-77d1"
    assert view["visitors"] == []


# --------------------------------------------------------------------------- the routes


class FakeRunner:
    """Stands in for running scripts/lanes.py: records (args, timeout, env), answers a CompletedProcess."""

    def __init__(self, code: int = 0, payload: dict | None = None, *, raises: BaseException | None = None,
                 done: subprocess.CompletedProcess | None = None) -> None:
        self.code, self.raises, self.done = code, raises, done
        self.payload = payload if payload is not None else {
            "ok": code == 0, "lane": None, "project": None, "action": "shown", "space_id": "sp-floor", "tab_id": "tb-1", "terminal": "t1",
            "sent": None, "message": "Showed Shop Floor / 1 in Herdr.", "dry_run": False, "argv": None, "error": None, "reason": None,
            "candidates": []}
        self.calls: list[tuple[list[str], float, dict]] = []

    def __call__(self, args: list[str], timeout: float, env: dict) -> subprocess.CompletedProcess:
        self.calls.append((args, timeout, env))
        if self.raises:
            raise self.raises
        if self.done is not None:
            return self.done
        return subprocess.CompletedProcess(args, self.code, stdout=json.dumps(self.payload) + "\n", stderr="")


def herdr_app_ls_text() -> str:
    """`herdr-app ls` as the window prints it, for SPACES."""
    return json.dumps({"spaces": [
        {"id": s["id"], "name": s["name"], "tabs": [
            {"id": t["id"], "name": t["name"], "terminals": [{"terminal": x["address"], "app": x["app"], "status": x["state"], "name": None}
                                                         for x in t["terminals"]]}
            for t in s["tabs"]]}
        for s in SPACES]})


@pytest.fixture
def app_settings(settings: Settings, world: dict[str, Path], tmp_path: Path) -> Settings:  # noqa: F811 (fixture)
    pins = tmp_path / "lanes.json"
    pins.write_text(json.dumps({"version": 1, "pins": PINS}), encoding="utf-8")
    return dataclasses.replace(settings, company_dir=world["company"], dispatch_dir=world["jobs"], lanes_file=pins,
                               herdr_app_bin=tmp_path / "no-herdr-app-here")


def office_client(app_settings: Settings, *, rows: tuple = PANES, runs: list[dict] | None = None, runner: FakeRunner | None = None) -> TestClient:
    sources = build_sources(app_settings)
    sources.heartbeat.portfolio = lambda: {"projects": PROJECTS}  # type: ignore[method-assign]
    sources.herdr.agents = lambda limit=50: {"available": True, "agents": list(rows)}  # type: ignore[method-assign]
    app = create_app(app_settings, sources=sources, herdr_app_ls=herdr_app_ls_text)
    app.state.chat_runs.list = lambda active_only=False: list(runs or [])  # type: ignore[method-assign]
    if runner is not None:
        app.dependency_overrides[office.get_lanes_runner] = lambda: runner
    return TestClient(app)


def test_get_office_places_her_hermes_panes_through_the_lanes_join(app_settings: Settings):
    with office_client(app_settings, runs=[chat_run()]) as c:
        body = c.get("/api/office").json()
    avery = person(body, CHIEF)
    assert [(x["kind"], x["terminal"], x["room"]) for x in avery["conversations"]] == [
        ("chat", None, None), ("herdr", "t1", "workshop"), ("herdr", "t2", "front-desk"), ("herdr", "t4", None)]
    assert avery["status"] == "working"
    assert {v["id"]: v["room"] for v in body["visitors"] if v["started_by"] == "you" and not v["conversation_of"]} == {"t3": "front-desk", "t5": None}


def test_show_in_herdr_runs_lanes_focus_for_that_terminal(app_settings: Settings):
    runner = FakeRunner()
    with office_client(app_settings, runner=runner) as c:
        res = c.post("/api/office/show/t1")
    assert res.status_code == 200, res.json()
    assert res.json()["ok"] is True and res.json()["message"] == "Showed Shop Floor / 1 in Herdr." and res.json()["action"] == "shown"
    [(args, timeout, env)] = runner.calls
    assert args == ["focus", "t1", "--json"] and timeout == office.LANES_TIMEOUT_S
    assert env["HERDR_APP_BIN"] == str(app_settings.herdr_app_bin)


@pytest.mark.parametrize("code, status", [(2, 404), (5, 503), (64, 400), (1, 502), (9, 502)])
def test_show_in_herdr_maps_the_scripts_answer_to_a_status(app_settings: Settings, code: int, status: int):
    payload = {"ok": False, "terminal": "t1", "action": None, "message": "Herdr does not show t1 any more", "error": "Herdr does not show t1 any more",
               "reason": "not_found"}
    with office_client(app_settings, runner=FakeRunner(code, payload)) as c:
        res = c.post("/api/office/show/t1")
    assert res.status_code == status and res.json()["ok"] is False and res.json()["message"]


@pytest.mark.parametrize("terminal", ["t1;ls", "a" * 70, "t%201"])
def test_show_in_herdr_refuses_what_is_not_a_terminal_and_runs_nothing(app_settings: Settings, terminal: str):
    runner = FakeRunner()
    with office_client(app_settings, runner=runner) as c:
        res = c.post(f"/api/office/show/{terminal}")
    assert res.status_code == 400 and res.json()["reason"] == "usage"
    assert runner.calls == []


def test_show_in_herdr_reports_a_timeout_or_a_broken_script(app_settings: Settings):
    with office_client(app_settings, runner=FakeRunner(raises=subprocess.TimeoutExpired(["lanes.py"], 20))) as c:
        assert c.post("/api/office/show/t1").status_code == 504
    with office_client(app_settings, runner=FakeRunner(raises=OSError("no python"))) as c:
        assert c.post("/api/office/show/t1").status_code == 502


def test_a_broken_helper_is_said_in_plain_words_without_script_names(app_settings: Settings):
    """What the CEO reads when the helper behind "Show in Herdr" crashes: no file names, no exit codes."""
    broken = subprocess.CompletedProcess(["lanes.py"], 1, stdout="", stderr="Traceback (most recent call last):\n  boom")
    with office_client(app_settings, runner=FakeRunner(done=broken)) as c:
        res = c.post("/api/office/show/t1")
    assert res.status_code == 502
    message = res.json()["message"]
    assert message == "Herdr could not be asked just now. Try again in a moment; if it keeps happening, restart the Console."
    assert "lanes.py" not in message and "exit" not in message
