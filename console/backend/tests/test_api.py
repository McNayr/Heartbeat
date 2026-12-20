"""HTTP contract tests: every endpoint in docs/API_CONTRACT.md against fixture-backed sources."""

from __future__ import annotations

import json
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from heartbeat_console import __version__
from heartbeat_console.app import create_app
from heartbeat_console.cache import TTLCache
from heartbeat_console.config import Settings
from heartbeat_console.orchestrator import BridgeUnavailable, NullBridge, OrchestratorBridge
from heartbeat_console.sources import heartbeat as hb
from heartbeat_console.sources import herdr as hd
from heartbeat_console.sources.registry import Sources, build_sources

from .fixtures_antigravity import NOW as AGY_NOW
from .fixtures_antigravity import build_agy_store
from .fixtures_hermes import NOW, hermes_home  # noqa: F401 (fixture)
from .test_herdr_source import ReplayTransport

FIXTURES = Path(__file__).parent / "fixtures"
SOURCE_KEYS = ("heartbeat", "herdr", "hermes", "claude_code", "codex", "antigravity")


@pytest.fixture
def settings(workspace: Path, hermes_home: Path, tmp_path: Path) -> Settings:
    return Settings(
        heartbeat_workspace=workspace,
        hermes_bag_dir=tmp_path / "no-hermes-bag",  # forces the brief-parser fallback
        hermes_home=hermes_home,
        claude_home=FIXTURES / "claude",
        codex_home=FIXTURES / "codex",
        antigravity_home=build_agy_store(tmp_path / "antigravity-cli"),
        herdr_socket=tmp_path / "missing.sock",
        frontend_dist=tmp_path / "dist",
        mode="NORMAL",
        cache_ttl=5.0,
        poll_interval=0.05,
        herdr_events=False,
    )


@pytest.fixture
def client(settings: Settings) -> TestClient:
    sources = build_sources(settings)
    sources.hermes._now = lambda: NOW  # deterministic "active" math
    sources.claude_code._list_processes = list
    sources.codex._list_processes = list
    sources.antigravity._list_processes = list
    sources.antigravity._now = lambda: AGY_NOW
    with TestClient(create_app(settings, sources=sources)) as c:
        yield c


@pytest.fixture
def client_with_herdr(settings: Settings) -> TestClient:
    sources = build_sources(settings)
    sources.hermes._now = lambda: NOW
    sources.herdr = hd.HerdrSource(client=hd.HerdrClient(transport=ReplayTransport()))
    with TestClient(create_app(settings, sources=sources)) as c:
        yield c


# ----------------------------------------------------------------------------- settings
def test_settings_from_env_defaults_and_overrides(tmp_path: Path):
    s = Settings.from_env({})
    assert (s.heartbeat_workspace / "console").is_dir()  # the kit root by default
    assert s.hermes_home == Path.home() / ".hermes"
    assert s.claude_home == Path.home() / ".claude" and s.codex_home == Path.home() / ".codex"
    assert s.antigravity_home == Path.home() / ".gemini" / "antigravity-cli"
    assert s.herdr_socket is None and s.mode == "NORMAL" and s.cache_ttl == 5.0 and s.poll_interval == 5.0
    s2 = Settings.from_env({"HEARTBEAT_WORKSPACE": str(tmp_path), "HERMES_HOME": "/x", "HERDR_SOCKET_PATH": "/s.sock", "HEARTBEAT_CONSOLE_MODE": "conserve", "HEARTBEAT_CONSOLE_CACHE_TTL": "1.5"})
    assert s2.heartbeat_workspace == tmp_path and s2.hermes_home == Path("/x")
    assert s2.herdr_socket == Path("/s.sock") and s2.mode == "CONSERVE" and s2.cache_ttl == 1.5


# ----------------------------------------------------------------------------- cache
def test_ttl_cache_returns_cached_value_within_ttl_and_recomputes_after():
    clock = [100.0]
    cache = TTLCache(ttl=5.0, clock=lambda: clock[0])
    calls = []
    compute = lambda: calls.append(1) or len(calls)  # noqa: E731
    assert cache.get_or_compute("k", compute) == 1
    assert cache.get_or_compute("k", compute) == 1
    clock[0] += 4.9
    assert cache.get_or_compute("k", compute) == 1
    clock[0] += 0.2
    assert cache.get_or_compute("k", compute) == 2
    cache.invalidate("k")
    assert cache.get_or_compute("k", compute) == 3
    assert cache.get_or_compute("other", compute) == 4


