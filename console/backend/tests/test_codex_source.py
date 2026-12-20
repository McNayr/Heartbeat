"""Codex source: ~/.codex/sessions/YYYY/MM/DD/rollout-*.jsonl + live processes."""

from __future__ import annotations

import json
from pathlib import Path

from heartbeat_console.sources.codex import CodexSource

FIXTURE = Path(__file__).parent / "fixtures" / "codex"


def _src(processes=()):
    return CodexSource(FIXTURE, process_lister=lambda: list(processes))


def test_sessions_list_contract_fields_sorted_desc():
    sessions = _src().sessions()
    assert [s["id"] for s in sessions] == ["cdx-2222", "cdx-1111"]  # empty + notes.txt skipped
    one = sessions[1]
    assert set(one) >= {"id", "cwd", "started_at", "last_active_at", "first_prompt", "message_count", "running", "model"}
    assert one["cwd"] == "/tmp/alpha"
    assert one["model"] == "gpt-6-sol"  # from turn_context
    assert one["started_at"].startswith("2026-11-05T") and one["last_active_at"] > one["started_at"]
    assert one["first_prompt"] == "Review the release blockers"  # environment_context skipped
    assert one["message_count"] == 3  # user + 2 assistant (developer/env-context/reasoning excluded)
    assert one["running"] is False


def test_model_is_null_when_no_turn_context_and_prompt_from_response_item():
    two = {s["id"]: s for s in _src().sessions()}["cdx-2222"]
    assert two["model"] is None
    assert two["first_prompt"] == "Summarise the diff"
    assert two["cwd"] == "/tmp/beta"


def test_running_matches_codex_process_by_cwd_or_session_id():
    procs = [{"pid": 5, "name": "codex", "cwd": "/tmp/beta", "cmdline": "codex"}]
    by_id = {s["id"]: s for s in _src(procs).sessions()}
    assert by_id["cdx-2222"]["running"] is True and by_id["cdx-1111"]["running"] is False
    procs = [{"pid": 6, "name": "codex", "cwd": "/", "cmdline": "codex resume cdx-1111"}]
    by_id = {s["id"]: s for s in _src(procs).sessions()}
    assert by_id["cdx-1111"]["running"] is True


def test_limit_caps_sessions():
    assert len(_src().sessions(limit=1)) == 1


def test_session_detail_transcript_tail_includes_tool_calls():
    detail = _src().session("cdx-1111")
    tail = detail["transcript_tail"]
    assert [m["role"] for m in tail] == ["user", "assistant", "tool", "tool", "assistant"]
    assert tail[0]["text"] == "Review the release blockers"
    assert tail[2]["text"] == "[tool call: update_plan]"
    assert tail[3]["text"] == "Plan updated"
    assert tail[4]["text"].startswith("**Findings**")
    assert all(m["ts"].startswith("2026-11-05") for m in tail)
    two = _src().session("cdx-2222")
    assert [m["role"] for m in two["transcript_tail"]] == ["user", "tool", "tool"]
    assert two["transcript_tail"][1]["text"] == "[tool call: shell] git diff"
    assert _src().session("nope") is None
    assert json.dumps(detail)


def test_missing_home_is_unavailable_and_empty(tmp_path: Path):
    src = CodexSource(tmp_path / "none", process_lister=list)
    assert src.available() is False
    assert src.sessions() == []
    assert src.session("x") is None
