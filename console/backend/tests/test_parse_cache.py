"""Session stores are large; unchanged transcript files must not be re-parsed on every poll."""

from __future__ import annotations

import os
import shutil
import time
from pathlib import Path

from heartbeat_console.sources.claude_code import ClaudeCodeSource
from heartbeat_console.sources.codex import CodexSource

FIXTURES = Path(__file__).parent / "fixtures"


def _count_parses(source, monkeypatch) -> list:
    calls: list = []
    original = source._parse

    def counting(path, with_tail):
        calls.append(path.name)
        return original(path, with_tail)

    monkeypatch.setattr(source, "_parse", counting)
    return calls


def test_claude_sessions_reuse_parsed_results_for_unchanged_files(tmp_path: Path, monkeypatch):
    home = tmp_path / "claude"
    shutil.copytree(FIXTURES / "claude", home)
    src = ClaudeCodeSource(home, process_lister=list)
    calls = _count_parses(src, monkeypatch)
    first = src.sessions()
    assert len(calls) == 3  # sess-aaa, sess-bbb, empty
    second = src.sessions()
    assert second == first and len(calls) == 3  # nothing re-parsed

    target = home / "projects" / "-tmp-alpha" / "sess-aaa.jsonl"
    with target.open("a") as fh:
        fh.write('{"type":"user","sessionId":"sess-aaa","timestamp":"2026-11-07T00:00:00.000Z","cwd":"/tmp/alpha","message":{"role":"user","content":"more"}}\n')
    future = time.time() + 5
    os.utime(target, (future, future))
    third = src.sessions()
    assert calls.count("sess-aaa.jsonl") == 2  # only the changed file was re-parsed
    assert {s["id"]: s["message_count"] for s in third}["sess-aaa"] == 5


def test_codex_sessions_reuse_parsed_results_for_unchanged_files(tmp_path: Path, monkeypatch):
    home = tmp_path / "codex"
    shutil.copytree(FIXTURES / "codex", home)
    src = CodexSource(home, process_lister=list)
    calls = _count_parses(src, monkeypatch)
    src.sessions()
    n = len(calls)
    assert n >= 2
    src.sessions()
    assert len(calls) == n
