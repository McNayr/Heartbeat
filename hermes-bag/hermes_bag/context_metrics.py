from __future__ import annotations

from collections import Counter
from contextlib import closing
from dataclasses import dataclass, field
from datetime import datetime
from statistics import median
from pathlib import Path
import re
import sqlite3
from typing import Iterable


API_RE = re.compile(
    r"API call #(?P<number>\d+): model=(?P<model>\S+) provider=(?P<provider>\S+) "
    r"in=(?P<input>\d+) out=(?P<output>\d+) total=(?P<total>\d+) latency=(?P<latency>\d+(?:\.\d+)?)s"
    r"(?: cache=(?P<cache_read>\d+)/(?:\d+) \((?P<cache_pct>\d+)%\))?"
)
TOOL_RE = re.compile(r"tool (?P<tool>[a-zA-Z_][\w]*) completed \([^)]*, (?P<chars>\d+) chars\)")
TIMESTAMP_RE = re.compile(r"^(?P<ts>\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2},\d{3})")
SESSION_RE = re.compile(r"^\S+ \S+ \w+ \[(?P<session>[^\]]+)\] ")
TURN_RE = re.compile(r"agent\.turn_context: conversation turn: .*?\bhistory=(?P<history>\d+) msg=.*?(?: origin=(?P<origin>[\w-]+))?$")

# Improvement Plan 2026-11 M1, redefined 2026-11-09 (docs/DECISIONS.md): the context a
# startup reads before its first reply = input at the last API call of turn 1 minus input
# at the first call. The first call is the session's own floor (system prompt + first
# message), reported apart because only Hermes config lowers it. The target applies to
# interactive sessions (turns >= 2); a single-turn subagent's turn 1 is its whole task.
M1_TARGET_TOKENS = 8000


@dataclass(frozen=True)
class ApiCallMetric:
    number: int
    model: str
    provider: str
    input_tokens: int
    output_tokens: int
    total_tokens: int
    latency_seconds: float
    cache_percent: int | None = None


@dataclass
class ContextCostMetrics:
    api_call_metrics: list[ApiCallMetric] = field(default_factory=list)
    tool_counts: Counter[str] = field(default_factory=Counter)
    tool_chars: Counter[str] = field(default_factory=Counter)
    scanned_files: list[str] = field(default_factory=list)

    @property
    def api_calls(self) -> int:
        return len(self.api_call_metrics)

    @property
    def max_input_tokens(self) -> int:
        return max((call.input_tokens for call in self.api_call_metrics), default=0)

    @property
    def first_input_tokens(self) -> int:
        return self.api_call_metrics[0].input_tokens if self.api_call_metrics else 0

    @property
    def latest_input_tokens(self) -> int:
        return self.api_call_metrics[-1].input_tokens if self.api_call_metrics else 0

    @property
    def input_token_growth(self) -> int:
        if len(self.api_call_metrics) < 2:
            return 0
        return self.latest_input_tokens - self.first_input_tokens

    @property
    def total_tool_chars(self) -> int:
        return sum(self.tool_chars.values())

    @property
    def repeated_file_tool_calls(self) -> int:
        return self.tool_counts.get("read_file", 0) + self.tool_counts.get("search_files", 0)


def _parse_timestamp(line: str) -> datetime | None:
    match = TIMESTAMP_RE.search(line)
    if not match:
        return None
    return datetime.strptime(match.group("ts"), "%Y-%m-%d %H:%M:%S,%f")


