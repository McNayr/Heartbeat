"""Antigravity (``agy``) store fixtures: a synthetic ``conversation_summaries.db`` in WAL mode with the
live schema (copied from ``~/.gemini/antigravity-cli/conversation_summaries.db`` on 2026-11-18, defaults
single-quoted) and rows shaped like the real ones: nanosecond UTC text timestamps, Go's zero time for
subagent conversations, ``workspace_uris`` as a JSON list of ``file://`` URIs, ``CASCADE_RUN_STATUS_*``.

Texts are made up. ``raw_summary`` holds a marker that must never reach the API (the source never
selects or decodes the protobuf blobs)."""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

NOW = datetime(2026, 11, 18, 13, 30, tzinfo=timezone.utc).timestamp()  # 09:30 AST, 08:30 New York
RAW_MARKER = b"RAW-SUMMARY-MARKER"
ZERO_TIME = "0001-01-01 00:00:00+00:00"  # Go's zero time.Time: agy writes it for "never"

AGY_SCHEMA = """
CREATE TABLE `conversation_summaries` (`conversation_id` text,`title` text NOT NULL DEFAULT '',
`preview` text NOT NULL DEFAULT '',`step_count` integer NOT NULL DEFAULT 0,`last_modified_time` datetime NOT NULL,
`workspace_uris` text NOT NULL,`status` text NOT NULL DEFAULT '',`source` text NOT NULL DEFAULT '',
`project_id` text NOT NULL DEFAULT '',`agent_name` text NOT NULL DEFAULT '',`parent_conversation_id` text NOT NULL DEFAULT '',
`nesting_depth` integer NOT NULL DEFAULT 0,`battle_id` text NOT NULL DEFAULT '',`winning_conversation_id` text NOT NULL DEFAULT '',
`not_fully_idle` numeric NOT NULL DEFAULT false,`killed` numeric NOT NULL DEFAULT false,`last_user_input_time` datetime NOT NULL,
`last_user_input_step_index` integer NOT NULL DEFAULT -1,`app_data_dir` text NOT NULL DEFAULT '',`raw_summary` blob,
`group_id` text NOT NULL DEFAULT '',PRIMARY KEY (`conversation_id`));
CREATE INDEX `idx_conversation_summaries_last_modified_time` ON `conversation_summaries`(`last_modified_time`);
"""


def agy_time(epoch: float) -> str:
    """agy's text timestamp: ``YYYY-MM-DD HH:MM:SS.<9 digits>+00:00`` (UTC, nanoseconds)."""
    dt = datetime.fromtimestamp(epoch, tz=timezone.utc)
    return dt.strftime("%Y-%m-%d %H:%M:%S.") + f"{dt.microsecond:06d}265+00:00"


@dataclass
class Conv:
    id: str
    last_modified: float
    title: str = ""
    preview: str = ""
    step_count: int = 0
    workspaces: tuple[str, ...] = ("file:///home/t",)
    status: str = "CASCADE_RUN_STATUS_IDLE"
    agent_name: str = ""
    parent: str = ""
    nesting_depth: int = 0
    killed: int = 0
    not_fully_idle: int = 0
    last_user_input: float | None = None  # None -> Go's zero time
    project_id: str = "default-cli-project"


LONG_PREVIEW = "Refactor the usage view so every store gets a row; " * 8  # > 200 chars

CONVERSATIONS = [
    # newest first: c-run, c-killed, c-new, c-stale-run, c-sub, c-title
    Conv("c-new", NOW - 600, preview="List the files directly inside the scripts folder", step_count=3,
         workspaces=("file:///home/t/Projects/heartbeat-console",), last_user_input=NOW - 608),
    Conv("c-title", NOW - 2 * 86400, title="Installing Proton-GE For Out Of Action", preview="Installing Proton-GE For Out Of Action",
         step_count=263, last_user_input=NOW - 2 * 86400 - 400),
    Conv("c-run", NOW - 60, title="Refactor the usage view", preview=LONG_PREVIEW, step_count=12,
         workspaces=("file:///home/t/My%20Projects/alpha", "file:///home/t/shared"), status="CASCADE_RUN_STATUS_RUNNING",
         last_user_input=NOW - 90),
    Conv("c-sub", NOW - 2 * 86400 + 100, step_count=323, agent_name="code-mapper", parent="c-title", nesting_depth=1),
    Conv("c-killed", NOW - 300, preview="Long task that was stopped", step_count=40, status="CASCADE_RUN_STATUS_RUNNING", killed=1,
         last_user_input=NOW - 900),
    Conv("c-stale-run", NOW - 3 * 3600, preview="Crashed mid-run", step_count=7, status="CASCADE_RUN_STATUS_RUNNING",
         last_user_input=NOW - 3 * 3600 - 30),
]


def _row(c: Conv) -> tuple:
    return (
        c.id, c.title, c.preview, c.step_count, agy_time(c.last_modified), json.dumps([*c.workspaces]), c.status,
        c.project_id, c.agent_name, c.parent, c.nesting_depth, c.not_fully_idle, c.killed,
        agy_time(c.last_user_input) if c.last_user_input is not None else ZERO_TIME, "antigravity-cli", RAW_MARKER + c.id.encode(),
    )


def insert(con: sqlite3.Connection, convs: list[Conv]) -> None:
    con.executemany(
        "INSERT INTO conversation_summaries (conversation_id, title, preview, step_count, last_modified_time, workspace_uris,"
        " status, project_id, agent_name, parent_conversation_id, nesting_depth, not_fully_idle, killed, last_user_input_time,"
        " app_data_dir, raw_summary) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        [_row(c) for c in convs],
    )


def build_agy_store(home: Path, convs: list[Conv] | None = None) -> Path:
    """``home/conversation_summaries.db`` in WAL mode, closed cleanly (so no ``-wal``/``-shm`` remain) plus a
    ``history.jsonl`` whose prompt text must never be exposed. Returns ``home``."""
    home.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(home / "conversation_summaries.db")
    con.execute("PRAGMA journal_mode=WAL")
    con.executescript(AGY_SCHEMA)
    insert(con, CONVERSATIONS if convs is None else convs)
    con.commit()
    con.close()
    (home / "history.jsonl").write_text(
        json.dumps({"display": "HISTORY-SECRET prompt text", "timestamp": int(NOW * 1000), "workspace": "/home/t"}) + "\n",
        encoding="utf-8",
    )
    return home
