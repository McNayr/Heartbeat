"""Chat runs: the Console's run hub over the orchestrator gateway's Runs API.

Contract: ``docs/API_CONTRACT.md`` → "Chat runs and history"; design:
``docs/specs/2026-11-19-chat-history-activity-design.md``. The Console starts each chat turn with
``POST /v1/runs`` and reads the run's event stream once, in its own thread, so a turn survives page switches,
reloads and second tabs: any number of SSE subscribers replay what the hub kept, then follow it live.

* The normalizer (pure): ``apply_event(state, raw)`` turns one Hermes ``/v1/runs/{id}/events`` payload into the
  Console events to emit (``step`` / ``status`` / ``approval`` / ``done``), each carrying the next Console
  ``seq`` (0, 1, 2, … per run, without gaps). It follows the plan's Normalizer rules table (``RULE_IDS``), and
  it never reads the clock: times come from the payloads (Hermes stamps every event), else from ``now``.
* ``RunHub`` (I/O): starts turns (``bridge.start_run``; one active run per chat), follows each run's stream in
  a consumer thread (reconnecting, then polling the run's status when the stream is gone), keeps every run's
  events (finished runs for 2 h, the newest 100) and hands them to SSE subscribers, replay first.
  ``EventHub.publish("chat", "run")`` tells the browsers when a run starts, changes status or ends.
* Restarts: with a ``RunStore`` (``chat_store.py``) every run and its events are also on disk. ``recover`` reloads
  them and follows the ones that were still active again: the gateway keeps running them while the Console is down.
"""

from __future__ import annotations

import asyncio
import builtins
import json
import logging
import re
import threading
import time
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Any, Callable, TypeGuard

from .chat_store import RunStore
from .orchestrator import BridgeUnavailable, RunRefused, _approval, _one_line
from .sources.hermes import log_error, masked

logger = logging.getLogger(__name__)

Event = tuple[str, dict[str, Any]]  # one Console run event: (step|status|approval|done, data carrying "seq")

ACTIVE_STATUSES = frozenset({"starting", "running", "waiting_for_approval", "stopping"})
FINISHED_STATUSES = frozenset({"completed", "failed", "cancelled", "interrupted", "lost"})
HERMES_FINISHED = frozenset({"completed", "failed", "cancelled", "interrupted"})  # GET /v1/runs/{id} terminal statuses
LABEL_MAX = 200  # a step's label: one line
NOTE_MAX = 300  # a note step's label (mid-turn commentary)
RESULT_MAX = 500  # a step's result
MESSAGE_MAX = 200  # a run's message (the operator's) in the ChatRun; kept whole on disk and in the detail
CURRENT_MAX = 160  # a run's current step, "<tool>: <label>"
HELPER_OK = frozenset({"completed", "success"})  # subagent.complete statuses that count as ok
RECONNECTS = 3  # stream reconnects before the hub falls back to polling the run's status
POLL_GIVE_UP = 30  # consecutive failed status polls (a minute at poll_s=2) before a run counts as lost
KEEP_S = 7200.0  # finished runs are kept 2 h ...
KEEP_MAX = 100  # ... at most the newest 100
LOST_ERROR = "the Console lost the orchestrator's event stream, and the orchestrator no longer knows this run"
NO_BRIDGE_ERROR = ("the Console restarted without a connection to the orchestrator's runs, so it cannot pick this turn up "
                   "again; any reply is in the chat's history")
# RunState fields a saved change carries; the steps are rebuilt from the step events, next_seq from their count
SAVED_FIELDS = ("status", "approval", "reply", "error", "usage", "ended_at", "last_hermes_seq")

# The plan's Normalizer rules table, one id per row; tests/test_chat_runs.py names a test_r_<id> test after each.
RULE_IDS = (
    "R-TOOL-START", "R-TOOL-DONE", "R-TOOL-FAIL", "R-DURATION", "R-ORPHAN-DONE", "R-SUBAGENT-START", "R-SUBAGENT-DONE",
    "R-NOTE", "R-APPROVAL", "R-RESUME", "R-COMPLETED", "R-FAILED", "R-CANCELLED", "R-INTERRUPTED", "R-STARTED",
    "R-IGNORE", "R-DEDUPE", "R-AFTER-DONE",
)


@dataclass
class RunState:
    """One run as the hub knows it. ``steps`` is ordered by first appearance (keyed by step id); ``approval`` is
    the pending approval event while ``waiting_for_approval``; ``next_seq`` is the next Console seq and
    ``last_hermes_seq`` the newest Hermes seq applied (R-DEDUPE)."""

    run_id: str
    session_id: str
    message: str
    status: str = "starting"
    steps: dict[str, dict[str, Any]] = field(default_factory=dict)
    approval: dict[str, Any] | None = None
    reply: str | None = None
    error: str | None = None
    usage: dict[str, Any] | None = None
    started_at: float = 0.0
    ended_at: float | None = None
    next_seq: int = 0
    last_hermes_seq: int = -1

    @property
    def active(self) -> bool:
        return self.status in ACTIVE_STATUSES


