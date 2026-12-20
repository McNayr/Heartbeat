"""POST /api/chat/stream: the Console chat's live progress as SSE (``progress`` / ``delta`` /
``approval`` / ``done`` / ``error``). Fake bridges and a loopback fake of the Hermes API server's
streaming Chat Completions (and its run-approval endpoint) only — nothing here talks to a real Hermes."""

from __future__ import annotations

import asyncio
import json
import threading
import time
from collections.abc import Callable, Iterable
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from heartbeat_console.app import create_app
from heartbeat_console.orchestrator import BridgeUnavailable, HermesApiBridge, NullBridge, astream_chat

from .fixtures_hermes import hermes_home  # noqa: F401 (fixture)
from .test_api import FakeBridge, _parse_sse, settings  # noqa: F401 (fixture: fixture-backed Settings)


def _stream(client: TestClient, body: dict) -> list[dict]:
    with client.stream("POST", "/api/chat/stream", json=body) as r:
        assert r.status_code == 200
        assert r.headers["content-type"].startswith("text/event-stream")
        return _parse_sse("".join(r.iter_text()))


# ----------------------------------------------------------------------------- fake Hermes stream
# Frame shapes as written by gateway/platforms/api_server_openai_routes.py (_write_sse_chat_completion)
# through api_server._sse_frame: ``[event: <name>\n]data: <json>\n\n``, ``: keepalive\n\n``, ``data: [DONE]``.
def sse(data: dict, event: str | None = None) -> bytes:
    return ((f"event: {event}\n" if event else "") + f"data: {json.dumps(data)}\n\n").encode()


def chunk(delta: dict, finish_reason: str | None = None, **extra) -> bytes:
    return sse({"id": "chatcmpl-1", "object": "chat.completion.chunk", "created": 1, "model": "orchestrator",
                "choices": [{"index": 0, "delta": delta, "finish_reason": finish_reason}], **extra})


DONE = b"data: [DONE]\n\n"
KEEPALIVE = b": keepalive\n\n"
USAGE = {"prompt_tokens": 10, "completion_tokens": 2, "total_tokens": 12}


def legacy_approval_answer(path: str, body: dict) -> tuple[int, dict]:
    """``_handle_run_approval`` without a session authority: 200 with the resolved count."""
    run_id = path.split("/")[3]
    request_id = {"request_id": body["request_id"]} if body.get("request_id") else {}
    return 200, {"object": "hermes.run.approval_response", "run_id": run_id, "choice": body.get("choice"),
                 **request_id, "resolved": 1}


