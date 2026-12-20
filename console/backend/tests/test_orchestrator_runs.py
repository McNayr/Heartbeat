"""``HermesApiBridge``'s Runs and Sessions calls, the transport of the chat run hub and the chat history:
``POST /v1/runs``, ``GET /v1/runs/{id}/events``, ``GET /v1/runs/{id}``, ``POST /v1/runs/{id}/stop``,
``GET /api/sessions``, ``GET /api/sessions/{id}/messages`` and ``GET /api/sessions/{id}``. A loopback fake of
the orchestrator gateway only: nothing here talks to a real Hermes."""

from __future__ import annotations

import json
import re
import threading
import urllib.parse
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from heartbeat_console.orchestrator import BridgeUnavailable, HermesApiBridge, RunRefused

KEY = "test-key-0123456789"


def hermes_error(message: str, code: str | None = None) -> dict:
    """Hermes' OpenAI-style error envelope (api_server._openai_error)."""
    return {"error": {"message": message, "type": "invalid_request_error", "param": None, "code": code}}


def sse_payload(payload: dict, seq: int) -> bytes:
    """One run event as api_server_runs._handle_run_events writes it: ``id: <seq>`` + ``data: <json>``
    (no ``event:`` line, so SSE calls it ``message``; the JSON ``event`` field is the type)."""
    return f"id: {seq}\ndata: {json.dumps({**payload, 'seq': seq})}\n\n".encode()


# ----------------------------------------------------------------------------- fake gateway
class FakeRunsApi:
    """Loopback stand-in for the orchestrator gateway's Runs and Sessions API. Shapes from
    gateway/platforms/api_server_runs.py and api_server.py, and a read-only probe on 2026-11-19.

    ``frames`` is the body of ``GET /v1/runs/{id}/events`` (sent as one flushed chunk per frame);
    ``sessions`` backs ``GET /api/sessions``; ``messages[session_id]`` backs the messages pages, at most
    ``page_cap`` rows each (Hermes caps a page at 500); ``refusal(handler)`` may answer any request with
    ``(status, body)`` instead."""

    def __init__(self, key: str = KEY):
        self.key = key
        self.requests: list[dict] = []
        self.frames: list[bytes] = []
        self.sessions: list[dict] = []
        self.messages: dict[str, list[dict]] = {}
        self.page_cap = 500
        self.status = {"object": "hermes.run", "run_id": "run_abc", "status": "running", "session_id": "console-0123456789abcdef"}
        self.refusal: Callable[[BaseHTTPRequestHandler], tuple[int, dict | str] | None] = lambda handler: None
        server = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *args):  # silence
                pass

            def _send(self, status: int, payload: dict | str):
                data = (payload if isinstance(payload, str) else json.dumps(payload)).encode()
                self.send_response(status)
                self.send_header("Content-Type", "text/plain" if isinstance(payload, str) else "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def _admit(self, body: dict | None) -> bool:
                url = urllib.parse.urlsplit(self.path)
                server.requests.append({"method": self.command, "path": url.path, "query": urllib.parse.parse_qs(url.query),
                                        "headers": dict(self.headers), "body": body})
                if self.headers.get("Authorization") != f"Bearer {server.key}":
                    self._send(401, hermes_error("Invalid API key", "invalid_api_key"))
                    return False
                if (refusal := server.refusal(self)) is not None:
                    self._send(*refusal)
                    return False
                return True

            def do_POST(self):
                length = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(length) or b"{}")
                if not self._admit(body):
                    return
                path = urllib.parse.urlsplit(self.path).path
                if path == "/v1/runs":
                    self._send(202, {"run_id": "run_abc", "status": "started", "replayed": False})
                elif re.fullmatch(r"/v1/runs/[^/]+/stop", path):
                    self._send(200, {"run_id": path.split("/")[3], "status": "stopping"})
                else:
                    self._send(404, hermes_error("not found"))

            def do_GET(self):
                if not self._admit(None):
                    return
                url = urllib.parse.urlsplit(self.path)
                query = urllib.parse.parse_qs(url.query)
                parts = url.path.split("/")
                if re.fullmatch(r"/v1/runs/[^/]+/events", url.path):
                    self._stream()
                elif re.fullmatch(r"/v1/runs/[^/]+", url.path):
                    self._send(200, server.status)
                elif url.path == "/api/sessions":
                    limit, offset = int(query["limit"][0]), int(query["offset"][0])
                    page = server.sessions[offset:offset + limit]
                    self._send(200, {"object": "list", "data": page, "limit": limit, "offset": offset,
                                     "has_more": offset + limit < len(server.sessions)})
                elif re.fullmatch(r"/api/sessions/[^/]+/messages", url.path) and parts[3] in server.messages:
                    rows = server.messages[parts[3]]
                    limit = min(int(query.get("limit", ["500"])[0]), server.page_cap)
                    offset = int(query.get("offset", ["0"])[0])
                    page = rows[offset:offset + limit]
                    self._send(200, {"object": "list", "session_id": parts[3], "data": page,
                                     "pagination": {"limit": limit, "offset": offset, "order": "oldest", "returned": len(page)}})
                elif re.fullmatch(r"/api/sessions/[^/]+", url.path) and parts[3] in server.messages:
                    self._send(200, {"object": "hermes.session", "session": {"id": parts[3], "title": "Nebula idle status check"}})
                else:
                    self._send(404, hermes_error(f"Session not found: {parts[-1]}", "session_not_found"))

            def _stream(self):
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.send_header("Transfer-Encoding", "chunked")
                self.end_headers()
                try:
                    for frame in [b": open\n\n", *server.frames, b": stream closed\n\n"]:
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
        self.httpd.shutdown()
        self.httpd.server_close()


