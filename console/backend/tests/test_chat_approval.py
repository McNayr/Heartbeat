"""Answering the orchestrator's own pending approvals from the Console: ``HermesApiBridge.approve``
(``POST {url}/v1/runs/{run_id}/approval``, gateway/platforms/api_server_runs._handle_run_approval) and
``POST /api/chat/approval``. Fake bridges and the loopback fake Hermes API server only — nothing here
talks to a real Hermes."""

from __future__ import annotations

import threading
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from heartbeat_console import orchestrator
from heartbeat_console.app import create_app
from heartbeat_console.orchestrator import ApprovalNotPending, BridgeUnavailable, HermesApiBridge, HermesCliBridge, NullBridge

from .fixtures_hermes import hermes_home  # noqa: F401 (fixture)
from .test_api import FakeBridge, settings  # noqa: F401 (fixture: fixture-backed Settings)
from .test_chat_stream import AUTHORITY_APPROVAL, DONE, USAGE, _stream, chunk, key_file, sse, stream_api  # noqa: F401 (fixtures)


def hermes_error(message: str, code: str | None) -> dict:
    """Hermes' OpenAI-style error envelope (api_server._openai_error)."""
    return {"error": {"message": message, "type": "invalid_request_error", "param": None, "code": code}}


def authority_answer(path: str, body: dict) -> tuple[int, dict]:
    """``_respond_authority_run`` (a gateway with a session authority): only the exact prompt is answered."""
    if set(body) != {"request_id", "execution_generation", "choice"}:
        return 400, hermes_error("invalid_params", "invalid_params")
    return 200, {"run_id": path.split("/")[3], "status": "resolved", "prompt_id": body["request_id"]}


# ----------------------------------------------------------------------------- HermesApiBridge.approve
def test_api_bridge_approve_posts_the_choice_to_the_runs_approval_endpoint_with_the_chat_key(stream_api, key_file):
    result = HermesApiBridge(url=stream_api.url, key_file=key_file).approve("chatcmpl-1", "once")

    assert result == {"run_id": "chatcmpl-1", "choice": "once", "resolved": True}
    req = stream_api.requests[-1]
    assert req["path"] == "/v1/runs/chatcmpl-1/approval"
    assert req["body"] == {"choice": "once"}
    assert req["headers"]["Authorization"] == "Bearer test-key"


def test_api_bridge_approve_echoes_the_prompt_a_session_authority_requires(stream_api, key_file):
    stream_api.approval_answer = authority_answer
    bridge = HermesApiBridge(url=stream_api.url, key_file=key_file)

    result = bridge.approve("chatcmpl-7", "deny", request_id="9d1e7c3b2a6f4e8d", execution_generation=3)

    assert result == {"run_id": "chatcmpl-7", "choice": "deny", "resolved": True}
    assert stream_api.requests[-1]["body"] == {"choice": "deny", "request_id": "9d1e7c3b2a6f4e8d", "execution_generation": 3}


@pytest.mark.parametrize("answer", [
    (409, hermes_error("Run has no pending approval: chatcmpl-1", "approval_not_pending")),
    (409, hermes_error("Run has no active approval session: chatcmpl-1", "approval_not_active")),
    (409, hermes_error("stale_generation", "stale_generation")),  # session authority: the turn moved on
    (404, hermes_error("Run not found: chatcmpl-1", "run_not_found")),  # the turn ended and was forgotten
    (200, {"run_id": "chatcmpl-1", "status": "already_resolved", "prompt_id": "5f0c2a9e"}),  # lost a race
], ids=["not-pending", "not-active", "stale-generation", "run-gone", "already-resolved"])
def test_api_bridge_approve_raises_approval_not_pending_when_hermes_has_nothing_to_answer(stream_api, key_file, answer):
    stream_api.approval_answer = lambda path, body: answer
    with pytest.raises(ApprovalNotPending):
        HermesApiBridge(url=stream_api.url, key_file=key_file).approve("chatcmpl-1", "once", request_id="5f0c2a9e")


@pytest.mark.parametrize(("answer", "match"), [
    ((400, hermes_error("Invalid approval choice; expected one of: always, deny, once, session", "invalid_approval_choice")),
     "HTTP 400: .*Invalid approval choice"),
    ((500, hermes_error("approval resolution failed", None)), "HTTP 500"),
])
def test_api_bridge_approve_maps_other_hermes_errors_like_chat(stream_api, key_file, answer, match):
    stream_api.approval_answer = lambda path, body: answer
    with pytest.raises(BridgeUnavailable, match=match) as failure:
        HermesApiBridge(url=stream_api.url, key_file=key_file).approve("chatcmpl-1", "once")
    assert not isinstance(failure.value, ApprovalNotPending)


