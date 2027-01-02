"""Chat history: the orchestrator's own sessions behind ``GET /api/chat/sessions`` and
``GET /api/chat/sessions/{id}``.

The Console's chats are the orchestrator gateway's sessions with ``console-`` ids (the bridge names a new chat
``console-<16 hex>``). They are read through the bridge's Sessions calls (``list_sessions``, ``get_session``,
``session_messages``) and shaped as the contract's ChatSession, ChatMessage and ChatTurn (``docs/API_CONTRACT.md``
→ "Chat runs and history"). The run hub says which chats are working: their live steps come from the hub, the
transcript from here. A chat's ``subject`` is the project it is about (``chat_subject.py``), from the lane rows of
``GET /api/lanes`` that the app hands in.
"""

from __future__ import annotations

import json
import logging
from typing import Any, Callable

from .chat_runs import LABEL_MAX, NOTE_MAX, RESULT_MAX, RunHub, _cut, _is_int, _number, _text, readable_result
from .chat_subject import chat_subject
from .orchestrator import RunRefused, _one_line
from .sources.hermes import log_error

logger = logging.getLogger(__name__)
LaneRows = Callable[[], list[dict[str, Any]]]  # GET /api/lanes rows (the app's cached join)

CONSOLE_PREFIX = "console-"
TITLE_MAX = 80  # a title taken from the first user message
NEW_CHAT = "New chat"
LIST_PAGE = 100  # sessions per gateway page while looking for console chats ...
LIST_MAX_PAGES = 10  # ... and at most this many pages
NO_RESULT = "no result recorded"
LABEL_ARGS = ("command", "path", "query", "goal")  # the argument a history label shows, in this order


def is_console_id(session_id: str) -> bool:
    """A Console chat id: ``console-`` and something after it."""
    return session_id.startswith(CONSOLE_PREFIX) and len(session_id) > len(CONSOLE_PREFIX)


# ----------------------------------------------------------------------------- the list
def list_chats(bridge: Any, hub: RunHub, limit: int = 50) -> list[dict[str, Any]]:
    """The newest ``limit`` Console chats as ChatSessions: chats with an active run first, then the newest
    ``started_at``. The gateway lists every session (newest activity first), so this pages through it, 100 at a
    time and at most 10 pages, until it has ``limit`` chats. A chat whose first turn is running may not be listed
    yet: the hub adds it, titled by its message."""
    active = {run["session_id"]: run for run in hub.list(active_only=True)}
    chats: list[dict[str, Any]] = []
    seen: set[str] = set()
    for page in range(LIST_MAX_PAGES):
        answer = bridge.list_sessions(LIST_PAGE, page * LIST_PAGE)
        rows = answer.get("data") or []
        for row in rows:
            session_id = str(row.get("id") or "")
            if is_console_id(session_id) and session_id not in seen:
                seen.add(session_id)
                chats.append(_chat(row, row.get("preview"), active.get(session_id, {}).get("run_id")))
        if len(chats) >= limit or not answer.get("has_more") or not rows:
            break
    chats = chats[:limit]
    for session_id, run in active.items():
        if session_id not in seen and is_console_id(session_id):
            chats.append({"id": session_id, "title": _title(None, run["message"]), "started_at": run["started_at"],
                          "message_count": 0, "tool_call_count": 0, "active_run_id": run["run_id"]})
    chats.sort(key=lambda chat: (chat["active_run_id"] is None, -chat["started_at"]))
    return chats[:limit]


def _chat(session: dict[str, Any], first_user: Any, active_run_id: str | None) -> dict[str, Any]:
    """A ChatSession from a gateway session object; ``first_user`` is the title's fallback (the list's ``preview``
    is the first user message, cut by Hermes)."""
    return {"id": str(session.get("id") or ""), "title": _title(session.get("title"), first_user),
            "started_at": _number(session.get("started_at"), 0.0), "message_count": _count(session.get("message_count")),
            "tool_call_count": _count(session.get("tool_call_count")), "active_run_id": active_run_id}


def _title(title: Any, first_user: Any) -> str:
    """Hermes' title, else the first user message on one line (at most 80 chars), else ``New chat``."""
    if isinstance(title, str) and title.strip():
        return title.strip()
    if isinstance(first_user, str) and (flat := _one_line(first_user, TITLE_MAX)):
        return flat
    return NEW_CHAT