@pytest.fixture
def api():
    server = FakeRunsApi()
    yield server
    server.close()


@pytest.fixture
def key_file(tmp_path: Path) -> Path:
    path = tmp_path / ".env"
    path.write_text(f"API_SERVER_ENABLED=true\nAPI_SERVER_KEY={KEY}\n")
    return path


@pytest.fixture
def bridge(api: FakeRunsApi, key_file: Path) -> HermesApiBridge:
    return HermesApiBridge(url=api.url, key_file=key_file)


# ----------------------------------------------------------------------------- runs
def test_start_run_posts_input_and_session_id(api: FakeRunsApi, bridge: HermesApiBridge):
    started = bridge.start_run("what's Nebula Idle doing?", "console-7a307cb64ec243a3")

    assert started == {"run_id": "run_abc", "session_id": "console-7a307cb64ec243a3"}
    req = api.requests[-1]
    assert (req["method"], req["path"]) == ("POST", "/v1/runs")
    assert req["body"] == {"input": "what's Nebula Idle doing?", "session_id": "console-7a307cb64ec243a3"}
    assert req["headers"]["Authorization"] == f"Bearer {KEY}"
    assert req["headers"]["X-Hermes-Session-Key"] == "heartbeat-console"


def test_start_run_makes_console_session_id_when_none(api: FakeRunsApi, bridge: HermesApiBridge):
    started = bridge.start_run("hello", None)

    assert re.fullmatch(r"^console-[0-9a-f]{16}$", started["session_id"])
    assert api.requests[-1]["body"]["session_id"] == started["session_id"]
    assert bridge.start_run("hello again", None)["session_id"] != started["session_id"]


def test_run_events_yields_payloads_and_skips_keepalives(api: FakeRunsApi, bridge: HermesApiBridge):
    started = {"event": "tool.started", "run_id": "run_abc", "timestamp": 1795123362.2, "tool": "terminal",
               "preview": "date +%H:%M", "tool_call_id": "toolu_01XBgucXQDXbNPNTEBwQgZxs"}
    completed = {"event": "run.completed", "run_id": "run_abc", "timestamp": 1795123363.0, "output": "It's 17:22.",
                 "usage": {"input_tokens": 66000, "output_tokens": 12, "total_tokens": 66012}, "interrupted": False}
    api.frames = [sse_payload(started, 0), b": keepalive\n\n", sse_payload(completed, 1)]

    events = list(bridge.run_events("run_abc"))

    assert events == [{**started, "seq": 0}, {**completed, "seq": 1}]
    req = api.requests[-1]
    assert (req["method"], req["path"]) == ("GET", "/v1/runs/run_abc/events")
    assert req["headers"]["Authorization"] == f"Bearer {KEY}"


def test_run_status_reads_the_run(api: FakeRunsApi, bridge: HermesApiBridge):
    api.status = {"object": "hermes.run", "run_id": "run_abc", "status": "completed", "output": "Done.",
                  "session_id": "console-7a307cb64ec243a3", "usage": {"total_tokens": 9}}

    assert bridge.run_status("run_abc") == api.status
    assert (api.requests[-1]["method"], api.requests[-1]["path"]) == ("GET", "/v1/runs/run_abc")


def test_stop_run_posts_stop(api: FakeRunsApi, bridge: HermesApiBridge):
    assert bridge.stop_run("run_abc") == {"run_id": "run_abc", "status": "stopping"}
    req = api.requests[-1]
    assert (req["method"], req["path"]) == ("POST", "/v1/runs/run_abc/stop")
    assert req["headers"]["Authorization"] == f"Bearer {KEY}"


def test_run_ids_stay_inside_their_path_segment(api: FakeRunsApi, bridge: HermesApiBridge):
    bridge.stop_run("run_abc/../../v1/runs")
    assert api.requests[-1]["path"] == "/v1/runs/run_abc%2F..%2F..%2Fv1%2Fruns/stop"


# ----------------------------------------------------------------------------- sessions
def test_list_sessions_passes_limit_and_offset(api: FakeRunsApi, bridge: HermesApiBridge):
    api.sessions = [{"id": f"console-{n:016x}", "title": f"chat {n}"} for n in range(7)]

    page = bridge.list_sessions(limit=2, offset=4)

    assert page == {"data": api.sessions[4:6], "has_more": True}
    req = api.requests[-1]
    assert (req["method"], req["path"], req["query"]) == ("GET", "/api/sessions", {"limit": ["2"], "offset": ["4"]})
    assert bridge.list_sessions(limit=100, offset=6) == {"data": api.sessions[6:], "has_more": False}