# ----------------------------------------------------------------------------- health
def test_health_reports_version_time_and_source_availability(client: TestClient):
    r = client.get("/api/health")
    assert r.status_code == 200
    body = r.json()
    assert body["ok"] is True and body["version"] == __version__ and body["time"]
    assert set(body["sources"]) == set(SOURCE_KEYS) | {"orchestrator"}
    assert body["sources"] == {"heartbeat": True, "herdr": False, "hermes": True, "claude_code": True, "codex": True, "antigravity": True, "orchestrator": False}


def test_health_reports_antigravity_false_when_its_store_is_missing(settings: Settings, tmp_path: Path):
    settings.antigravity_home = tmp_path / "no-agy"
    with TestClient(create_app(settings)) as c:
        assert c.get("/api/health").json()["sources"]["antigravity"] is False


def test_health_reports_orchestrator_when_bridge_available(settings: Settings):
    with TestClient(create_app(settings, bridge=FakeBridge())) as c:
        assert c.get("/api/health").json()["sources"]["orchestrator"] is True


# ----------------------------------------------------------------------------- portfolio
def test_portfolio_matches_contract(client: TestClient, workspace: Path):
    body = client.get("/api/portfolio").json()
    assert body["workspace"] == str(workspace) and body["mode"] == "NORMAL" and body["generated_at"]
    assert body["open_first"] == ["MISSION_BOARD.md", "PROJECTS.md"]
    slugs = [p["slug"] for p in body["projects"]]
    assert slugs == ["alpha", "beta-two", "gamma-tool", "delta"]
    alpha = body["projects"][0]
    expected_keys = {"slug", "name", "priority", "status", "home", "brief_path", "mission", "state_summary", "resume_steps",
                     "next_moves", "do_not_assume", "last_review", "autonomy_level", "git"}
    assert set(alpha) == expected_keys
    assert alpha["git"]["branch"] == "main"


def test_project_detail_and_404(client: TestClient, homes: Path):
    r = client.get("/api/projects/beta-two")
    assert r.status_code == 200
    body = r.json()
    assert body["slug"] == "beta-two" and body["handoff"]["todo"] == str(homes / "beta" / "todo" / "TODO.md")
    assert set(body["handoff"]) == {"current_state", "session_save", "todo", "chronology", "readme"}
    missing = client.get("/api/projects/nope")
    assert missing.status_code == 404 and missing.json() == {"error": "project not found"}


def test_project_context_nulls_for_missing_files(client: TestClient):
    body = client.get("/api/projects/gamma-tool/context").json()
    assert body["slug"] == "gamma-tool" and body["brief_md"].startswith("# Gamma Tool")
    assert body["readme_md"] is None and body["chronology_tail_md"] is None and body["git"] is None
    alpha = client.get("/api/projects/alpha/context").json()
    assert alpha["git"]["last_commits"][0]["subject"] == "fixture: second commit"
    assert client.get("/api/projects/nope/context").status_code == 404


# ----------------------------------------------------------------------------- agents
def test_agents_aggregates_all_sources(client: TestClient):
    body = client.get("/api/agents").json()
    assert body["generated_at"]
    assert body["herdr"]["available"] is False and body["herdr"]["agents"] == [] and body["herdr"]["error"]
    assert body["hermes"]["available"] is True
    assert [s["id"] for s in body["hermes"]["sessions"]] == ["sess-sub", "sess-active", "sess-stale", "sess-ended"]
    assert body["claude_code"]["available"] is True
    assert [s["id"] for s in body["claude_code"]["sessions"]] == ["sess-bbb", "sess-aaa"]
    assert body["codex"]["available"] is True
    assert [s["id"] for s in body["codex"]["sessions"]] == ["cdx-2222", "cdx-1111"]
    agy = body["antigravity"]
    assert agy["available"] is True and agy["error"] is None
    assert [s["id"] for s in agy["sessions"]] == ["c-run", "c-killed", "c-new", "c-stale-run", "c-sub", "c-title"]
    assert [s["id"] for s in agy["sessions"] if s["active"]] == ["c-run"]


def test_agents_limit_query_param(client: TestClient):
    body = client.get("/api/agents?limit=1").json()
    assert len(body["hermes"]["sessions"]) == 1 and len(body["claude_code"]["sessions"]) == 1 and len(body["codex"]["sessions"]) == 1
    assert [s["id"] for s in body["antigravity"]["sessions"]] == ["c-run"]
    assert client.get("/api/agents?limit=0").status_code == 422
    assert client.get("/api/agents?limit=abc").status_code == 422