def _count(value: Any) -> int:
    return value if _is_int(value) else 0


# ----------------------------------------------------------------------------- one chat
def chat_detail(bridge: Any, hub: RunHub, session_id: str, *, lanes: LaneRows | None = None) -> dict[str, Any] | None:
    """``{"session", "messages", "turns", "subject"}`` for a Console chat, or ``None`` for an id that is not a
    ``console-`` one (the gateway is not asked) or that the gateway does not know (404). A chat whose first turn is
    running may not exist on the gateway yet: if the hub has a run on it, the chat comes from the hub, still empty.
    Other bridge errors pass through. ``subject`` is the lane the chat is about, from its title and first user
    message over ``lanes()`` (null without lanes, without a match, or when reading them fails)."""
    if not is_console_id(session_id):
        return None
    active_run_id = hub.active_run_for(session_id)
    try:
        session = bridge.get_session(session_id)
        rows = bridge.session_messages(session_id)
    except RunRefused as exc:
        if exc.status != 404:
            raise
        return _hub_chat(hub, session_id, lanes)
    turns, messages = _transcript(rows, live=active_run_id is not None)
    first_user = next((message["text"] for message in messages if message["role"] == "user"), None)
    chat = _chat(session, first_user, active_run_id)
    return {"session": chat, "messages": messages, "turns": turns, "subject": _subject(chat["title"], first_user, lanes)}


def _subject(title: str, first_user: Any, lanes: LaneRows | None) -> dict[str, Any] | None:
    if lanes is None:
        return None
    try:
        return chat_subject(title, first_user if isinstance(first_user, str) else "", lanes())
    except Exception as exc:  # noqa: BLE001 - the subject is a hint: a broken lanes join must not break the chat
        log_error(logger, "chat subject failed", exc)
        return None


def _hub_chat(hub: RunHub, session_id: str, lanes: LaneRows | None = None) -> dict[str, Any] | None:
    run = next((run for run in hub.list(active_only=False) if run["session_id"] == session_id), None)
    if run is None:
        return None
    session = {"id": session_id, "title": _title(None, run["message"]), "started_at": run["started_at"], "message_count": 0,
               "tool_call_count": 0, "active_run_id": run["run_id"] if run["active"] else None}
    return {"session": session, "messages": [], "turns": [], "subject": _subject(session["title"], run["message"], lanes)}


def _transcript(rows: list[dict[str, Any]], *, live: bool) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """The contract's ChatTurns and ChatMessages from a session's rows, oldest first.

    A turn per user message. Each assistant tool call becomes a ``tool`` step (started at that message, ended at
    its ``tool`` row, joined by call id); an assistant message with text and tool calls is mid-turn commentary: a
    ``note`` step before its calls, never the reply. A turn's reply is its last assistant message with text and no
    tool calls. A call without a result is still ``running`` only in the last turn of a chat with an active run
    (the contract says "if the chat has an active run": an older turn's call cannot be the one running); otherwise
    it never got one. Rows of any other role (``session_meta``, ``system``) carry nothing to show.
    """
    turns: list[dict[str, Any]] = []
    asked: list[bool] = []  # whether the turn starts with a user message (not assistant rows before any)
    replies: list[dict[str, Any] | None] = []
    waiting: dict[str, tuple[int, dict[str, Any]]] = {}  # call id -> (turn index, its step) until its result
    for row in rows:
        role, at = row.get("role"), _number(row.get("timestamp"), 0.0)
        if role == "user":
            turns.append({"index": len(turns), "user": _content(row), "at": at, "steps": []})
            asked.append(True)
            replies.append(None)
        elif role == "assistant":
            if not turns:
                turns.append({"index": 0, "user": "", "at": at, "steps": []})
                asked.append(False)
                replies.append(None)
            steps = turns[-1]["steps"]
            text = _content(row).strip()
            calls = [call for call in row.get("tool_calls") or [] if isinstance(call, dict)]
            if text and calls:
                steps.append(_note_step(row, text, at, len(steps), len(turns) - 1))
            for call in calls:
                step = _call_step(call, at, len(steps), len(turns) - 1)
                steps.append(step)
                waiting[step["id"]] = (len(turns) - 1, step)
            if text and not calls:
                replies[-1] = {"role": "assistant", "text": text, "at": at}
        elif role == "tool" and (found := waiting.pop(str(row.get("tool_call_id") or ""), None)):
            _close_step(found[1], _content(row), at)
    for index, step in waiting.values():
        if not (live and index == len(turns) - 1):
            step.update(status="error", result=NO_RESULT)
    messages: list[dict[str, Any]] = []
    for turn, was_asked, reply in zip(turns, asked, replies):
        if was_asked:
            messages.append({"role": "user", "text": turn["user"], "at": turn["at"]})
        if reply:
            messages.append(reply)
    return turns, messages


