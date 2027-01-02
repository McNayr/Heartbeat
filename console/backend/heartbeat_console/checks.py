"""GET /api/health/checks: the latest results of the Heartbeat standing checks. Read-only; nothing is run or written.

The checks are listed in ``<HEARTBEAT_WORKSPACE>/integrations/standing-checks/checks.json``. The engine
(``scripts/standing_checks.py``) saves their results to ``$XDG_STATE_HOME/heartbeat/standing-checks/state.json``
(default ``~/.local/state``), so the Console has to see the same ``XDG_STATE_HOME`` as whatever runs the checks.

Only a fresh pass is ever ``pass``. A pass older than the check's ``every`` plus ``GRACE`` is ``stale``, a check with
no result is ``never``, and anything unreadable or unexpected is ``unknown``. A finding the engine still holds open
is listed even after its row left ``checks.json``. What a check said, its question and its row's own ``fix`` are shown
masked (``tool_calls._mask``); when that cannot be done they are withheld, ``errors`` says why, and the rest of the page
stays.

A row of ``checks.json`` may carry a ``fix`` sentence; without one the words come from ``FIXES`` below.
"""

from __future__ import annotations

import json
import math
import os
import re
import time
from pathlib import Path
from typing import Any, Mapping

from fastapi import APIRouter

from . import tool_calls, util
from .config import Settings
from .sources.hermes import masked

FOLDER = Path("integrations") / "standing-checks"
UNITS = {"m": 60, "h": 3600, "d": 86400}
SEVERITIES = ("critical", "high", "low")
GRACE = 30 * 60  # a 15 minute scheduler, plus time for the slow checks to finish
AHEAD = 5 * 60  # a result dated further ahead than this cannot be trusted

# What to do about a failure, in plain words: by check id, else by probe type.
FIXES = {
    "heartbeat-self-test": "Ask Master Control to fix what the self-test reported. Details shows which part failed.",
    "console-health": "Start the Console again if it is down. If it is up now, ask Master Control why it did not answer.",
    "hermes-gateway-active": "Start the Hermes gateway again. Scheduled work may be waiting on it.",
    "backup-timer-ran": "Ask Master Control to check the nightly backup timer. Changing it needs your OK.",
    "backup-succeeded": "Do not rely on the last backup. Ask Master Control why it did not finish.",
    "disk-free-root": "The disk is nearly full. Move large files somewhere else.",
    "program-status-plugin-in-sync": "Ask Master Control to reinstall the program status plugin.",
}
PROBE_FIXES = {
    "command": "Ask Master Control to look into it. Details shows what the check said.",
    "http": "Start the service again, or ask Master Control why it is not answering.",
    "unit_running": "Start the service again, or ask Master Control why it stopped.",
    "timer_ran": "Ask Master Control to check the timer.",
    "backup_status": "Do not rely on the last backup. Ask Master Control why it did not finish.",
    "disk_free": "The disk is nearly full. Move large files somewhere else.",
}
UNKNOWN_FIX = "The check could not answer. Ask Master Control to find out why; Details shows what it said."
STALE_FIX = "Ask Master Control to run the checks now and to find out why they are not running on time."
NEVER_FIX = "This check has no result yet. Ask Master Control to run the checks and to make sure a schedule runs them."
UNREADABLE_FIX = "The saved results could not be read, so what this check last said is not known. Ask Master Control to look into it."
REMOVED_FIX = (
    "This check was taken off the list. Its finding can only close if the check is put back and passes; "
    "ask Master Control to put it back."
)


def state_file(env: Mapping[str, str] | None = None) -> Path:
    """Where the engine saves its results (the same rule as ``standing_checks.state_dir``)."""
    base = (os.environ if env is None else env).get("XDG_STATE_HOME") or ""
    root = Path(base) if base.startswith("/") else Path.home() / ".local" / "state"
    return root / "heartbeat" / "standing-checks" / "state.json"


def _seconds(text: Any) -> int:
    match = re.fullmatch(r"(\d+)([mhd])", str(text))
    if not match or int(match.group(1)) == 0:
        raise ValueError(f"bad duration {text!r}")
    return int(match.group(1)) * UNITS[match.group(2)]


class _BadRow(ValueError):
    """A row of checks.json that cannot be used. Its text is shown, so it gives the row's position and never a value."""


def _row_problem(row: Any, seen: set[str]) -> str | None:
    """What is wrong with a row of checks.json, in words that quote nothing from it."""
    if not isinstance(row, dict):
        return "not an object"
    check_id = row.get("id")
    if not isinstance(check_id, str) or not re.fullmatch(r"[a-z0-9][a-z0-9-]*", check_id) or check_id in seen:
        return "bad or duplicate id"
    if not row.get("question") or row.get("severity") not in SEVERITIES:
        return "needs a question and a severity"
    try:
        _seconds(row.get("every"))
    except ValueError:
        return "bad duration"
    return None


def _load_checks(path: Path) -> list[dict[str, Any]]:
    """The rows of checks.json, refused as a whole where the engine would refuse it."""
    rows = json.loads(path.read_text(encoding="utf-8"))["checks"]
    seen: set[str] = set()
    for position, row in enumerate(rows, 1):
        if problem := _row_problem(row, seen):
            raise _BadRow(f"row {position}: {problem}")
        seen.add(row["id"])
    if not rows:
        raise ValueError("no checks")
    return rows


