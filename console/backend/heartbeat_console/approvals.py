"""POST /api/agents/{terminal}/approval: answer a Hermes approval prompt in an hc terminal.

The Console's approval buttons land here. The work is done by ``scripts/approve.py --json``, the
same script the orchestrator runs, so every check (the terminal is blocked on a permission prompt,
the panel on its screen offers the choice, ``expect`` is on it) lives in one place. The script runs
in a subprocess, in a worker thread (never on the event loop), for at most ``TIMEOUT_S`` seconds.

Its exit code becomes the HTTP status; the body is always the script's result object
``{ok, terminal, choice, key, state_after, error, reason, offered}``:

* 0 answered -> 200
* 3 not waiting for an approval, 4 choice not offered, 5 no approval panel on screen,
  6 ``expect`` not on the panel -> 409 (nothing was sent)
* 2 bad arguments (and a bad choice / terminal id, refused here before anything runs) -> 400
* 7 hc failed -> 502
* 8 key sent, but the terminal still showed the prompt after the wait -> 504; also 504 when the
  script did not finish in time (the key may have been sent: check the pane)
* no result from the script -> 502

The app wires it with ``app.include_router(approvals.router)``.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Any, Callable

from fastapi import APIRouter, Depends
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse
from pydantic import BaseModel

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "approve.py"
TIMEOUT_S = 20.0
CHOICES = ("once", "session", "always", "deny")
TERMINAL_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:@-]{0,63}$")  # hc ids and names; never an option
STATUS_BY_EXIT = {0: 200, 2: 400, 3: 409, 4: 409, 5: 409, 6: 409, 7: 502, 8: 504}

Runner = Callable[[list[str], float], "subprocess.CompletedProcess[str]"]


class ApprovalRequest(BaseModel):
    choice: str | None = None
    expect: str | None = None


def run_approve_script(args: list[str], timeout: float) -> "subprocess.CompletedProcess[str]":
    """``scripts/approve.py <args>`` with this interpreter (stdlib only), output captured."""
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args], capture_output=True, text=True, timeout=timeout, stdin=subprocess.DEVNULL, check=False
    )


def get_runner() -> Runner:
    """Dependency: how the script is run (tests override it)."""
    return run_approve_script


def _result(terminal: str, choice: Any, error: str, reason: str) -> dict[str, Any]:
    return {
        "ok": False, "terminal": terminal, "choice": choice, "key": None, "state_after": None,
        "error": error, "reason": reason, "offered": None,
    }


def _script_result(stdout: str) -> dict[str, Any] | None:
    """The JSON object approve.py printed (its last non-empty line), else None."""
    lines = [line for line in (stdout or "").splitlines() if line.strip()]
    if not lines:
        return None
    try:
        parsed = json.loads(lines[-1])
    except ValueError:
        return None
    return parsed if isinstance(parsed, dict) else None


router = APIRouter()


@router.post("/api/agents/{terminal}/approval")
async def answer_approval(terminal: str, body: ApprovalRequest | None = None, runner: Runner = Depends(get_runner)) -> JSONResponse:
    body = body or ApprovalRequest()
    if body.choice not in CHOICES:
        return JSONResponse(_result(terminal, body.choice, f"choice must be one of {', '.join(CHOICES)}", "usage"), status_code=400)
    if not TERMINAL_RE.match(terminal):
        return JSONResponse(_result(terminal, body.choice, f"not an hc terminal id: {terminal!r}", "usage"), status_code=400)
    args = [terminal, body.choice, "--json"]
    expect = (body.expect or "").strip()
    if expect:
        args.append(f"--expect={expect}")  # one argument: a value starting with "-" is never read as an option
    try:
        done = await run_in_threadpool(runner, args, TIMEOUT_S)
    except subprocess.TimeoutExpired:
        message = f"approve.py did not finish within {TIMEOUT_S:g} s; the key may have been sent, check the pane"
        return JSONResponse(_result(terminal, body.choice, message, "timeout"), status_code=504)
    except OSError as exc:
        return JSONResponse(_result(terminal, body.choice, f"could not run approve.py: {exc}", "script_error"), status_code=502)
    result = _script_result(done.stdout)
    if result is None:
        detail = (done.stderr or done.stdout or "").strip()[-300:] or "no output"
        message = f"approve.py gave no result (exit {done.returncode}): {detail}"
        return JSONResponse(_result(terminal, body.choice, message, "script_error"), status_code=502)
    return JSONResponse(result, status_code=STATUS_BY_EXIT.get(done.returncode, 502))
