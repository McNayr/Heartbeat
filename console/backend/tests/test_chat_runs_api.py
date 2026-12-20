"""The chat runs and history routes (``docs/API_CONTRACT.md`` → "Chat runs and history"): ``POST /api/chat/runs``,
``GET /api/chat/runs[/{id}[/events]]``, ``POST /api/chat/runs/{id}/stop`` and ``GET /api/chat/sessions[/{id}]``,
through ``TestClient`` with fake bridges (the run hub's consumers are real threads over those fakes). Nothing here
talks to a real Hermes."""

from __future__ import annotations

import itertools
import json
import threading
import time
from collections.abc import Sequence

import pytest
from fastapi.testclient import TestClient

from heartbeat_console import lanes
from heartbeat_console.app import create_app
from heartbeat_console.orchestrator import BridgeUnavailable, HermesCliBridge, NullBridge, RunRefused

from .fixtures_hermes import hermes_home  # noqa: F401 (fixture)
from .test_api import settings  # noqa: F401 (fixture: fixture-backed Settings)

CHAT = "console-7a307cb64ec243a3"
RUN_KEYS = {"run_id", "session_id", "status", "active", "message", "started_at", "ended_at", "current", "step_count", "error"}
USAGE = {"input_tokens": 66000, "output_tokens": 12, "total_tokens": 66012}


