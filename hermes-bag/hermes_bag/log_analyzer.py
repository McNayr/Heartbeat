from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
import re
from typing import Iterable


TIMESTAMP_RE = re.compile(r"^(?P<ts>\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2},\d{3})")
SESSION_RE = re.compile(r"\[(?P<session>[^\]]+)\]")
PREFLIGHT_RE = re.compile(r"Preflight compression: ~(?P<tokens>[\d,]+) tokens >= (?P<threshold>[\d,]+) threshold")
START_RE = re.compile(
    r"context compression started: session=(?P<session>\S+) messages=(?P<messages>\d+) tokens=~(?P<tokens>[\d,]+) model=(?P<model>\S+)"
)
DONE_RE = re.compile(
    r"context compression done: session=(?P<session>\S+) messages=(?P<before>\d+)->(?P<after>\d+) tokens=~(?P<tokens>[\d,]+)"
)
API_FAILURE_RE = re.compile(r"API call failed after \d+ retries.*tokens=~(?P<tokens>[\d,]+)")
TIMEOUT_RE = re.compile(r"exceeded (?P<seconds>\d+(?:\.\d+)?)s total timeout")


@dataclass
class CompressionAttempt:
    session_id: str = "unknown"
    started_at: datetime | None = None
    ended_at: datetime | None = None
    model: str | None = None
    message_count: int | None = None
    input_tokens: int | None = None
    output_tokens: int | None = None
    timeout_seconds: float | None = None
    failures: list[str] = field(default_factory=list)
    source: str | None = None

    @property
    def duration_seconds(self) -> float | None:
        if self.started_at and self.ended_at:
            return (self.ended_at - self.started_at).total_seconds()
        return self.timeout_seconds

    @property
    def failed(self) -> bool:
        return bool(self.failures)


@dataclass
class LogAnalysis:
    attempts: list[CompressionAttempt] = field(default_factory=list)
    orphan_failures: list[str] = field(default_factory=list)
    failure_timestamps: list[datetime] = field(default_factory=list)
    rate_limit_failures: int = 0
    fallback_unavailable_failures: int = 0
    timeout_failures: int = 0
    scanned_files: list[str] = field(default_factory=list)

    @property
    def total_attempts(self) -> int:
        return len(self.attempts)

    @property
    def latest_attempt(self) -> CompressionAttempt:
        if not self.attempts:
            return CompressionAttempt()
        return max(self.attempts, key=lambda attempt: attempt.started_at or attempt.ended_at or datetime.min)

    @property
    def latest_failure_at(self) -> datetime | None:
        return max(self.failure_timestamps) if self.failure_timestamps else None

    @property
    def historical_failures_cleared(self) -> bool:
        latest_failure = self.latest_failure_at
        latest_attempt = self.latest_attempt
        latest_attempt_time = latest_attempt.ended_at or latest_attempt.started_at
        return bool(
            latest_failure
            and latest_attempt_time
            and latest_attempt_time > latest_failure
            and not latest_attempt.failed
        )

    @property
    def risk_level(self) -> str:
        if self.historical_failures_cleared:
            return "watch" if self.total_attempts else "unknown"
        if self.rate_limit_failures:
            return "critical"
        if self.timeout_failures >= 2 or self.fallback_unavailable_failures >= 2:
            return "critical"
        if self.timeout_failures or self.fallback_unavailable_failures:
            return "high"
        if self.total_attempts:
            return "watch"
        return "unknown"

    @property
    def recommendations(self) -> list[str]:
        if self.risk_level == "critical":
            return [
                "Run the usage-budget check before continuing broad work or agent fan-out.",
                "Write a checkpoint immediately and keep future turns compact until reset/healthy telemetry is confirmed.",
            ]
        if self.risk_level == "high":
            return [
                "Write a checkpoint before broad research, large file reads, or multi-agent fan-out.",
                "Prefer packet/query outputs over rereading full Heartbeat docs until compression succeeds cleanly.",
            ]
        if self.risk_level == "watch":
            return ["Compression has run; monitor for timeout/fallback warnings and keep checkpoints fresh."]
        return ["No compression evidence found in scanned logs; verify the log path if this was unexpected."]


def _parse_timestamp(line: str) -> datetime | None:
    match = TIMESTAMP_RE.search(line)
    if not match:
        return None
    return datetime.strptime(match.group("ts"), "%Y-%m-%d %H:%M:%S,%f")


def _int_from_group(value: str | None) -> int | None:
    if value is None:
        return None
    return int(value.replace(",", ""))


def _session_from_line(line: str) -> str:
    match = SESSION_RE.search(line)
    return match.group("session") if match else "unknown"


def _latest_open_attempt(attempts_by_session: dict[str, list[CompressionAttempt]], session: str) -> CompressionAttempt | None:
    attempts = attempts_by_session.get(session, [])
    if not attempts:
        return None
    return attempts[-1]