def test_agents_reports_an_unreadable_antigravity_store_without_failing(settings: Settings, tmp_path: Path):
    settings.antigravity_home = tmp_path / "broken-agy"
    settings.antigravity_home.mkdir()
    (settings.antigravity_home / "conversation_summaries.db").write_bytes(b"not sqlite " * 100)
    with TestClient(create_app(settings)) as c:
        res = c.get("/api/agents")
    assert res.status_code == 200
    agy = res.json()["antigravity"]
    assert agy["available"] is False and agy["sessions"] == [] and agy["error"]
    assert res.json()["codex"]["available"] is True  # the other sources are unaffected


def test_antigravity_agent_detail_and_404(client: TestClient):
    detail = client.get("/api/agents/antigravity/c-title").json()
    assert detail["id"] == "c-title" and detail["title"] == "Installing Proton-GE For Out Of Action"
    assert detail["step_count"] == 263 and detail["transcript_tail"] == []
    missing = client.get("/api/agents/antigravity/nope")
    assert missing.status_code == 404 and missing.json() == {"error": "agent not found"}


def test_agents_with_herdr_available(client_with_herdr: TestClient):
    body = client_with_herdr.get("/api/agents").json()
    assert body["herdr"]["available"] is True and body["herdr"]["error"] is None
    assert [a["id"] for a in body["herdr"]["agents"]] == ["w3:p1", "w3:p2", "w2:p1", "w3:p4"]  # agents, then plain panes
    assert [a["role"] for a in body["herdr"]["agents"]] == ["agent", "agent", "pane", "pane"]
    assert client_with_herdr.get("/api/health").json()["sources"]["herdr"] is True


def test_agent_detail_per_source_and_404s(client_with_herdr: TestClient):
    c = client_with_herdr
    hermes = c.get("/api/agents/hermes/sess-active").json()
    assert hermes["id"] == "sess-active" and [m["role"] for m in hermes["transcript_tail"]] == ["user", "assistant", "tool", "assistant"]
    claude = c.get("/api/agents/claude_code/sess-aaa").json()
    assert claude["transcript_tail"][0]["text"] == "please open heartbeat"
    codex = c.get("/api/agents/codex/cdx-1111").json()
    assert codex["model"] == "gpt-6-sol" and codex["transcript_tail"]
    herdr = c.get("/api/agents/herdr/w3:p1").json()
    assert herdr["state"] == "working" and herdr["transcript_tail"][-1]["text"] == "4 passed in 0.12s"
    assert c.get("/api/agents/hermes/nope").status_code == 404
    assert c.get("/api/agents/unknown-source/x").status_code == 404
    assert c.get("/api/agents/unknown-source/x").json() == {"error": "unknown source"}


# ----------------------------------------------------------------------------- board
def test_board_matches_contract(client: TestClient):
    body = client.get("/api/board").json()
    assert body["available"] is True and body["generated_at"]
    assert body["boards"][0] == {"slug": "default", "name": "Default"}
    task = next(t for t in body["tasks"] if t["id"] == "t-epic")
    assert set(task) == {"id", "board", "title", "status", "assignee", "priority", "parents", "children", "updated_at", "summary", "project_slug"}


def test_board_tasks_carry_project_slug_from_workspace_path_or_board(client: TestClient, hermes_home: Path, homes: Path):
    import sqlite3

    con = sqlite3.connect(hermes_home / "kanban.db")
    con.execute("UPDATE tasks SET workspace_path = ? WHERE id = 't-child'", (str(homes / "alpha" / "src"),))
    con.commit()
    con.close()
    (hermes_home / "kanban" / "boards" / "beta-two").mkdir(parents=True)
    import json as _json
    import shutil

    shutil.copy(hermes_home / "kanban" / "boards" / "console" / "kanban.db", hermes_home / "kanban" / "boards" / "beta-two" / "kanban.db")
    (hermes_home / "kanban" / "boards" / "beta-two" / "board.json").write_text(_json.dumps({"slug": "beta-two", "name": "Beta"}))
    client.app.state.cache.invalidate()
    tasks = {(t["board"], t["id"]): t for t in client.get("/api/board").json()["tasks"]}
    assert tasks[("default", "t-child")]["project_slug"] == "alpha"  # workspace_path under the alpha home
    assert tasks[("default", "t-epic")]["project_slug"] is None  # nothing to match
    assert tasks[("beta-two", "c-1")]["project_slug"] == "beta-two"  # board slug == project slug
    assert tasks[("console", "c-1")]["project_slug"] is None


# ----------------------------------------------------------------------------- chat
def test_chat_returns_503_until_bridge_exists(client: TestClient):
    r = client.post("/api/chat", json={"message": "hello"})
    assert r.status_code == 503 and r.json() == {"error": "orchestrator not configured"}
    assert client.post("/api/chat", json={}).status_code == 422


class FakeBridge(OrchestratorBridge):
    name = "fake"

    def available(self) -> bool:
        return True

    def chat(self, message: str, session_id: str | None = None) -> dict:
        return {"reply": f"echo: {message}", "session_id": session_id or "new-session"}


