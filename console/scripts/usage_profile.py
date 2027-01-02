#!/usr/bin/env python3
"""Where a cold GET /api/usage spends its time, on this machine's real records.

Run from a checkout's backend folder: ``uv run python ../scripts/usage_profile.py`` (an older checkout: give this
file's full path). It reads the stores as the Console does (Settings.from_env) and runs the two limit commands. It
prints counts, bytes and seconds, no text of any record. It writes one thing, and only where the Console can keep its
usage cache: cache files in new temporary folders, which it leaves there. It never writes the Console's own cache."""

from __future__ import annotations

import inspect
import json
import sys
import tempfile
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Callable

sys.path.insert(0, str(Path.cwd()))  # the backend of the checkout this is run from

from heartbeat_console import usage_value  # noqa: E402
from heartbeat_console.config import REPO_ROOT, Settings  # noqa: E402
from heartbeat_console.sources.usage import UsageSource  # noqa: E402

DAY_S = 86400.0


def timed(label: str, work: Callable[[], Any]) -> Any:
    wall, cpu = time.perf_counter(), time.process_time()
    result = work()
    print(f"{label:<58} {time.perf_counter() - wall:8.2f} s wall {time.process_time() - cpu:8.2f} s cpu", flush=True)
    return result


def source(settings: Settings, **extra: Any) -> UsageSource:
    return UsageSource(settings.hermes_home, settings.claude_home, settings.codex_home, settings.hermes_bag_dir,
                       antigravity_home=settings.antigravity_home, **extra)


def line_mix(paths: list[Path]) -> None:
    """How much of the Claude bytes are lines that can hold usage."""
    total, wanted, biggest = Counter(), Counter(), 0
    for path in paths:
        try:
            with open(path, "r", encoding="utf-8", errors="replace") as fh:
                for line in fh:
                    total.update(lines=1, chars=len(line))
                    biggest = max(biggest, len(line))
                    if '"usage"' in line and '"assistant"' in line:
                        wanted.update(lines=1, chars=len(line))
        except OSError:
            total.update(unreadable=1)
    print(f"  claude lines {total['lines']}, {total['chars'] / 1e6:.0f} M chars; with usage {wanted['lines']},"
          f" {wanted['chars'] / 1e6:.0f} M chars; longest line {biggest / 1e6:.1f} M; unreadable {total['unreadable']}")


def parse_every_line(paths: list[Path]) -> None:
    for path in paths:
        try:
            with open(path, "r", encoding="utf-8", errors="replace") as fh:
                for line in fh:
                    try:
                        json.loads(line.strip())
                    except ValueError:
                        pass
        except OSError:
            pass


def parse_all(paths: list[Path], parse: Callable[[Path], Any]) -> None:
    for path in paths:
        try:
            parse(path)
        except OSError:
            pass


def main() -> None:
    settings = Settings.from_env()
    usage = source(settings)
    now = time.time()
    for days in (7, 28, 90):
        since = now - (days + 1) * DAY_S
        claude, codex = usage._claude_files(since), usage._codex_files(since)
        for name, paths in (("claude", claude), ("codex", codex)):
            print(f"{days:>2} days: {name} {len(paths)} files, {sum(p.stat().st_size for p in paths) / 1e6:.0f} MB")

    since = now - 8 * DAY_S  # the default window
    claude, codex = timed("7 days: list and stat the files", lambda: (usage._claude_files(since), usage._codex_files(since)))
    timed("7 days: read the lines (first read from disk if not cached)", lambda: line_mix(claude))
    timed("7 days: json.loads of every claude line (what main does)", lambda: parse_every_line(claude))
    timed("7 days: this checkout's claude parser", lambda: parse_all(claude, usage._parse_claude))
    timed("7 days: codex parser", lambda: parse_all(codex, usage._parse_codex))
    timed("7 days: hermes query", lambda: usage._hermes_records(since, set()))
    timed("limit commands (both)", usage.rate_limits)
    if usage._antigravity is not None:
        timed("antigravity conversations", usage._antigravity.conversations)

    month = now - 28 * DAY_S
    timed("value page: transcript heads, 28 days",
          lambda: parse_all(usage._claude_files(month), usage_value._claude_head)
          or parse_all(usage._codex_files(month), usage_value._codex_head))

    fresh = source(settings)
    timed("usage(7) cold, alone", lambda: fresh.usage(days=7))
    timed("usage(7) warm", lambda: fresh.usage(days=7))
    both = source(settings)
    with ThreadPoolExecutor(max_workers=2) as pool:
        timed("cold usage(7) and the value figures at once (the page)", lambda: [job.result() for job in (
            pool.submit(both.usage, 7), pool.submit(usage_value.build_value, settings, both, REPO_ROOT))])

    if "cache_file" in inspect.signature(UsageSource.__init__).parameters:
        cache = Path(tempfile.mkdtemp(prefix="usage-profile-")) / "usage.jsonl"
        timed("usage(7) cold, writing the cache", lambda: source(settings, cache_file=cache).usage(days=7))
        timed("usage(7) after a restart, from the cache", lambda: source(settings, cache_file=cache).usage(days=7))
        print(f"  cache file {cache.stat().st_size / 1e6:.1f} MB at {cache}")

        kept = Path(tempfile.mkdtemp(prefix="usage-profile-")) / "usage.jsonl"  # its own: nothing kept for the cold run
        for label in ("value figures cold, writing the caches", "value figures after a restart, from the caches"):
            timed(label, lambda: usage_value.build_value(settings, source(settings, cache_file=kept), REPO_ROOT))
        heads = kept.with_name("usage-heads.jsonl")  # as `usage_value._head_cache` names it
        if heads.exists():
            print(f"  transcript heads file {heads.stat().st_size / 1e6:.1f} MB at {heads}")
        else:  # an older checkout, or no job or token record to match
            print("  no transcript heads file: the restart figure says nothing about kept heads")


if __name__ == "__main__":
    main()