def analyze_context_costs(paths: Iterable[str | Path], *, since: datetime | None = None) -> ContextCostMetrics:
    metrics = ContextCostMetrics()
    for raw_path in paths:
        path = Path(raw_path).expanduser()
        if not path.exists() or not path.is_file():
            continue
        metrics.scanned_files.append(str(path))
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            timestamp = _parse_timestamp(line)
            if since is not None and timestamp is not None and timestamp < since:
                continue
            api = API_RE.search(line)
            if api:
                metrics.api_call_metrics.append(
                    ApiCallMetric(
                        number=int(api.group("number")),
                        model=api.group("model"),
                        provider=api.group("provider"),
                        input_tokens=int(api.group("input")),
                        output_tokens=int(api.group("output")),
                        total_tokens=int(api.group("total")),
                        latency_seconds=float(api.group("latency")),
                        cache_percent=int(api.group("cache_pct")) if api.group("cache_pct") is not None else None,
                    )
                )
                continue
            tool = TOOL_RE.search(line)
            if tool:
                name = tool.group("tool")
                chars = int(tool.group("chars"))
                metrics.tool_counts[name] += 1
                metrics.tool_chars[name] += chars
    return metrics


def context_metrics_to_dict(metrics: ContextCostMetrics) -> dict:
    return {
        "api_calls": metrics.api_calls,
        "first_input_tokens": metrics.first_input_tokens,
        "latest_input_tokens": metrics.latest_input_tokens,
        "max_input_tokens": metrics.max_input_tokens,
        "input_token_growth": metrics.input_token_growth,
        "tool_counts": dict(metrics.tool_counts),
        "tool_chars": dict(metrics.tool_chars),
        "total_tool_chars": metrics.total_tool_chars,
        "repeated_file_tool_calls": metrics.repeated_file_tool_calls,
        "scanned_files": metrics.scanned_files,
    }


def format_context_metrics_markdown(metrics: ContextCostMetrics) -> str:
    lines = [
        "# Context Cost Metrics",
        "",
        f"- API calls observed: {metrics.api_calls}",
        f"- First input tokens: {metrics.first_input_tokens}",
        f"- Latest input tokens: {metrics.latest_input_tokens}",
        f"- Max input tokens: {metrics.max_input_tokens}",
        f"- Input token growth: {metrics.input_token_growth}",
        f"- Repeated file/search tool calls: {metrics.repeated_file_tool_calls}",
        f"- Tool output chars observed: {metrics.total_tool_chars}",
        "",
        "## Success metrics to track",
        "",
        "- Startup token reduction: compare first-turn input tokens before/after packet-first startup.",
        "- Repeated file-read reduction: reduce read_file/search_files count and tool-output chars per startup.",
        "- Compaction timeout recovery: reduce timeout/fallback warnings after checkpoint/status habit adoption.",
        "- Clean resume quality: checkpoint contains active task, modified files, verification, blockers, and exact next step.",
        "- Usage-aware task selection: status mode controls agent count, research breadth, and runtime experiments.",
    ]
    if metrics.tool_counts:
        lines.extend(["", "## Tool counts", ""])
        for tool, count in metrics.tool_counts.most_common():
            lines.append(f"- {tool}: {count} calls, {metrics.tool_chars[tool]} chars")
    if metrics.scanned_files:
        lines.extend(["", "## Scanned Files", ""])
        lines.extend(f"- {path}" for path in metrics.scanned_files)
    return "\n".join(lines) + "\n"


def startup_log_paths(hermes_home: str | Path = "~/.hermes") -> list[Path]:
    """`agent.log` plus its size-rotated predecessors, oldest first.

    Hermes rotates by size, so today's startups usually sit in `agent.log.1`;
    scanning only `agent.log` would mark most sessions partial.
    """
    logs = Path(hermes_home).expanduser() / "logs"
    rotated = [path for path in logs.glob("agent.log.*") if path.suffix[1:].isdigit()]
    rotated.sort(key=lambda path: int(path.suffix[1:]), reverse=True)
    current = logs / "agent.log"
    return rotated + ([current] if current.exists() else [])


