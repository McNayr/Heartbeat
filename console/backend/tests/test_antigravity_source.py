"""Antigravity (agy) source: ~/.gemini/antigravity-cli/conversation_summaries.db (SQLite, WAL, written by a
running agy) read strictly read-only, plus live agy processes for ``active``."""

from __future__ import annotations

import hashlib
import json
import shutil
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

from heartbeat_console.config import Settings
from heartbeat_console.sources.antigravity import AntigravitySource

from .fixtures_antigravity import LONG_PREVIEW, NOW, RAW_MARKER, Conv, build_agy_store, insert


def _src(home: Path, processes=(), now: float = NOW) -> AntigravitySource:
    return AntigravitySource(home, process_lister=lambda: list(processes), now=lambda: now)


@pytest.fixture
def agy_home(tmp_path: Path) -> Path:
    return build_agy_store(tmp_path / "antigravity-cli")


# ----------------------------------------------------------------------------- settings
def test_settings_point_at_the_agy_store_and_honour_the_override():
    assert Settings.from_env({}).antigravity_home == Path.home() / ".gemini" / "antigravity-cli"
    assert Settings.from_env({"HOME": "/home/x"}).antigravity_home == Path("/home/x/.gemini/antigravity-cli")
    assert Settings.from_env({"HEARTBEAT_CONSOLE_AGY_DIR": "/data/agy"}).antigravity_home == Path("/data/agy")
    assert Settings().antigravity_home == Path.home() / ".gemini" / "antigravity-cli"


# ----------------------------------------------------------------------------- listing
def test_listing_has_the_contract_fields_newest_first(agy_home: Path):
    listing = _src(agy_home).listing()
    assert listing["available"] is True and listing["error"] is None
    sessions = listing["sessions"]
    assert [s["id"] for s in sessions] == ["c-run", "c-killed", "c-new", "c-stale-run", "c-sub", "c-title"]
    new = sessions[2]
    assert set(new) >= {"id", "title", "preview", "cwd", "workspaces", "started_at", "last_active_at", "last_user_input_at",
                        "step_count", "status", "active", "killed", "agent_name", "parent_id", "nesting_depth", "project_id"}
    assert new["cwd"] == "/home/t/Projects/heartbeat-console"
    assert new["workspaces"] == ["/home/t/Projects/heartbeat-console"]
    assert new["step_count"] == 3 and new["status"] == "idle" and new["killed"] is False
    assert new["started_at"] is None  # the summaries table has no creation time (only the undecoded protobuf)
    assert new["agent_name"] is None and new["parent_id"] is None and new["nesting_depth"] == 0
    assert new["project_id"] == "default-cli-project"


def test_timestamps_are_iso_instants_with_nanoseconds_dropped(agy_home: Path):
    from datetime import datetime, timezone

    by_id = {s["id"]: s for s in _src(agy_home).listing()["sessions"]}
    assert datetime.fromisoformat(by_id["c-new"]["last_active_at"]) == datetime.fromtimestamp(NOW - 600, tz=timezone.utc)
    assert datetime.fromisoformat(by_id["c-new"]["last_user_input_at"]) == datetime.fromtimestamp(NOW - 608, tz=timezone.utc)
    assert by_id["c-sub"]["last_user_input_at"] is None  # Go's zero time 0001-01-01 means "never"


def test_title_falls_back_to_preview_then_subagent_name_and_texts_stay_short(agy_home: Path):
    by_id = {s["id"]: s for s in _src(agy_home).listing()["sessions"]}
    assert by_id["c-title"]["title"] == "Installing Proton-GE For Out Of Action"
    assert by_id["c-new"]["title"] == "List the files directly inside the scripts folder"  # empty title -> preview
    assert by_id["c-sub"]["title"] == "code-mapper (subagent)" and by_id["c-sub"]["preview"] is None
    assert by_id["c-sub"]["agent_name"] == "code-mapper" and by_id["c-sub"]["parent_id"] == "c-title" and by_id["c-sub"]["nesting_depth"] == 1
    run = by_id["c-run"]
    assert len(LONG_PREVIEW) > 200 and len(run["preview"]) == 200 and run["preview"].endswith("…")
    assert run["preview"].startswith("Refactor the usage view so every store gets a row;")
    assert all(len(s["title"]) <= 200 and (s["preview"] is None or len(s["preview"]) <= 200) for s in by_id.values())


def test_workspace_uris_are_decoded_to_paths(agy_home: Path):
    run = {s["id"]: s for s in _src(agy_home).listing()["sessions"]}["c-run"]
    assert run["cwd"] == "/home/t/My Projects/alpha"  # percent-decoded
    assert run["workspaces"] == ["/home/t/My Projects/alpha", "/home/t/shared"]


