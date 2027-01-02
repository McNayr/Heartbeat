"""POST /api/lanes/{key}/resume: show a lane's agent in its Herdr space, or start a Hermes session there.

The Console's Resume button lands here. The work is done by ``scripts/lanes.py resume <lane> --row - --json``,
the script the orchestrator runs too, so the decision (show / open a tab / create a space / refuse) and every
``herdr-app do`` call live in one place. The backend resolves ``key`` to a lane row itself, freshly (never the
cached listing: the operator may have just opened or closed a terminal), and hands the script that row on
stdin; the script runs in a subprocess, in a worker thread (never on the event loop), for at most
``TIMEOUT_S`` seconds.

Its exit code becomes the HTTP status; the body is always the script's result object
``{ok, lane, project, action, space_id, tab_id, terminal, sent, message, dry_run, argv, error, reason, candidates}``:

* 0 done (``shown`` / ``opened_tab`` / ``created_space``) -> 200
* 2 not found -> 404, 3 ambiguous -> 409, 4 refused (no project home: open it yourself) -> 409
* 5 the Herdr window is not running -> 503, 64 bad arguments -> 400
* 1 error (herdr-app failed), any other exit, or no JSON result -> 502
* not finished in time -> 504 (it may have acted: look at the Herdr window)

A key the resolver cannot place is answered here, with the same keys, before anything runs: 404 / 409 with
``candidates``. The app wires the route (``app.py``) and drops its cached ``/api/lanes`` after every call.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import Any, Callable

from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from . import lanes

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "lanes.py"
TIMEOUT_S = 20.0
STATUS_BY_EXIT = {0: 200, 2: 404, 3: 409, 4: 409, 5: 503, 64: 400, 1: 502}

Runner = Callable[[list[str], str, float], subprocess.CompletedProcess]


class ResumeRequest(BaseModel):
    new: bool = False  # start a new session even when the lane has an agent (lanes.py --new)
    focus: bool = True  # false keeps the space the operator is looking at (lanes.py --no-focus)


def run_lanes_script(args: list[str], stdin: str, timeout: float) -> subprocess.CompletedProcess:
    """``scripts/lanes.py <args>`` with this interpreter (it is stdlib only), ``stdin`` piped in, output captured."""
    return subprocess.run([sys.executable, str(SCRIPT), *args], input=stdin, capture_output=True, text=True, timeout=timeout, check=False)


def get_runner() -> Runner:
    """Dependency: how the script is run (tests override it)."""
    return run_lanes_script


def result(lane: str | None = None, project: str | None = None, *, error: str, reason: str, message: str | None = None,
           candidates: list[str] | None = None) -> dict[str, Any]:
    """A failure in the shape of the script's own result object."""
    return {
        "ok": False, "lane": lane, "project": project, "action": None, "space_id": None, "tab_id": None, "terminal": None,
        "sent": None, "message": message or error, "dry_run": False, "argv": None, "error": error, "reason": reason,
        "candidates": list(candidates or []),
    }


# the fields of a script's result that say what happened: flags, ids and names, never a sentence
WHAT_HAPPENED = frozenset({"ok", "action", "reason", "slug", "job", "verdict", "by", "stage", "lane", "project", "space_id",
                           "tab_id", "terminal", "running_jobs", "stopped_jobs"})


def without_key(result: dict[str, Any]) -> dict[str, Any]:
    """A script's result as a button answers it: without the chat gateway's key. While that key cannot be read, any text
    may hold it, so the texts are withheld and what happened to the action is still said (as app.py does for an
    approval's answer): a 503 would hide that the action had already been taken."""
    from . import tool_calls  # here, because tool_calls imports office.py, which imports this module

    try:
        return tool_calls.without_gateway_key(result)
    except tool_calls.KeyUnreadable:
        pass
    # numbers, flags and null hold no key; of the rest only WHAT_HAPPENED stays
    kept = {name: value if name in WHAT_HAPPENED or value is None or isinstance(value, (bool, int, float))
            else [] if isinstance(value, list) else None
            for name, value in result.items()}
    if result.get("ok") is True:
        done = "It was done. What was said about it is"
    else:  # not "it failed": a step that was not answered in time may still have happened
        done = "It did not report success, and it may still have acted: check before trying again. The reason is"
    message = f"{done} withheld: {tool_calls.KEY_UNREADABLE}."
    if left := result.get("running_jobs"):
        message += f" {len(left)} job(s) still running or not closed."
    kept["message"] = message
    if result.get("error"):
        kept["error"] = message
    return kept