def _load_state(path: Path) -> tuple[dict, dict]:
    """(last answers, open findings); both empty when the checks have never saved anything."""
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return {}, {}
    state = json.loads(text)
    checks, findings = state["checks"], state["findings"]
    if not isinstance(checks, dict) or not isinstance(findings, dict):
        raise ValueError("not a results file")
    return checks, findings


def _number(value: Any) -> float | None:
    if not isinstance(value, (int, float)) or isinstance(value, bool) or not math.isfinite(value):
        return None  # Python's JSON reader accepts NaN and Infinity
    return float(value)


def _entry(
    check_id: str, row: dict | None, last: Any, finding: Any, readable: bool, removed: bool, now: float
) -> dict[str, Any]:
    last = last if isinstance(last, dict) else None
    finding = finding if isinstance(finding, dict) else None
    # an open finding closes only on a pass, so it decides when the last answer does not say otherwise
    source = last if last and not (finding and last.get("result") == "pass") else finding
    checked = _number((source or {}).get("last_run", (source or {}).get("last_seen")))
    result = (source or {}).get("result")
    detail = (source or {}).get("detail")
    out_of_date = False
    if not readable:
        status = "unknown"
    elif source is None:
        status = "never"
    elif checked is None or checked > now + AHEAD:
        status = "unknown"
    else:
        status = result if result in ("pass", "fail") else "unknown"
        if row is not None and now - checked > _seconds(row["every"]) + GRACE:
            out_of_date = True
            status = "stale" if status == "pass" else status

    probe = row.get("probe") if row else None
    kind = probe.get("type") if isinstance(probe, dict) else None
    own = row.get("fix") if row else None
    fix = {
        "pass": None,
        "fail": masked(own) if isinstance(own, str) and own else FIXES.get(check_id) or PROBE_FIXES.get(str(kind)) or UNKNOWN_FIX,
        "unknown": UNKNOWN_FIX,
        "stale": STALE_FIX,
        "never": NEVER_FIX,
    }[status]
    if not readable:
        fix = UNREADABLE_FIX
    elif removed and status != "pass":
        fix = REMOVED_FIX
    return {
        "id": check_id,
        "question": masked(str(row["question"])) if row else "A check that has since been taken off the list",
        "severity": row["severity"] if row else "high",
        "every": row["every"] if row else None,
        "listed": row is not None,
        "status": status,
        "out_of_date": out_of_date,
        "checked_at": util.epoch_to_iso(checked),
        "found": masked(detail) if isinstance(detail, str) and detail else None,
        "fix": fix,
        "failing_since": util.epoch_to_iso(_number((finding or {}).get("opened"))),
    }


def build_checks(workspace: Path, results: Path, now: float | None = None) -> dict[str, Any]:
    now = time.time() if now is None else now
    errors: list[dict[str, str]] = []

    def failed(message: str, exc: Exception) -> None:
        errors.append({"message": message, "detail": str(exc) if isinstance(exc, _BadRow) else util.safe_reason(exc)})

    answers: dict = {}
    findings: dict = {}
    readable = True
    try:
        answers, findings = _load_state(results)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        readable = False
        failed("The saved check results could not be read.", exc)

    rows: list[dict[str, Any]] = []
    installed = True
    try:
        rows = _load_checks(workspace / FOLDER / "checks.json")
    except FileNotFoundError as exc:
        installed = (workspace / FOLDER).is_dir() or bool(findings)
        if installed:
            failed("The list of checks is missing.", exc)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        failed("The list of checks is broken, so the checks cannot run.", exc)

    checks = []
    if installed:
        known = {row["id"]: row for row in rows}
        for check_id in [*known, *(i for i in findings if i not in known)]:
            removed = bool(known) and check_id not in known  # a list that could not be read removed nothing
            checks.append(_entry(check_id, known.get(check_id), answers.get(check_id), findings.get(check_id), readable, removed, now))
        checks.sort(key=lambda c: (c["status"] == "pass", SEVERITIES.index(c["severity"]), c["id"]))
        if any(c["found"] or c["listed"] for c in checks):  # a listed check's question and own fix are shown masked too
            try:
                tool_calls._mask("")
            except tool_calls.RedactionUnavailable as exc:  # its text is "<what> not shown: <why>"
                errors.append({"message": "What the checks said is not shown.", "detail": str(exc).partition(": ")[2]})
    else:
        errors = []
    counts = {status: sum(c["status"] == status for c in checks) for status in ("pass", "fail", "unknown", "stale", "never")}
    return {
        "generated_at": util.now_iso(),
        "available": installed,
        "ok": installed and not errors and bool(checks) and counts["pass"] == len(checks),
        "errors": errors,
        "counts": counts,
        "checks": checks,
    }


def router(settings: Settings) -> APIRouter:
    api = APIRouter()

    @api.get("/api/health/checks")
    def health_checks() -> dict[str, Any]:
        return build_checks(settings.heartbeat_workspace, state_file())

    return api