def session_start_times(state_db: str | Path, title_like: str | None = None) -> dict[str, float]:
    """Hermes session id -> `started_at` (epoch seconds) from the state DB, opened read-only;
    `title_like` keeps only sessions whose title matches that SQL LIKE pattern."""
    uri = Path(state_db).expanduser().resolve().as_uri() + "?mode=ro"
    where, params = (" WHERE title LIKE ?", (title_like,)) if title_like is not None else ("", ())
    with closing(sqlite3.connect(uri, uri=True)) as conn:
        return dict(conn.execute("SELECT id, started_at FROM sessions" + where, params).fetchall())


def startup_metrics(
    paths: Iterable[str | Path],
    *,
    since: datetime | None = None,
    sessions: Iterable[str] | None = None,
    started_at: dict[str, float] | None = None,
) -> dict:
    """Per-session startup cost from Hermes agent logs.

    Each user turn opens with a `conversation turn: ... history=N` marker (logged
    since 2026-10-30) and `history=0` opens turn 1: the first call after it is the
    session's floor (system prompt + first message), growth to the last call before
    the next marker is M1, and the largest `in=` is the peak context (M3). Markers
    count the turns, except fork markers (`origin=`) and any later `history=0` (so
    far only subagent retries), which only end turn 1. `API call #N` is no turn boundary (an
    interactive agent keeps counting across turns); logs without markers fall back
    to one `#1` per turn, a first visible call of #1 and a state-DB start not before
    the oldest call or marker line. A session with a line before `since` is partial,
    untagged lines (`unknown`) never form a complete one, and lines are taken in time
    order (untimestamped last), whatever the order of `paths`.
    `sessions` limits the report to those ids and then the M1 summary counts every
    one of them, one-shot startups included; otherwise it counts interactive
    sessions (turns >= 2).
    """
    wanted = set(sessions) if sessions is not None else None
    rows_by_session: dict[str, dict] = {}
    scanned: list[str] = []
    calls: list[tuple] = []
    for raw_path in paths:
        path = Path(raw_path).expanduser()
        if not path.exists() or not path.is_file():
            continue
        scanned.append(str(path))
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            event = TURN_RE.search(line) or API_RE.search(line)  # a marker's msg is user text and may quote an API line
            if event:
                session_match = SESSION_RE.match(line)
                calls.append((_parse_timestamp(line), len(calls), session_match.group("session") if session_match else "unknown", event))
    calls.sort(key=lambda call: (call[0] is None, call[0] or datetime.min, call[1]))  # time order, not --log order
    log_start = next((call[0] for call in calls if call[0] is not None), None)
    before_window: set[str] = set()
    histories: dict[str, list[int]] = {}  # per session, each marker's `history=`; -1 for a fork or retry (a boundary, not a turn)
    for timestamp, _, session, api in calls:
        if wanted is not None and session not in wanted:
            continue
        if since is not None and timestamp is not None and timestamp < since:
            before_window.add(session)
            continue
        marks = histories.setdefault(session, [])
        if api.re is TURN_RE:
            marks.append(-1 if api.group("origin") or (marks and api.group("history") == "0") else int(api.group("history")))
            continue
        input_tokens = int(api.group("input"))
        row = rows_by_session.get(session)
        if row is None:
            first_call_number = int(api.group("number"))
            row = rows_by_session[session] = {
                "session": session,
                "started": timestamp.strftime("%Y-%m-%d %H:%M:%S") if timestamp else "",
                "model": api.group("model"),
                "provider": api.group("provider"),
                "first_call_number": first_call_number,
                # without markers: a first visible call other than #1 means turn 1 is out of view
                "complete": first_call_number == 1,
                "first_input_tokens": input_tokens if first_call_number == 1 else None,
                "turn1_last_input_tokens": None,
                "max_input_tokens": input_tokens,
                "turns": 0,
                "api_calls": 0,
            }
        row["api_calls"] += 1
        row["max_input_tokens"] = max(row["max_input_tokens"], input_tokens)
        if api.group("number") == "1":
            row["turns"] += 1
        if row["complete"] and row["turns"] == 1:
            row["turn1_last_input_tokens"] = input_tokens
        if marks == [0]:  # inside turn 1 by the markers: [first, last] input
            row.setdefault("turn1", [input_tokens, input_tokens])[1] = input_tokens
    rows = sorted(rows_by_session.values(), key=lambda row: row["started"])
    for row in rows:
        marks, turn1 = histories.get(row["session"]), row.pop("turn1", None)
        start = (started_at or {}).get(row["session"])  # epoch vs naive log times: assumes the logs' zone is today's (docs/TODO.md)
        if marks:  # the markers decide; a `history=0` marker in view also makes the state-DB check moot
            row["turns"], row["complete"], row["turn_markers"], start = sum(mark >= 0 for mark in marks), turn1 is not None, True, None
            row["first_input_tokens"], row["turn1_last_input_tokens"] = turn1 or (None, None)
        if row["session"] in before_window or row["session"] == "unknown" or (start is not None and log_start is not None and datetime.fromtimestamp(start) < log_start):
            row["complete"] = False  # turn 1 is out of view: a later turn's #1 posed as the startup
            row["first_input_tokens"] = row["turn1_last_input_tokens"] = None
        row["m1_tokens"] = row["turn1_last_input_tokens"] - row["first_input_tokens"] if row["complete"] else None
    complete_rows = [row for row in rows if row["complete"]]
    firsts = [row["first_input_tokens"] for row in complete_rows]
    m1_values = [row["m1_tokens"] for row in complete_rows if wanted is not None or row["turns"] >= 2]
    return {
        "sessions": rows,
        "summary": {
            "sessions": len(complete_rows),
            "partial_sessions": len(rows) - len(complete_rows),
            "median_first_input_tokens": int(median(firsts)) if firsts else 0,
            "min_first_input_tokens": min(firsts) if firsts else 0,
            "max_first_input_tokens": max(firsts) if firsts else 0,
            "m1_scope": "selected sessions" if wanted is not None else "interactive sessions (turns >= 2)",
            "m1_sessions": len(m1_values),
            "median_m1_tokens": int(median(m1_values)) if m1_values else None,
            "over_m1_target": sum(1 for value in m1_values if value > M1_TARGET_TOKENS),
            "m1_target_tokens": M1_TARGET_TOKENS,
        },
        "scanned_files": scanned,
    }