# ----------------------------------------------------------------------------- the normalizer
def apply_event(state: RunState, raw: dict[str, Any], *, now: float | None = None) -> list[Event]:
    """Apply one Hermes run event (its type is the JSON ``event`` field) to ``state`` and return the Console
    events it produces, already numbered. ``now`` only stands in for a payload without a ``timestamp``."""
    if not state.active:  # R-AFTER-DONE
        return []
    hermes_seq = raw.get("seq")
    if _is_int(hermes_seq):
        if hermes_seq <= state.last_hermes_seq:  # R-DEDUPE: Hermes replays the whole run after a reconnect
            return []
        state.last_hermes_seq = hermes_seq
    kind = str(raw.get("event") or "")
    if kind == "replay.truncated":  # Hermes' note about its replay buffer (no seq), not news from the run
        return []
    at = _number(raw.get("timestamp"), now if now is not None else state.started_at)
    if ending := _ENDINGS.get(kind):
        return ending(state, raw, at)
    out = _transition(state, kind)
    if handler := _HANDLERS.get(kind):  # R-IGNORE: deltas (the reply comes with run.completed), reasoning, unknown types
        out += handler(state, raw, at)
    return out


def set_status(state: RunState, status: str, note: str | None = None) -> list[Event]:
    """A status change as a ``status`` event (``stopping`` comes from the hub); nothing when the run already has
    that status or has finished."""
    if state.status == status or not state.active:
        return []
    state.status = status
    return [_emit(state, "status", {"status": status, "note": note})]


def finish(
    state: RunState, status: str, *, at: float, reply: str | None = None, error: str | None = None, usage: dict[str, Any] | None = None
) -> list[Event]:
    """End the run with the terminal ``done`` event: the terminal rules, and the hub's own endings (``lost``, or
    a finished status read by polling). ``reply`` is kept only for a completed run (the contract); a no-op once
    the run has finished."""
    if not state.active:
        return []
    state.status, state.ended_at, state.error, state.usage, state.approval = status, at, error, usage, None
    state.reply = reply if status == "completed" else None
    return [_emit(state, "done", {"run_id": state.run_id, "session_id": state.session_id, "status": status,
                                  "reply": state.reply, "error": error, "usage": usage})]


def apply_status(state: RunState, answer: dict[str, Any]) -> list[Event]:
    """What a polled, unfinished ``GET /v1/runs/{id}`` says about approvals, for a run whose event stream is gone
    (the gateway drops an old run's stream): ``waiting_for_approval`` shows as such, with the approval when the
    answer carries it (once per prompt); ``running`` again clears it. A stop in progress stays ``stopping``."""
    if not state.active or state.status == "stopping":
        return []
    status = answer.get("status")
    if status == "running" and state.status == "waiting_for_approval":
        state.approval = None
        return set_status(state, "running")
    if status != "waiting_for_approval":
        return []
    raw = answer.get("approval")
    if not isinstance(raw, dict):
        return set_status(state, "waiting_for_approval")
    shown = {key: value for key, value in (state.approval or {}).items() if key != "seq"}
    return [] if shown == _approval(raw) else _approval_requested(state, raw, state.started_at)


def _transition(state: RunState, kind: str) -> list[Event]:
    """What a non-terminal event says about the run's status, emitted before the event's own output.

    * R-STARTED: ``starting`` → ``running`` on ``run.started``, and on the first other event but ``run.queued``
      (queued stays ``starting``): Hermes' ``/v1/runs`` stream sends no ``run.started`` (only its session chat
      stream does, api_server.py), so a turn would otherwise look ``starting`` until it ends.
    * R-RESUME: any event but ``approval.request`` while ``waiting_for_approval`` means the approval was
      answered (or timed out): back to ``running``, approval cleared.
    """
    if kind == "approval.request":
        return []
    if state.status == "starting" and kind != "run.queued":
        return set_status(state, "running")
    if state.status == "waiting_for_approval":
        state.approval = None
        return set_status(state, "running")
    return []


def _tool_started(state: RunState, raw: dict[str, Any], at: float) -> list[Event]:
    """R-TOOL-START: ``tool.started {tool, preview, tool_call_id}`` → a running tool step."""
    step_id = str(raw.get("tool_call_id") or f"seq-{raw.get('seq', state.next_seq)}")
    step = state.steps[step_id] = _new_step(step_id, "tool", str(raw.get("tool") or ""), _one_line(_text(raw.get("preview")), LABEL_MAX), at)
    return [_emit_step(state, step)]


