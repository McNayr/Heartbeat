"""Name your business: the Office starts the company with its name and renames it, through scripts/company.py.

The routes only pass a checked name on (1 to 60 characters after trimming, no control characters) and map the
script's exit code to a status; company.py makes every change. Everything is scratch data (Acme Repairs): no test
reaches the operator's company.
"""

from __future__ import annotations

import dataclasses
import json
import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from heartbeat_console import office
from heartbeat_console.app import create_app
from heartbeat_console.config import Settings

from .fixtures_hermes import hermes_home  # noqa: F401 (fixture)
from .test_api import settings  # noqa: F401 (fixture)


class FakeRunner:
    """Stands in for running scripts/company.py: records (args, timeout, env), answers a CompletedProcess."""

    def __init__(self, code: int = 0, payload: dict | None = None, *, raises: BaseException | None = None) -> None:
        self.code, self.raises = code, raises
        self.payload = payload if payload is not None else {"ok": code == 0, "action": "init", "message": "Acme Repairs is open, with 30 staff.",
                                                            "name": "Acme Repairs", "error": None, "reason": None}
        self.calls: list[tuple[list[str], float, dict]] = []

    def __call__(self, args: list[str], timeout: float, env: dict) -> subprocess.CompletedProcess:
        self.calls.append((args, timeout, env))
        if self.raises:
            raise self.raises
        return subprocess.CompletedProcess(args, self.code, stdout=json.dumps(self.payload) + "\n", stderr="")


@pytest.fixture
def scratch(settings: Settings, tmp_path: Path) -> Settings:  # noqa: F811 (fixture)
    jobs = tmp_path / "jobs"
    jobs.mkdir()
    return dataclasses.replace(settings, company_dir=tmp_path / "company", dispatch_dir=jobs)


def client(s: Settings, runner: FakeRunner | None = None) -> TestClient:
    app = create_app(s)
    if runner is not None:
        app.dependency_overrides[office.get_runner] = lambda: runner
    return TestClient(app)


# --------------------------------------------------------------------------- GET /api/office without a company


def test_no_company_offers_the_name_form_in_plain_words(scratch: Settings):
    with client(scratch) as c:
        body = c.get("/api/office").json()
    assert body["configured"] is False and body["can_start"] is True
    assert body["setup_hint"] == "No company yet. Name your business to open your Office."
    assert "company.py" not in body["setup_hint"] and "`" not in body["setup_hint"]  # no command to type


def test_a_roster_that_cannot_be_read_is_not_offered_a_fresh_start(scratch: Settings):
    assert scratch.company_dir is not None
    scratch.company_dir.mkdir()
    (scratch.company_dir / "org.json").write_text("{ broken", encoding="utf-8")
    with client(scratch) as c:
        body = c.get("/api/office").json()
    assert body["configured"] is False and body["can_start"] is False
    assert body["setup_hint"].startswith("The company roster could not be read")


def test_a_company_put_off_for_later_still_gets_the_form(scratch: Settings):
    assert scratch.company_dir is not None
    scratch.company_dir.mkdir()
    (scratch.company_dir / office.company().LATER_MARKER).write_text("later\n", encoding="utf-8")
    with client(scratch) as c:
        body = c.get("/api/office").json()
    assert body["configured"] is False and body["can_start"] is True


# --------------------------------------------------------------------------- the routes


def test_start_runs_company_init_with_the_trimmed_name(scratch: Settings):
    runner = FakeRunner()
    with client(scratch, runner) as c:
        res = c.post("/api/office/company", json={"name": "  Acme    Repairs "})
    assert res.status_code == 200, res.json()
    assert res.json()["ok"] is True and res.json()["action"] == "start" and res.json()["message"] == "Acme Repairs is open, with 30 staff."
    [(args, timeout, env)] = runner.calls
    assert args == ["init", "--name=Acme Repairs", "--json"] and timeout == office.TIMEOUT_S
    assert env["HEARTBEAT_COMPANY_DIR"] == str(scratch.company_dir)