@pytest.fixture(autouse=True)
def _no_live_herdr_app(monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:
    """A chat's detail joins the lanes for its subject: keep ``herdr-app ls`` off the operator's live window."""
    monkeypatch.setattr(lanes, "herdr_app_binary", lambda configured=None: str(tmp_path / "no-herdr-app"))


def ev(event: str, seq: int, ts: float = 1795123362.2, **fields) -> dict:
    return {"event": event, "run_id": "run_x", "timestamp": ts, **fields, "seq": seq}


# what the live probe streamed for a one-command turn (tool.completed: duration 0, preview "")
TURN = [ev("tool.started", 0, tool="terminal", preview="date +%H:%M", tool_call_id="toolu_01XBgucXQDXbNPNTEBwQgZxs"),
        ev("tool.completed", 1, 1795123362.324, tool="terminal", tool_call_id="toolu_01XBgucXQDXbNPNTEBwQgZxs", duration=0, error=False, preview=""),
        ev("message.delta", 2, delta="It's 17:22."),
        ev("run.completed", 3, 1795123363.0, output="It's 17:22.", usage=USAGE, interrupted=False, partial=False, completed=True)]


class RunsBridge:
    """A chat bridge with the Runs and Sessions API over in-memory data. Each run streams ``TURN``; with ``hold``
    its stream waits for ``release`` first (the run keeps working). ``*_error`` makes that call raise."""

    name = "fake-runs"

    def __init__(self, sessions: Sequence[dict] = (), messages: dict[str, list[dict]] | None = None, *, hold: bool = False) -> None:
        self.sessions = list(sessions)
        self.messages = dict(messages or {})
        self.hold = hold
        self.release = threading.Event()
        self.started: list[tuple[str, str | None]] = []
        self.stopped: list[str] = []
        self.start_error: Exception | None = None
        self.stop_error: Exception | None = None
        self.sessions_error: Exception | None = None

    def available(self) -> bool:
        return True

    def chat(self, message: str, session_id: str | None = None) -> dict:
        raise AssertionError("POST /api/chat/runs must use the Runs API")

    def start_run(self, message: str, session_id: str | None = None) -> dict:
        if self.start_error:
            raise self.start_error
        self.started.append((message, session_id))
        n = len(self.started)
        return {"run_id": f"run_{n}", "session_id": session_id or f"console-{n:016x}"}

    def run_events(self, run_id: str):
        if self.hold and not self.release.wait(5):
            return  # never released: the test failed; end the stream rather than hang
        yield from TURN

    def run_status(self, run_id: str) -> dict:
        return {"status": "completed", "output": "It's 17:22."}

    def stop_run(self, run_id: str) -> dict:
        if self.stop_error:
            raise self.stop_error
        self.stopped.append(run_id)
        return {"run_id": run_id, "status": "stopping"}

    def list_sessions(self, limit: int = 50, offset: int = 0) -> dict:
        if self.sessions_error:
            raise self.sessions_error
        return {"data": self.sessions[offset:offset + limit], "has_more": offset + limit < len(self.sessions)}

    def get_session(self, session_id: str) -> dict:
        if self.sessions_error:
            raise self.sessions_error
        for item in self.sessions:
            if item["id"] == session_id:
                return item
        raise RunRefused(404, f"Session not found: {session_id}")

    def session_messages(self, session_id: str) -> list[dict]:
        return self.messages.get(session_id, [])


class ChatOnlyBridge:
    name = "chat-only"

    def available(self) -> bool:
        return True

    def chat(self, message: str, session_id: str | None = None) -> dict:
        return {"reply": "echo", "session_id": session_id or "s"}


def parse_sse(text: str) -> list[dict]:
    """SSE frames with their ``id``; comments (``: ping``) are skipped."""
    events = []
    for block in text.replace("\r\n", "\n").strip().split("\n\n"):
        event: dict = {}
        for line in block.splitlines():
            field, _, value = line.partition(":")
            if field in ("event", "id"):
                event[field] = value.strip()
            elif field == "data":
                event["data"] = json.loads(value.strip())
        if "event" in event:
            events.append(event)
    return events


def run_events(client: TestClient, run_id: str, query: str = "", headers: dict | None = None) -> list[dict]:
    with client.stream("GET", f"/api/chat/runs/{run_id}/events{query}", headers=headers or {}) as r:
        assert r.status_code == 200 and r.headers["content-type"].startswith("text/event-stream")
        return parse_sse("".join(r.iter_text()))


# ----------------------------------------------------------------------------- POST /api/chat/runs
def test_post_runs_202(settings):
    bridge = RunsBridge()
    with TestClient(create_app(settings, bridge=bridge)) as c:
        r = c.post("/api/chat/runs", json={"message": "what's Nebula Idle doing?"})
        again = c.post("/api/chat/runs", json={"message": "and now?", "session_id": CHAT})

    assert r.status_code == 202
    run = r.json()
    assert set(run) == RUN_KEYS
    assert (run["run_id"], run["session_id"], run["status"], run["active"]) == ("run_1", "console-0000000000000001", "starting", True)
    assert run["message"] == "what's Nebula Idle doing?" and run["step_count"] == 0 and run["error"] is None
    assert again.status_code == 202 and again.json()["session_id"] == CHAT
    assert bridge.started == [("what's Nebula Idle doing?", None), ("and now?", CHAT)]


def test_post_runs_409_when_working(settings):
    bridge = RunsBridge(hold=True)
    with TestClient(create_app(settings, bridge=bridge)) as c:
        first = c.post("/api/chat/runs", json={"message": "one", "session_id": CHAT}).json()
        second = c.post("/api/chat/runs", json={"message": "two", "session_id": CHAT})
        bridge.release.set()

    assert second.status_code == 409
    assert second.json() == {"error": "this chat is still working", "run_id": first["run_id"]}
    assert bridge.started == [("one", CHAT)]


@pytest.mark.parametrize("bridge", [HermesCliBridge(hermes_cmd="/fake/hermes"), ChatOnlyBridge()], ids=["cli", "chat-only"])
def test_post_runs_501_for_cli_bridge(settings, bridge):
    with TestClient(create_app(settings, bridge=bridge)) as c:
        r = c.post("/api/chat/runs", json={"message": "hi"})
    assert r.status_code == 501 and r.json() == {"error": "runs unsupported", "reason": "unsupported"}


def test_post_runs_501_for_a_gateway_without_the_runs_api(settings):
    bridge = RunsBridge()
    bridge.start_error = RunRefused(404, "Not Found")  # an older gateway: no POST /v1/runs
    with TestClient(create_app(settings, bridge=bridge)) as c:
        r = c.post("/api/chat/runs", json={"message": "hi"})
    assert r.status_code == 501 and r.json() == {"error": "runs unsupported", "reason": "unsupported"}


def test_post_runs_502_when_the_gateway_refuses_or_is_down(settings):
    bridge = RunsBridge()
    with TestClient(create_app(settings, bridge=bridge)) as c:
        bridge.start_error = RunRefused(429, "Too many concurrent runs")
        refused = c.post("/api/chat/runs", json={"message": "hi"})
        bridge.start_error = BridgeUnavailable("orchestrator unreachable at http://127.0.0.1:8643: [Errno 111] Connection refused")
        down = c.post("/api/chat/runs", json={"message": "hi", "session_id": CHAT})
        bridge.start_error = None
        retried = c.post("/api/chat/runs", json={"message": "hi", "session_id": CHAT})  # a failed start leaves the chat free

    assert refused.status_code == 502 and refused.json() == {"error": "Too many concurrent runs"}
    assert down.status_code == 502 and down.json() == {"error": "orchestrator unreachable at http://127.0.0.1:8643: [Errno 111] Connection refused"}
    assert retried.status_code == 202


def test_post_runs_503_not_configured(settings):
    with TestClient(create_app(settings, bridge=NullBridge())) as c:
        r = c.post("/api/chat/runs", json={"message": "hello"})
        longest = c.post("/api/chat/runs", json={"message": "x" * 20000})
        invalid = [c.post("/api/chat/runs", json=body).status_code
                   for body in ({}, {"message": ""}, {"message": "x" * 20001}, {"message": 5}, {"message": "hi", "session_id": 7})]

    assert r.status_code == 503 and r.json() == {"error": "orchestrator not configured"}
    assert longest.status_code == 503  # 20000 chars is a valid message
    assert invalid == [422] * 5


# ----------------------------------------------------------------------------- GET /api/chat/runs[/{id}[/events]]
def test_get_runs_active_filter(settings):
    bridge = RunsBridge()
    app = create_app(settings, bridge=bridge)
    # The fake events carry fixed 2026-11-19 stamps and the hub drops finished runs KEEP_S after they end, so the hub's
    # clock ticks on from the fixture's time: on the wall clock this test broke 2 h after the stamps (19:22 AST).
    ticks = itertools.count()
    app.state.chat_runs.clock = lambda: 1795123362.0 + next(ticks) / 1000
    with TestClient(app) as c:
        done = c.post("/api/chat/runs", json={"message": "one", "session_id": "console-000000000000000a"}).json()["run_id"]
        run_events(c, done)  # until its done event
        bridge.hold = True
        working = c.post("/api/chat/runs", json={"message": "two", "session_id": "console-000000000000000b"}).json()["run_id"]
        everything = c.get("/api/chat/runs").json()
        active = c.get("/api/chat/runs?active=1").json()
        bridge.release.set()

    assert [(r["run_id"], r["status"]) for r in everything["runs"]] == [(working, "starting"), (done, "completed")]
    assert all(set(r) == RUN_KEYS for r in everything["runs"])
    assert [r["run_id"] for r in active["runs"]] == [working]


def test_run_detail_404(settings):
    with TestClient(create_app(settings, bridge=RunsBridge())) as c:
        missing = c.get("/api/chat/runs/run_nope")
        missing_events = c.get("/api/chat/runs/run_nope/events")
        run_id = c.post("/api/chat/runs", json={"message": "what time is it?"}).json()["run_id"]
        run_events(c, run_id)
        detail = c.get(f"/api/chat/runs/{run_id}").json()

    assert missing.status_code == 404 and missing.json() == {"error": "run not found"}
    assert missing_events.status_code == 404 and missing_events.json() == {"error": "run not found"}
    assert set(detail) == RUN_KEYS | {"steps", "reply", "approval", "last_seq"}
    assert (detail["status"], detail["reply"], detail["approval"], detail["last_seq"]) == ("completed", "It's 17:22.", None, 3)
    assert detail["steps"] == [{"id": "toolu_01XBgucXQDXbNPNTEBwQgZxs", "seq": 2, "kind": "tool", "tool": "terminal", "label": "date +%H:%M",
                                "status": "ok", "started_at": 1795123362.2, "ended_at": 1795123362.324, "duration_s": 0.124, "result": None}]


def test_run_events_sse_replays_with_ids_and_ends_after_done(settings):
    with TestClient(create_app(settings, bridge=RunsBridge())) as c:
        run = c.post("/api/chat/runs", json={"message": "what time is it?", "session_id": CHAT}).json()
        events = run_events(c, run["run_id"])
        later = run_events(c, run["run_id"], "?after=1")
        resumed = run_events(c, run["run_id"], headers={"Last-Event-ID": "2"})  # a browser EventSource reconnecting
        bad_after = c.get(f"/api/chat/runs/{run['run_id']}/events?after=-2")

    assert [e["event"] for e in events] == ["status", "step", "step", "done"]
    assert [e["id"] for e in events] == ["0", "1", "2", "3"]
    assert all(e["data"]["seq"] == int(e["id"]) for e in events)
    assert events[0]["data"] == {"seq": 0, "status": "running", "note": None}
    assert events[-1]["data"] == {"seq": 3, "run_id": run["run_id"], "session_id": CHAT, "status": "completed", "reply": "It's 17:22.",
                                  "error": None, "usage": USAGE}
    assert [e["id"] for e in later] == ["2", "3"]
    assert [e["id"] for e in resumed] == ["3"]
    assert bad_after.status_code == 422


# ----------------------------------------------------------------------------- POST /api/chat/runs/{id}/stop
def test_stop_202_404_409(settings):
    bridge = RunsBridge(hold=True)
    with TestClient(create_app(settings, bridge=bridge)) as c:
        run_id = c.post("/api/chat/runs", json={"message": "long job", "session_id": CHAT}).json()["run_id"]
        stopping = c.post(f"/api/chat/runs/{run_id}/stop")
        status = c.get(f"/api/chat/runs/{run_id}").json()["status"]
        unknown = c.post("/api/chat/runs/run_nope/stop")
        bridge.release.set()
        run_events(c, run_id)
        finished = c.post(f"/api/chat/runs/{run_id}/stop")

        bridge.hold, bridge.release = True, threading.Event()
        other = c.post("/api/chat/runs", json={"message": "again", "session_id": CHAT}).json()["run_id"]
        bridge.stop_error = BridgeUnavailable("orchestrator unreachable at http://127.0.0.1:8643: timed out")
        down = c.post(f"/api/chat/runs/{other}/stop")
        bridge.stop_error = RunRefused(404, f"Run not found: {other}")
        forgotten = c.post(f"/api/chat/runs/{other}/stop")
        bridge.release.set()

    assert stopping.status_code == 202 and stopping.json() == {"run_id": run_id, "status": "stopping"}
    assert status == "stopping" and bridge.stopped == [run_id]
    assert unknown.status_code == 404 and unknown.json() == {"error": "run not found"}
    assert finished.status_code == 409 and finished.json() == {"error": "run already finished"}
    assert down.status_code == 502 and down.json() == {"error": "orchestrator unreachable at http://127.0.0.1:8643: timed out"}
    assert forgotten.status_code == 404 and forgotten.json() == {"error": f"Run not found: {other}"}


# ----------------------------------------------------------------------------- GET /api/chat/sessions[/{id}]
SESSIONS = [
    {"id": CHAT, "source": "api_server", "title": "Nebula idle status check", "started_at": 1795108701.7, "message_count": 3,
     "tool_call_count": 1, "parent_session_id": None, "last_active": 1795122740.2, "preview": "status of nebula idle"},
    {"id": "api_1795123360_ab12cd34", "source": "api_server", "title": "an API client", "started_at": 1795123360.0, "message_count": 2,
     "tool_call_count": 0, "parent_session_id": None, "last_active": 1795123365.0, "preview": "hi"},
    {"id": "console-4ea28f537bef487f", "source": "api_server", "title": None, "started_at": 1795099473.0, "message_count": 7,
     "tool_call_count": 2, "parent_session_id": None, "last_active": 1795099481.7, "preview": "What is the Nebula Idle session doing"},
]
MESSAGES = {CHAT: [
    {"id": 171, "role": "user", "content": "status of nebula idle", "timestamp": 1795108701.8},
    {"id": 172, "role": "assistant", "content": "", "timestamp": 1795108702.0, "finish_reason": "tool_calls",
     "tool_calls": [{"id": "toolu_1", "call_id": "toolu_1", "type": "function",
                     "function": {"name": "terminal", "arguments": "{\"command\": \"hc read t31 --lines 40\"}"}}]},
    {"id": 173, "role": "tool", "content": "{\"output\": \"working\", \"exit_code\": 0, \"error\": null}", "tool_call_id": "toolu_1",
     "tool_name": "terminal", "timestamp": 1795108703.0},
    {"id": 174, "role": "assistant", "content": "Nebula Idle (t31) is working.", "timestamp": 1795108704.0, "finish_reason": "stop"},
    {"id": 175, "role": "session_meta", "content": None, "timestamp": 1795108704.1},
]}


def test_sessions_list_and_detail(settings):
    with TestClient(create_app(settings, bridge=RunsBridge(SESSIONS, MESSAGES))) as c:
        listed = c.get("/api/chat/sessions")
        one = c.get("/api/chat/sessions?limit=1").json()
        bad_limits = [c.get(f"/api/chat/sessions?limit={n}").status_code for n in (0, 201)]
        detail = c.get(f"/api/chat/sessions/{CHAT}")
        not_console = c.get("/api/chat/sessions/api_1795123360_ab12cd34")
        unknown = c.get("/api/chat/sessions/console-0000000000000404")

    assert listed.status_code == 200
    assert listed.json() == {"sessions": [
        {"id": CHAT, "title": "Nebula idle status check", "started_at": 1795108701.7, "message_count": 3, "tool_call_count": 1, "active_run_id": None},
        {"id": "console-4ea28f537bef487f", "title": "What is the Nebula Idle session doing", "started_at": 1795099473.0, "message_count": 7,
         "tool_call_count": 2, "active_run_id": None},
    ]}
    assert [s["id"] for s in one["sessions"]] == [CHAT]
    assert bad_limits == [422, 422]
    assert detail.status_code == 200
    body = detail.json()
    assert body["session"]["id"] == CHAT and body["session"]["active_run_id"] is None
    assert body["messages"] == [{"role": "user", "text": "status of nebula idle", "at": 1795108701.8},
                                {"role": "assistant", "text": "Nebula Idle (t31) is working.", "at": 1795108704.0}]
    assert [(s["label"], s["status"], s["result"]) for s in body["turns"][0]["steps"]] == [
        ("hc read t31 --lines 40", "ok", "working")]  # a terminal result reads as its output
    assert not_console.status_code == 404 and not_console.json() == {"error": "chat not found"}
    assert unknown.status_code == 404 and unknown.json() == {"error": "chat not found"}


def test_session_detail_subject_comes_from_the_cached_lanes_join(settings):
    """The fixture workspace's projects are Alpha, Beta Two and Gamma Tool; herdr-app lists no spaces."""
    calls: list[int] = []

    def herdr_app_ls() -> str:
        calls.append(1)
        return json.dumps({"spaces": []})

    beta = {**SESSIONS[0], "title": "Beta Two build check"}
    bridge = RunsBridge([beta, SESSIONS[2]], MESSAGES)
    with TestClient(create_app(settings, bridge=bridge, herdr_app_ls=herdr_app_ls)) as c:
        about_beta = c.get(f"/api/chat/sessions/{CHAT}").json()
        about_nothing = c.get("/api/chat/sessions/console-4ea28f537bef487f").json()
        row = next(r for r in c.get("/api/lanes").json()["lanes"] if r["name"] == "Beta Two")

    assert about_beta["subject"] == {"lane": row["lane"], "project": row["project"], "name": "Beta Two", "matched": "title"}
    assert about_nothing["subject"] is None  # "What is the Nebula Idle session doing": no such project here
    assert calls == [1]  # both details and /api/lanes share the join cached under "lanes"


@pytest.mark.parametrize(("error", "status", "body"), [
    (BridgeUnavailable("orchestrator unreachable at http://127.0.0.1:8643: [Errno 111] Connection refused"), 502,
     {"error": "orchestrator unreachable at http://127.0.0.1:8643: [Errno 111] Connection refused"}),
    (RunRefused(503, "Session database unavailable"), 502, {"error": "Session database unavailable"}),
    (RunRefused(404, "Not Found"), 501, {"error": "chat history unsupported", "reason": "unsupported"}),  # an older gateway
], ids=["unreachable", "refused", "no-sessions-api"])
def test_sessions_map_bridge_errors_to_502(settings, error, status, body):
    bridge = RunsBridge(SESSIONS, MESSAGES)
    bridge.sessions_error = error
    with TestClient(create_app(settings, bridge=bridge)) as c:
        listed = c.get("/api/chat/sessions")
        detail = c.get(f"/api/chat/sessions/{CHAT}")
    assert (listed.status_code, listed.json()) == (status, body)
    assert (detail.status_code, detail.json()) == ((404, {"error": "chat not found"}) if status == 501 else (status, body))


@pytest.mark.parametrize(("bridge", "status", "body"), [
    (NullBridge(), 503, {"error": "orchestrator not configured"}),
    (HermesCliBridge(hermes_cmd="/fake/hermes"), 501, {"error": "chat history unsupported", "reason": "unsupported"}),
    (ChatOnlyBridge(), 501, {"error": "chat history unsupported", "reason": "unsupported"}),
], ids=["null", "cli", "chat-only"])
def test_sessions_need_a_bridge_with_the_sessions_api(settings, bridge, status, body):
    with TestClient(create_app(settings, bridge=bridge)) as c:
        for path in ("/api/chat/sessions", f"/api/chat/sessions/{CHAT}"):
            r = c.get(path)
            assert (r.status_code, r.json()) == (status, body)


# ----------------------------------------------------------------------------- live updates
def test_events_stream_carries_chat_event(settings):
    settings.poll_interval = 5.0  # the poll must not fire before the pushed events
    app = create_app(settings, bridge=RunsBridge())
    with TestClient(app) as c:

        def post_once_subscribed() -> None:  # a condition, not a timer: the browser is listening, then a run starts
            deadline = time.monotonic() + 5
            while not app.state.hub._subscribers and time.monotonic() < deadline:
                time.sleep(0.005)
            c.post("/api/chat/runs", json={"message": "hi"})

        poster = threading.Thread(target=post_once_subscribed)
        started = time.monotonic()
        poster.start()
        with c.stream("GET", "/api/events?max_events=4") as r:
            events = parse_sse("".join(r.iter_text()))
        poster.join()

    chats = [e for e in events if e["event"] == "chat"]
    assert events[0]["event"] == "hello" and chats  # the run's start (and its status changes) reach the browsers
    assert all(e["data"]["reason"] == "run" and e["data"]["ts"] for e in chats)
    assert time.monotonic() - started < 4.0  # pushed, not the 5 s poll