def test_api_bridge_approve_raises_on_a_rejected_key(stream_api, tmp_path: Path):
    wrong = tmp_path / "wrong.key"
    wrong.write_text("nope\n")
    with pytest.raises(BridgeUnavailable, match="HTTP 401"):
        HermesApiBridge(url=stream_api.url, key_file=wrong).approve("chatcmpl-1", "once")


def test_api_bridge_approve_raises_without_a_key_and_sends_nothing(stream_api, tmp_path: Path):
    with pytest.raises(BridgeUnavailable, match="API key not found"):
        HermesApiBridge(url=stream_api.url, key_file=tmp_path / "missing.key").approve("chatcmpl-1", "once")
    assert stream_api.requests == []


def test_api_bridge_approve_raises_when_the_server_is_down(key_file):
    with pytest.raises(BridgeUnavailable, match="unreachable"):
        HermesApiBridge(url="http://127.0.0.1:9", key_file=key_file, timeout=0.5).approve("chatcmpl-1", "once")


def test_api_bridge_approve_keeps_the_run_id_inside_its_path_segment(stream_api, key_file):
    HermesApiBridge(url=stream_api.url, key_file=key_file).approve("chatcmpl-1/../../v1/chat/completions", "deny")
    assert stream_api.requests[-1]["path"] == "/v1/runs/chatcmpl-1%2F..%2F..%2Fv1%2Fchat%2Fcompletions/approval"


def test_api_bridge_approve_does_not_wait_the_turn_timeout(monkeypatch, stream_api, key_file):
    """A click must not hang for the 600 s turn timeout when Hermes stalls."""
    monkeypatch.setattr(orchestrator, "APPROVAL_TIMEOUT", 0.2)
    stream_api.approval_answer = lambda path, body: (time.sleep(1.5), (200, {"resolved": 1}))[1]
    started = time.monotonic()
    with pytest.raises(BridgeUnavailable):
        HermesApiBridge(url=stream_api.url, key_file=key_file, timeout=600).approve("chatcmpl-1", "once")
    assert time.monotonic() - started < 1.2


def test_bridges_without_the_runs_api_cannot_answer_approvals(tmp_path: Path):
    cli = HermesCliBridge(profile="orchestrator", profile_home=tmp_path, hermes_cmd="/fake/hermes", runner=lambda cmd, timeout: None)
    for bridge in (NullBridge(), cli):
        with pytest.raises(BridgeUnavailable):
            bridge.approve("chatcmpl-1", "once")


# ----------------------------------------------------------------------------- POST /api/chat/approval
class ApprovingBridge(FakeBridge):
    """A chat bridge that can answer approvals: records each ``approve`` call, then returns or raises."""

    def __init__(self, error: Exception | None = None):
        self.error = error
        self.calls: list[tuple] = []

    def approve(self, run_id: str, choice: str, *, request_id: str | None = None, execution_generation: int | None = None) -> dict:
        self.calls.append((run_id, choice, request_id, execution_generation))
        if self.error:
            raise self.error
        return {"run_id": run_id, "choice": choice, "resolved": True}


def test_chat_approval_answers_the_pending_approval_through_the_bridge(settings):
    bridge = ApprovingBridge()
    with TestClient(create_app(settings, bridge=bridge)) as c:
        r = c.post("/api/chat/approval", json={"run_id": "chatcmpl-7", "choice": "session",
                                               "request_id": "9d1e7c3b2a6f4e8d", "execution_generation": 3})
        assert r.status_code == 200 and r.json() == {"run_id": "chatcmpl-7", "choice": "session", "resolved": True}
        c.post("/api/chat/approval", json={"run_id": "chatcmpl-1", "choice": "deny"})
    assert bridge.calls == [("chatcmpl-7", "session", "9d1e7c3b2a6f4e8d", 3), ("chatcmpl-1", "deny", None, None)]


@pytest.mark.parametrize("body", [
    {"run_id": "chatcmpl-1", "choice": "approve"},  # a Hermes alias, not one of the four answers
    {"run_id": "chatcmpl-1", "choice": "view"},  # the TUI's show-full-command entry
    {"run_id": "chatcmpl-1", "choice": ""},
    {"run_id": "chatcmpl-1"},
])
def test_chat_approval_rejects_a_choice_outside_the_four_answers_with_400(settings, body):
    bridge = ApprovingBridge()
    with TestClient(create_app(settings, bridge=bridge)) as c:
        r = c.post("/api/chat/approval", json=body)
    assert r.status_code == 400 and r.json() == {"error": "choice must be one of: once, session, always, deny"}
    assert bridge.calls == []