def _call_step(call: dict[str, Any], at: float, seq: int, turn: int) -> dict[str, Any]:
    """A running ``tool`` step for an assistant tool call; ``seq`` is its place in the turn (history has no
    Console seq)."""
    function = call.get("function") or {}
    return {"id": str(call.get("id") or call.get("call_id") or f"call-{turn}-{seq}"), "seq": seq, "kind": "tool",
            "tool": str(function.get("name") or ""), "label": _label(function.get("arguments")), "status": "running",
            "started_at": at, "ended_at": None, "duration_s": None, "result": None}


def _note_step(row: dict[str, Any], text: str, at: float, seq: int, turn: int) -> dict[str, Any]:
    note_id = f"note-{row['id']}" if row.get("id") is not None else f"note-{turn}-{seq}"
    return {"id": note_id, "seq": seq, "kind": "note", "tool": "", "label": _one_line(text, NOTE_MAX), "status": "ok",
            "started_at": at, "ended_at": at, "duration_s": None, "result": None}


def _close_step(step: dict[str, Any], content: str, at: float) -> None:
    """A tool step meets its result: ``error`` when the result JSON has a non-null ``error`` (``false`` and ``""``
    count as none) or a non-zero ``exit_code``, else ``ok``. The result is the content read as text first
    (``readable_result``: a terminal call's ``{"output", "exit_code", "error"}`` reads as its output), then cut to
    500 chars, so a long output is never left as unreadable cut-off JSON."""
    data = _json_object(content)
    failed = data is not None and (data.get("error") not in (None, "", False)
                                   or (_is_int(data.get("exit_code")) and data["exit_code"] != 0))
    readable = readable_result(content) if content.strip() else ""
    step.update(status="error" if failed else "ok", ended_at=at, duration_s=round(max(0.0, at - step["started_at"]), 3),
                result=_cut(readable, RESULT_MAX) if readable.strip() else None)


def _label(arguments: Any) -> str:
    """A history label from the tool arguments (a JSON string): ``command`` (terminal), ``path`` (file tools),
    ``query`` (search), ``goal`` or ``tasks[].goal`` (delegate_task), else the arguments as compact JSON; one
    line, at most 200 chars."""
    args = arguments
    if isinstance(arguments, str):
        if not arguments.strip():
            return ""
        try:
            args = json.loads(arguments)
        except ValueError:
            return _one_line(arguments, LABEL_MAX)
    if args is None:
        return ""
    if isinstance(args, dict):
        for key in LABEL_ARGS:
            if isinstance(value := args.get(key), str) and value.strip():
                return _one_line(value, LABEL_MAX)
        tasks = args.get("tasks")
        goals = [task["goal"] for task in tasks if isinstance(task, dict) and isinstance(task.get("goal"), str)] if isinstance(tasks, list) else []
        if goals:
            return _one_line("; ".join(goals), LABEL_MAX)
    return _one_line(json.dumps(args, separators=(",", ":"), ensure_ascii=False), LABEL_MAX)


def _content(row: dict[str, Any]) -> str:
    """A row's text: a string, or the text parts of an OpenAI-style list."""
    content = row.get("content")
    if isinstance(content, list):
        return "".join(part.get("text", "") for part in content if isinstance(part, dict) and isinstance(part.get("text"), str))
    return _text(content)


def _json_object(content: str) -> dict[str, Any] | None:
    try:
        data = json.loads(content)
    except ValueError:
        return None
    return data if isinstance(data, dict) else None