def output_end(printed: str) -> str:
    """The end of what a script printed when it gave no result, without the chat gateway's key. The key goes before the
    cut, which could otherwise leave its last part."""
    from . import tool_calls

    if not printed.strip():
        return "no output"
    try:
        printed = tool_calls.without_gateway_key(printed)
    except tool_calls.KeyUnreadable:
        return f"what it printed is withheld: {tool_calls.KEY_UNREADABLE}"
    return printed.strip()[-300:]


def script_result(stdout: str) -> dict[str, Any] | None:
    """The JSON object lanes.py printed, else None: all of stdout, its last line, or (pretty-printed after other
    output) everything from the last line that opens an object."""
    text = (stdout or "").strip()
    if not text:
        return None
    lines = text.splitlines()
    attempts = [text, lines[-1]]
    start = next((i for i in range(len(lines) - 1, -1, -1) if lines[i].startswith("{")), None)
    if start is not None:
        attempts.append("\n".join(lines[start:]))
    for attempt in attempts:
        try:
            parsed = json.loads(attempt)
        except ValueError:
            continue
        if isinstance(parsed, dict):
            return parsed
    return None


def resume_args(lane: str, body: ResumeRequest) -> list[str]:
    args = ["resume", lane, "--row", "-", "--json"]
    if body.new:
        args.append("--new")
    if not body.focus:
        args.append("--no-focus")
    return args


async def resume(key: str, body: ResumeRequest, lanes_payload: Callable[[], dict[str, Any]], runner: Runner) -> JSONResponse:
    """Resolve ``key`` against a fresh ``lanes_payload()`` and run lanes.py on the row (see the module doc)."""
    payload = await run_in_threadpool(lanes_payload)  # reads herdr-app, checkpoints, pins: off the event loop
    found = lanes.resolve_lane(payload.get("lanes") or [], key)
    if found.row is None:
        if found.reason == "ambiguous":
            message = f"{key!r} matches several lanes: {', '.join(found.candidates)}; name one of them."
            return JSONResponse(result(error="ambiguous lane", reason="ambiguous", message=message, candidates=found.candidates), status_code=409)
        hint = f" Did you mean {', '.join(found.candidates)}?" if found.candidates else ""
        message = f"No lane matches {key!r}.{hint}"
        return JSONResponse(result(error="lane not found", reason="not_found", message=message, candidates=found.candidates), status_code=404)
    row = found.row
    lane, project = row["lane"], row.get("project")
    if lane.startswith("-"):  # argparse would read it as an option
        return JSONResponse(result(lane, project, error=f"lane {lane!r} cannot be passed to lanes.py", reason="usage"), status_code=400)
    try:
        done = await run_in_threadpool(runner, resume_args(lane, body), json.dumps(row, ensure_ascii=False), TIMEOUT_S)
    except subprocess.TimeoutExpired:
        error = f"lanes.py did not finish within {TIMEOUT_S:g} s; it may have acted, look at the Herdr window"
        return JSONResponse(result(lane, project, error=error, reason="timeout"), status_code=504)
    except OSError as exc:
        return JSONResponse(result(lane, project, error=f"could not run lanes.py: {exc}", reason="error"), status_code=502)
    parsed = script_result(done.stdout)
    if parsed is None:
        detail = output_end(done.stderr or done.stdout or "")
        return JSONResponse(result(lane, project, error=f"lanes.py gave no result (exit {done.returncode}): {detail}", reason="error"), status_code=502)
    return JSONResponse(without_key(parsed), status_code=STATUS_BY_EXIT.get(done.returncode, 502))