def test_session_messages_reads_all_pages(api: FakeRunsApi, bridge: HermesApiBridge):
    rows = [{"id": n, "role": "user" if n % 2 == 0 else "assistant", "content": f"message {n}", "timestamp": 100.0 + n} for n in range(5)]
    api.messages["console-7a307cb64ec243a3"] = rows
    api.page_cap = 2  # the gateway answers fewer rows than asked for: the pagination object says how many

    assert bridge.session_messages("console-7a307cb64ec243a3") == rows
    pages = [r["query"] for r in api.requests if r["path"] == "/api/sessions/console-7a307cb64ec243a3/messages"]
    assert [q["offset"] for q in pages] == [["0"], ["2"], ["4"]]
    assert all(q["order"] == ["oldest"] for q in pages)  # Hermes' default page is the LATEST 500 messages


def test_get_session_returns_the_session_object(api: FakeRunsApi, bridge: HermesApiBridge):
    api.messages["console-7a307cb64ec243a3"] = []
    assert bridge.get_session("console-7a307cb64ec243a3") == {"id": "console-7a307cb64ec243a3", "title": "Nebula idle status check"}


# ----------------------------------------------------------------------------- errors
@pytest.mark.parametrize(("call", "answer", "status", "text"), [
    (lambda b: b.start_run("hi", None), (429, hermes_error("Too many concurrent runs", "rate_limit_exceeded")), 429, "Too many concurrent runs"),
    (lambda b: b.run_status("run_gone"), (404, hermes_error("Run not found: run_gone", "run_not_found")), 404, "Run not found: run_gone"),
    (lambda b: list(b.run_events("run_gone")), (404, hermes_error("Run not found: run_gone", "run_not_found")), 404, "Run not found: run_gone"),
    (lambda b: b.stop_run("run_abc"), (409, {"error": "run is not active"}), 409, "run is not active"),
    (lambda b: b.list_sessions(50, 0), (503, hermes_error("Session database unavailable", "session_db_unavailable")), 503, "Session database unavailable"),
    (lambda b: b.session_messages("console-x"), (500, "Internal Server Error"), 500, "orchestrator API answered HTTP 500: Internal Server Error"),
], ids=["start", "status", "events", "stop", "sessions", "plain-text"])
def test_refusal_carries_status_and_hermes_error_text(api: FakeRunsApi, bridge: HermesApiBridge, call, answer, status, text):
    api.refusal = lambda handler: answer

    with pytest.raises(RunRefused) as refused:
        call(bridge)

    assert refused.value.status == status
    assert str(refused.value) == text
    assert isinstance(refused.value, BridgeUnavailable)  # every existing BridgeUnavailable handler still catches it


def test_an_unknown_session_is_a_404_refusal(bridge: HermesApiBridge):
    with pytest.raises(RunRefused) as refused:
        bridge.get_session("console-0000000000000000")
    assert refused.value.status == 404 and str(refused.value) == "Session not found: console-0000000000000000"


def test_unreachable_gateway_is_bridge_unavailable_not_a_refusal(key_file: Path):
    bridge = HermesApiBridge(url="http://127.0.0.1:9", key_file=key_file, timeout=0.5)
    for call in (lambda: bridge.start_run("hi", None), lambda: list(bridge.run_events("run_abc")), lambda: bridge.list_sessions(50, 0)):
        with pytest.raises(BridgeUnavailable, match="unreachable") as failure:
            call()
        assert not isinstance(failure.value, RunRefused)


def test_key_never_appears_in_errors(api: FakeRunsApi, bridge: HermesApiBridge, key_file: Path):
    """A gateway (or proxy) that echoes the request back must not leak the key into the Console's error texts,
    which reach the browser as 502 bodies."""
    api.refusal = lambda handler: (403, hermes_error(f"refused {handler.headers['Authorization']} for {handler.path}"))
    calls = [lambda b: b.start_run("hi", None), lambda b: list(b.run_events("run_abc")), lambda b: b.run_status("run_abc"),
             lambda b: b.stop_run("run_abc"), lambda b: b.list_sessions(50, 0), lambda b: b.session_messages("console-x"),
             lambda b: b.get_session("console-x")]
    for call in calls:
        with pytest.raises(RunRefused) as refused:
            call(bridge)
        assert KEY not in str(refused.value) and "refused Bearer" in str(refused.value)

    api.refusal = lambda handler: (502, f"upstream said: Authorization: {handler.headers['Authorization']}")
    with pytest.raises(RunRefused) as refused:
        bridge.start_run("hi", None)
    assert KEY not in str(refused.value)

    with pytest.raises(BridgeUnavailable) as unreachable:
        HermesApiBridge(url="http://127.0.0.1:9", key_file=key_file, timeout=0.5).start_run("hi", None)
    assert KEY not in str(unreachable.value)
