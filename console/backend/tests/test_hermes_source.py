"""Hermes source: sessions from state.db, board from kanban DBs, runtime files."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from heartbeat_console.sources.hermes import HermesSource

from .fixtures_hermes import NOW, hermes_home  # noqa: F401 (fixture)


def _src(home: Path) -> HermesSource:
    return HermesSource(home, now=lambda: NOW)


def test_sessions_sorted_by_last_active_desc_with_contract_fields(hermes_home: Path):
    sessions = _src(hermes_home).sessions()
    assert [s["id"] for s in sessions] == ["sess-sub", "sess-active", "sess-stale", "sess-ended"]
    active = sessions[1]
    assert set(active) >= {"id", "title", "source", "profile", "model", "started_at", "last_active_at", "active", "message_count", "cwd"}
    assert active["title"] == "Open heartbeat #4"
    assert active["source"] == "cli"
    assert active["profile"] == "default"
    assert active["model"] == "claude-fable-5-1"
    assert active["message_count"] == 4
    assert active["cwd"] == "/home/t"
    assert active["started_at"].startswith("20") and active["last_active_at"].startswith("20")


def test_active_requires_open_session_and_recent_activity(hermes_home: Path):
    by_id = {s["id"]: s for s in _src(hermes_home).sessions()}
    assert by_id["sess-active"]["active"] is True  # last_activity_at 2 min ago
    assert by_id["sess-sub"]["active"] is True  # no last_activity_at -> newest message 1 min ago
    assert by_id["sess-stale"]["active"] is False  # 60 min ago
    assert by_id["sess-ended"]["active"] is False  # ended_at set


def test_subagent_source_maps_to_delegate_and_missing_title_falls_back(hermes_home: Path):
    by_id = {s["id"]: s for s in _src(hermes_home).sessions()}
    assert by_id["sess-sub"]["source"] == "delegate"
    assert by_id["sess-sub"]["profile"] == "default"
    assert by_id["sess-stale"]["title"] == "cron session"


def test_sessions_limit_caps_list(hermes_home: Path):
    assert len(_src(hermes_home).sessions(limit=2)) == 2


def test_session_detail_has_transcript_tail(hermes_home: Path):
    detail = _src(hermes_home).session("sess-active")
    assert detail["id"] == "sess-active"
    tail = detail["transcript_tail"]
    assert [m["role"] for m in tail] == ["user", "assistant", "tool", "assistant"]  # session_meta skipped
    assert tail[0]["text"] == "Open heartbeat please"
    assert tail[1]["text"] == "[tool calls: terminal]"
    assert tail[2]["text"].startswith("terminal: ")
    assert all(m["ts"].startswith("20") for m in tail)
    assert _src(hermes_home).session("nope") is None


def test_board_merges_default_and_named_boards_and_skips_archived(hermes_home: Path):
    board = _src(hermes_home).board()
    assert board["available"] is True
    assert board["boards"] == [{"slug": "default", "name": "Default"}, {"slug": "console", "name": "Heartbeat Console"}]
    tasks = {t["id"]: t for t in board["tasks"]}
    assert set(tasks) == {"t-epic", "t-child", "t-triage", "c-1"}
    epic = tasks["t-epic"]
    assert epic["board"] == "default" and epic["status"] == "running" and epic["assignee"] == "orchestrator"
    assert epic["priority"] == 2 and epic["children"] == ["t-child"] and epic["parents"] == []
    assert epic["summary"] == "Epic body line 1"
    child = tasks["t-child"]
    assert child["parents"] == ["t-epic"] and child["summary"] == "Backend green: 30 tests"
    assert tasks["t-triage"]["assignee"] is None and tasks["t-triage"]["summary"] is None
    assert tasks["c-1"]["board"] == "console" and tasks["c-1"]["status"] == "review"
    assert all(t["updated_at"].startswith("20") for t in board["tasks"])


def test_board_updated_at_prefers_latest_timestamp(hermes_home: Path):
    tasks = {t["id"]: t for t in _src(hermes_home).board()["tasks"]}
    # t-epic: created -5000, started -4000, heartbeat -100 -> updated_at from heartbeat
    assert tasks["t-epic"]["updated_at"] > tasks["t-child"]["updated_at"] > tasks["c-1"]["updated_at"]


def test_runtime_reads_gateway_cron_processes_and_ledger(hermes_home: Path):
    rt = _src(hermes_home).runtime()
    assert rt["gateway"]["pid"] == 7085 and rt["gateway"]["state"] == "running" and rt["gateway"]["active_agents"] == 3
    assert rt["gateway"]["platforms"] == {"matrix": "connected"}
    assert rt["gateway"]["version"] == "0.23.0"
    assert rt["cron"]["jobs"] == 2 and rt["cron"]["enabled"] == 1
    assert rt["processes"] == []
    assert rt["spawn_ledger"][0]["pid"] == 8882 and rt["spawn_ledger"][0]["purpose"] == "cli"


def test_missing_home_degrades_gracefully(tmp_path: Path):
    src = HermesSource(tmp_path / "nohome", now=lambda: NOW)
    assert src.available() is False
    assert src.sessions() == []
    assert src.session("x") is None
    assert src.board() == {"available": False, "boards": [], "tasks": []}
    assert src.runtime()["gateway"] is None


def test_corrupt_db_does_not_raise(tmp_path: Path):
    home = tmp_path / "hermes"
    home.mkdir()
    (home / "state.db").write_text("not a database")
    (home / "kanban.db").write_text("garbage")
    src = HermesSource(home, now=lambda: NOW)
    assert src.sessions() == []
    assert src.board()["tasks"] == []


def test_db_is_opened_read_only(hermes_home: Path):
    src = _src(hermes_home)
    con = src._connect(hermes_home / "state.db")
    try:
        with __import__("pytest").raises(sqlite3.OperationalError):
            con.execute("INSERT INTO sessions (id, source, started_at) VALUES ('w', 'cli', 1)")
    finally:
        con.close()


def test_hidden_or_archived_sessions_are_excluded(hermes_home: Path):
    con = sqlite3.connect(hermes_home / "state.db")
    con.execute("INSERT INTO sessions (id, source, started_at, hidden) VALUES ('sess-hidden', 'cli', ?, 1)", (NOW,))
    con.execute("INSERT INTO sessions (id, source, started_at, archived) VALUES ('sess-arch', 'cli', ?, 1)", (NOW,))
    con.commit()
    con.close()
    ids = {s["id"] for s in _src(hermes_home).sessions()}
    assert "sess-hidden" not in ids and "sess-arch" not in ids
    assert json.dumps(_src(hermes_home).sessions())
