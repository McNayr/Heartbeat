"""GET /api/office and the staff actions (McNayr Industries part 3).

`build_office` joins a scratch company (org.json, ledger, persona catalog), scratch dispatch job folders and
a fake agents snapshot. The action routes run a fake company.py runner and, end to end, the real script on
the scratch company. Nothing here reaches the operator's company, jobs, terminals or orchestrator.
"""

from __future__ import annotations

import dataclasses
import json
import os
import subprocess
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from heartbeat_console import office
from heartbeat_console.app import create_app
from heartbeat_console.config import Settings

from .fixtures_hermes import hermes_home  # noqa: F401 (fixture)
from .test_api import settings  # noqa: F401 (fixture)
from .test_company_script import CATALOG, ORG

NOW = time.time()


@pytest.fixture
def world(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict[str, Path]:
    cdir, cat, jobs = tmp_path / "company", tmp_path / "catalog", tmp_path / "jobs"
    for d in (cdir, cat, jobs):
        d.mkdir()
    for name, (desc, tools, model) in CATALOG.items():
        (cat / f"{name}.md").write_text(f"---\nname: {name}\ndescription: \"{desc}\"\ntools: {tools}\nmodel: {model}\n---\n\nYou are a senior {name}.\n", encoding="utf-8")
    (cdir / "org.json").write_text(json.dumps(ORG, ensure_ascii=False), encoding="utf-8")
    monkeypatch.setenv("HEARTBEAT_AGENT_CATALOG", str(cat))
    monkeypatch.setenv("HEARTBEAT_COMPANY_DIR", str(tmp_path / "not-this-one"))  # the backend passes its own folder
    return {"company": cdir, "catalog": cat, "jobs": jobs}


def job(world: dict[str, Path], name: str, employee: str | None, *, exit_code: int | None = None, age_min: float = 5,
        finished_min_ago: float | None = None, closed: bool = False, report: str | None = None, task: str = "Fix the header",
        project: str = "console", mode: str = "edit") -> Path:
    path = world["jobs"] / name
    path.mkdir()
    started = time.strftime("%Y-%m-%dT%H:%M:%S%z", time.localtime(NOW - age_min * 60))
    meta = {"name": name, "runtime": "claude", "mode": mode, "cwd": "/tmp", "project": project, "lane": project, "model": None,
            "address": f"local/{name}", "started_at": started[:-2] + ":" + started[-2:],
            "closed_at": started if closed else None, "error": None, "employee": employee, "task": task}
    (path / "meta.json").write_text(json.dumps(meta), encoding="utf-8")
    if exit_code is not None:
        (path / "exit").write_text(f"{exit_code}\n", encoding="utf-8")
        when = NOW - (finished_min_ago if finished_min_ago is not None else 1) * 60
        os.utime(path / "exit", (when, when))
    if report is not None:
        (path / "report.md").write_text(report, encoding="utf-8")
    return path


def row(rid: str, name: str, state: str, *, activity: str | None = None, blocked_kind: str | None = None,
        role: str = "agent", lifecycle: str = "live", program: str = "claude") -> dict:
    return {"id": rid, "name": name, "kind": program, "state": state, "workspace": "Heartbeat", "tab": "main", "pane": rid,
            "cwd": "/tmp", "last_output": ["last line"], "role": role, "program": program, "lifecycle": lifecycle,
            "activity": activity, "blocked_kind": blocked_kind}


def snapshot(*rows: dict) -> dict:
    return {"herdr": {"available": True, "agents": list(rows)}, "hermes": {"available": True, "sessions": []},
            "claude_code": {"available": True, "sessions": []}, "codex": {"available": True, "sessions": []}}


def build(world: dict[str, Path], *rows: dict, busy: bool = False) -> dict:
    return office.build_office(world["company"], world["jobs"], snapshot(*rows), orchestrator_busy=busy, now=NOW)


def person(view: dict, slug: str) -> dict:
    return next(s for s in view["staff"] if s["slug"] == slug)


def write_org(world: dict[str, Path], org: dict) -> None:
    (world["company"] / "org.json").write_text(json.dumps(org, ensure_ascii=False), encoding="utf-8")


def add_ledger(world: dict[str, Path], *events: dict) -> None:
    with open(world["company"] / "ledger.jsonl", "a", encoding="utf-8") as fh:
        for e in events:
            fh.write(json.dumps(e) + "\n")


# --------------------------------------------------------------------------- the read side

def test_without_a_roster_the_office_says_how_to_start(world: dict[str, Path], tmp_path: Path):
    view = office.build_office(tmp_path / "empty", world["jobs"], snapshot(), orchestrator_busy=False, now=NOW)
    assert view["configured"] is False and view["staff"] == [] and view["rooms"] == []
    assert view["setup_hint"] == "No company yet. Name your business to open your Office." and view["can_start"] is True  # no command to type


def test_rooms_staff_and_reporting_lines_come_from_the_roster(world: dict[str, Path]):
    view = build(world)
    assert view["configured"] is True and view["company"]["name"] == "Test Industries"
    assert [(r["id"], r["head"]) for r in view["rooms"]] == [("ceo", "avery-fenwick"), ("tech", "daniel-kessler"), ("breakroom", None)]
    kai = person(view, "kai-nakamura")
    assert kai["reports_to"] == "owen-mercer" and kai["reports_to_seat"] == "software-lead"
    assert kai["manager_label"] == "Owen Mercer, Software Lead" and kai["tier"] == "employee" and kai["room"] == "tech"
    assert kai["status"] == "idle" and kai["job"] is None and kai["approval"] is None and kai["activity"] is None
    assert kai["scorecard"]["jobs_started"] == 0 and kai["scorecard"]["judge_after"] == 10
    assert person(view, "daniel-kessler")["manager_label"] == "CEO"
    assert view["vacancies"] == [] and view["alumni"] == [] and view["visitors"] == []


def test_a_running_staff_job_puts_them_to_work_with_the_live_activity(world: dict[str, Path]):
    job(world, "kai-job-1", "kai-nakamura")
    view = build(world, row("t12", "kai-job-1", "working", activity="Editing src/App.tsx"))
    kai = person(view, "kai-nakamura")
    assert kai["status"] == "working" and kai["activity"] == "Editing src/App.tsx"
    assert kai["job"]["name"] == "kai-job-1" and kai["job"]["state"] == "working" and kai["job"]["task"] == "Fix the header"
    assert kai["job"]["agent_id"] == "t12" and kai["job"]["terminal"] == "t12" and kai["job"]["project"] == "console"
    assert view["visitors"] == []  # the terminal is explained by Kai's job
    assert view["events"][0]["text"] == "Kai Nakamura started a job on console"


def test_a_blocked_job_raises_a_hand_with_the_approval(world: dict[str, Path]):
    job(world, "kai-job-2", "kai-nakamura")
    view = build(world, row("t14", "kai-job-2", "blocked", activity="Dangerous command: rm -rf build", blocked_kind="permission"))
    kai = person(view, "kai-nakamura")
    assert kai["status"] == "blocked"
    assert kai["approval"] == {"terminal": "t14", "kind": "permission", "description": "Dangerous command: rm -rf build", "command": None}
    assert kai["scorecard"]["blocked"] == 1  # stuck right now counts, even before dispatch.py noticed


def test_finished_jobs_wait_for_review_until_reviewed_or_stale(world: dict[str, Path]):
    job(world, "kai-job-3", "kai-nakamura", exit_code=0, report="All 3 headers fixed.\nDetails follow.")
    job(world, "owen-job-1", "owen-mercer", exit_code=1)
    job(world, "daniel-job-1", "daniel-kessler", exit_code=0, finished_min_ago=13 * 60)
    view = build(world)
    kai = person(view, "kai-nakamura")
    assert kai["status"] == "done" and kai["job"]["state"] == "done" and kai["activity"] == "Finished: All 3 headers fixed."
    assert kai["job"]["finished_at"]
    owen = person(view, "owen-mercer")
    assert owen["status"] == "error" and owen["activity"] == "Stopped with exit code 1"
    assert person(view, "daniel-kessler")["status"] == "idle"  # finished 13 h ago: past done_hours
    add_ledger(world, {"at": "2026-12-26T10:00:00-04:00", "event": "reviewed", "job": "kai-job-3", "slug": "kai-nakamura", "name": "Kai Nakamura", "verdict": "accept"})
    view = build(world)
    assert person(view, "kai-nakamura")["status"] == "idle"
    assert person(view, "kai-nakamura")["scorecard"]["accepted_first_pass"] == 1


def test_a_job_whose_terminal_vanished_without_an_exit_is_an_error(world: dict[str, Path]):
    job(world, "kai-job-4", "kai-nakamura", age_min=10)
    kai = person(build(world), "kai-nakamura")
    assert kai["status"] == "error" and "terminal is gone" in kai["activity"]


def test_paused_staff_show_paused_and_the_chief_works_while_the_orchestrator_runs(world: dict[str, Path]):
    org = json.loads(json.dumps(ORG))
    org["seats"][3]["holder"]["status"] = "paused"
    write_org(world, org)
    job(world, "kai-job-5", "kai-nakamura")
    view = build(world, row("t15", "kai-job-5", "working"), busy=True)
    assert person(view, "kai-nakamura")["status"] == "paused"
    assert person(view, "kai-nakamura")["job"]["state"] == "working"  # the job it had still shows
    chief = person(view, "avery-fenwick")
    assert chief["status"] == "working" and chief["agent_kind"] == "profile"
    assert person(build(world), "avery-fenwick")["status"] == "idle"


def test_vacancies_alumni_and_the_ticker(world: dict[str, Path]):
    org = json.loads(json.dumps(ORG))
    org["seats"][3]["holder"] = None
    org["alumni"] = [{"slug": "kai-nakamura", "name": "Kai Nakamura", "title": "Frontend Developer", "seat": "frontend-developer",
                      "kind": "catalog", "agent": "frontend-developer", "left_at": "2026-12-26T11:00:00-04:00", "reason": "Kept breaking the build"}]
    write_org(world, org)
    add_ledger(world, {"at": "2026-12-26T11:00:00-04:00", "event": "fired", "slug": "kai-nakamura", "name": "Kai Nakamura", "reason": "Kept breaking the build"},
               {"at": "2026-12-26T09:00:00-04:00", "event": "paused", "slug": "owen-mercer", "name": "Owen Mercer"})
    view = build(world)
    assert [s["slug"] for s in view["staff"]] == ["avery-fenwick", "daniel-kessler", "owen-mercer"]
    [vacant] = view["vacancies"]
    assert vacant["seat"] == "frontend-developer" and vacant["candidates"][0] == "frontend-developer" and vacant["room"] == "tech"
    [gone] = view["alumni"]
    assert gone["agent_file"] == "frontend-developer" and gone["reason"] == "Kept breaking the build" and gone["left_at"]
    texts = [e["text"] for e in view["events"]]
    assert "Kai Nakamura was let go: Kept breaking the build" in texts and "Owen Mercer was paused" in texts
    assert texts.index("Kai Nakamura was let go: Kept breaking the build") < texts.index("Owen Mercer was paused")  # newest first


def test_visitors_are_live_agents_no_staff_job_explains(world: dict[str, Path]):
    job(world, "kai-job-6", "kai-nakamura")
    view = build(world,
                 row("t12", "kai-job-6", "working"),
                 row("t3", "hermes-main", "working", activity="Reading MISSION_BOARD.md", program="hermes"),
                 row("t4", "old", "done", lifecycle="finished"),
                 row("t5", "zsh", "idle", role="pane", program="zsh"))
    old_fields = {"id": "t3", "source": "herdr", "label": "hermes in Heartbeat / main", "state": "working",
                  "activity": "Reading MISSION_BOARD.md", "blocked_kind": None, "terminal": "t3"}
    [visitor] = view["visitors"]
    assert {k: visitor[k] for k in old_fields} == old_fields  # the old fields keep their meaning; the rest is additive
    assert visitor["app"] == "hermes" and visitor["started_by"] == "you" and visitor["space"] == "Heartbeat"
    assert visitor["conversation_of"] == view["chief_of_staff"]  # his own Hermes pane is the Chief of Staff


# --------------------------------------------------------------------------- the routes

class FakeRunner:
    """Stands in for running scripts/company.py: records (args, timeout, env), answers a CompletedProcess."""

    def __init__(self, code: int = 0, payload: dict | None = None, *, raises: BaseException | None = None):
        self.code, self.raises = code, raises
        self.payload = payload if payload is not None else {"ok": code == 0, "action": "fire", "slug": "kai-nakamura",
                                                            "message": "done", "error": None, "reason": None}
        self.calls: list[tuple[list[str], float, dict]] = []

    def __call__(self, args: list[str], timeout: float, env: dict) -> subprocess.CompletedProcess:
        self.calls.append((args, timeout, env))
        if self.raises:
            raise self.raises
        return subprocess.CompletedProcess(args, self.code, stdout="noise\n" + json.dumps(self.payload) + "\n", stderr="")


@pytest.fixture
def app_settings(settings: Settings, world: dict[str, Path]) -> Settings:  # noqa: F811 (fixture)
    return dataclasses.replace(settings, company_dir=world["company"], dispatch_dir=world["jobs"])


def client_with(app_settings: Settings, runner: FakeRunner | None = None) -> TestClient:
    app = create_app(app_settings)
    if runner is not None:
        app.dependency_overrides[office.get_runner] = lambda: runner
    return TestClient(app)


def test_get_office_serves_the_roster(app_settings: Settings):
    with client_with(app_settings) as c:
        body = c.get("/api/office").json()
    assert body["configured"] is True and len(body["staff"]) == 4 and body["rooms"][1]["head"] == "daniel-kessler"


def test_fire_runs_company_py_with_the_reason_and_the_folders(app_settings: Settings, world: dict[str, Path]):
    runner = FakeRunner()
    with client_with(app_settings, runner) as c:
        res = c.post("/api/office/staff/kai-nakamura/fire", json={"reason": "  Kept breaking the build ", "stop_live": True})
    assert res.status_code == 200 and res.json()["message"] == "done"
    [(args, timeout, env)] = runner.calls
    assert args == ["fire", "kai-nakamura", "--reason=Kept breaking the build", "--stop-live", "--json"]
    assert timeout == office.TIMEOUT_S
    assert env["HEARTBEAT_COMPANY_DIR"] == str(world["company"]) and env["HEARTBEAT_DISPATCH_DIR"] == str(world["jobs"])


@pytest.mark.parametrize("path, body", [
    ("/api/office/staff/kai-nakamura/fire", {"reason": "   "}),
    ("/api/office/staff/kai-nakamura/fire", {}),
    ("/api/office/staff/kai-nakamura/fire", {"reason": "x" * 501}),
    ("/api/office/staff/Bad%20Slug/pause", {}),
    ("/api/office/jobs/kai-job-1/review", {"verdict": "approve"}),
    ("/api/office/jobs/bad%20job/review", {"verdict": "accept"}),
])
def test_bad_requests_are_400_and_run_nothing(app_settings: Settings, path: str, body: dict):
    runner = FakeRunner()
    with client_with(app_settings, runner) as c:
        res = c.post(path, json=body)
    assert res.status_code == 400 and res.json()["reason"] == "usage" and res.json()["ok"] is False
    assert runner.calls == []


def test_unknown_actions_are_404(app_settings: Settings):
    with client_with(app_settings, FakeRunner()) as c:
        assert c.post("/api/office/staff/kai-nakamura/promote", json={}).status_code == 404


@pytest.mark.parametrize("code, status", [(0, 200), (2, 400), (3, 404), (4, 409), (1, 502), (9, 502)])
def test_the_scripts_exit_code_sets_the_status(app_settings: Settings, code: int, status: int):
    payload = {"ok": code == 0, "action": "pause", "slug": "kai-nakamura", "message": "m", "error": None if code == 0 else "e",
               "reason": None if code == 0 else "x"}
    with client_with(app_settings, FakeRunner(code, payload)) as c:
        res = c.post("/api/office/staff/kai-nakamura/pause", json={"note": "break"})
    assert res.status_code == status and res.json()["slug"] == "kai-nakamura"


def test_a_timeout_or_a_broken_script_is_reported(app_settings: Settings):
    with client_with(app_settings, FakeRunner(raises=subprocess.TimeoutExpired(["company.py"], 30))) as c:
        res = c.post("/api/office/staff/kai-nakamura/resume", json={})
    assert res.status_code == 504 and res.json()["reason"] == "timeout"
    with client_with(app_settings, FakeRunner(raises=OSError("no python"))) as c:
        res = c.post("/api/office/staff/kai-nakamura/resume", json={})
    assert res.status_code == 502 and res.json()["reason"] == "script_error"


def test_pause_review_and_resume_pass_their_arguments(app_settings: Settings):
    runner = FakeRunner()
    with client_with(app_settings, runner) as c:
        c.post("/api/office/staff/kai-nakamura/pause", json={"note": "taking stock"})
        c.post("/api/office/staff/kai-nakamura/resume", json={})
        c.post("/api/office/jobs/kai-job-1/review", json={"verdict": "rework", "note": "the header still wraps"})
    assert [a for a, _t, _e in runner.calls] == [
        ["pause", "kai-nakamura", "--note=taking stock", "--json"],
        ["resume", "kai-nakamura", "--json"],
        ["review", "kai-job-1", "rework", "--note=the header still wraps", "--json"],
    ]


def test_end_to_end_the_real_script_pauses_and_the_office_shows_it(app_settings: Settings, world: dict[str, Path]):
    with client_with(app_settings) as c:
        res = c.post("/api/office/staff/kai-nakamura/pause", json={"note": "end to end"})
        assert res.status_code == 200, res.json()
        assert res.json()["message"] == "Kai Nakamura is paused: no new jobs until resumed"
        assert person(c.get("/api/office").json(), "kai-nakamura")["status"] == "paused"
        assert c.post("/api/office/staff/kai-nakamura/pause", json={}).status_code == 409
    assert json.loads((world["company"] / "org.json").read_text())["seats"][3]["holder"]["status"] == "paused"
