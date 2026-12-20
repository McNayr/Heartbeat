"""POST /api/agents/{terminal}/approval: the Console answers a Hermes approval prompt in an hc terminal.

The route runs scripts/approve.py --json in a subprocess; these tests swap that runner for a fake
(and, end to end, give the real script a fake hc binary). Nothing reaches a live terminal.
"""

from __future__ import annotations

import asyncio
import json
import subprocess
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from heartbeat_console import approvals

from .test_approve_script import WORKING, facts, fake_hc_binary


@pytest.fixture(autouse=True)
def _no_real_hc(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """The real script, if a test reaches it, must never find the operator's hc."""
    monkeypatch.setenv("HC_BIN", str(tmp_path / "no-hc-here"))


def result(code: int = 0, **fields) -> dict:
    base = {
        "ok": code == 0, "terminal": "t7", "choice": "once", "key": "1" if code in (0, 7, 8) else None,
        "state_after": "working" if code == 0 else None, "error": None, "reason": None,
        "offered": ["once", "session", "always", "deny"],
    }
    return {**base, **fields}


class FakeRunner:
    """Stands in for running scripts/approve.py: records (args, timeout), answers a CompletedProcess."""

    def __init__(self, code: int = 0, payload: dict | None = None, *, stdout: str | None = None, stderr: str = "", raises: BaseException | None = None):
        self.code, self.stderr, self.raises = code, stderr, raises
        self.stdout = stdout if stdout is not None else json.dumps(payload if payload is not None else result(code))
        self.calls: list[tuple[list[str], float]] = []
        self.on_event_loop: list[bool] = []

    def __call__(self, args: list[str], timeout: float) -> subprocess.CompletedProcess:
        try:
            asyncio.get_running_loop()
            self.on_event_loop.append(True)
        except RuntimeError:
            self.on_event_loop.append(False)
        self.calls.append((args, timeout))
        if self.raises is not None:
            raise self.raises
        return subprocess.CompletedProcess(["approve.py", *args], self.code, self.stdout, self.stderr)


def client_with(runner=None) -> TestClient:
    app = FastAPI()
    app.include_router(approvals.router)
    if runner is not None:
        app.dependency_overrides[approvals.get_runner] = lambda: runner
    return TestClient(app)


def test_an_answered_prompt_is_200_with_the_scripts_result():
    runner = FakeRunner(0)
    res = client_with(runner).post("/api/agents/t7/approval", json={"choice": "once"})
    assert res.status_code == 200
    assert res.json() == result(0)
    assert runner.calls == [(["t7", "once", "--json"], approvals.TIMEOUT_S)]
    assert 15 <= approvals.TIMEOUT_S <= 30


def test_the_script_runs_off_the_event_loop():
    runner = FakeRunner(0)
    client_with(runner).post("/api/agents/t7/approval", json={"choice": "deny"})
    assert runner.on_event_loop == [False]


def test_expect_is_passed_to_the_script_as_one_argument():
    runner = FakeRunner(0)
    client = client_with(runner)
    client.post("/api/agents/t7/approval", json={"choice": "session", "expect": "recursive delete: rm -rf build"})
    client.post("/api/agents/t7/approval", json={"choice": "deny", "expect": "-rf --json"})  # never read as options
    client.post("/api/agents/t7/approval", json={"choice": "once", "expect": "   "})
    assert [args for args, _ in runner.calls] == [
        ["t7", "session", "--json", "--expect=recursive delete: rm -rf build"],
        ["t7", "deny", "--json", "--expect=-rf --json"],
        ["t7", "once", "--json"],
    ]


@pytest.mark.parametrize("code, reason", [(3, "not_waiting"), (4, "not_offered"), (5, "no_panel"), (6, "expect_mismatch")])
def test_a_prompt_that_cannot_take_this_answer_is_409_with_the_scripts_reason(code, reason):
    error = f"refused ({reason})"
    runner = FakeRunner(code, result(code, error=error, reason=reason))
    res = client_with(runner).post("/api/agents/t7/approval", json={"choice": "always"})
    assert res.status_code == 409
    assert res.json()["error"] == error and res.json()["reason"] == reason and res.json()["ok"] is False


@pytest.mark.parametrize("body", [{"choice": "view"}, {"choice": "yes"}, {"choice": ""}, {}, {"choice": "ONCE"}, None])
def test_a_bad_choice_is_400_and_runs_nothing(body):
    runner = FakeRunner(0)
    res = client_with(runner).post("/api/agents/t7/approval", **({} if body is None else {"json": body}))
    assert res.status_code == 400
    assert "once, session, always, deny" in res.json()["error"] and res.json()["reason"] == "usage"
    assert runner.calls == []


@pytest.mark.parametrize("terminal", ["-rf", "t7;ls", "t%207", "%2E%2E"])
def test_a_terminal_id_hc_would_not_accept_is_400_and_runs_nothing(terminal):
    runner = FakeRunner(0)
    res = client_with(runner).post(f"/api/agents/{terminal}/approval", json={"choice": "once"})
    assert res.status_code == 400 and res.json()["reason"] == "usage"
    assert runner.calls == []


def test_the_script_refusing_its_arguments_is_400():
    runner = FakeRunner(2, result(2, error="not an hc terminal id", reason="usage"))
    res = client_with(runner).post("/api/agents/t7/approval", json={"choice": "once"})
    assert res.status_code == 400 and res.json()["error"] == "not an hc terminal id"


def test_an_hc_failure_is_502():
    runner = FakeRunner(7, result(7, error="hc failed: core restarting", reason="hc_error"))
    res = client_with(runner).post("/api/agents/t7/approval", json={"choice": "once"})
    assert res.status_code == 502 and res.json()["error"] == "hc failed: core restarting"


def test_a_key_sent_but_not_confirmed_is_504_and_says_so():
    payload = result(8, error="pressed 1 on t7, but it still shows the prompt after 6 s; check the pane", reason="unconfirmed")
    res = client_with(FakeRunner(8, payload)).post("/api/agents/t7/approval", json={"choice": "once"})
    assert res.status_code == 504 and res.json()["key"] == "1" and "check the pane" in res.json()["error"]


def test_a_script_that_does_not_finish_in_time_is_504():
    runner = FakeRunner(raises=subprocess.TimeoutExpired(["approve.py"], approvals.TIMEOUT_S))
    res = client_with(runner).post("/api/agents/t7/approval", json={"choice": "deny"})
    assert res.status_code == 504
    body = res.json()
    assert body["ok"] is False and body["reason"] == "timeout" and "check the pane" in body["error"]
    assert body["terminal"] == "t7" and body["choice"] == "deny"


@pytest.mark.parametrize(
    "runner",
    [FakeRunner(1, stdout="Traceback (most recent call last):\n  boom\n", stderr="boom"), FakeRunner(raises=OSError(2, "No such file")), FakeRunner(0, stdout="")],
    ids=["crash", "cannot-start", "no-output"],
)
def test_a_script_without_a_result_is_502(runner):
    res = client_with(runner).post("/api/agents/t7/approval", json={"choice": "once"})
    assert res.status_code == 502
    assert res.json()["ok"] is False and res.json()["reason"] == "script_error" and res.json()["error"]


def test_post_reaches_the_route_when_the_app_already_serves_get_agent_detail():
    # app.py registers GET /api/agents/{source}/{agent_id:path} and the SPA's GET /{full_path:path} before the
    # parent includes this router: a POST still reaches it (those routes match the path, not the method).
    app = FastAPI()

    @app.get("/api/agents/{source}/{agent_id:path}")
    def agent_detail(source: str, agent_id: str):
        return {"source": source, "id": agent_id}

    @app.get("/{full_path:path}")
    def spa(full_path: str):
        return {"spa": full_path}

    app.include_router(approvals.router)
    runner = FakeRunner(0)
    app.dependency_overrides[approvals.get_runner] = lambda: runner
    client = TestClient(app)
    assert client.post("/api/agents/t7/approval", json={"choice": "once"}).status_code == 200
    assert client.get("/api/agents/herdr/t7").json() == {"source": "herdr", "id": "t7"}
    assert client.get("/agents").json() == {"spa": "agents"}
    assert len(runner.calls) == 1


# --------------------------------------------------------------------------- end to end: the real script, a fake hc


def test_the_route_runs_the_real_script_against_hc(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    binary, state = fake_hc_binary(tmp_path)
    monkeypatch.setenv("HC_BIN", str(binary))
    monkeypatch.setenv("FAKE_HC_STATE", str(state))
    res = client_with().post("/api/agents/zz-approve-fake-2/approval", json={"choice": "always", "expect": "rm -rf /tmp/hb-approve-demo"})
    assert res.status_code == 200, res.text
    assert res.json()["ok"] is True and res.json()["key"] == "3" and res.json()["state_after"] == "working"
    calls = json.loads(state.read_text())["calls"]
    assert ["keys", "--json", "zz-approve-fake-2", "3"] in calls


def test_the_route_reports_a_terminal_that_is_not_waiting_as_409(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    binary, state = fake_hc_binary(tmp_path, before=WORKING, after=facts())
    monkeypatch.setenv("HC_BIN", str(binary))
    monkeypatch.setenv("FAKE_HC_STATE", str(state))
    res = client_with().post("/api/agents/zz-approve-fake-3/approval", json={"choice": "once"})
    assert res.status_code == 409 and res.json()["reason"] == "not_waiting"
    assert all(call[0] != "keys" for call in json.loads(state.read_text())["calls"])
