"""Chat history (``chat_sessions.py``): the orchestrator's ``console-`` sessions as the contract's ChatSession,
ChatMessage and ChatTurn, read through a fake Sessions bridge, with a real run hub for the chats that are working.
Row shapes from a read-only probe of the gateway's ``GET /api/sessions`` and ``GET /api/sessions/{id}/messages``
(2026-11-19). Nothing here talks to a real Hermes."""

from __future__ import annotations

import json
from collections.abc import Callable, Sequence
from typing import Any

import pytest

from heartbeat_console.chat_runs import RunHub
from heartbeat_console.chat_sessions import chat_detail, list_chats
from heartbeat_console.orchestrator import BridgeUnavailable, RunRefused

CHAT = "console-7a307cb64ec243a3"


def session(sid: str, started_at: float, title: str | None = None, preview: str | None = None, **fields) -> dict:
    """A ``GET /api/sessions`` item (api_server._session_response)."""
    return {"id": sid, "source": "api_server", "user_id": "api", "model": "claude-opus-5-5", "title": title, "started_at": started_at,
            "ended_at": None, "end_reason": None, "message_count": 4, "tool_call_count": 1, "parent_session_id": None,
            "last_active": started_at + 60, "preview": preview, "pinned": False, "archived": False, "hidden": False, **fields}


def user(text: str, ts: float, row_id: int | None = None) -> dict:
    # every user row of a console chat carries display_kind "internal_notification" (live probe): it is no filter
    return {"id": row_id, "session_id": CHAT, "role": "user", "content": text, "tool_call_id": None, "tool_calls": None,
            "tool_name": None, "timestamp": ts, "finish_reason": None, "display_kind": "internal_notification"}


def assistant(ts: float, text: str = "", calls: Sequence[tuple[str, str, Any]] = (), row_id: int | None = None) -> dict:
    tool_calls = [{"id": call_id, "call_id": call_id, "response_item_id": f"fc_{call_id}", "type": "function",
                   "function": {"name": name, "arguments": args if isinstance(args, str) else json.dumps(args)}}
                  for call_id, name, args in calls]
    return {"id": row_id, "session_id": CHAT, "role": "assistant", "content": text, "tool_call_id": None,
            "tool_calls": tool_calls or None, "tool_name": None, "timestamp": ts, "finish_reason": "tool_calls" if calls else "stop"}


def tool(call_id: str, name: str, content: dict | str, ts: float) -> dict:
    return {"session_id": CHAT, "role": "tool", "content": content if isinstance(content, str) else json.dumps(content),
            "tool_call_id": call_id, "tool_calls": None, "tool_name": name, "timestamp": ts, "finish_reason": None}


def terminal_result(output: str, exit_code: int = 0, error: str | None = None) -> dict:
    return {"output": output, "exit_code": exit_code, "error": error}


META = {"session_id": CHAT, "role": "session_meta", "content": None, "tool_calls": None, "timestamp": 999.0}


class SessionsBridge:
    """A chat bridge with the Sessions (and Runs) API over in-memory data: ``sessions`` in the gateway's listing order
    (last activity first) and ``messages[session_id]``; records the pages it served and the sessions it read."""

    name = "fake-sessions"

    def __init__(self, sessions: Sequence[dict] = (), messages: dict[str, list[dict]] | None = None) -> None:
        self.sessions = list(sessions)
        self.messages = dict(messages or {})
        self.pages: list[tuple[int, int]] = []
        self.reads: list[str] = []
        self.started = 0

    def available(self) -> bool:
        return True

    def chat(self, message: str, session_id: str | None = None) -> dict:
        raise AssertionError("history never chats")

    def start_run(self, message: str, session_id: str | None = None) -> dict:
        self.started += 1
        return {"run_id": f"run_{self.started}", "session_id": session_id or f"console-{self.started:016x}"}

    def list_sessions(self, limit: int = 50, offset: int = 0) -> dict:
        self.pages.append((limit, offset))
        return {"data": self.sessions[offset:offset + limit], "has_more": offset + limit < len(self.sessions)}

    def get_session(self, session_id: str) -> dict:
        self.reads.append(session_id)
        for item in self.sessions:
            if item["id"] == session_id:
                return {k: v for k, v in item.items() if k not in ("last_active", "preview")}  # GET /api/sessions/{id} has neither
        raise RunRefused(404, f"Session not found: {session_id}")

    def session_messages(self, session_id: str) -> list[dict]:
        if session_id not in self.messages:
            raise RunRefused(404, f"Session not found: {session_id}")
        return self.messages[session_id]