def _tool_ended(state: RunState, raw: dict[str, Any], at: float) -> list[Event]:
    """R-TOOL-DONE / R-TOOL-FAIL: ``tool.completed {tool_call_id, duration, error, preview}`` or ``tool.failed``
    closes its step (R-DURATION); R-ORPHAN-DONE: a completion without a started step becomes a step of its own."""
    step = _started_tool_step(state, raw)
    if step is None:
        step_id = str(raw.get("tool_call_id") or f"seq-{raw.get('seq', state.next_seq)}")
        step = state.steps[step_id] = _new_step(step_id, "tool", str(raw.get("tool") or ""), "", at)
    error = raw.get("error")
    failed = raw.get("event") == "tool.failed" or bool(error)
    # Hermes sends "" for a terminal call, and JSON (cut at 500 chars) for some others: read it as text
    result = readable_result(_text(raw.get("preview"))) or (error if isinstance(error, str) else "")
    _close(step, "error" if failed else "ok", at, raw.get("duration"), result)
    return [_emit_step(state, step)]


def _started_tool_step(state: RunState, raw: dict[str, Any]) -> dict[str, Any] | None:
    """The step a tool completion closes: by ``tool_call_id``; without one, the oldest running call of that tool."""
    if call_id := raw.get("tool_call_id"):
        return state.steps.get(str(call_id))
    tool = str(raw.get("tool") or "")
    return next((s for s in state.steps.values() if s["kind"] == "tool" and s["status"] == "running" and s["tool"] == tool), None)


# subagent.start / subagent.complete fields, as the gateway's run stream forwards them
# (~/.hermes/hermes-agent gateway/platforms/api_server_runs.py, _make_run_event_callback: ``preview`` plus the
# non-null _SUBAGENT_EVENT_KEYS "goal", "task_count", "task_index", "subagent_id", "child_session_id",
# "delegation_id", "parent_id", "depth", "model", "tool_count", "status", "summary", "duration_seconds",
# "input_tokens", "output_tokens", "reasoning_tokens", "api_calls", "cost_usd", "files_read", "files_written",
# "output_tail"). tools/delegate_tool_progress._ChildProgressRelay sends goal / task_index / task_count /
# subagent_id / tool_count with every event, child_session_id once the child session exists;
# tools/delegate_tool_child_run.emit_complete adds status ("completed", or "failed" / "error" / "timeout" /
# "interrupted"), summary (≤ 500 chars), duration_seconds and the token counts.
def _helper_started(state: RunState, raw: dict[str, Any], at: float) -> list[Event]:
    """R-SUBAGENT-START: a running ``subagent`` step, ``subagent-<child_session_id>`` (else ``subagent-<seq>``)."""
    child = raw.get("child_session_id")
    step_id = f"subagent-{child}" if child else f"subagent-{state.next_seq}"
    goal = _one_line(_text(raw.get("goal")) or _text(raw.get("preview")), LABEL_MAX)
    step = state.steps[step_id] = _new_step(step_id, "subagent", "delegate_task", goal, at)
    return [_emit_step(state, step)]


def _helper_done(state: RunState, raw: dict[str, Any], at: float) -> list[Event]:
    """R-SUBAGENT-DONE: the matching helper (by child session id, else the oldest running one) ends ``ok`` when
    its status is completed/success, else ``error``; its summary is the result."""
    child = raw.get("child_session_id")
    step = state.steps.get(f"subagent-{child}") if child else None
    if step is None:
        step = next((s for s in state.steps.values() if s["kind"] == "subagent" and s["status"] == "running"), None)
    if step is None:  # it started before the hub listened: show it anyway
        step_id = f"subagent-{child}" if child else f"subagent-{state.next_seq}"
        goal = _one_line(_text(raw.get("goal")), LABEL_MAX)
        step = state.steps[step_id] = _new_step(step_id, "subagent", "delegate_task", goal, at)
    status = "ok" if raw.get("status") in HELPER_OK else "error"
    _close(step, status, at, raw.get("duration_seconds"), _text(raw.get("summary")) or _text(raw.get("preview")))
    return [_emit_step(state, step)]


def _note(state: RunState, raw: dict[str, Any], at: float) -> list[Event]:
    """R-NOTE: ``message.interim {text}``, the orchestrator's mid-turn commentary, as a ``note`` step."""
    text = _one_line(_text(raw.get("text")), NOTE_MAX)
    if not text:
        return []
    step_id = f"note-{state.next_seq}"
    step = state.steps[step_id] = _new_step(step_id, "note", "", text, at, status="ok", ended_at=at)
    return [_emit_step(state, step)]


def _approval_requested(state: RunState, raw: dict[str, Any], at: float) -> list[Event]:
    """R-APPROVAL: ``waiting_for_approval`` (a stop in progress stays ``stopping``), then the approval in the
    shape ``POST /api/chat/stream`` sends, plus ``seq``; answered with ``POST /api/chat/approval``."""
    out = [] if state.status == "stopping" else set_status(state, "waiting_for_approval")
    approval = _emit(state, "approval", _approval(raw))
    state.approval = approval[1]
    return [*out, approval]


