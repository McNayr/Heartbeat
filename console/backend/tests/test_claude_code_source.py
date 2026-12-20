"""Claude Code source: ~/.claude/projects/<encoded-cwd>/<session>.jsonl + history.jsonl + live processes."""

from __future__ import annotations

import json
from pathlib import Path

from heartbeat_console.sources.claude_code import ClaudeCodeSource, decode_project_dir

FIXTURE = Path(__file__).parent / "fixtures" / "claude"


def _src(processes=()):
    return ClaudeCodeSource(FIXTURE, process_lister=lambda: list(processes))


def test_decode_project_dir_name_best_effort():
    assert decode_project_dir("-home-fakeuser") == "/home/fakeuser"
    assert decode_project_dir("-tmp-alpha") == "/tmp/alpha"


def test_sessions_list_contract_fields_sorted_desc():
    sessions = _src().sessions()
    assert [s["id"] for s in sessions] == ["sess-bbb", "sess-aaa"]  # empty.jsonl skipped
    aaa = sessions[1]
    assert set(aaa) >= {"id", "project_dir", "cwd", "started_at", "last_active_at", "first_prompt", "message_count", "running"}
    assert aaa["project_dir"] == str(FIXTURE / "projects" / "-tmp-alpha")
    assert aaa["cwd"] == "/tmp/alpha"
    assert aaa["started_at"] == "2026-11-05T10:00:00+00:00" or aaa["started_at"].startswith("2026-11-05T")
    assert aaa["last_active_at"].startswith("2026-11-05T")
    assert aaa["first_prompt"] == "please open heartbeat"
    assert aaa["message_count"] == 4  # user, assistant, tool-result user, assistant; noise + malformed skipped
    assert aaa["running"] is False


def test_first_prompt_falls_back_to_history_when_transcript_has_only_meta_and_tool_results():
    bbb = {s["id"]: s for s in _src().sessions()}["sess-bbb"]
    assert bbb["first_prompt"] == "fix the flaky test"
    assert bbb["message_count"] == 2  # isMeta user skipped


def test_running_matches_claude_process_by_cwd_or_session_id():
    procs = [{"pid": 1, "name": "claude", "cwd": "/tmp/alpha", "cmdline": "claude"}]
    by_id = {s["id"]: s for s in _src(procs).sessions()}
    assert by_id["sess-aaa"]["running"] is True and by_id["sess-bbb"]["running"] is True  # both share the cwd
    procs = [{"pid": 2, "name": "claude", "cwd": "/elsewhere", "cmdline": "claude --resume sess-aaa"}]
    by_id = {s["id"]: s for s in _src(procs).sessions()}
    assert by_id["sess-aaa"]["running"] is True and by_id["sess-bbb"]["running"] is False
    procs = [{"pid": 3, "name": "node", "cwd": "/tmp/alpha", "cmdline": "node server.js"}]
    assert all(s["running"] is False for s in _src(procs).sessions())


def test_limit_caps_sessions():
    assert len(_src().sessions(limit=1)) == 1


def test_session_detail_transcript_tail_maps_roles_and_flattens_blocks():
    detail = _src().session("sess-aaa")
    tail = detail["transcript_tail"]
    assert [m["role"] for m in tail] == ["user", "assistant", "tool", "assistant"]
    assert tail[0]["text"] == "please open heartbeat"
    assert tail[1]["text"] == "I'll open Heartbeat using its skill.\n[tool use: Bash]"  # thinking dropped
    assert tail[2]["text"] == "README.md\ndocs"
    assert all(m["ts"].startswith("2026-11-05") for m in tail)
    assert _src().session("missing") is None
    assert json.dumps(detail)


def test_missing_home_is_unavailable_and_empty(tmp_path: Path):
    src = ClaudeCodeSource(tmp_path / "none", process_lister=list)
    assert src.available() is False
    assert src.sessions() == []
    assert src.session("x") is None
