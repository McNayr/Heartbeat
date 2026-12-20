"""scripts/sessions.py: the one-call session list the orchestrator answers "list my sessions" with."""

from __future__ import annotations

import importlib.util
import io
import urllib.error
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "sessions.py"
spec = importlib.util.spec_from_file_location("console_sessions_script", SCRIPT)
assert spec is not None and spec.loader is not None, SCRIPT
sessions = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sessions)


def _row(id_, state, kind="hermes", where=None, *, role=None, lifecycle="live", activity=None, cwd=str(Path.home()), last=None):
    return {
        "id": id_, "name": where or id_, "where": where, "kind": kind, "state": state,
        "role": role or ("agent" if kind != "shell" else "pane"), "backend": "hc", "lifecycle": lifecycle,
        "activity": activity, "cwd": cwd, "last_active_at": last,
    }


PAYLOAD = {
    "generated_at": "2026-11-12T19:40:00Z",
    "herdr": {
        "available": True, "error": None,
        "backends": {"hc": {"available": True, "error": None}, "legacy": {"available": True, "error": None}},
        "agents": [
            _row("t2", "done", where="Cove - Seabreeze / 1", last="2026-11-12T19:00:00Z"),
            _row("t4", "working", where="hermes-bag / improvement-plan", cwd=str(Path.home() / "Projects" / "hermes-bag"),
                 activity="Running the test suite", last="2026-11-12T19:39:00Z"),
            _row("t1", "unknown", kind="shell", where="Herdr customization / 1"),
            _row("t7", "blocked", where="heartbeat / 2", activity="Waiting for approval: git push", last="2026-11-12T19:30:00Z"),
            _row("t3", "working", where="heartbeat / 1", last="2026-11-12T19:38:00Z"),
            _row("t9", "done", where="old / 1", lifecycle="finished"),
            _row("t17", "unknown", kind="shell", where="Cove - Seabreeze / 2"),
            {**_row("p-1", "idle", where="legacy pane"), "backend": "legacy"},
        ],
    },
    "hermes": {"available": True, "sessions": [
        {"id": f"h{i}", "title": f"hermes session {i}", "last_active_at": f"2026-11-12T1{i}:00:00Z", "active": i == 9, "profile": "default"}
        for i in range(9, 0, -1)
    ]},
    "claude_code": {"available": True, "sessions": [
        {"id": "c1", "first_prompt": "fix the roku remote", "last_active_at": "2026-11-12T18:00:00Z", "running": True}
    ]},
    "codex": {"available": False, "error": "codex store missing", "sessions": []},
}


def test_live_agents_come_first_needing_the_operator_first_then_working_then_most_recent():
    out = sessions.format_sessions(PAYLOAD)
    lines = out.splitlines()
    assert lines[0].startswith("Herdr terminals: 6 live (4 agents: 1 blocked, 2 working, 1 done; 2 shells)")
    agent_lines = [ln for ln in lines if ln.startswith("t")]
    assert [ln.split()[0] for ln in agent_lines] == ["t7", "t4", "t3", "t2"]
    assert "Waiting for approval: git push" in agent_lines[0] and "heartbeat / 2" in agent_lines[0]
    assert "~/Projects/hermes-bag" in agent_lines[1] and "Running the test suite" in agent_lines[1]
    assert "Shells: t1 Herdr customization / 1, t17 Cove - Seabreeze / 2" in out
    assert not any(ln.split()[:1] == ["t9"] for ln in lines) and "old / 1" not in out  # finished: counted, not listed
    assert "1 finished (hidden)" in out
    assert "legacy" in out and "p-1" in out


def test_all_adds_the_most_recent_session_records_per_runtime():
    out = sessions.format_sessions(PAYLOAD, show_all=True)
    assert "Recent Hermes sessions" in out and "hermes session 9" in out and "hermes session 5" in out
    assert "hermes session 4" not in out  # five per runtime
    assert "fix the roku remote" in out and "running" in out
    assert "Codex: unavailable (codex store missing)" in out
    assert "Recent Hermes sessions" not in sessions.format_sessions(PAYLOAD)


def test_herdr_unavailable_reports_each_backend_error():
    payload = {**PAYLOAD, "herdr": {"available": False, "error": "both down", "agents": [], "backends": {
        "hc": {"available": False, "error": "hc response not understood: TypeError: x"},
        "legacy": {"available": False, "error": "socket missing"}}}}
    out = sessions.format_sessions(payload)
    assert "Herdr unavailable" in out and "hc response not understood" in out and "socket missing" in out


def test_console_down_exits_1_with_a_hint():
    def down(url, timeout):
        raise urllib.error.URLError("Connection refused")

    err = io.StringIO()
    rc = sessions.main([], fetch=down, out=io.StringIO(), err=err)
    assert rc == 1
    assert "console_up.sh" in err.getvalue() and "hc ls" in err.getvalue()


def test_main_prints_the_formatted_list():
    out = io.StringIO()
    rc = sessions.main(["--all"], fetch=lambda url, timeout: PAYLOAD, out=out, err=io.StringIO())
    assert rc == 0 and out.getvalue().startswith("Herdr terminals:") and "Recent Hermes sessions" in out.getvalue()