def test_chat_uses_pluggable_bridge(settings: Settings):
    with TestClient(create_app(settings, bridge=FakeBridge())) as c:
        r = c.post("/api/chat", json={"message": "plan", "session_id": "s1"})
        assert r.status_code == 200 and r.json() == {"reply": "echo: plan", "session_id": "s1"}


def test_null_bridge_is_unavailable_and_raises():
    bridge = NullBridge()
    assert bridge.available() is False
    with pytest.raises(BridgeUnavailable):
        bridge.chat("x")


# ----------------------------------------------------------------------------- events
def _parse_sse(text: str) -> list[dict]:
    events = []
    for block in text.replace("\r\n", "\n").strip().split("\n\n"):
        evt: dict = {}
        for line in block.splitlines():
            if line.startswith("event:"):
                evt["event"] = line.split(":", 1)[1].strip()
            elif line.startswith("data:"):
                evt["data"] = json.loads(line.split(":", 1)[1].strip())
        if evt:
            events.append(evt)
    return events


def test_events_stream_emits_agents_and_board_ticks(client: TestClient):
    with client.stream("GET", "/api/events?max_events=4") as r:
        assert r.status_code == 200
        assert r.headers["content-type"].startswith("text/event-stream")
        events = _parse_sse("".join(r.iter_text()))
    names = [e["event"] for e in events]
    assert names[:3] == ["hello", "agents", "board"]
    assert len(events) == 4
    assert events[0]["data"]["reason"] == "connect"
    assert all(e["data"]["reason"] == "poll" and e["data"]["ts"] for e in events[1:])


def test_events_hub_publishes_herdr_triggered_refresh(settings: Settings):
    import threading

    settings.poll_interval = 5.0  # the poll must not fire before the pushed event
    app = create_app(settings)
    with TestClient(app) as c:
        timer = threading.Timer(0.3, app.state.hub.publish, args=("agents", "herdr"))
        started = time.monotonic()
        timer.start()
        with c.stream("GET", "/api/events?max_events=4") as r:
            events = _parse_sse("".join(r.iter_text()))
        elapsed = time.monotonic() - started
    assert [e["event"] for e in events] == ["hello", "agents", "board", "agents"]
    assert [e["data"]["reason"] for e in events] == ["connect", "poll", "poll", "herdr"]
    assert elapsed < 4.0  # the herdr push ended the wait early, not the 5 s poll


# ----------------------------------------------------------------------------- root / static
def test_root_returns_friendly_json_when_dist_missing(client: TestClient):
    body = client.get("/").json()
    assert body["ok"] is True and "frontend" in body["message"].lower() and body["api"] == "/api/health"


def test_root_serves_static_dist_when_present(settings: Settings):
    settings.frontend_dist.mkdir()
    (settings.frontend_dist / "index.html").write_text("<!doctype html><title>Console</title>")
    (settings.frontend_dist / "assets").mkdir()
    (settings.frontend_dist / "assets" / "app.js").write_text("console.log(1)")
    with TestClient(create_app(settings)) as c:
        assert "<title>Console</title>" in c.get("/").text
        assert c.get("/assets/app.js").text == "console.log(1)"
        assert c.get("/api/health").status_code == 200  # api routes win over static
        assert "<title>Console</title>" in c.get("/projects/alpha").text  # SPA fallback


def test_cache_serves_same_payload_within_ttl(client: TestClient):
    first = client.get("/api/portfolio").json()
    second = client.get("/api/portfolio").json()
    assert first["generated_at"] == second["generated_at"]


# ----------------------------------------------------------------------------- session approvals
def test_the_app_answers_session_approvals_through_approve_py(client: TestClient):
    """create_app wires approvals.router: a bad choice is the route's own 400 (not a 404/405), and
    an answer reaches the approve.py runner (overridden here, so no hc is touched)."""
    from typing import cast

    from fastapi import FastAPI

    from heartbeat_console import approvals

    from .test_agent_approval_route import FakeRunner

    app = cast(FastAPI, client.app)
    runner = FakeRunner(0)
    app.dependency_overrides[approvals.get_runner] = lambda: runner
    try:
        bad = client.post("/api/agents/t7/approval", json={"choice": "maybe"})
        assert bad.status_code == 400 and bad.json()["reason"] == "usage"
        answered = client.post("/api/agents/t7/approval", json={"choice": "deny"})
        assert answered.status_code == 200 and answered.json()["ok"] is True
        assert runner.calls == [(["t7", "deny", "--json"], approvals.TIMEOUT_S)]
    finally:
        app.dependency_overrides.clear()