def hub_for(bridge: SessionsBridge) -> RunHub:
    """A run hub whose runs never get a consumer: a started run stays active."""
    return RunHub(bridge, _NoEvents(), start_thread=lambda target: None)


class _NoEvents:
    def publish(self, kind: str, reason: str = "poll") -> None:
        pass


def detail_for(rows: list[dict], *, working: bool = False, lanes: Callable[[], list[dict]] | None = None, **session_fields) -> dict:
    bridge = SessionsBridge([session(CHAT, 1795108701.7, **session_fields)], {CHAT: rows})
    hub = hub_for(bridge)
    if working:
        hub.start("still working", CHAT)
    detail = chat_detail(bridge, hub, CHAT, lanes=lanes)
    assert detail is not None
    return detail


# ----------------------------------------------------------------------------- list
def test_list_keeps_only_console_sessions():
    bridge = SessionsBridge([
        session("console-aaaaaaaaaaaaaaaa", 300.0, "Newest console chat"),
        session("api_1795123360_ab12cd34", 400.0, "an API client's session"),
        session("20261119_172200_ab12cd", 350.0, "a CLI session"),
        session("console-bbbbbbbbbbbbbbbb", 100.0, "Oldest console chat", message_count=31, tool_call_count=11),
        session("cron_daily", 50.0),
    ])

    chats = list_chats(bridge, hub_for(bridge))

    assert chats == [
        {"id": "console-aaaaaaaaaaaaaaaa", "title": "Newest console chat", "started_at": 300.0, "message_count": 4, "tool_call_count": 1,
         "active_run_id": None},
        {"id": "console-bbbbbbbbbbbbbbbb", "title": "Oldest console chat", "started_at": 100.0, "message_count": 31, "tool_call_count": 11,
         "active_run_id": None},
    ]


def test_list_pages_until_it_has_the_limit():
    mixed = [session(f"console-{n:016x}" if n % 5 == 0 else f"api_{n}", float(n)) for n in range(2000)]  # every 5th is a chat
    bridge = SessionsBridge(mixed)

    chats = list_chats(bridge, hub_for(bridge), limit=30)

    assert bridge.pages == [(100, 0), (100, 100)] and len(chats) == 30
    assert [c["started_at"] for c in chats] == sorted((c["started_at"] for c in chats), reverse=True)

    none = SessionsBridge([session(f"api_{n}", float(n)) for n in range(2000)])
    assert list_chats(none, hub_for(none)) == [] and len(none.pages) == 10  # at most 10 pages of 100


def test_list_puts_active_chat_first():
    bridge = SessionsBridge([session("console-aaaaaaaaaaaaaaaa", 300.0, "Newer chat"), session("console-bbbbbbbbbbbbbbbb", 100.0, "Older chat")])
    hub = hub_for(bridge)
    run_id = hub.start("keep going", "console-bbbbbbbbbbbbbbbb")["run_id"]

    chats = list_chats(bridge, hub)

    assert [(c["id"], c["active_run_id"]) for c in chats] == [("console-bbbbbbbbbbbbbbbb", run_id), ("console-aaaaaaaaaaaaaaaa", None)]


def test_list_shows_a_new_chat_before_the_gateway_lists_it():
    bridge = SessionsBridge([session("console-aaaaaaaaaaaaaaaa", 300.0, "Older chat")])
    hub = hub_for(bridge)
    run = hub.start("what's\nNebula Idle doing?", None)

    chats = list_chats(bridge, hub)

    assert chats[0] == {"id": run["session_id"], "title": "what's Nebula Idle doing?", "started_at": run["started_at"],
                        "message_count": 0, "tool_call_count": 0, "active_run_id": run["run_id"]}
    assert [c["id"] for c in chats] == [run["session_id"], "console-aaaaaaaaaaaaaaaa"]


def test_title_falls_back_to_first_user_message_then_new_chat():
    bridge = SessionsBridge([
        session("console-aaaaaaaaaaaaaaaa", 300.0, "Nebula idle status check", "status of nebula idle"),
        session("console-bbbbbbbbbbbbbbbb", 200.0, None, "status of\nnebula idle"),
        session("console-cccccccccccccccc", 150.0, None, "x" * 120),
        session("console-dddddddddddddddd", 100.0, "", ""),
    ])

    titles = [c["title"] for c in list_chats(bridge, hub_for(bridge))]

    assert titles[:2] == ["Nebula idle status check", "status of nebula idle"]
    assert len(titles[2]) == 80 and titles[2].endswith("…")
    assert titles[3] == "New chat"

    untitled = detail_for([META, user("what's the time?\nquick one", 100.0), assistant(101.0, "17:22")], title=None)
    assert untitled["session"]["title"] == "what's the time? quick one"
    assert detail_for([META], title=None)["session"]["title"] == "New chat"


