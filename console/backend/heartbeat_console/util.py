"""Small shared helpers: time formatting, tolerant file reading, bounded subprocesses."""

from __future__ import annotations

import json
import re
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

_PATH = re.compile(r":?\s*(?<![\w.])~?/[^:\n]*")  # up to the next colon, so a path with spaces goes whole


def without_paths(text: str) -> str:
    """One of the app's own messages with any file path cut out."""
    return _PATH.sub("", text)


def safe_reason(exc: BaseException) -> str:
    """What to say about an error without its text, which can carry a path or a record's content."""
    return (exc.strerror if isinstance(exc, OSError) else None) or type(exc).__name__


def now_iso() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def epoch_to_iso(value: Any) -> str | None:
    """Seconds (float/int, or ms if > 1e12) since the epoch -> local ISO-8601, else None."""
    if value is None or value == "":
        return None
    try:
        ts = float(value)
    except (TypeError, ValueError):
        return None
    if ts > 1e12:  # milliseconds
        ts /= 1000.0
    try:
        return datetime.fromtimestamp(ts, tz=timezone.utc).astimezone().isoformat(timespec="seconds")
    except (OverflowError, OSError, ValueError):
        return None


def parse_iso(value: Any) -> datetime | None:
    """ISO-8601 string (``Z`` accepted) -> aware datetime, else None."""
    if not isinstance(value, str) or not value:
        return None
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def normalise_iso(value: Any) -> str | None:
    dt = parse_iso(value)
    return dt.astimezone().isoformat(timespec="seconds") if dt else None


def read_text(path: Path | str | None, limit: int | None = None) -> str | None:
    """File contents or None (missing, unreadable, or a directory). Never raises."""
    if not path:
        return None
    try:
        p = Path(path)
        if not p.is_file():
            return None
        text = p.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    return text[:limit] if limit else text


def read_json(path: Path | str | None, default: Any = None) -> Any:
    text = read_text(path)
    if text is None:
        return default
    try:
        return json.loads(text)
    except ValueError:
        return default


def iter_jsonl(path: Path | str) -> Iterator[dict]:
    """Yield JSON objects from a .jsonl file, skipping malformed/non-object lines."""
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    obj = json.loads(line)
                except ValueError:
                    continue
                if isinstance(obj, dict):
                    yield obj
    except OSError:
        return


def run(cmd: list[str], cwd: Path | str | None = None, timeout: float = 5.0) -> str | None:
    """stdout of a successful command, else None. Never raises."""
    try:
        proc = subprocess.run(
            cmd, cwd=str(cwd) if cwd else None, capture_output=True, text=True, timeout=timeout, check=False
        )
    except (OSError, subprocess.SubprocessError, ValueError):
        return None
    if proc.returncode != 0:
        return None
    return proc.stdout


def tail_lines(text: str | None, n: int) -> str | None:
    if text is None:
        return None
    lines = text.splitlines()
    return "\n".join(lines[-n:]) if len(lines) > n else text.rstrip("\n")


def truncate(text: str | None, limit: int) -> str | None:
    if text is None:
        return None
    return text if len(text) <= limit else text[: limit - 1] + "…"


def json_dumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))
