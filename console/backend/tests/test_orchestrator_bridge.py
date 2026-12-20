"""Chat bridges behind POST /api/chat: ``HermesApiBridge`` (orchestrator profile's API server)
and the ``HermesCliBridge`` fallback (``hermes --profile orchestrator -z``). Fake HTTP server /
fake subprocess only — nothing here talks to a real Hermes."""

from __future__ import annotations

import json
import sqlite3
import subprocess
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

from heartbeat_console.orchestrator import BridgeUnavailable, HermesApiBridge, HermesCliBridge, read_api_key

from .fixtures_hermes import hermes_home  # noqa: F401 (fixture)
from .test_api import settings  # noqa: F401 (fixture: fixture-backed Settings)


# ----------------------------------------------------------------------------- fake API server
class FakeHermesApi:
    """Minimal stand-in for the Hermes API server: /health plus /v1/chat/completions."""

    def __init__(self, key: str = "test-key", health_ok: bool = True):
        self.key = key
        self.health_ok = health_ok
        self.requests: list[dict] = []
        self.reply = "hello from orchestrator"
        self.status = 200
        self.finish_reason = "stop"
        server = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):  # silence
                pass

            def do_GET(self):
                if self.path == "/health" and server.health_ok:
                    self._send(200, {"status": "ok"})
                else:
                    self._send(404, {"error": "not found"})

            def do_POST(self):
                length = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(length) or b"{}")
                server.requests.append({"path": self.path, "headers": dict(self.headers), "body": body})
                if self.headers.get("Authorization") != f"Bearer {server.key}":
                    self._send(401, {"error": {"message": "invalid api key"}})
                    return
                if server.status != 200:
                    self._send(server.status, {"error": {"message": "boom"}})
                    return
                self._send(200, {
                    "id": "chatcmpl-1", "object": "chat.completion", "model": "orchestrator",
                    "choices": [{"index": 0, "message": {"role": "assistant", "content": server.reply},
                                 "finish_reason": server.finish_reason}],
                })

            def _send(self, status: int, payload: dict):
                data = json.dumps(payload).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

        self.httpd = HTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.httpd.server_port}"
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()


@pytest.fixture
def api():
    server = FakeHermesApi()
    yield server
    server.close()


@pytest.fixture
def key_file(tmp_path: Path) -> Path:
    path = tmp_path / "console-api.key"
    path.write_text("test-key\n")
    return path


# ----------------------------------------------------------------------------- availability
def test_api_bridge_is_unavailable_without_a_key_file(api: FakeHermesApi, tmp_path: Path):
    bridge = HermesApiBridge(url=api.url, key_file=tmp_path / "missing.key")
    assert bridge.available() is False


def test_api_bridge_is_available_when_health_answers_ok(api: FakeHermesApi, key_file: Path):
    bridge = HermesApiBridge(url=api.url, key_file=key_file)
    assert bridge.available() is True


def test_api_bridge_is_unavailable_when_nothing_listens(key_file: Path):
    bridge = HermesApiBridge(url="http://127.0.0.1:9", key_file=key_file, timeout=0.5)
    assert bridge.available() is False


# ----------------------------------------------------------------------------- chat
def test_api_bridge_chat_posts_a_chat_completion_with_a_fresh_session_header(api: FakeHermesApi, key_file: Path):
    bridge = HermesApiBridge(url=api.url, key_file=key_file)
    api.reply = "Heartbeat Console has priority 1."

    result = bridge.chat("which project has priority 1?")

    assert result["reply"] == "Heartbeat Console has priority 1."
    assert result["session_id"].startswith("console-") and len(result["session_id"]) > len("console-")
    req = api.requests[-1]
    assert req["path"] == "/v1/chat/completions"
    assert req["headers"]["Authorization"] == "Bearer test-key"
    assert req["headers"]["X-Hermes-Session-Id"] == result["session_id"]
    assert req["body"]["messages"] == [{"role": "user", "content": "which project has priority 1?"}]
    assert req["body"]["stream"] is False


def test_api_bridge_chat_reuses_the_given_session_id(api: FakeHermesApi, key_file: Path):
    bridge = HermesApiBridge(url=api.url, key_file=key_file)
    result = bridge.chat("and priority 3?", session_id="console-abc123")
    assert result["session_id"] == "console-abc123"
    assert api.requests[-1]["headers"]["X-Hermes-Session-Id"] == "console-abc123"