def _started(state: RunState, raw: dict[str, Any], at: float) -> list[Event]:
    """R-STARTED: ``run.started`` / ``run.queued`` have no output of their own (see ``_transition``)."""
    return []


def _completed(state: RunState, raw: dict[str, Any], at: float) -> list[Event]:
    """R-COMPLETED: ``run.completed {output, usage, interrupted}``."""
    status = "interrupted" if raw.get("interrupted") else "completed"
    return finish(state, status, at=at, reply=_text(raw.get("output")), usage=_usage(raw))


def _failed(state: RunState, raw: dict[str, Any], at: float) -> list[Event]:
    """R-FAILED: ``run.failed {error}``."""
    return finish(state, "failed", at=at, error=_text(raw.get("error")) or "the orchestrator run failed", usage=_usage(raw))


def _cancelled(state: RunState, raw: dict[str, Any], at: float) -> list[Event]:
    """R-CANCELLED: ``run.cancelled`` (a stop)."""
    return finish(state, "cancelled", at=at, error=_text(raw.get("error")) or None, usage=_usage(raw))


def _interrupted(state: RunState, raw: dict[str, Any], at: float) -> list[Event]:
    """R-INTERRUPTED: ``run.interrupted`` (the gateway shut down mid-turn)."""
    return finish(state, "interrupted", at=at, error=_text(raw.get("error")) or None, usage=_usage(raw))


_Handler = Callable[[RunState, dict[str, Any], float], list[Event]]
_HANDLERS: dict[str, _Handler] = {
    "tool.started": _tool_started,
    "tool.completed": _tool_ended,
    "tool.failed": _tool_ended,
    "subagent.start": _helper_started,
    "subagent.complete": _helper_done,
    "message.interim": _note,
    "approval.request": _approval_requested,
    "run.started": _started,
    "run.queued": _started,
}
_ENDINGS: dict[str, _Handler] = {
    "run.completed": _completed,
    "run.failed": _failed,
    "run.cancelled": _cancelled,
    "run.interrupted": _interrupted,
}


# ----------------------------------------------------------------------------- steps and events
def _new_step(
    step_id: str, kind: str, tool: str, label: str, at: float, *, status: str = "running", ended_at: float | None = None
) -> dict[str, Any]:
    """A ChatStep (the contract's key order); ``seq`` is set when it is emitted."""
    return {"id": step_id, "seq": 0, "kind": kind, "tool": tool, "label": label, "status": status, "started_at": at,
            "ended_at": ended_at, "duration_s": None, "result": None}


def _close(step: dict[str, Any], status: str, at: float, hermes_duration: Any, result: str) -> None:
    """End a step. R-DURATION: Hermes' duration when it is > 0 (it sent 0 for a 0.12 s command), else the
    timestamps' difference, never negative."""
    step["status"], step["ended_at"] = status, at
    if _is_number(hermes_duration) and hermes_duration > 0:
        step["duration_s"] = round(float(hermes_duration), 3)
    else:
        step["duration_s"] = round(max(0.0, at - step["started_at"]), 3)
    step["result"] = _cut(result, RESULT_MAX) if result else None


def _emit(state: RunState, name: str, data: dict[str, Any]) -> Event:
    event = (name, {"seq": state.next_seq, **data})
    state.next_seq += 1
    return event


def _emit_step(state: RunState, step: dict[str, Any]) -> Event:
    """A ``step`` event: a copy of the step, whose ``seq`` becomes this event's (the event that last changed it)."""
    step["seq"] = state.next_seq
    return _emit(state, "step", dict(step))


def _usage(raw: dict[str, Any]) -> dict[str, Any] | None:
    usage = raw.get("usage")
    return usage if isinstance(usage, dict) else None


def _cut(text: str, limit: int) -> str:
    """At most ``limit`` characters (lines kept, unlike ``_one_line``)."""
    return text if len(text) <= limit else text[: limit - 1] + "…"


def readable_result(text: str) -> str:
    """A tool result as the operator reads it. Hermes' terminal tool answers JSON (``{"output", "exit_code",
    "error"}``): that reads as its output, then ``(exit code N)`` when it failed and ``Error: …`` when there is one.
    Hermes cuts live previews at 500 chars, which can leave that JSON unclosed: its output then reads as far as it
    goes, ending in ``…``. Other JSON and plain text stay as they are. Live check 2026-11-19: an expanded history
    step showed ``{"output": "│ software-development: │\\n…`` before this."""
    stripped = text.strip()
    if not stripped.startswith("{"):
        return text
    try:
        data = json.loads(stripped)
    except ValueError:
        partial = _partial_output(stripped)
        return text if partial is None else partial
    if not isinstance(data, dict) or not isinstance(data.get("output"), str):
        return text
    lines = [data["output"].rstrip()]
    code = data.get("exit_code")
    if _is_int(code) and code != 0:
        lines.append(f"(exit code {code})")
    error = data.get("error")
    if isinstance(error, str) and error.strip():
        lines.append(f"Error: {error.strip()}")
    return "\n".join(line for line in lines if line)


