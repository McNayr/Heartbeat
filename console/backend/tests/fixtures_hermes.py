"""Hermes store fixtures: tiny synthetic ``state.db``, ``kanban.db`` (+ a second board),
cron jobs, gateway state, processes and spawn ledger under a fake HERMES_HOME."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest

NOW = 1_794_005_400.0  # fixed "now" (epoch seconds) for deterministic active/updated math

STATE_SCHEMA = """
CREATE TABLE sessions (
    id TEXT PRIMARY KEY, source TEXT NOT NULL, user_id TEXT, model TEXT, parent_session_id TEXT,
    started_at REAL NOT NULL, ended_at REAL, end_reason TEXT, message_count INTEGER DEFAULT 0,
    title TEXT, cwd TEXT, profile_name TEXT, last_activity_at REAL, archived INTEGER NOT NULL DEFAULT 0,
    hidden INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT, session_id TEXT NOT NULL, role TEXT NOT NULL, content TEXT,
    tool_call_id TEXT, tool_calls TEXT, tool_name TEXT, timestamp REAL NOT NULL, active INTEGER NOT NULL DEFAULT 1
);
"""

KANBAN_SCHEMA = """
CREATE TABLE tasks (
    id TEXT PRIMARY KEY, title TEXT NOT NULL, body TEXT, assignee TEXT, status TEXT NOT NULL,
    priority INTEGER DEFAULT 0, created_by TEXT, created_at INTEGER NOT NULL, started_at INTEGER,
    completed_at INTEGER, tenant TEXT, result TEXT, last_heartbeat_at INTEGER, project_id TEXT, workspace_path TEXT
);
CREATE TABLE task_links (parent_id TEXT NOT NULL, child_id TEXT NOT NULL, PRIMARY KEY (parent_id, child_id));
"""


def _build_state_db(path: Path) -> None:
    con = sqlite3.connect(path)
    con.executescript(STATE_SCHEMA)
    sessions = [
        # id, source, model, started_at, ended_at, end_reason, message_count, title, cwd, profile, last_activity_at
        ("sess-active", "cli", "claude-fable-5-1", NOW - 3600, None, None, 4, "Open heartbeat #4", "/home/t", "default", NOW - 120),
        ("sess-ended", "matrix", "gpt-6.1-sol", NOW - 86400, NOW - 80000, "reset", 2, "Phone lane", "/home/t", "default", NOW - 80000),
        ("sess-sub", "subagent", "claude-fable-5-1", NOW - 900, None, None, 3, "Subagent: build backend", "/home/t/p", None, None),
        ("sess-stale", "cron", "claude-fable-5-1", NOW - 7200, None, None, 1, None, None, "default", NOW - 3600),
    ]
    con.executemany(
        "INSERT INTO sessions (id, source, model, started_at, ended_at, end_reason, message_count, title, cwd, profile_name, last_activity_at)"
        " VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        sessions,
    )
    messages = [
        ("sess-active", "session_meta", "{}", None, None, NOW - 3600),
        ("sess-active", "user", "Open heartbeat please", None, None, NOW - 3500),
        ("sess-active", "assistant", "", json.dumps([{"function": {"name": "terminal"}}]), None, NOW - 3400),
        ("sess-active", "tool", '{"output": "ok"}', None, "terminal", NOW - 3300),
        ("sess-active", "assistant", "Done. Resume candidates listed.", None, None, NOW - 120),
        ("sess-sub", "user", "Build the backend", None, None, NOW - 900),
        ("sess-sub", "assistant", "Working on it.", None, None, NOW - 60),  # most recent activity -> active
        ("sess-ended", "user", "hi", None, None, NOW - 86000),
    ]
    con.executemany(
        "INSERT INTO messages (session_id, role, content, tool_calls, tool_name, timestamp) VALUES (?,?,?,?,?,?)", messages
    )
    con.commit()
    con.close()


def _build_kanban_db(path: Path, tasks: list[tuple], links: list[tuple]) -> None:
    con = sqlite3.connect(path)
    con.executescript(KANBAN_SCHEMA)
    con.executemany(
        "INSERT INTO tasks (id, title, body, assignee, status, priority, created_at, started_at, completed_at, result, last_heartbeat_at)"
        " VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        tasks,
    )
    con.executemany("INSERT INTO task_links (parent_id, child_id) VALUES (?,?)", links)
    con.commit()
    con.close()


@pytest.fixture
def hermes_home(tmp_path: Path) -> Path:
    home = tmp_path / "hermes"
    home.mkdir()
    _build_state_db(home / "state.db")
    now = int(NOW)
    _build_kanban_db(
        home / "kanban.db",
        tasks=[
            ("t-epic", "Ship console v1", "Epic body line 1\nline 2", "orchestrator", "running", 2, now - 5000, now - 4000, None, None, now - 100),
            ("t-child", "Backend data layer", None, "worker-a", "done", 1, now - 4500, now - 4000, now - 300, "Backend green: 30 tests", None),
            ("t-triage", "Decide herdr conventions", "", None, "triage", 0, now - 100, None, None, None, None),
        ],
        links=[("t-epic", "t-child")],
    )
    console_board = home / "kanban" / "boards" / "console"
    console_board.mkdir(parents=True)
    (console_board / "board.json").write_text(json.dumps({"slug": "console", "name": "Heartbeat Console", "archived": False}))
    _build_kanban_db(
        console_board / "kanban.db",
        tasks=[("c-1", "Frontend map view", "Vite app", "worker-b", "review", 0, now - 2000, now - 1900, None, None, None)],
        links=[],
    )
    archived = home / "kanban" / "boards" / "old"
    archived.mkdir(parents=True)
    (archived / "board.json").write_text(json.dumps({"slug": "old", "name": "Old", "archived": True}))
    (archived / "kanban.db").write_bytes(b"")

    cron = home / "cron"
    cron.mkdir()
    (cron / "jobs.json").write_text(
        json.dumps({"jobs": [{"id": "j1", "name": "afk-blocker", "enabled": True}, {"id": "j2", "name": "nightly", "enabled": False}]})
    )
    (home / "gateway_state.json").write_text(
        json.dumps(
            {
                "pid": 7085,
                "gateway_state": "running",
                "active_agents": 3,
                "platforms": {"matrix": {"state": "connected"}},
                "updated_at": "2026-11-06T22:49:30.296461+00:00",
                "code_version": "0.23.0",
            }
        )
    )
    (home / "gateway.pid").write_text(json.dumps({"pid": 7085, "kind": "hermes-gateway"}))
    (home / "processes.json").write_text("[]")
    (home / "spawn-ledger.json").write_text(
        json.dumps([{"pid": 8882, "purpose": "cli", "profile": "", "registered_at": NOW - 3000, "argv": "-c --skills heartbeat"}])
    )
    return home