class FakeStreamingHermesApi:
    """Loopback stand-in for the Hermes API server's streaming Chat Completions: answers
    POST /v1/chat/completions with ``frames`` as a chunked text/event-stream, one flushed chunk per
    frame (``frames`` may be a callable returning an iterable, to pace or hold the stream), and
    POST /v1/runs/{run_id}/approval with ``approval_answer(path, body) -> (status, json)`` (``approved``
    is set after each answer)."""

    def __init__(self, key: str = "test-key"):
        self.key = key
        self.requests: list[dict] = []
        self.frames: Iterable[bytes] | Callable[[], Iterable[bytes]] = []
        self.approval_answer: Callable[[str, dict], tuple[int, dict]] = legacy_approval_answer
        self.approved = threading.Event()
        self.sent = 0
        self.stop = threading.Event()
        server = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *args):  # silence
                pass

            def _json(self, status: int, payload: dict):
                data = json.dumps(payload).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self):  # HermesApiBridge.available() probes /health
                if self.path == "/health":
                    self._json(200, {"status": "ok"})
                else:
                    self._json(404, {"error": "not found"})

            def do_POST(self):
                length = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(length) or b"{}")
                server.requests.append({"path": self.path, "headers": dict(self.headers), "body": body})
                if self.headers.get("Authorization") != f"Bearer {server.key}":
                    self._json(401, {"error": {"message": "invalid api key"}})
                    return
                if self.path.startswith("/v1/runs/"):
                    self._json(*server.approval_answer(self.path, body))
                    server.approved.set()
                    return
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.send_header("Transfer-Encoding", "chunked")
                self.end_headers()
                frames = server.frames() if callable(server.frames) else server.frames
                try:
                    for frame in frames:
                        server.sent += 1  # counted before the write, so a client that read it sees it counted
                        self.wfile.write(b"%x\r\n%s\r\n" % (len(frame), frame))
                        self.wfile.flush()
                    self.wfile.write(b"0\r\n\r\n")
                    self.wfile.flush()
                except (BrokenPipeError, ConnectionResetError):
                    pass  # the bridge hung up

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.httpd.daemon_threads = True
        self.url = f"http://127.0.0.1:{self.httpd.server_port}"
        threading.Thread(target=self.httpd.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()

    def close(self):
        self.stop.set()
        self.httpd.shutdown()
        self.httpd.server_close()


@pytest.fixture
def stream_api():
    server = FakeStreamingHermesApi()
    yield server
    server.close()


@pytest.fixture
def key_file(tmp_path: Path) -> Path:
    path = tmp_path / "console-api.key"
    path.write_text("test-key\n")
    return path


class StreamingFakeBridge:
    """A bridge with ``chat_stream``: replays ``events``; ``chat`` must not be used for streams."""

    name = "fake-stream"

    def __init__(self, events: list[tuple[str, dict]]):
        self.events = events
        self.calls: list[tuple[str, str | None]] = []

    def available(self) -> bool:
        return True

    def chat(self, message: str, session_id: str | None = None) -> dict:
        raise AssertionError("the stream route must use chat_stream")

    def chat_stream(self, message: str, session_id: str | None = None):
        self.calls.append((message, session_id))
        yield from self.events


# ----------------------------------------------------------------------------- route
def test_chat_stream_sends_one_done_event_for_a_bridge_without_streaming(settings):
    with TestClient(create_app(settings, bridge=FakeBridge())) as c:
        events = _stream(c, {"message": "plan", "session_id": "s1"})
    assert events == [{"event": "done", "data": {"reply": "echo: plan", "session_id": "s1"}}]


def test_chat_stream_forwards_a_streaming_bridges_events_in_order(settings):
    bridge = StreamingFakeBridge([
        ("progress", {"tool": "terminal", "preview": "git status"}),
        ("delta", {"text": "Resume "}),
        ("delta", {"text": "heartbeat-console."}),
        ("done", {"reply": "Resume heartbeat-console.", "session_id": "console-1"}),
    ])
    with TestClient(create_app(settings, bridge=bridge)) as c:
        events = _stream(c, {"message": "what first?"})
    assert events == [
        {"event": "progress", "data": {"tool": "terminal", "preview": "git status"}},
        {"event": "delta", "data": {"text": "Resume "}},
        {"event": "delta", "data": {"text": "heartbeat-console."}},
        {"event": "done", "data": {"reply": "Resume heartbeat-console.", "session_id": "console-1"}},
    ]
    assert bridge.calls == [("what first?", None)]


class SessionlessBridge(FakeBridge):
    def chat(self, message: str, session_id: str | None = None) -> dict:
        return {"reply": "ok"}


def test_chat_stream_done_falls_back_to_the_request_session_id_like_chat(settings):
    with TestClient(create_app(settings, bridge=SessionlessBridge())) as c:
        assert _stream(c, {"message": "hi", "session_id": "s9"}) == [{"event": "done", "data": {"reply": "ok", "session_id": "s9"}}]
        assert _stream(c, {"message": "hi"}) == [{"event": "done", "data": {"reply": "ok", "session_id": ""}}]


def test_chat_stream_answers_503_json_before_streaming_when_the_orchestrator_is_unavailable(settings):
    with TestClient(create_app(settings, bridge=NullBridge())) as c:
        r = c.post("/api/chat/stream", json={"message": "hello"})
        assert r.status_code == 503 and r.json() == {"error": "orchestrator not configured"}
        assert c.post("/api/chat/stream", json={}).status_code == 422


class MidTurnFailureBridge(StreamingFakeBridge):
    def chat_stream(self, message: str, session_id: str | None = None):
        yield ("progress", {"tool": "terminal", "preview": "pytest -q"})
        raise BridgeUnavailable("orchestrator turn exceeded the 600 s timeout")


def test_chat_stream_ends_with_an_error_event_when_the_bridge_fails_mid_turn(settings):
    with TestClient(create_app(settings, bridge=MidTurnFailureBridge([]))) as c:
        events = _stream(c, {"message": "run the tests"})
    assert events == [
        {"event": "progress", "data": {"tool": "terminal", "preview": "pytest -q"}},
        {"event": "error", "data": {"error": "orchestrator turn exceeded the 600 s timeout"}},
    ]


class BuggyBridge(FakeBridge):
    def chat(self, message: str, session_id: str | None = None) -> dict:
        raise KeyError("choices")


def test_chat_stream_reports_an_unexpected_bridge_exception_as_an_error_event(settings):
    with TestClient(create_app(settings, bridge=BuggyBridge())) as c:
        events = _stream(c, {"message": "hi"})
    assert events == [{"event": "error", "data": {"error": "orchestrator stream failed: KeyError: 'choices'"}}]


def test_chat_stream_always_ends_with_a_terminal_event(settings):
    bridge = StreamingFakeBridge([("progress", {"tool": "terminal", "preview": "ls"})])  # never says done
    with TestClient(create_app(settings, bridge=bridge)) as c:
        events = _stream(c, {"message": "hi"})
    assert events == [
        {"event": "progress", "data": {"tool": "terminal", "preview": "ls"}},
        {"event": "error", "data": {"error": "orchestrator stream ended without a reply"}},
    ]


# ----------------------------------------------------------------------------- astream_chat
async def test_astream_chat_finishes_the_turn_after_the_client_goes_away():
    """Like a POST /api/chat whose caller left, the orchestrator's turn runs to completion: closing
    the upstream stream early would make Hermes interrupt the agent mid-turn."""
    drained = threading.Event()

    class Bridge(StreamingFakeBridge):
        def chat_stream(self, message: str, session_id: str | None = None):
            yield ("progress", {"tool": "kanban_create", "preview": "C4 live chat progress"})
            yield ("delta", {"text": "Created the card."})
            yield ("done", {"reply": "Created the card.", "session_id": "console-1"})
            drained.set()  # reached only when the bridge stream is consumed to its end

    events = astream_chat(Bridge([]), "create the card")
    assert await anext(events) == ("progress", {"tool": "kanban_create", "preview": "C4 live chat progress"})
    await events.aclose()  # the browser went away mid-turn
    assert await asyncio.to_thread(drained.wait, 2)


async def test_astream_chat_never_runs_the_bridge_on_the_event_loop():
    """Pin (met by the pump thread): a turn blocks for minutes; the loop must keep serving."""
    release = threading.Event()

    class SlowBridge(FakeBridge):
        def chat(self, message: str, session_id: str | None = None) -> dict:
            released = release.wait(2)  # only the event loop below can set it in time
            return {"reply": "released" if released else "the bridge blocked the event loop", "session_id": "s"}

    first = asyncio.ensure_future(anext(astream_chat(SlowBridge(), "hi")))
    await asyncio.sleep(0.05)  # runs only while the bridge is blocked somewhere else
    release.set()
    assert await first == ("done", {"reply": "released", "session_id": "s"})


# ----------------------------------------------------------------------------- HermesApiBridge.chat_stream
def test_api_bridge_chat_stream_posts_a_streaming_completion_and_yields_deltas_then_done(stream_api, key_file):
    stream_api.frames = [chunk({"role": "assistant"}), chunk({"content": "Resume "}), chunk({"content": "heartbeat-console."}),
                         chunk({}, "stop", usage=USAGE), DONE]
    bridge = HermesApiBridge(url=stream_api.url, key_file=key_file)

    events = list(bridge.chat_stream("what first?"))

    sid = events[-1][1]["session_id"]
    assert sid.startswith("console-") and len(sid) > len("console-")
    assert events == [
        ("delta", {"text": "Resume "}),
        ("delta", {"text": "heartbeat-console."}),
        ("done", {"reply": "Resume heartbeat-console.", "session_id": sid}),
    ]
    req = stream_api.requests[-1]
    assert req["path"] == "/v1/chat/completions"
    assert req["body"] == {"model": "orchestrator", "messages": [{"role": "user", "content": "what first?"}], "stream": True}
    assert req["headers"]["Authorization"] == "Bearer test-key"
    assert req["headers"]["X-Hermes-Session-Id"] == sid
    assert req["headers"]["X-Hermes-Session-Key"] == "heartbeat-console"


def tool_progress(tool: str, label: str | None = None, call_id: str = "call_1", status: str = "running") -> bytes:
    """``hermes.tool.progress``: running frames carry emoji + label (the tool preview), completed ones don't."""
    data = {"tool": tool, "emoji": "\U0001f4bb", "label": label or tool, "toolCallId": call_id, "status": status}
    if status != "running":
        data = {"tool": tool, "toolCallId": call_id, "status": status}
    return sse(data, event="hermes.tool.progress")


def test_api_bridge_chat_stream_turns_started_tools_into_progress_events(stream_api, key_file):
    stream_api.frames = [
        chunk({"role": "assistant"}),
        tool_progress("terminal", "git status --short"),
        KEEPALIVE,
        tool_progress("terminal", status="completed"),
        chunk({"reasoning_content": "The tree is clean."}),
        tool_progress("read_file", call_id="call_2"),  # no preview: the label is the tool name
        chunk({"content": "Clean."}),
        chunk({}, "stop", usage=USAGE),
        DONE,
    ]
    events = list(HermesApiBridge(url=stream_api.url, key_file=key_file).chat_stream("status?"))
    assert events[:-1] == [
        ("progress", {"tool": "terminal", "preview": "git status --short"}),
        ("progress", {"tool": "read_file", "preview": ""}),
        ("delta", {"text": "Clean."}),
    ]
    assert events[-1][0] == "done" and events[-1][1]["reply"] == "Clean."


def test_api_bridge_chat_stream_yields_each_event_while_the_turn_is_still_running(stream_api, key_file):
    """Pin: events are forwarded as Hermes sends them, not after the turn ends."""
    hold = threading.Event()

    def frames():
        yield tool_progress("terminal", "pytest -q")
        hold.wait(5)  # Hermes is still running the tool
        yield from (chunk({"content": "All green."}), chunk({}, "stop", usage=USAGE), DONE)

    stream_api.frames = frames
    events = HermesApiBridge(url=stream_api.url, key_file=key_file).chat_stream("run the tests")
    assert next(events) == ("progress", {"tool": "terminal", "preview": "pytest -q"})
    assert stream_api.sent == 1  # the rest of the turn has not been sent yet
    hold.set()
    assert [name for name, _ in events] == ["delta", "done"]


def test_api_bridge_chat_stream_raises_on_a_rejected_key(stream_api, tmp_path: Path):
    wrong = tmp_path / "wrong.key"
    wrong.write_text("nope\n")
    with pytest.raises(BridgeUnavailable, match="HTTP 401"):
        list(HermesApiBridge(url=stream_api.url, key_file=wrong).chat_stream("hello"))


def test_api_bridge_chat_stream_raises_when_the_server_is_down(key_file):
    with pytest.raises(BridgeUnavailable, match="unreachable"):
        list(HermesApiBridge(url="http://127.0.0.1:9", key_file=key_file, timeout=0.5).chat_stream("hello"))


def failed_finish(message: str) -> bytes:
    """The finish chunk of a failed turn: finish_reason "error" plus ``error`` and ``hermes`` extras."""
    return chunk({}, "error", usage=USAGE, error={"message": message, "type": "agent_error"},
                 hermes={"completed": False, "partial": False, "failed": True, "error": message, "error_code": "agent_error"})


def test_api_bridge_chat_stream_flags_an_errored_turn_like_chat(stream_api, key_file):
    stream_api.frames = [chunk({"role": "assistant"}), chunk({"content": "Created 2 of 3 cards."}), failed_finish("provider overloaded"), DONE]
    events = list(HermesApiBridge(url=stream_api.url, key_file=key_file).chat_stream("create the cards"))
    assert events[-1][1]["reply"] == "Created 2 of 3 cards.\n\n[orchestrator turn ended with finish_reason=error]"


def test_api_bridge_chat_stream_raises_when_the_turn_fails_without_a_reply(stream_api, key_file):
    """Non-streaming Hermes answers 502 here (chat() raises); the stream carries the message instead."""
    stream_api.frames = [chunk({"role": "assistant"}), failed_finish("provider overloaded"), DONE]
    with pytest.raises(BridgeUnavailable, match="orchestrator turn failed: provider overloaded"):
        list(HermesApiBridge(url=stream_api.url, key_file=key_file).chat_stream("hi"))


def test_api_bridge_chat_stream_raises_when_the_stream_ends_before_done(stream_api, key_file):
    stream_api.frames = [chunk({"role": "assistant"}), chunk({"content": "Created 1 of"})]  # Hermes went away
    events = HermesApiBridge(url=stream_api.url, key_file=key_file).chat_stream("create the cards")
    assert next(events) == ("delta", {"text": "Created 1 of"})
    with pytest.raises(BridgeUnavailable, match="ended before the turn finished"):
        next(events)


def test_api_bridge_chat_stream_caps_the_turn_at_the_chat_timeout(stream_api, key_file):
    """chat() gives up after ``timeout`` s; Hermes's keepalives must not let a stream outlive it."""

    def frames():
        yield chunk({"role": "assistant"})
        for _ in range(60):  # ~3 s of keepalives, then the fake hangs up (a missing deadline fails, not hangs)
            if stream_api.stop.wait(0.05):
                return
            yield KEEPALIVE

    stream_api.frames = frames
    started = time.monotonic()
    with pytest.raises(BridgeUnavailable, match=r"exceeded the 0\.3 s timeout"):
        list(HermesApiBridge(url=stream_api.url, key_file=key_file, timeout=0.3).chat_stream("hi"))
    assert time.monotonic() - started < 2


def test_api_bridge_chat_stream_keeps_tool_previews_to_one_short_line(stream_api, key_file):
    """The orchestrator profile sets ``display.tool_preview_length: 0`` (unlimited labels): a heredoc
    must not flood the chat with a wall of text."""
    command = "cat > notes.md <<'EOF'\n" + "a line of notes\n" * 40 + "EOF"
    stream_api.frames = [tool_progress("terminal", command), chunk({}, "stop", usage=USAGE), DONE]
    events = list(HermesApiBridge(url=stream_api.url, key_file=key_file).chat_stream("write notes"))
    preview = events[0][1]["preview"]
    assert preview.startswith("cat > notes.md <<'EOF' a line of notes a line of notes")
    assert "\n" not in preview and len(preview) <= 160 and preview.endswith("…")


# approval.request frames as api_server._approval_request_event builds them for a streaming completion
# (run_id = the completion id). Without a session authority the agent's approval entry is relayed as is
# (tools/approval.py data + _ApprovalEntry's request_id / timeout_s):
APPROVAL = {"command": "rm -rf build/", "pattern_key": "recursive_delete", "pattern_keys": ["recursive_delete"],
            "description": "recursive delete", "allow_permanent": True, "allow_session": True,
            "request_id": "5f0c2a9e41d84b7f9a0e6c1d2b3a4f50", "timeout_s": 300,
            "event": "approval.request", "run_id": "chatcmpl-1", "timestamp": 1.0, "session_id": "console-abc",
            "choices": ["once", "session", "always", "deny"]}
# ... and under the gateway's session authority (gateway/session_api_turn.run_api_turn) it is the shared,
# generation-fenced prompt: no pattern keys, plus the execution_generation POST .../approval must echo.
AUTHORITY_APPROVAL = {"execution_generation": 3, "command": "rm -rf /srv/old", "description": "delete in root path",
                      "timeout_s": 300, "request_id": "9d1e7c3b2a6f4e8d", "allow_session": False,
                      "allow_permanent": False, "event": "approval.request", "run_id": "chatcmpl-7",
                      "timestamp": 2.0, "session_id": "console-abc", "choices": ["once", "deny"]}


@pytest.mark.parametrize(("frame", "approval"), [
    (APPROVAL, {"run_id": "chatcmpl-1", "command": "rm -rf build/", "description": "recursive delete",
                "choices": ["once", "session", "always", "deny"], "pattern_key": "recursive_delete",
                "request_id": "5f0c2a9e41d84b7f9a0e6c1d2b3a4f50", "execution_generation": None, "timeout_s": 300}),
    (AUTHORITY_APPROVAL, {"run_id": "chatcmpl-7", "command": "rm -rf /srv/old", "description": "delete in root path",
                          "choices": ["once", "deny"], "pattern_key": None, "request_id": "9d1e7c3b2a6f4e8d",
                          "execution_generation": 3, "timeout_s": 300}),
], ids=["gateway-queue", "session-authority"])
def test_api_bridge_chat_stream_turns_an_approval_request_into_a_progress_line_and_an_approval_event(stream_api, key_file, frame, approval):
    """Streaming turns route dangerous-command approvals to the stream and wait (approvals.timeout) for
    POST /v1/runs/{run_id}/approval: the Console shows one progress line and gets everything it needs to answer."""
    stream_api.frames = [sse(frame, event="approval.request"), chunk({"content": "Deleted."}),
                         chunk({}, "stop", usage=USAGE), DONE]
    events = list(HermesApiBridge(url=stream_api.url, key_file=key_file).chat_stream("clean the build"))
    assert events[:3] == [
        ("progress", {"tool": "approval", "preview": f"{frame['command']} (waiting for approval)"}),
        ("approval", approval),
        ("delta", {"text": "Deleted."}),
    ]
    assert events[3][0] == "done" and len(events) == 4


def test_api_bridge_chat_stream_shows_hermes_status_lines_as_progress(stream_api, key_file):
    """``hermes.status`` says why a stream is quiet (provider wait, retry, compaction)."""
    stream_api.frames = [sse({"kind": "lifecycle", "text": "Provider busy; retrying in 20 s"}, event="hermes.status"),
                         chunk({"content": "Done."}), chunk({}, "stop", usage=USAGE), DONE]
    events = HermesApiBridge(url=stream_api.url, key_file=key_file).chat_stream("hi")
    assert next(events) == ("progress", {"tool": "status", "preview": "Provider busy; retrying in 20 s"})


# ----------------------------------------------------------------------------- app wiring
def test_env_selected_api_bridge_streams_through_the_route_with_session_continuity(monkeypatch, stream_api, key_file, settings):
    """Integration pin: HEARTBEAT_CONSOLE_BRIDGE + ORCHESTRATOR_* env -> POST /api/chat/stream relays the
    (fake) Hermes stream, and a second turn continues the first turn's session like POST /api/chat."""
    monkeypatch.setenv("HEARTBEAT_CONSOLE_BRIDGE", "heartbeat_console.orchestrator:HermesApiBridge")
    monkeypatch.setenv("ORCHESTRATOR_API_URL", stream_api.url)
    monkeypatch.setenv("ORCHESTRATOR_API_KEY_FILE", str(key_file))
    stream_api.frames = [chunk({"role": "assistant"}), tool_progress("read_file", "docs/TODO.md"),
                         chunk({"content": "Heartbeat Console."}), chunk({}, "stop", usage=USAGE), DONE]
    with TestClient(create_app(settings)) as c:
        first = _stream(c, {"message": "priority 1?"})
        sid = first[-1]["data"]["session_id"]
        assert sid.startswith("console-")
        assert first == [
            {"event": "progress", "data": {"tool": "read_file", "preview": "docs/TODO.md"}},
            {"event": "delta", "data": {"text": "Heartbeat Console."}},
            {"event": "done", "data": {"reply": "Heartbeat Console.", "session_id": sid}},
        ]
        second = _stream(c, {"message": "and 2?", "session_id": sid})
    assert second[-1] == {"event": "done", "data": {"reply": "Heartbeat Console.", "session_id": sid}}
    assert [r["headers"]["X-Hermes-Session-Id"] for r in stream_api.requests] == [sid, sid]
    assert all(r["body"]["stream"] is True for r in stream_api.requests)