_OUTPUT_START = re.compile(r'^\{\s*"output"\s*:\s*"')
_ESCAPES = {"n": "\n", "t": "\t", "r": "\r", "b": "\b", "f": "\f", '"': '"', "\\": "\\", "/": "/"}


def _partial_output(text: str) -> str | None:
    """The ``output`` string of terminal JSON that was cut short, decoded as far as it goes: complete when its
    closing quote made it in (only later keys were cut), else ending in ``…``. ``None`` for anything else."""
    match = _OUTPUT_START.match(text)
    if match is None:
        return None
    body, out, i = text[match.end():], [], 0
    while i < len(body):
        ch = body[i]
        if ch == '"':
            return "".join(out).rstrip()
        if ch != "\\":
            out.append(ch)
            i += 1
            continue
        if i + 1 >= len(body):
            break  # a lone backslash where the cut fell
        esc = body[i + 1]
        if esc != "u":
            out.append(_ESCAPES.get(esc, esc))
            i += 2
            continue
        code = _hex4(body, i + 2)
        if code is None:
            break  # a \u escape the cut split
        i += 6
        if 0xD800 <= code <= 0xDBFF and body[i:i + 2] == "\\u" and (low := _hex4(body, i + 2)) is not None and 0xDC00 <= low <= 0xDFFF:
            code, i = 0x10000 + ((code - 0xD800) << 10) + (low - 0xDC00), i + 6
        out.append("\ufffd" if 0xD800 <= code <= 0xDFFF else chr(code))  # a lone surrogate cannot be sent as UTF-8
    return "".join(out) + "…"


def _hex4(text: str, start: int) -> int | None:
    digits = text[start:start + 4]
    if len(digits) < 4:
        return None
    try:
        return int(digits, 16)
    except ValueError:
        return None


def _text(value: Any) -> str:
    return value if isinstance(value, str) else ""


def _is_int(value: Any) -> TypeGuard[int]:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _number(value: Any, default: float) -> float:
    return float(value) if _is_number(value) else default


# ----------------------------------------------------------------------------- what the API shows
def summarize(state: RunState) -> dict[str, Any]:
    """The contract's ChatRun: the run without its steps. ``current`` is ``<tool>: <label>`` of the newest running
    step of an active run; a finished run works on nothing, whatever its last steps said."""
    return {"run_id": state.run_id, "session_id": state.session_id, "status": state.status, "active": state.active,
            "message": _cut(state.message, MESSAGE_MAX), "started_at": state.started_at, "ended_at": state.ended_at,
            "current": _current(state),
            "step_count": len(state.steps), "error": state.error}


def describe(state: RunState) -> dict[str, Any]:
    """The contract's ChatRunDetail: the ChatRun with the whole message, plus its steps, reply, pending approval
    and ``last_seq`` (the newest event's seq, -1 before any), from which a client streams on with ``?after=``."""
    return {**summarize(state), "message": state.message, "steps": [dict(step) for step in state.steps.values()],
            "reply": state.reply, "approval": state.approval, "last_seq": state.next_seq - 1}


def _current(state: RunState) -> str | None:
    if not state.active:
        return None
    for step in reversed(state.steps.values()):
        if step["status"] == "running":
            return _one_line(f"{step['tool']}: {step['label']}" if step["label"] else step["tool"], CURRENT_MAX)
    return None


# ----------------------------------------------------------------------------- the hub
class ChatBusy(Exception):
    """``RunHub.start`` on a chat that has an active run (409): the operator stops it or waits. ``run_id`` is that
    run, or ``None`` while another request is still starting one."""

    def __init__(self, run_id: str | None) -> None:
        super().__init__("this chat is still working")
        self.run_id = run_id


class RunsUnsupported(Exception):
    """The bridge has no Runs API (the ``hermes -z`` bridge, a chat-only bridge): the UI falls back to
    ``POST /api/chat/stream``."""


class RunFinished(Exception):
    """``RunHub.stop`` on a run that has already ended."""


@dataclass
class _Run:
    """A run in the hub: its state, every event it emitted (the replay; ``events[n]`` has seq ``n``) and the wake-up
    callbacks of its current subscribers."""

    state: RunState
    events: list[Event] = field(default_factory=list)
    waiters: set[Callable[[], None]] = field(default_factory=set)