# ----------------------------------------------------------------------------- detail
def test_detail_messages_are_user_and_final_replies():
    rows = [
        user("what's the time?", 100.0),
        assistant(101.0, calls=[("toolu_1", "terminal", {"command": "date +%H:%M"})]),
        tool("toolu_1", "terminal", terminal_result("17:22"), 101.2),
        assistant(102.0, "It's 17:22."),
        user("and the date?", 200.0),
        assistant(201.0, "Let me check.", calls=[("toolu_2", "terminal", {"command": "date +%F"})], row_id=7),
        tool("toolu_2", "terminal", terminal_result("2026-11-19"), 201.5),
        assistant(202.0, "It's 2026-11-19."),
        user("thanks", 300.0),  # a turn without a reply yet
        META,
    ]

    detail = detail_for(rows, title="Time check")

    assert detail["messages"] == [
        {"role": "user", "text": "what's the time?", "at": 100.0},
        {"role": "assistant", "text": "It's 17:22.", "at": 102.0},
        {"role": "user", "text": "and the date?", "at": 200.0},
        {"role": "assistant", "text": "It's 2026-11-19.", "at": 202.0},
        {"role": "user", "text": "thanks", "at": 300.0},
    ]
    assert detail["session"] == {"id": CHAT, "title": "Time check", "started_at": 1795108701.7, "message_count": 4, "tool_call_count": 1,
                                 "active_run_id": None}
    assert [(t["index"], t["user"], t["at"]) for t in detail["turns"]] == [(0, "what's the time?", 100.0), (1, "and the date?", 200.0), (2, "thanks", 300.0)]


def test_detail_turn_steps_join_tool_results_by_call_id():
    rows = [
        user("check both", 100.0),
        assistant(101.0, calls=[("toolu_a", "read_file", {"path": "docs/TODO.md", "offset": 1}),
                                ("toolu_b", "terminal", {"command": "git status --short"})]),
        tool("toolu_b", "terminal", terminal_result(" M app.py"), 101.5),  # results come back in any order
        tool("toolu_a", "read_file", "1|# TODO\n2|- ship it", 103.0),
        assistant(104.0, "Done."),
    ]

    turns = detail_for(rows)["turns"]

    assert turns == [{"index": 0, "user": "check both", "at": 100.0, "steps": [
        {"id": "toolu_a", "seq": 0, "kind": "tool", "tool": "read_file", "label": "docs/TODO.md", "status": "ok", "started_at": 101.0,
         "ended_at": 103.0, "duration_s": 2.0, "result": "1|# TODO\n2|- ship it"},
        {"id": "toolu_b", "seq": 1, "kind": "tool", "tool": "terminal", "label": "git status --short", "status": "ok", "started_at": 101.0,
         "ended_at": 101.5, "duration_s": 0.5, "result": " M app.py"},
    ]}]

    long = detail_for([user("dump", 1.0), assistant(2.0, calls=[("toolu_l", "terminal", {"command": "cat big.log"})]),
                       tool("toolu_l", "terminal", terminal_result("z" * 900), 3.0)])
    result = long["turns"][0]["steps"][0]["result"]
    assert len(result) == 500 and result.startswith("zzz") and result.endswith("…")  # read first, then cut


def test_step_error_from_exit_code_or_error_field():
    calls = [("c1", "terminal", {"command": "false"}), ("c2", "terminal", {"command": "cat /root/x"}), ("c3", "terminal", {"command": "true"}),
             ("c4", "kanban_create", {"title": "C4"}), ("c5", "vision_analyze", {"image": "shot.png"}), ("c6", "browser_click", {"ref": "e1"})]
    rows = [user("go", 1.0), assistant(2.0, calls=calls),
            tool("c1", "terminal", terminal_result("", exit_code=1), 3.0),
            tool("c2", "terminal", terminal_result("", error="Permission denied"), 3.0),
            tool("c3", "terminal", terminal_result("ok"), 3.0),
            tool("c4", "kanban_create", {"ok": True, "task_id": "t_83e93fb8", "status": "todo"}, 3.0),
            tool("c5", "vision_analyze", "Image loaded into your context", 3.0),
            tool("c6", "browser_click", {"success": False, "error": "element e1 is gone"}, 3.0)]

    steps = {s["id"]: s for s in detail_for(rows)["turns"][0]["steps"]}

    assert {k: s["status"] for k, s in steps.items()} == {"c1": "error", "c2": "error", "c3": "ok", "c4": "ok", "c5": "ok", "c6": "error"}
    # a terminal result reads as its output, plus the exit code when it failed and the error; other JSON stays JSON
    assert steps["c1"]["result"] == "(exit code 1)"
    assert steps["c2"]["result"] == "Error: Permission denied" and steps["c3"]["result"] == "ok"
    assert json.loads(steps["c4"]["result"]) == {"ok": True, "task_id": "t_83e93fb8", "status": "todo"}
    assert steps["c5"]["result"] == "Image loaded into your context"