def test_rename_runs_company_rename_with_the_trimmed_name(scratch: Settings):
    runner = FakeRunner(payload={"ok": True, "action": "rename", "message": "Acme Repairs is now called Acme Bikes.", "name": "Acme Bikes",
                                 "old_name": "Acme Repairs", "error": None, "reason": None})
    with client(scratch, runner) as c:
        res = c.post("/api/office/company/rename", json={"name": "Acme Bikes"})
    assert res.status_code == 200 and res.json()["action"] == "rename" and res.json()["old_name"] == "Acme Repairs"
    assert runner.calls[0][0] == ["rename", "--name=Acme Bikes", "--json"]


@pytest.mark.parametrize("path", ["/api/office/company", "/api/office/company/rename"])
@pytest.mark.parametrize("bad", [{}, {"name": ""}, {"name": "   "}, {"name": "x" * 61}, {"name": "Acme\u0007Repairs"}, {"name": "Acme\nRepairs"},
                                 {"name": 7}])
def test_a_bad_name_is_refused_before_anything_runs(scratch: Settings, path: str, bad: dict):
    runner = FakeRunner()
    with client(scratch, runner) as c:
        res = c.post(path, json=bad)
    assert res.status_code == 400 and res.json()["reason"] == "usage"
    assert res.json()["message"] == "Give your business a name of 1 to 60 characters."
    assert runner.calls == []


@pytest.mark.parametrize("code, status", [(4, 409), (2, 400), (1, 502), (9, 502)])
def test_the_scripts_answer_becomes_the_status(scratch: Settings, code: int, status: int):
    payload = {"ok": False, "action": "init", "message": "There is already a company here.", "error": "exists", "reason": "conflict"}
    with client(scratch, FakeRunner(code, payload)) as c:
        res = c.post("/api/office/company", json={"name": "Acme Repairs"})
    assert res.status_code == status and res.json()["ok"] is False and res.json()["message"] == "There is already a company here."
    assert res.json()["action"] == "start"


def test_a_timeout_or_a_broken_script_is_said_plainly(scratch: Settings):
    with client(scratch, FakeRunner(raises=subprocess.TimeoutExpired(["company.py"], 30))) as c:
        assert c.post("/api/office/company/rename", json={"name": "Acme"}).status_code == 504
    with client(scratch, FakeRunner(raises=OSError("no python"))) as c:
        assert c.post("/api/office/company", json={"name": "Acme"}).status_code == 502


# --------------------------------------------------------------------------- end to end, real company.py, scratch company


def test_start_and_rename_end_to_end_with_the_real_script(scratch: Settings, tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    example = json.loads(office.company().EXAMPLE.read_text(encoding="utf-8"))
    catalog = tmp_path / "catalog"
    catalog.mkdir()
    for seat in example["seats"]:
        holder = seat.get("holder")
        if holder and holder.get("kind") == "catalog":
            (catalog / f"{holder['agent']}.md").write_text("---\nname: x\ndescription: \"d\"\nmodel: inherit\n---\n\nYou are x.\n", encoding="utf-8")
    monkeypatch.setenv("HEARTBEAT_AGENT_CATALOG", str(catalog))
    with client(scratch) as c:
        assert c.get("/api/office").json()["configured"] is False
        res = c.post("/api/office/company", json={"name": "Test Co"})
        assert res.status_code == 200, res.json()
        body = c.get("/api/office").json()
        assert body["configured"] is True and body["company"]["name"] == "Test Co"
        again = c.post("/api/office/company", json={"name": "Test Co"})
        assert again.status_code == 409 and again.json()["ok"] is False  # a company is never started twice
        res = c.post("/api/office/company/rename", json={"name": "Test Company"})
        assert res.status_code == 200, res.json()
        assert res.json()["message"] == "Test Co is now called Test Company."
        body = c.get("/api/office").json()
    assert body["company"]["name"] == "Test Company"
    assert body["events"][0]["text"] == "The company was renamed from Test Co to Test Company"
    events = [json.loads(line) for line in (tmp_path / "company" / "ledger.jsonl").read_text(encoding="utf-8").splitlines()]
    assert [e["event"] for e in events] == ["renamed"]
    assert scratch.company_dir == tmp_path / "company"