def test_api_bridge_chat_raises_when_the_server_is_down(key_file: Path):
    bridge = HermesApiBridge(url="http://127.0.0.1:9", key_file=key_file, timeout=0.5)
    with pytest.raises(BridgeUnavailable, match="unreachable"):
        bridge.chat("hello")


def test_api_bridge_chat_raises_on_a_rejected_key(api: FakeHermesApi, tmp_path: Path):
    wrong = tmp_path / "wrong.key"
    wrong.write_text("nope\n")
    bridge = HermesApiBridge(url=api.url, key_file=wrong)
    with pytest.raises(BridgeUnavailable, match="HTTP 401"):
        bridge.chat("hello")


def test_api_bridge_chat_flags_an_errored_turn(api: FakeHermesApi, key_file: Path):
    api.finish_reason = "error"
    api.reply = ""
    bridge = HermesApiBridge(url=api.url, key_file=key_file)
    assert "finish_reason=error" in bridge.chat("hello")["reply"]


# ----------------------------------------------------------------------------- key file
def test_read_api_key_accepts_a_plain_key_file_or_the_profile_dotenv(tmp_path: Path):
    plain = tmp_path / "plain.key"
    plain.write_text("  abc123  \n")
    dotenv = tmp_path / ".env"
    dotenv.write_text("# comment\nHF_TOKEN=hf_x\nAPI_SERVER_ENABLED=true\nAPI_SERVER_KEY='dotenv-key'\n")
    empty = tmp_path / "empty.env"
    empty.write_text("API_SERVER_ENABLED=true\n")
    assert read_api_key(plain) == "abc123"
    assert read_api_key(dotenv) == "dotenv-key"
    assert read_api_key(empty) is None
    assert read_api_key(tmp_path / "missing") is None


def test_api_bridge_reads_its_settings_from_the_environment(monkeypatch, key_file: Path):
    monkeypatch.setenv("ORCHESTRATOR_API_URL", "http://127.0.0.1:65000/")
    monkeypatch.setenv("ORCHESTRATOR_API_KEY_FILE", str(key_file))
    monkeypatch.setenv("ORCHESTRATOR_TIMEOUT", "12")
    bridge = HermesApiBridge()
    assert bridge.url == "http://127.0.0.1:65000"
    assert bridge.key_file == key_file
    assert bridge.timeout == 12.0


# ----------------------------------------------------------------------------- app wiring
def test_env_selected_api_bridge_makes_health_and_chat_live(monkeypatch, api: FakeHermesApi, key_file: Path, settings):
    """HEARTBEAT_CONSOLE_BRIDGE + ORCHESTRATOR_* env -> /api/health says orchestrator: true and
    POST /api/chat round-trips through the (fake) API server with session continuity."""
    from fastapi.testclient import TestClient

    from heartbeat_console.app import create_app

    monkeypatch.setenv("HEARTBEAT_CONSOLE_BRIDGE", "heartbeat_console.orchestrator:HermesApiBridge")
    monkeypatch.setenv("ORCHESTRATOR_API_URL", api.url)
    monkeypatch.setenv("ORCHESTRATOR_API_KEY_FILE", str(key_file))
    api.reply = "Heartbeat Console."
    with TestClient(create_app(settings)) as c:
        assert c.get("/api/health").json()["sources"]["orchestrator"] is True
        first = c.post("/api/chat", json={"message": "priority 2?"}).json()
        assert first["reply"] == "Heartbeat Console." and first["session_id"].startswith("console-")
        second = c.post("/api/chat", json={"message": "and 3?", "session_id": first["session_id"]}).json()
        assert second["session_id"] == first["session_id"]
        assert api.requests[-1]["headers"]["X-Hermes-Session-Id"] == first["session_id"]


def test_env_selected_api_bridge_reports_unavailable_when_the_server_is_down(monkeypatch, key_file: Path, settings):
    from fastapi.testclient import TestClient

    from heartbeat_console.app import create_app

    monkeypatch.setenv("HEARTBEAT_CONSOLE_BRIDGE", "heartbeat_console.orchestrator:HermesApiBridge")
    monkeypatch.setenv("ORCHESTRATOR_API_URL", "http://127.0.0.1:9")
    monkeypatch.setenv("ORCHESTRATOR_API_KEY_FILE", str(key_file))
    monkeypatch.setenv("ORCHESTRATOR_TIMEOUT", "0.5")
    with TestClient(create_app(settings)) as c:
        assert c.get("/api/health").json()["sources"]["orchestrator"] is False
        r = c.post("/api/chat", json={"message": "hello"})
        assert r.status_code == 503 and r.json() == {"error": "orchestrator not configured"}