def test_terminal_results_read_as_their_output():
    rows = [user("go", 1.0), assistant(2.0, calls=[("t1", "terminal", {"command": "ls"}), ("t2", "terminal", {"command": "make"})]),
            tool("t1", "terminal", terminal_result("a.txt\nb.txt\n"), 3.0),
            tool("t2", "terminal", terminal_result("build failed\n", exit_code=2, error="make: *** [all] Error 2"), 4.0)]

    steps = {s["id"]: s for s in detail_for(rows)["turns"][0]["steps"]}

    assert steps["t1"]["result"] == "a.txt\nb.txt"
    assert steps["t2"]["result"] == "build failed\n(exit code 2)\nError: make: *** [all] Error 2"


def test_labels_from_command_path_query_goal():
    calls = [("l1", "terminal", {"command": "cd /srv &&\n  ls -la", "timeout": 60}),
             ("l2", "read_file", {"path": "docs/TODO.md", "offset": 10}),
             ("l3", "web_search", {"query": "nebula idle"}),
             ("l4", "delegate_task", {"goal": "check the build", "context": "..."}),
             ("l5", "delegate_task", {"tasks": [{"goal": "name the game"}, {"goal": "check the names"}]}),
             ("l6", "kanban_create", {"title": "C4", "assignee": "codex"}),
             ("l7", "terminal", {"command": "echo " + "x" * 300}),
             ("l8", "terminal", "not json"),
             ("l9", "todo", {})]
    rows = [user("go", 1.0), assistant(2.0, calls=calls)]

    labels = [s["label"] for s in detail_for(rows)["turns"][0]["steps"]]

    assert labels[:6] == ["cd /srv && ls -la", "docs/TODO.md", "nebula idle", "check the build", "name the game; check the names",
                          '{"title":"C4","assignee":"codex"}']
    assert len(labels[6]) == 200 and labels[6].endswith("…")
    assert labels[7:] == ["not json", "{}"]  # no command/path/query/goal: the arguments as compact JSON


def test_missing_result_is_running_only_with_active_run():
    rows = [user("first", 100.0), assistant(101.0, calls=[("toolu_old", "terminal", {"command": "sleep 600"})]),
            assistant(102.0, "Stopped."),  # an earlier turn whose result was never recorded
            user("second", 200.0), assistant(201.0, calls=[("toolu_new", "terminal", {"command": "pytest -q"})])]

    idle = {s["id"]: s for t in detail_for(rows)["turns"] for s in t["steps"]}
    working = detail_for(rows, working=True)
    live = {s["id"]: s for t in working["turns"] for s in t["steps"]}

    assert (idle["toolu_new"]["status"], idle["toolu_new"]["result"], idle["toolu_new"]["ended_at"]) == ("error", "no result recorded", None)
    assert (live["toolu_new"]["status"], live["toolu_new"]["result"]) == ("running", None)
    assert (live["toolu_old"]["status"], live["toolu_old"]["result"]) == ("error", "no result recorded")  # only the last turn can still run
    assert working["session"]["active_run_id"] == "run_1"


def test_commentary_with_tool_calls_becomes_note_step():
    rows = [user("check the build", 100.0),
            assistant(101.0, "Checking the build first,\nthen the tests.", calls=[("toolu_1", "terminal", {"command": "make"})], row_id=172),
            tool("toolu_1", "terminal", terminal_result("ok"), 105.0),
            assistant(106.0, "Build is green.")]

    detail = detail_for(rows)

    assert detail["turns"][0]["steps"][0] == {"id": "note-172", "seq": 0, "kind": "note", "tool": "", "label": "Checking the build first, then the tests.",
                                              "status": "ok", "started_at": 101.0, "ended_at": 101.0, "duration_s": None, "result": None}
    assert [(s["kind"], s["seq"]) for s in detail["turns"][0]["steps"]] == [("note", 0), ("tool", 1)]
    assert [m["text"] for m in detail["messages"]] == ["check the build", "Build is green."]

    # a turn that ended (or is still working) after commentary has no reply: the commentary is a step, not a message
    cut_short = detail_for(rows[:2])
    assert cut_short["messages"] == [{"role": "user", "text": "check the build", "at": 100.0}]
    assert [s["kind"] for s in cut_short["turns"][0]["steps"]] == ["note", "tool"]