def test_status_is_the_lower_cased_cascade_run_status(tmp_path: Path):
    convs = [
        Conv("a", NOW - 10, status="CASCADE_RUN_STATUS_BUSY"),
        Conv("b", NOW - 20, status="CASCADE_RUN_STATUS_CANCELING"),
        Conv("c", NOW - 30, status="CASCADE_RUN_STATUS_UNSPECIFIED"),
        Conv("d", NOW - 40, status=""),
        Conv("e", NOW - 50, status="SOMETHING_NEW"),
    ]
    by_id = {s["id"]: s["status"] for s in _src(build_agy_store(tmp_path / "s", convs)).listing()["sessions"]}
    assert by_id == {"a": "busy", "b": "canceling", "c": "unspecified", "d": "unknown", "e": "something_new"}


def test_limit_caps_the_list(agy_home: Path):
    assert [s["id"] for s in _src(agy_home).listing(limit=2)["sessions"]] == ["c-run", "c-killed"]
    assert len(_src(agy_home).sessions(limit=1)) == 1


def test_never_exposes_protobuf_blobs_or_prompt_history(agy_home: Path):
    """Pin: the source never selects ``raw_summary`` and never reads ``history.jsonl`` (prompt history)."""
    src = _src(agy_home)
    text = json.dumps([src.listing(), src.session("c-new")])
    assert RAW_MARKER.decode() not in text
    assert "HISTORY-SECRET" not in text


def test_session_detail_is_the_row_plus_an_empty_transcript(agy_home: Path):
    detail = _src(agy_home).session("c-title")
    assert detail is not None and detail["id"] == "c-title" and detail["step_count"] == 263
    assert detail["transcript_tail"] == []  # steps are protobuf blobs: never decoded
    assert _src(agy_home).session("nope") is None


# ----------------------------------------------------------------------------- read-only
def _snapshot(home: Path) -> dict[str, tuple[int, int, str]]:
    return {p.name: (p.stat().st_size, p.stat().st_mtime_ns, hashlib.sha256(p.read_bytes()).hexdigest()) for p in sorted(home.iterdir())}


def test_reading_a_store_agy_has_closed_creates_no_sidecars_and_changes_nothing(agy_home: Path):
    before = _snapshot(agy_home)
    assert "conversation_summaries.db-wal" not in before  # the fixture's writer closed cleanly, like agy does
    src = _src(agy_home)
    src.listing()
    src.session("c-new")
    src.available()
    assert _snapshot(agy_home) == before  # no -wal/-shm created; db bytes and mtime untouched


def test_while_agy_has_the_store_open_the_newest_rows_come_from_its_wal(agy_home: Path):
    """Pin for the WAL path: rows agy committed but has not checkpointed are visible (an always-immutable read
    would miss them)."""
    writer = sqlite3.connect(agy_home / "conversation_summaries.db")
    try:
        writer.execute("PRAGMA wal_autocheckpoint=0")
        insert(writer, [Conv("c-live", NOW - 5, preview="Just started", step_count=1, status="CASCADE_RUN_STATUS_RUNNING")])
        writer.commit()
        assert (agy_home / "conversation_summaries.db-wal").stat().st_size > 0  # the row lives in the WAL only
        first = _src(agy_home).listing()["sessions"][0]
        assert first["id"] == "c-live" and first["status"] == "running" and first["step_count"] == 1
    finally:
        writer.close()


_LIVE_AGY = """
import sqlite3, sys
con = sqlite3.connect(sys.argv[1])
con.execute("PRAGMA wal_autocheckpoint=0")
con.execute("INSERT INTO conversation_summaries (conversation_id, title, last_modified_time, workspace_uris, last_user_input_time)"
            " VALUES ('c-live', 'Live one', '2026-11-18 13:29:55.000000000+00:00', '[]', '0001-01-01 00:00:00+00:00')")
con.commit()
print("ready", flush=True)
sys.stdin.readline()
con.close()
"""