def start_daemon_thread(target: Callable[[], None]) -> None:
    """The default consumer starter: a daemon thread, so a turn never holds up the Console's shutdown."""
    threading.Thread(target=target, name="console-chat-run", daemon=True).start()


def _restore(header: dict[str, Any], records: list[dict[str, Any]]) -> _Run:
    """A run as it was saved (``RunStore.load``)."""
    state = RunState(run_id=str(header["run_id"]), session_id=str(header["session_id"]), message=str(header["message"]),
                     started_at=float(header["started_at"]))
    run = _Run(state)
    for record in records:
        for name, data in record["events"]:
            run.events.append((name, data))
            if name == "step":
                state.steps[data["id"]] = dict(data)
        for key in SAVED_FIELDS:
            setattr(state, key, record["state"][key])
    state.next_seq = len(run.events)
    return run


class RunHub:
    """The Console's chat runs. One consumer thread per run reads ``bridge.run_events`` and applies each
    payload (``apply_event``); routes, consumer threads and SSE subscribers on the event loop share the runs under
    one lock. With a ``store`` they outlive a Console restart (``recover``); without one a restart forgets them and
    only their chats keep the history (``chat_sessions.py``).

    ``clock`` stamps starts and the hub's own endings, ``start_thread(target)`` runs a consumer (tests run them
    inline), ``poll_s`` paces the status poll after a lost stream, and ``keep_s`` / ``keep_max`` bound the
    finished runs kept for replay.
    """

    def __init__(
        self,
        bridge: Any,
        events: Any,
        *,
        clock: Callable[[], float] = time.time,
        start_thread: Callable[[Callable[[], None]], None] = start_daemon_thread,
        poll_s: float = 2.0,
        keep_s: float = KEEP_S,
        keep_max: int = KEEP_MAX,
        store: RunStore | None = None,
    ) -> None:
        self.bridge = bridge
        self.store = store
        self.events = events  # EventHub: publish("chat", "run") on a start, a status change and an end
        self.clock = clock
        self.start_thread = start_thread
        self.poll_s = poll_s
        self.keep_s = keep_s
        self.keep_max = keep_max
        self._runs: dict[str, _Run] = {}
        self._starting: set[str] = set()  # chats whose POST /v1/runs is in flight
        self._lock = threading.Lock()

    # -- restarts -------------------------------------------------------------------------------
    def recover(self) -> None:
        """Call once at startup: reload the saved runs and follow the active ones again. The follower reads the
        gateway's stream from its start (R-DEDUPE drops what was applied, so seqs continue), and falls back to
        ``GET /v1/runs/{id}``: a run that finished meanwhile gets its reply, one the gateway no longer knows ends
        ``lost``."""
        if self.store is None:
            return
        with self._lock:
            restored: builtins.list[_Run] = []
            for header, records in self.store.load():
                try:
                    restored.append(_restore(header, records))
                except (KeyError, TypeError, ValueError) as exc:
                    log_error(logger, f"chat run {masked(str(header.get('run_id')))!r}: its saved state is unreadable", exc)
            # what cannot be loaded would never expire: delete it by age, with a crash's temporary files
            self.store.purge({run.state.run_id for run in restored}, older_than=self.clock() - self.keep_s)
            for run in sorted(restored, key=lambda run: run.state.started_at):
                self._runs.setdefault(run.state.run_id, run)
            self._prune_locked()
            active = [run_id for run_id, run in self._runs.items() if run.state.active]
        can_follow = callable(getattr(self.bridge, "run_events", None))
        for run_id in active:
            if can_follow:
                logger.info("chat run %r: following it again after a restart", masked(run_id))
                self.start_thread(lambda run_id=run_id: self._consume(run_id))
            else:
                self._end(run_id, "lost", NO_BRIDGE_ERROR)

    def close(self) -> None:
        """Shutdown: stop writing, and free the store for the next process."""
        with self._lock:
            if self.store is not None:
                self.store.close()

    # -- starting and stopping ------------------------------------------------------------------
    def start(self, message: str, session_id: str | None = None) -> dict[str, Any]:
        """Start a turn (``bridge.start_run``) and its consumer; returns the ChatRun, ``starting``. Raises
        ``RunsUnsupported`` for a bridge without the Runs API and ``ChatBusy`` when the chat has an active run (or
        a start in flight: a double click must not start two turns); the bridge's own errors pass through."""
        start_run: Callable[..., dict[str, Any]] | None = getattr(self.bridge, "start_run", None)
        if not callable(start_run):
            raise RunsUnsupported(f"the {getattr(self.bridge, 'name', 'chat')} bridge has no Runs API")
        with self._lock:
            if session_id:
                if busy := self._active_run_locked(session_id):
                    raise ChatBusy(busy)
                if session_id in self._starting:
                    raise ChatBusy(None)
                self._starting.add(session_id)
        try:
            started = start_run(message, session_id)
        except BaseException:
            with self._lock:
                self._starting.discard(session_id or "")
            raise
        run_id = str(started["run_id"])
        state = RunState(run_id=run_id, session_id=str(started.get("session_id") or session_id or ""),
                         message=str(started.get("message", message)),  # the bridge's copy is without the gateway's key
                         started_at=self.clock())
        with self._lock:  # registered in the same hold that frees the chat: no second start slips in between
            self._starting.discard(session_id or "")
            self._prune_locked()
            self._runs[run_id] = _Run(state)
            if self.store is not None:
                self.store.create({"run_id": run_id, "session_id": state.session_id, "message": state.message,
                                   "started_at": state.started_at})
            run = summarize(state)
        self.events.publish("chat", "run")
        self.start_thread(lambda: self._consume(run_id))
        return run

    def stop(self, run_id: str) -> dict[str, Any]:
        """Ask Hermes to stop the run (``bridge.stop_run``): it stops at its next safe point, and the run is
        ``stopping`` until its stream ends it (``cancelled``). Raises ``KeyError`` for an unknown run and
        ``RunFinished`` for an ended one; a bridge error passes through and changes nothing."""
        with self._lock:
            run = self._runs.get(run_id)
            if run is None:
                raise KeyError(run_id)
            if not run.state.active:
                raise RunFinished(run_id)
        stop_run = getattr(self.bridge, "stop_run", None)
        if not callable(stop_run):
            raise RunsUnsupported(f"the {getattr(self.bridge, 'name', 'chat')} bridge cannot stop runs")
        stop_run(run_id)
        if self._update(run_id, lambda state: set_status(state, "stopping")) in FINISHED_STATUSES:
            raise RunFinished(run_id)  # it ended while Hermes was being asked
        return {"run_id": run_id, "status": "stopping"}

    # -- reading --------------------------------------------------------------------------------
    def detail(self, run_id: str) -> dict[str, Any] | None:
        """The ChatRunDetail, or ``None`` for a run the hub does not know (any more)."""
        with self._lock:
            run = self._runs.get(run_id)
            return describe(run.state) if run else None

    def any_active(self) -> bool:
        """True while any chat turn runs: the Office view shows the Chief of Staff at work."""
        with self._lock:
            return any(run.state.active for run in self._runs.values())

    def active_run_for(self, session_id: str) -> str | None:
        """The chat's active run, else ``None``."""
        with self._lock:
            return self._active_run_locked(session_id)

    async def subscribe(self, run_id: str, after: int = -1) -> AsyncIterator[Event]:
        """The run's events with ``seq > after``: the replay first, then the live ones; it ends after ``done``.
        Every subscriber gets each event once and in order, since it reads the run's own event list by index. The
        consumer thread wakes it through the subscriber's loop (``call_soon_threadsafe``). Raises ``KeyError`` (at
        the first iteration) for an unknown run."""
        loop = asyncio.get_running_loop()
        news = asyncio.Event()

        def wake() -> None:
            loop.call_soon_threadsafe(news.set)

        with self._lock:
            run = self._runs.get(run_id)
            if run is None:
                raise KeyError(run_id)
            run.waiters.add(wake)
        sent = max(after + 1, 0)
        try:
            while True:
                news.clear()  # before reading: an event appended after the read sets it again
                with self._lock:
                    batch = run.events[sent:]
                    ended = not run.state.active  # read with the batch: an ended run's batch holds its done
                for event in batch:
                    yield event
                sent += len(batch)
                if ended:
                    return
                await news.wait()
        finally:
            with self._lock:
                run.waiters.discard(wake)

    # -- the consumer thread --------------------------------------------------------------------
    def _consume(self, run_id: str) -> None:
        """Follow the run's stream, else poll its status, until it ends. A bug here must not leave the chat
        working forever, so it ends the run as ``lost``."""
        try:
            if not self._follow(run_id):
                self._poll(run_id)
        except Exception as exc:  # noqa: BLE001
            log_error(logger, f"chat run {masked(run_id)!r}: the consumer failed", exc)
            self._end(run_id, "lost", "the Console stopped following this run after an internal error")

    def _follow(self, run_id: str) -> bool:
        """Apply the run's events until a terminal one (True). A stream that ends or fails before it is opened
        again, ``RECONNECTS`` times: Hermes replays the run, and R-DEDUPE drops what was applied. A 404 means
        Hermes keeps no stream for the run any more (its buffer expired, or the gateway restarted), so the run's
        status decides at once (False)."""
        for _ in range(1 + RECONNECTS):
            stream: Any = None
            try:
                stream = self.bridge.run_events(run_id)
                for raw in stream:
                    if self._apply(run_id, raw):
                        return True
            except RunRefused as exc:
                logger.info("chat run %r: the gateway refused its stream: %s", masked(run_id), exc.status)
                if exc.status == 404:
                    return False
            except BridgeUnavailable as exc:
                logger.info("chat run %r: its stream broke: %s", masked(run_id), type(exc).__name__)
            finally:
                if callable(close := getattr(stream, "close", None)):
                    close()
        return False

    def _poll(self, run_id: str) -> None:
        """The stream is gone: poll ``bridge.run_status`` every ``poll_s`` until Hermes reports the run finished
        (``done`` from that status, its ``output`` as the reply), answers 404 (it no longer knows the run:
        ``lost``), or stays unreachable for ``POLL_GIVE_UP`` polls in a row (``lost``)."""
        run_status: Callable[[str], dict[str, Any]] | None = getattr(self.bridge, "run_status", None)
        failures = 0
        while callable(run_status) and failures < POLL_GIVE_UP:
            try:
                answer = run_status(run_id)
            except RunRefused as exc:
                if exc.status == 404:
                    break
                failures += 1
            except BridgeUnavailable:
                failures += 1
            else:
                failures = 0
                if answer.get("status") in HERMES_FINISHED:
                    self._end_from_status(run_id, answer)
                    return
                self._update(run_id, lambda state: apply_status(state, answer))
            if self.poll_s > 0:
                time.sleep(self.poll_s)
        reason = LOST_ERROR if failures < POLL_GIVE_UP else "the orchestrator stayed unreachable, so the Console stopped following this run"
        self._end(run_id, "lost", reason)

    def _apply(self, run_id: str, raw: dict[str, Any]) -> bool:
        """One Hermes payload; True once the run has ended (or left the hub)."""
        status = self._update(run_id, lambda state: apply_event(state, raw, now=self.clock()))
        return status is None or status in FINISHED_STATUSES

    def _end_from_status(self, run_id: str, answer: dict[str, Any]) -> None:
        usage = answer.get("usage")
        at = _number(answer.get("updated_at"), self.clock())
        self._update(run_id, lambda state: finish(state, str(answer["status"]), at=at, reply=_text(answer.get("output")),
                                                  error=_text(answer.get("error")) or None, usage=usage if isinstance(usage, dict) else None))

    def _end(self, run_id: str, status: str, error: str) -> None:
        self._update(run_id, lambda state: finish(state, status, at=self.clock(), error=error))

    def _update(self, run_id: str, change: Callable[[RunState], list[Event]]) -> str | None:
        """Apply ``change`` to the run's state under the lock and keep the events it emits; then wake the run's
        subscribers, and tell the browsers (``chat`` event) when its status changed. Returns the run's status
        afterwards, ``None`` for a run the hub does not have."""
        with self._lock:
            run = self._runs.get(run_id)
            if run is None:
                return None
            before = run.state.status
            emitted = change(run.state)
            run.events.extend(emitted)
            status = run.state.status
            if emitted and self.store is not None:  # saved before any subscriber hears of it
                saved = {key: getattr(run.state, key) for key in SAVED_FIELDS}
                self.store.append(run_id, {"events": emitted, "state": saved}, sync=not run.state.active)
            waiters = list(run.waiters) if emitted else []
        for wake in waiters:
            try:
                wake()
            except RuntimeError:  # that subscriber's event loop is closed; it is gone
                pass
        if status != before:
            self.events.publish("chat", "run")
        return status

    # -- bookkeeping ----------------------------------------------------------------------------
    def _active_run_locked(self, session_id: str) -> str | None:
        for run in reversed(self._runs.values()):
            if run.state.active and run.state.session_id == session_id:
                return run.state.run_id
        return None

    def _prune_locked(self) -> None:
        """Retention: a finished run leaves ``keep_s`` (2 h) after it ended, and beyond the newest ``keep_max``
        (100) runs the oldest finished ones leave; an active run always stays."""
        now = self.clock()
        for run_id, run in tuple(self._runs.items()):
            if not run.state.active and now - (run.state.ended_at or run.state.started_at) > self.keep_s:
                self._drop_locked(run_id)
        excess = len(self._runs) - self.keep_max
        if excess > 0:
            finished = sorted((run.state for run in self._runs.values() if not run.state.active), key=lambda state: state.started_at)
            for state in finished[:excess]:
                self._drop_locked(state.run_id)

    def _drop_locked(self, run_id: str) -> None:
        del self._runs[run_id]
        if self.store is not None:
            self.store.delete(run_id)

    def list(self, active_only: bool = False) -> builtins.list[dict[str, Any]]:
        """ChatRuns, newest first; ``active_only`` keeps the active ones."""
        with self._lock:
            self._prune_locked()
            states = [run.state for run in reversed(self._runs.values()) if run.state.active or not active_only]
            return [summarize(state) for state in sorted(states, key=lambda state: state.started_at, reverse=True)]