# ----------------------------------------------------------------------------- CLI fallback
def _fake_state_db(path: Path, sessions: list[tuple[str, str, float]]) -> None:
    """Minimal ``state.db`` with the columns the bridge reads: (id, source, started_at)."""
    con = sqlite3.connect(path)
    con.execute("CREATE TABLE sessions (id TEXT PRIMARY KEY, source TEXT, profile_name TEXT, started_at REAL, ended_at REAL)")
    con.executemany("INSERT INTO sessions VALUES (?, ?, 'orchestrator', ?, NULL)", sessions)
    con.commit()
    con.close()


class FakeRunner:
    def __init__(self, stdout: str = "OK", returncode: int = 0, on_run=None):
        self.stdout, self.returncode, self.on_run = stdout, returncode, on_run
        self.calls: list[list[str]] = []

    def __call__(self, cmd: list[str], timeout: float) -> subprocess.CompletedProcess:
        self.calls.append(cmd)
        if self.on_run:
            self.on_run()
        return subprocess.CompletedProcess(cmd, self.returncode, stdout=self.stdout, stderr="")


@pytest.fixture
def profile_home(tmp_path: Path) -> Path:
    home = tmp_path / "profiles" / "orchestrator"
    home.mkdir(parents=True)
    (home / "config.yaml").write_text("model:\n  default: claude-fable-5-1\n")
    _fake_state_db(home / "state.db", [("local-old", "oneshot", 1000.0)])
    return home


def test_cli_bridge_first_turn_runs_oneshot_and_recovers_the_new_session_id(profile_home: Path):
    def add_session():  # the real `hermes -z` records its oneshot session in state.db
        con = sqlite3.connect(profile_home / "state.db")
        con.execute("INSERT INTO sessions VALUES ('local-new', 'oneshot', 'orchestrator', 2000.0, NULL)")
        con.commit()
        con.close()

    runner = FakeRunner(stdout="Heartbeat Console.\n", on_run=add_session)
    bridge = HermesCliBridge(profile="orchestrator", profile_home=profile_home, hermes_cmd="/fake/hermes", runner=runner)

    result = bridge.chat("priority 2?")

    assert runner.calls == [["/fake/hermes", "--profile", "orchestrator", "-z", "priority 2?"]]
    assert result == {"reply": "Heartbeat Console.", "session_id": "local-new"}


def test_cli_bridge_resumes_the_given_session(profile_home: Path):
    runner = FakeRunner(stdout="hermes-bag.")
    bridge = HermesCliBridge(profile="orchestrator", profile_home=profile_home, hermes_cmd="/fake/hermes", runner=runner)
    result = bridge.chat("and 3?", session_id="local-old")
    assert runner.calls[-1] == ["/fake/hermes", "--profile", "orchestrator", "--resume", "local-old", "-z", "and 3?"]
    assert result["session_id"] == "local-old"


def test_cli_bridge_raises_when_the_command_fails(profile_home: Path):
    bridge = HermesCliBridge(profile="orchestrator", profile_home=profile_home, hermes_cmd="/fake/hermes", runner=FakeRunner(returncode=1))
    with pytest.raises(BridgeUnavailable, match="exit 1"):
        bridge.chat("hello")


def test_cli_bridge_availability_needs_the_binary_and_the_profile(tmp_path: Path, profile_home: Path):
    fake_hermes = tmp_path / "hermes"
    fake_hermes.write_text("#!/bin/sh\n")
    fake_hermes.chmod(0o755)
    assert HermesCliBridge(profile="orchestrator", profile_home=profile_home, hermes_cmd=str(fake_hermes)).available() is True
    assert HermesCliBridge(profile="orchestrator", profile_home=tmp_path / "nope", hermes_cmd=str(fake_hermes)).available() is False
    assert HermesCliBridge(profile="orchestrator", profile_home=profile_home, hermes_cmd=str(tmp_path / "missing")).available() is False