def test_chat_approval_needs_a_run_id(settings):
    with TestClient(create_app(settings, bridge=ApprovingBridge())) as c:
        assert c.post("/api/chat/approval", json={"choice": "once"}).status_code == 422
        assert c.post("/api/chat/approval", json={"run_id": "", "choice": "once"}).status_code == 422


@pytest.mark.parametrize(("bridge", "error"), [
    (NullBridge(), "orchestrator not configured"),
    (HermesCliBridge(hermes_cmd="/fake/hermes"), "the hermes -z bridge cannot answer approvals (they need HermesApiBridge)"),
    (FakeBridge(), "this chat bridge cannot answer approvals"),  # chat only: no approve()
], ids=["null", "cli", "chat-only"])
def test_chat_approval_answers_503_without_a_bridge_that_can_approve(settings, bridge, error):
    with TestClient(create_app(settings, bridge=bridge)) as c:
        r = c.post("/api/chat/approval", json={"run_id": "chatcmpl-1", "choice": "once"})
    assert r.status_code == 503 and r.json() == {"error": error}


def test_chat_approval_answers_409_when_hermes_has_no_pending_approval(settings):
    bridge = ApprovingBridge(ApprovalNotPending('no pending approval for run chatcmpl-1: HTTP 409: {"error": ...}'))
    with TestClient(create_app(settings, bridge=bridge)) as c:
        r = c.post("/api/chat/approval", json={"run_id": "chatcmpl-1", "choice": "once"})
    assert r.status_code == 409 and r.json() == {"error": "no pending approval (already answered or expired)"}


def test_chat_approval_answers_502_when_the_orchestrator_fails(settings):
    failure = BridgeUnavailable("orchestrator unreachable at http://127.0.0.1:8643: <urlopen error [Errno 111] Connection refused>")
    with TestClient(create_app(settings, bridge=ApprovingBridge(failure))) as c:
        r = c.post("/api/chat/approval", json={"run_id": "chatcmpl-1", "choice": "deny"})
    assert r.status_code == 502 and r.json() == {"error": str(failure)}


# ----------------------------------------------------------------------------- end to end
def test_env_selected_api_bridge_answers_an_approval_while_its_turn_streams(monkeypatch, stream_api, key_file, settings):
    """Integration: the stream relays the approval and stays open; POST /api/chat/approval reaches Hermes
    (Bearer key, the exact prompt) meanwhile; Hermes then finishes the turn and the stream ends as usual."""
    monkeypatch.setenv("HEARTBEAT_CONSOLE_BRIDGE", "heartbeat_console.orchestrator:HermesApiBridge")
    monkeypatch.setenv("ORCHESTRATOR_API_URL", stream_api.url)
    monkeypatch.setenv("ORCHESTRATOR_API_KEY_FILE", str(key_file))
    stream_api.approval_answer = authority_answer

    def frames():  # Hermes blocks the agent until the approval is answered
        yield chunk({"role": "assistant"})
        yield sse(AUTHORITY_APPROVAL, event="approval.request")
        if stream_api.approved.wait(5):  # unanswered: hang up without [DONE], so the test fails instead of hanging
            yield from (chunk({"content": "Deleted /srv/old."}), chunk({}, "stop", usage=USAGE), DONE)

    stream_api.frames = frames
    answers = []
    with TestClient(create_app(settings)) as c:
        def click_once_the_approval_is_out():
            deadline = time.monotonic() + 5
            while stream_api.sent < 2 and time.monotonic() < deadline:
                time.sleep(0.01)
            answers.append(c.post("/api/chat/approval", json={"run_id": "chatcmpl-7", "choice": "once",
                                                              "request_id": "9d1e7c3b2a6f4e8d", "execution_generation": 3}))

        clicker = threading.Thread(target=click_once_the_approval_is_out)
        clicker.start()
        events = _stream(c, {"message": "clean up /srv"})
        clicker.join(5)

    assert answers[0].status_code == 200 and answers[0].json() == {"run_id": "chatcmpl-7", "choice": "once", "resolved": True}
    assert [e["event"] for e in events] == ["progress", "approval", "delta", "done"]
    assert events[1]["data"] == {"run_id": "chatcmpl-7", "command": "rm -rf /srv/old", "description": "delete in root path",
                                 "choices": ["once", "deny"], "pattern_key": None, "request_id": "9d1e7c3b2a6f4e8d",
                                 "execution_generation": 3, "timeout_s": 300}
    assert events[-1]["data"]["reply"] == "Deleted /srv/old."
    approval = [r for r in stream_api.requests if r["path"].startswith("/v1/runs/")]
    assert [(r["path"], r["body"], r["headers"]["Authorization"]) for r in approval] == [
        ("/v1/runs/chatcmpl-7/approval", {"choice": "once", "request_id": "9d1e7c3b2a6f4e8d", "execution_generation": 3}, "Bearer test-key"),
    ]