def analyze_log_paths(paths: Iterable[str | Path], *, since: datetime | None = None) -> LogAnalysis:
    analysis = LogAnalysis()
    attempts_by_session: dict[str, list[CompressionAttempt]] = {}

    for raw_path in paths:
        path = Path(raw_path).expanduser()
        if not path.exists() or not path.is_file():
            continue
        analysis.scanned_files.append(str(path))
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            timestamp = _parse_timestamp(line)
            if since is not None and timestamp is not None and timestamp < since:
                continue
            session = _session_from_line(line)

            start = START_RE.search(line)
            if start:
                attempt = CompressionAttempt(
                    session_id=start.group("session"),
                    started_at=timestamp,
                    model=start.group("model"),
                    message_count=_int_from_group(start.group("messages")),
                    input_tokens=_int_from_group(start.group("tokens")),
                    source=str(path),
                )
                attempts_by_session.setdefault(session, []).append(attempt)
                analysis.attempts.append(attempt)
                continue

            preflight = PREFLIGHT_RE.search(line)
            if preflight:
                # Keep preflight as context for the current session if a start line follows later.
                continue

            attempt = _latest_open_attempt(attempts_by_session, session)

            if "Failed to generate context summary:" in line:
                failure = line.split("Failed to generate context summary:", 1)[1].strip()
                if attempt:
                    attempt.failures.append(failure)
                    if timestamp and attempt.ended_at is None:
                        attempt.ended_at = timestamp
                else:
                    analysis.orphan_failures.append(failure)
                if "usage limit" in line.lower() or "429" in line:
                    analysis.rate_limit_failures += 1
                    if timestamp:
                        analysis.failure_timestamps.append(timestamp)
                timeout = TIMEOUT_RE.search(line)
                if timeout:
                    analysis.timeout_failures += 1
                    if timestamp:
                        analysis.failure_timestamps.append(timestamp)
                    if attempt:
                        attempt.timeout_seconds = float(timeout.group("seconds"))
                continue

            if "Auxiliary compression:" in line and "no fallback available" in line:
                analysis.fallback_unavailable_failures += 1
                if timestamp:
                    analysis.failure_timestamps.append(timestamp)
                if attempt:
                    attempt.failures.append(line.split("Auxiliary compression:", 1)[1].strip())
                continue

            if "Auxiliary compression:" in line and "total timeout" in line:
                timeout = TIMEOUT_RE.search(line)
                if timeout and attempt:
                    attempt.timeout_seconds = float(timeout.group("seconds"))
                continue

            done = DONE_RE.search(line)
            if done:
                done_attempt = _latest_open_attempt(attempts_by_session, session)
                if done_attempt:
                    done_attempt.ended_at = timestamp
                    done_attempt.output_tokens = _int_from_group(done.group("tokens"))
                continue

            if "API call failed after" in line and ("429" in line or "usage limit" in line.lower()):
                analysis.rate_limit_failures += 1
                if timestamp:
                    analysis.failure_timestamps.append(timestamp)
                api = API_FAILURE_RE.search(line)
                if api:
                    analysis.orphan_failures.append(f"API rate-limit failure around ~{api.group('tokens')} tokens")

    return analysis


def default_log_paths(hermes_home: str | Path = "~/.hermes") -> list[Path]:
    root = Path(hermes_home).expanduser()
    return [root / "logs" / "agent.log", root / "logs" / "errors.log"]


def analysis_to_dict(analysis: LogAnalysis) -> dict:
    latest = analysis.latest_attempt
    return {
        "risk_level": analysis.risk_level,
        "total_attempts": analysis.total_attempts,
        "timeout_failures": analysis.timeout_failures,
        "fallback_unavailable_failures": analysis.fallback_unavailable_failures,
        "rate_limit_failures": analysis.rate_limit_failures,
        "scanned_files": analysis.scanned_files,
        "latest_attempt": {
            "session_id": latest.session_id,
            "model": latest.model,
            "message_count": latest.message_count,
            "input_tokens": latest.input_tokens,
            "output_tokens": latest.output_tokens,
            "duration_seconds": latest.duration_seconds,
            "failed": latest.failed,
            "failures": latest.failures,
            "source": latest.source,
        },
        "orphan_failures": analysis.orphan_failures,
        "recommendations": analysis.recommendations,
    }


def format_log_analysis_markdown(analysis: LogAnalysis) -> str:
    latest = analysis.latest_attempt
    lines = [
        "# Hermes Log Analysis",
        "",
        f"Risk: {analysis.risk_level.upper()}",
        "",
        "## Counts",
        "",
        f"- Compression attempts: {analysis.total_attempts}",
        f"- Timeout failures: {analysis.timeout_failures}",
        f"- Fallback-unavailable failures: {analysis.fallback_unavailable_failures}",
        f"- Rate-limit failures: {analysis.rate_limit_failures}",
        "",
        "## Latest Compression Attempt",
        "",
        f"- Session: {latest.session_id}",
        f"- Model: {latest.model or 'unknown'}",
        f"- Messages: {latest.message_count if latest.message_count is not None else 'unknown'}",
        f"- Input tokens: {latest.input_tokens if latest.input_tokens is not None else 'unknown'}",
        f"- Output tokens after compression: {latest.output_tokens if latest.output_tokens is not None else 'unknown'}",
        f"- Duration seconds: {latest.duration_seconds if latest.duration_seconds is not None else 'unknown'}",
        f"- Failed: {latest.failed}",
        "",
        "## Recommendations",
        "",
    ]
    lines.extend(f"- {item}" for item in analysis.recommendations)
    if analysis.rate_limit_failures:
        lines.append("- Run `python -m hermes_bag.cli usage --format markdown` for the current usage-budget mode.")
    if latest.failures or analysis.orphan_failures:
        lines.extend(["", "## Failure Evidence", ""])
        for failure in latest.failures[-5:]:
            lines.append(f"- {failure}")
        for failure in analysis.orphan_failures[-5:]:
            lines.append(f"- {failure}")
    if analysis.scanned_files:
        lines.extend(["", "## Scanned Files", ""])
        lines.extend(f"- {path}" for path in analysis.scanned_files)
    return "\n".join(lines) + "\n"