def format_startup_markdown(report: dict) -> str:
    summary = report["summary"]
    lines = [
        "# Startup Context Metrics",
        "",
        f"- sessions: {summary['sessions']}; median first-turn input: {summary['median_first_input_tokens']} tokens "
        f"(min {summary['min_first_input_tokens']}, max {summary['max_first_input_tokens']}); "
        "that first call is the floor (system prompt + first message), a Hermes-config lever",
        f"- M1 target: <= {summary['m1_target_tokens']} tokens of turn-1 context growth (reads before the first reply); "
        f"{summary['m1_scope']}: {summary['m1_sessions']}; median M1: {'n/a' if summary['median_m1_tokens'] is None else summary['median_m1_tokens']}; "
        f"over target: {summary['over_m1_target']}",
        f"- partial sessions (start predates the log window): {summary['partial_sessions']}",
        "",
        "| started | session | first input | peak input | turns | M1 | note |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    for row in report["sessions"]:
        first = row["first_input_tokens"] if row["complete"] else "—"
        m1 = row["m1_tokens"] if row["complete"] else "—"
        note = "" if row["complete"] else "partial (untagged lines)" if row["session"] == "unknown" else "partial (turn 1 not in view)" if row.get("turn_markers") \
            else "partial (started before the window)" if row["first_call_number"] == 1 else f"partial (first visible call #{row['first_call_number']})"
        lines.append(f"| {row['started']} | {row['session']} | {first} | {row['max_input_tokens']} | {row['turns']} | {m1} | {note} |")
    if report.get("scanned_files"):
        lines.extend(["", "Scanned: " + ", ".join(f"`{path}`" for path in report["scanned_files"])])
    return "\n".join(lines) + "\n"