def test_reading_while_agy_runs_never_writes_its_shared_memory(agy_home: Path):
    """agy (another process) holds the store open. A plain ``mode=ro`` reader records a read mark in agy's
    ``-shm``; the source opens the ``-shm`` read-only and still sees the rows agy has not checkpointed."""
    agy = subprocess.Popen([sys.executable, "-c", _LIVE_AGY, str(agy_home / "conversation_summaries.db")],
                           stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    try:
        assert agy.stdout is not None and agy.stdout.readline().strip() == "ready"
        before = _snapshot(agy_home)
        assert {"conversation_summaries.db-wal", "conversation_summaries.db-shm"} <= set(before)
        first = _src(agy_home).listing()["sessions"][0]
        assert first["id"] == "c-live" and first["title"] == "Live one"
        assert _snapshot(agy_home) == before
    finally:
        agy.communicate("\n", timeout=10)


def test_sidecars_left_by_a_killed_agy_are_read_but_never_rebuilt(tmp_path: Path):
    """A killed agy leaves ``-wal``/``-shm`` behind. A plain ``mode=ro`` reader would take the shared memory over
    and rebuild it (truncate + recover: writes in ~/.gemini); the source reads the WAL with a read-only ``-shm``."""
    live = build_agy_store(tmp_path / "live")
    writer = sqlite3.connect(live / "conversation_summaries.db")
    crashed = tmp_path / "crashed"
    crashed.mkdir()
    try:
        writer.execute("PRAGMA wal_autocheckpoint=0")
        insert(writer, [Conv("c-crash", NOW - 5, preview="Was running when agy died", step_count=2)])
        writer.commit()
        for name in ("conversation_summaries.db", "conversation_summaries.db-wal", "conversation_summaries.db-shm"):
            shutil.copy2(live / name, crashed / name)  # the three files exactly as a killed agy leaves them
    finally:
        writer.close()
    before = _snapshot(crashed)
    listing = _src(crashed).listing()
    assert listing["available"] is True and listing["sessions"][0]["id"] == "c-crash"  # the WAL's rows are read
    assert _snapshot(crashed) == before


# ----------------------------------------------------------------------------- failures
def test_missing_store_is_unavailable_with_the_reason(tmp_path: Path):
    src = _src(tmp_path / "none")
    listing = src.listing()
    assert listing["available"] is False and listing["sessions"] == []
    assert "conversation_summaries.db" in listing["error"]
    assert src.available() is False and src.sessions() == [] and src.session("x") is None


def test_a_locked_store_is_unavailable_with_the_lock_error(agy_home: Path):
    writer = sqlite3.connect(agy_home / "conversation_summaries.db")
    try:
        writer.execute("PRAGMA locking_mode=EXCLUSIVE")
        insert(writer, [Conv("c-lock", NOW)])
        writer.commit()  # an exclusive-mode writer keeps the lock until it closes
        src = AntigravitySource(agy_home, process_lister=list, now=lambda: NOW, busy_timeout=0.05)
        listing = src.listing()
        assert listing["available"] is False and listing["sessions"] == []
        assert "locked" in listing["error"]
        assert src.available() is False and src.session("c-new") is None
    finally:
        writer.close()


def test_a_corrupt_store_is_unavailable(tmp_path: Path):
    home = tmp_path / "agy"
    home.mkdir()
    (home / "conversation_summaries.db").write_bytes(b"this is not a database " * 200)
    listing = _src(home).listing()
    assert listing["available"] is False and listing["error"] and listing["sessions"] == []


def test_a_store_without_the_summaries_table_is_unavailable(tmp_path: Path):
    home = tmp_path / "agy"
    home.mkdir()
    con = sqlite3.connect(home / "conversation_summaries.db")
    con.execute("CREATE TABLE other (x)")
    con.commit()
    con.close()
    listing = _src(home).listing()
    assert listing["available"] is False and "conversation_summaries" in listing["error"]


# ----------------------------------------------------------------------------- active
def _active(home: Path, processes=(), now: float = NOW) -> set[str]:
    return {s["id"] for s in _src(home, processes, now).listing()["sessions"] if s["active"]}


def test_active_when_the_store_says_running_recently_and_not_killed(agy_home: Path):
    assert _active(agy_home) == {"c-run"}  # c-killed is killed; c-stale-run kept RUNNING for 3 h (a crashed run)
    assert _src(agy_home).session("c-run")["active"] is True


def test_the_stores_running_status_expires_after_the_active_window(agy_home: Path):
    assert _active(agy_home, now=NOW + 11 * 60) == set()


def test_not_fully_idle_counts_as_running(tmp_path: Path):
    home = build_agy_store(tmp_path / "s", [Conv("bg", NOW - 30, not_fully_idle=1), Conv("idle", NOW - 20)])
    assert _active(home) == {"bg"}


def test_an_agy_process_naming_the_conversation_makes_it_active(agy_home: Path):
    procs = [{"pid": 7, "name": "agy", "cwd": "/elsewhere", "cmdline": "agy --conversation c-title"}]
    assert _active(agy_home, procs) == {"c-run", "c-title"}


def test_an_agy_process_in_a_workspace_marks_only_the_newest_top_level_conversation_there(tmp_path: Path):
    convs = [
        Conv("old", NOW - 7200),
        Conv("newest", NOW - 3600),
        Conv("sub", NOW - 1800, agent_name="reviewer", parent="newest", nesting_depth=1),
        Conv("gone", NOW - 900, killed=1),
        Conv("elsewhere", NOW - 100, workspaces=("file:///home/t/other",)),
    ]
    home = build_agy_store(tmp_path / "s", convs)
    procs = [{"pid": 8, "name": "agy", "cwd": "/home/t/", "cmdline": "agy"}]
    assert _active(home, procs) == {"newest"}


def test_other_programs_do_not_count(agy_home: Path):
    procs = [{"pid": 9, "name": "node", "cwd": "/home/t/Projects/heartbeat-console", "cmdline": "node agy c-new"}]
    assert _active(agy_home, procs) == {"c-run"}


def test_a_failing_process_lister_falls_back_to_the_store_status(agy_home: Path):
    def boom():
        raise RuntimeError("no /proc")

    src = AntigravitySource(agy_home, process_lister=boom, now=lambda: NOW)
    assert {s["id"] for s in src.listing()["sessions"] if s["active"]} == {"c-run"}