def test_non_console_id_is_none():
    bridge = SessionsBridge([session("api_1795123360_ab12cd34", 1.0, "an API client's session")], {"api_1795123360_ab12cd34": []})
    hub = hub_for(bridge)

    assert chat_detail(bridge, hub, "api_1795123360_ab12cd34") is None
    assert chat_detail(bridge, hub, "console-") is None
    assert bridge.reads == []  # never asked the gateway
    assert chat_detail(bridge, hub, "console-0000000000000404") is None  # the gateway's 404

    class Failing(SessionsBridge):
        def get_session(self, session_id: str) -> dict:
            raise RunRefused(500, "Session database unavailable")

    with pytest.raises(BridgeUnavailable, match="Session database unavailable"):
        chat_detail(Failing(), hub, CHAT)


def test_detail_of_a_new_chat_comes_from_the_hub():
    bridge = SessionsBridge()
    hub = hub_for(bridge)
    run = hub.start("first message of a new chat", None)

    detail = chat_detail(bridge, hub, run["session_id"])

    assert detail == {"session": {"id": run["session_id"], "title": "first message of a new chat", "started_at": run["started_at"],
                                  "message_count": 0, "tool_call_count": 0, "active_run_id": run["run_id"]},
                      "messages": [], "turns": [], "subject": None}


LANE_ROWS = [  # GET /api/lanes rows, the fields chat_subject reads
    {"lane": "nebula-idle", "project": "nebula-idle", "name": "Nebula Idle", "kind": "main"},
    {"lane": "steam", "project": "steam", "name": "Steam", "kind": "main"},
    {"lane": "default", "project": None, "name": "default", "kind": "unattached"},
]
NEBULA = {"lane": "nebula-idle", "project": "nebula-idle", "name": "Nebula Idle"}


def test_chat_detail_includes_subject():
    calls: list[int] = []

    def lanes() -> list[dict]:
        calls.append(1)
        return LANE_ROWS

    titled = detail_for([user("status?", 100.0)], lanes=lanes, title="Nebula idle status check")
    assert titled["subject"] == {**NEBULA, "matched": "title"}
    asked = detail_for([user("what is nebula idle doing?", 100.0), assistant(101.0, "Working."), user("and steam?", 200.0)],
                       lanes=lanes, title="List sessions")
    assert asked["subject"] == {**NEBULA, "matched": "message"}  # the first user message; a later one never counts
    untitled = detail_for([user("how is Steam doing?", 100.0)], lanes=lanes)  # no gateway title: the first message is both
    assert untitled["session"]["title"] == "how is Steam doing?" and untitled["subject"] == {
        "lane": "steam", "project": "steam", "name": "Steam", "matched": "title"}
    assert detail_for([user("list the herdr sessions", 100.0)], lanes=lanes, title="List sessions")["subject"] is None
    assert len(calls) == 4  # one lanes read per detail
    assert detail_for([user("status?", 100.0)], title="Nebula idle status check")["subject"] is None  # no lanes given

    def broken() -> list[dict]:
        raise RuntimeError("lanes join failed")

    assert detail_for([user("status?", 100.0)], lanes=broken, title="Nebula idle status check")["subject"] is None  # never a 500

    bridge = SessionsBridge()
    hub = hub_for(bridge)
    run = hub.start("Check the Nebula Idle session", None)  # a new chat, first turn running: from the hub
    assert chat_detail(bridge, hub, run["session_id"], lanes=lanes)["subject"] == {**NEBULA, "matched": "title"}


def test_session_meta_rows_skipped():
    rows = [META, user("hi", 100.0), {"session_id": CHAT, "role": "system", "content": "You are the orchestrator.", "timestamp": 100.5},
            assistant(101.0, "Hello."), META]

    detail = detail_for(rows)

    assert detail["messages"] == [{"role": "user", "text": "hi", "at": 100.0}, {"role": "assistant", "text": "Hello.", "at": 101.0}]
    assert detail["turns"] == [{"index": 0, "user": "hi", "at": 100.0, "steps": []}]
