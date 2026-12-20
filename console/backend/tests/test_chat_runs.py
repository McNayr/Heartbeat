"""The chat run hub (``chat_runs.py``): the pure normalizer from Hermes ``/v1/runs/{id}/events`` payloads to
Console events (one test per rule of the plan's Normalizer rules table, ``RULE_IDS``), then ``RunHub`` over
fake bridges, an injected clock and injected thread starters. Nothing here talks to a real Hermes."""

from __future__ import annotations

import asyncio
import queue
import sys
from collections.abc import AsyncIterator
from types import SimpleNamespace

import pytest

from heartbeat_console.chat_runs import (
    RULE_IDS,
    ChatBusy,
    RunFinished,
    RunHub,
    RunsUnsupported,
    RunState,
    apply_event,
    summarize,
)
from heartbeat_console.orchestrator import BridgeUnavailable, RunRefused, _approval

RUN = "run_0213fad266e142d3801e3482586c0975"
CHAT = "console-7a307cb64ec243a3"


def ev(event: str, seq: int, ts: float = 1795123362.2, **fields) -> dict:
    """A Hermes run event as ``GET /v1/runs/{id}/events`` delivers it (api_server_runs._run_event + ``seq``)."""
    return {"event": event, "run_id": RUN, "timestamp": ts, **fields, "seq": seq}


def state(status: str = "running", **fields) -> RunState:
    return RunState(run_id=RUN, session_id=CHAT, message="what's Nebula Idle doing?", status=status, started_at=1795123360.1, **fields)


def tool_step(**fields) -> dict:
    """A ChatStep with the defaults of a freshly started terminal call."""
    return {"id": "toolu_01", "seq": 0, "kind": "tool", "tool": "terminal", "label": "date +%H:%M", "status": "running",
            "started_at": 1795123362.2, "ended_at": None, "duration_s": None, "result": None, **fields}


def started(seq: int = 0, call_id: str | None = "toolu_01", ts: float = 1795123362.2, **fields) -> dict:
    call = {"tool_call_id": call_id} if call_id else {}
    return ev("tool.started", seq, ts, **{"tool": "terminal", "preview": "date +%H:%M", **call, **fields})


def completed(seq: int = 1, call_id: str | None = "toolu_01", ts: float = 1795123362.324, **fields) -> dict:
    call = {"tool_call_id": call_id} if call_id else {}
    return ev("tool.completed", seq, ts, **{"tool": "terminal", "duration": 0, "error": False, "preview": "", **call, **fields})


# approval.request under the gateway's session authority (gateway/session_api_turn.observe_api_controls): the
# shared, generation-fenced prompt, relayed on the run's stream with the run id.
APPROVAL = ev("approval.request", 2, execution_generation=3, command="rm -rf /srv/old", description="delete in root path",
              timeout_s=300, request_id="9d1e7c3b2a6f4e8d", allow_session=False, allow_permanent=False, choices=["once", "deny"])


# ----------------------------------------------------------------------------- normalizer rules
def test_r_tool_start_creates_running_step():
    run = state()

    out = apply_event(run, started(preview="date \n   +%H:%M"))

    assert out == [("step", tool_step())]
    assert run.steps == {"toolu_01": tool_step()} and run.next_seq == 1

    long = apply_event(run, started(seq=1, call_id=None, tool="read_file", preview="x" * 300))  # no tool_call_id
    assert long[0][1]["id"] == "seq-1" and long[0][1]["tool"] == "read_file"
    assert len(long[0][1]["label"]) == 200 and long[0][1]["label"].endswith("…")


def test_r_tool_done_marks_ok_or_error_with_result():
    run = state()
    apply_event(run, started())
    apply_event(run, started(seq=1, call_id="toolu_02", preview="cat missing.txt"))

    ok = apply_event(run, completed(seq=2, preview="17:22", duration=0.5))
    failed = apply_event(run, completed(seq=3, call_id="toolu_02", ts=1795123363.0, error=True, preview="", duration=0.1))

    assert ok == [("step", tool_step(seq=2, status="ok", ended_at=1795123362.324, duration_s=0.5, result="17:22"))]
    assert failed == [("step", tool_step(id="toolu_02", seq=3, label="cat missing.txt", status="error", ended_at=1795123363.0,
                                         duration_s=0.1, result=None))]
    assert [s["status"] for s in run.steps.values()] == ["ok", "error"]

    apply_event(run, started(seq=4, call_id="toolu_03"))
    capped = apply_event(run, completed(seq=5, call_id="toolu_03", preview="y" * 600))[0][1]["result"]
    assert len(capped) == 500 and capped.endswith("…")


def test_tool_preview_json_reads_as_its_output():
    run = state()
    apply_event(run, started())
    apply_event(run, started(seq=1, call_id="toolu_02"))

    whole = apply_event(run, completed(seq=2, preview='{"output": "line 1\\nline 2\\n", "exit_code": 0, "error": null}'))
    # Hermes cuts its previews at 500 chars, which can leave the JSON unclosed: the output still reads as text
    cut_short = apply_event(run, completed(seq=3, call_id="toolu_02", preview='{"output": "a \\"quoted\\" word\\n' + "x" * 470 + "\\"))

    assert whole[0][1]["result"] == "line 1\nline 2"
    assert cut_short[0][1]["result"].startswith('a "quoted" word\nxxx') and cut_short[0][1]["result"].endswith("…")


def test_r_tool_fail_marks_error():
    run = state()
    apply_event(run, started())

    out = apply_event(run, ev("tool.failed", 1, 1795123363.0, tool="terminal", tool_call_id="toolu_01", error="permission denied"))

    assert out == [("step", tool_step(seq=1, status="error", ended_at=1795123363.0, duration_s=0.8, result="permission denied"))]


def test_r_duration_falls_back_to_timestamps_when_zero():
    run = state()
    apply_event(run, started(ts=1795123362.200))
    apply_event(run, started(seq=1, call_id="toolu_02", ts=1795123362.200))
    apply_event(run, started(seq=2, call_id="toolu_03", ts=1795123365.0))

    zero = apply_event(run, completed(seq=3, ts=1795123362.324, duration=0))  # what Hermes sent live for a 0.12 s command
    given = apply_event(run, completed(seq=4, call_id="toolu_02", ts=1795123370.0, duration=2.5))
    skewed = apply_event(run, completed(seq=5, call_id="toolu_03", ts=1795123364.0, duration=0))

    assert zero[0][1]["duration_s"] == 0.124
    assert given[0][1]["duration_s"] == 2.5  # Hermes' own duration wins when it has one
    assert skewed[0][1]["duration_s"] == 0.0  # never negative


def test_r_orphan_done_creates_step_from_completion():
    run = state()

    out = apply_event(run, completed(seq=7, call_id="toolu_09", ts=1795123370.0, preview="done", duration=1.5))

    assert out == [("step", tool_step(id="toolu_09", seq=0, label="", status="ok", started_at=1795123370.0, ended_at=1795123370.0,
                                      duration_s=1.5, result="done"))]
    assert list(run.steps) == ["toolu_09"]


# subagent.start / subagent.complete as the gateway's run stream forwards them (verified in ~/.hermes/hermes-agent:
# api_server_runs._make_run_event_callback copies _SUBAGENT_EVENT_KEYS from tools/delegate_tool_progress._ChildProgressRelay).
def helper_started(seq: int, child: str | None, goal: str, ts: float = 1795123370.0) -> dict:
    ids = {"child_session_id": child} if child else {}
    return ev("subagent.start", seq, ts, preview=goal, goal=goal, task_index=0, task_count=2, subagent_id=f"sa-{seq}",
              depth=1, model="claude-opus-5-5", tool_count=0, **ids)


def helper_done(seq: int, child: str | None, status: str, summary: str, ts: float = 1795123400.0, **fields) -> dict:
    ids = {"child_session_id": child} if child else {}
    payload = {"preview": summary[:160], "status": status, "summary": summary, "duration_seconds": 0, "api_calls": 3, **ids, **fields}
    return ev("subagent.complete", seq, ts, **payload)


def test_r_subagent_start_creates_running_helper():
    run = state()

    out = apply_event(run, helper_started(0, "20261119_172200_ab12cd", "check the\nbuild"))
    unnamed = apply_event(run, helper_started(1, None, "name the game"))  # the child session id can arrive later

    assert out == [("step", {"id": "subagent-20261119_172200_ab12cd", "seq": 0, "kind": "subagent", "tool": "delegate_task",
                             "label": "check the build", "status": "running", "started_at": 1795123370.0, "ended_at": None,
                             "duration_s": None, "result": None})]
    assert unnamed[0][1]["id"] == "subagent-1" and unnamed[0][1]["label"] == "name the game"


def test_r_subagent_done_closes_matching_helper():
    run = state()
    apply_event(run, helper_started(0, "child-a", "check the build", ts=1795123370.0))
    apply_event(run, helper_started(1, "child-b", "name the game", ts=1795123371.0))

    by_id = apply_event(run, helper_done(2, "child-b", "completed", "GHOST//PROTOCOL is free", ts=1795123381.0, duration_seconds=9.5))
    oldest = apply_event(run, helper_done(3, None, "failed", "build broke", ts=1795123390.0))

    assert by_id[0][1] | {"seq": 0} == {"id": "subagent-child-b", "seq": 0, "kind": "subagent", "tool": "delegate_task",
                                        "label": "name the game", "status": "ok", "started_at": 1795123371.0,
                                        "ended_at": 1795123381.0, "duration_s": 9.5, "result": "GHOST//PROTOCOL is free"}
    assert (oldest[0][1]["id"], oldest[0][1]["status"], oldest[0][1]["result"], oldest[0][1]["duration_s"]) == (
        "subagent-child-a", "error", "build broke", 20.0)
    assert apply_event(run, helper_started(4, "child-c", "x"))[0][1]["status"] == "running"
    assert apply_event(run, helper_done(5, "child-c", "success", "ok"))[0][1]["status"] == "ok"


def test_r_note_records_commentary():
    run = state()

    out = apply_event(run, ev("message.interim", 0, 1795123365.5, text="Checking the build first,\nthen the tests.", already_streamed=False))

    assert out == [("step", {"id": "note-0", "seq": 0, "kind": "note", "tool": "", "label": "Checking the build first, then the tests.",
                             "status": "ok", "started_at": 1795123365.5, "ended_at": 1795123365.5, "duration_s": None, "result": None})]
    assert len(apply_event(run, ev("message.interim", 1, text="z" * 400))[0][1]["label"]) == 300


def test_r_approval_waits_and_emits_approval():
    run = state()

    out = apply_event(run, APPROVAL)

    assert out == [("status", {"seq": 0, "status": "waiting_for_approval", "note": None}), ("approval", {"seq": 1, **_approval(APPROVAL)})]
    assert out[1][1]["run_id"] == RUN and out[1][1]["request_id"] == "9d1e7c3b2a6f4e8d" and out[1][1]["execution_generation"] == 3
    assert run.status == "waiting_for_approval" and run.approval == out[1][1]


def test_r_resume_returns_to_running_after_approval():
    run = state()
    apply_event(run, started(seq=0))
    apply_event(run, APPROVAL)

    out = apply_event(run, completed(seq=3))

    assert [name for name, _ in out] == ["status", "step"]
    assert out[0][1] == {"seq": 3, "status": "running", "note": None} and out[1][1]["seq"] == 4
    assert run.status == "running" and run.approval is None

    apply_event(run, ev("approval.request", 4, command="rm -rf build/", choices=["once", "deny"]))
    settled = apply_event(run, ev("approval.settled", 5, request_id="r2", choice="once"))  # a type the Console otherwise ignores
    assert settled == [("status", {"seq": 7, "status": "running", "note": None})]


def test_r_completed_ends_with_reply():
    run = state()
    usage = {"input_tokens": 66000, "output_tokens": 12, "total_tokens": 66012}

    out = apply_event(run, ev("run.completed", 0, 1795123380.0, output="It's 17:22.", usage=usage, interrupted=False, partial=False,
                              completed=True, runtime={"model": "claude-opus-5-5"}))

    assert out == [("done", {"seq": 0, "run_id": RUN, "session_id": CHAT, "status": "completed", "reply": "It's 17:22.", "error": None,
                             "usage": usage})]
    assert (run.status, run.reply, run.usage, run.ended_at) == ("completed", "It's 17:22.", usage, 1795123380.0)

    cut_short = state()
    out = apply_event(cut_short, ev("run.completed", 0, output="Created 1 of", usage=usage, interrupted=True))
    assert (out[0][1]["status"], out[0][1]["reply"]) == ("interrupted", None)  # the contract: no reply unless completed


def test_r_failed_ends_with_error():
    run = state()

    out = apply_event(run, ev("run.failed", 0, 1795123380.0, error="provider overloaded", completed=False, partial=False, interrupted=False))

    assert out == [("done", {"seq": 0, "run_id": RUN, "session_id": CHAT, "status": "failed", "reply": None,
                             "error": "provider overloaded", "usage": None})]
    assert run.error == "provider overloaded" and run.ended_at == 1795123380.0


def test_r_cancelled_ends_cancelled():
    run = state("stopping")

    out = apply_event(run, ev("run.cancelled", 0, 1795123380.0, completed=False, partial=False, interrupted=True))

    assert out == [("done", {"seq": 0, "run_id": RUN, "session_id": CHAT, "status": "cancelled", "reply": None, "error": None, "usage": None})]
    assert run.status == "cancelled"


def test_r_interrupted_ends_interrupted():
    run = state()

    out = apply_event(run, ev("run.interrupted", 0, 1795123380.0, error="Gateway shutdown interrupted the run."))

    assert out == [("done", {"seq": 0, "run_id": RUN, "session_id": CHAT, "status": "interrupted", "reply": None,
                             "error": "Gateway shutdown interrupted the run.", "usage": None})]


def test_r_started_moves_starting_to_running_once():
    run = state("starting")

    assert apply_event(run, ev("run.queued", 0, message="admission_queued")) == [] and run.status == "starting"
    assert apply_event(run, ev("run.started", 1)) == [("status", {"seq": 0, "status": "running", "note": None})]
    assert apply_event(run, ev("run.started", 2)) == []
    assert run.status == "running"

    # Hermes' /v1/runs stream sends no run.started (only its session chat stream does): the first event of the turn starts it.
    fresh = state("starting")
    out = apply_event(fresh, started(seq=0))
    assert [name for name, _ in out] == ["status", "step"] and out[0][1]["status"] == "running" and fresh.status == "running"


def test_r_ignore_drops_deltas_and_unknown_types():
    run = state()

    for raw in (ev("message.delta", 0, delta="It's "), ev("reasoning.available", 1, text="the user wants the time"),
                ev("hermes.something.new", 2, detail="x"), ev("replay.truncated", 3, oldest_retained_seq=10)):
        assert apply_event(run, raw) == []
    assert run.next_seq == 0 and run.steps == {}

    waiting = state("waiting_for_approval", approval={"seq": 0})
    assert apply_event(waiting, {"event": "replay.truncated", "run_id": RUN, "oldest_retained_seq": 10}) == []  # no seq: not news
    assert waiting.status == "waiting_for_approval"


def test_r_dedupe_skips_replayed_hermes_seq():
    run = state()
    apply_event(run, started(seq=0))
    apply_event(run, completed(seq=1))

    assert apply_event(run, started(seq=0)) == [] and apply_event(run, completed(seq=1)) == []  # the replay after a reconnect
    assert run.last_hermes_seq == 1 and run.next_seq == 2
    assert [name for name, _ in apply_event(run, started(seq=2, call_id="toolu_02"))] == ["step"]


def test_r_after_done_ignores_late_events():
    run = state()
    apply_event(run, ev("run.completed", 0, output="Done.", interrupted=False))

    assert apply_event(run, started(seq=1)) == []
    assert apply_event(run, ev("run.failed", 2, error="late")) == []
    assert run.steps == {} and run.status == "completed" and run.next_seq == 1


def test_every_rule_id_has_a_named_test():
    tests = [name for name in dir(sys.modules[__name__]) if name.startswith("test_r_")]
    missing = [rule for rule in RULE_IDS
               if not any(name == f"test_{rule.lower().replace('-', '_')}" or name.startswith(f"test_{rule.lower().replace('-', '_')}_")
                          for name in tests)]
    assert RULE_IDS and not missing, f"rules without a test_r_<id> test: {missing}"


# ----------------------------------------------------------------------------- RunHub
TERMINAL = ("run.completed", "run.failed", "run.cancelled", "run.interrupted")


class ScriptedBridge:
    """A chat bridge with the Runs API, scripted per run. ``streams[run_id]`` lists the run's connections in
    order, each a list of payloads that may end with an exception (the stream dropped); a connection past the
    script yields nothing. ``statuses[run_id]`` answers ``run_status`` in turn, the last answer repeating (a dict,
    or an exception to raise); a run without one is completed."""

    name = "fake-runs"

    def __init__(self) -> None:
        self.started: list[tuple[str, str | None]] = []
        self.streams: dict[str, list[list]] = {}
        self.statuses: dict[str, list] = {}
        self.connects: dict[str, int] = {}
        self.polls: dict[str, int] = {}
        self.stopped: list[str] = []
        self.stop_error: Exception | None = None

    def available(self) -> bool:
        return True

    def chat(self, message: str, session_id: str | None = None) -> dict:
        raise AssertionError("the run hub must use the Runs API")

    def start_run(self, message: str, session_id: str | None = None) -> dict:
        self.started.append((message, session_id))
        n = len(self.started)
        return {"run_id": f"run_{n}", "session_id": session_id or f"console-{n:016x}"}

    def run_events(self, run_id: str):
        self.connects[run_id] = self.connects.get(run_id, 0) + 1
        script = self.streams.get(run_id) or []
        for item in script.pop(0) if script else []:
            if isinstance(item, BaseException):
                raise item
            yield item

    def run_status(self, run_id: str) -> dict:
        self.polls[run_id] = self.polls.get(run_id, 0) + 1
        if self.polls[run_id] > 50:
            raise AssertionError("the hub polls a finished run")
        answers = self.statuses.get(run_id) or [{"status": "completed"}]
        answer = answers.pop(0) if len(answers) > 1 else answers[0]
        if isinstance(answer, BaseException):
            raise answer
        return answer

    def stop_run(self, run_id: str) -> dict:
        if self.stop_error:
            raise self.stop_error
        self.stopped.append(run_id)
        return {"run_id": run_id, "status": "stopping"}


class LiveBridge(ScriptedBridge):
    """Its (one) run's event stream is fed live by the test (``feed``) and ends after a terminal event."""

    def __init__(self) -> None:
        super().__init__()
        self.queue: queue.Queue[dict] = queue.Queue()

    def feed(self, *payloads: dict) -> None:
        for payload in payloads:
            self.queue.put(payload)

    def run_events(self, run_id: str):
        self.connects[run_id] = self.connects.get(run_id, 0) + 1
        while True:
            payload = self.queue.get(timeout=5)
            yield payload
            if payload["event"] in TERMINAL:
                return


class ChatOnlyBridge:
    name = "chat-only"

    def available(self) -> bool:
        return True

    def chat(self, message: str, session_id: str | None = None) -> dict:
        return {"reply": "echo", "session_id": session_id or "s"}


class Starter:
    """An injected thread starter: it keeps each run's consumer loop, and the test runs them (``run_all``) in its
    own thread when it wants."""

    def __init__(self) -> None:
        self.targets: list = []

    def __call__(self, target) -> None:
        self.targets.append(target)

    def run_all(self) -> None:
        while self.targets:
            self.targets.pop(0)()


class Clock:
    def __init__(self, now: float = 1795123360.0) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now


class RecordingEvents:
    """Stands in for ``EventHub``: records ``publish(kind, reason)``."""

    def __init__(self) -> None:
        self.published: list[tuple[str, str]] = []

    def publish(self, kind: str, reason: str = "poll") -> None:
        self.published.append((kind, reason))


def make_hub(bridge: ScriptedBridge | None = None, **options) -> SimpleNamespace:
    """A hub whose consumers run when the test says (``starter.run_all()``), with a fixed clock and no poll sleeps."""
    t = SimpleNamespace(bridge=bridge or ScriptedBridge(), starter=Starter(), events=RecordingEvents(), clock=Clock())
    t.hub = RunHub(t.bridge, t.events, clock=t.clock, start_thread=t.starter, poll_s=0, **options)
    return t


async def next_event(events: AsyncIterator, timeout: float = 2.0):
    return await asyncio.wait_for(anext(events), timeout)


async def drain(events: AsyncIterator, timeout: float = 2.0) -> list:
    async def collect() -> list:
        return [event async for event in events]

    return await asyncio.wait_for(collect(), timeout)


def test_hub_start_returns_starting_run_and_publishes_chat_event():
    t = make_hub()

    run = t.hub.start("what's Nebula Idle doing?", None)

    assert run == {"run_id": "run_1", "session_id": "console-0000000000000001", "status": "starting", "active": True,
                   "message": "what's Nebula Idle doing?", "started_at": 1795123360.0, "ended_at": None, "current": None,
                   "step_count": 0, "error": None}
    assert t.bridge.started == [("what's Nebula Idle doing?", None)]
    assert t.events.published == [("chat", "run")]
    assert len(t.starter.targets) == 1  # its consumer, started once
    assert t.hub.detail("run_1") == {**run, "steps": [], "reply": None, "approval": None, "last_seq": -1}
    assert len(t.hub.start("x" * 300, None)["message"]) == 200


def test_hub_rejects_second_run_on_same_session():
    t = make_hub()
    first = t.hub.start("one", CHAT)

    with pytest.raises(ChatBusy) as busy:
        t.hub.start("two", CHAT)

    assert busy.value.run_id == first["run_id"]
    assert t.bridge.started == [("one", CHAT)]  # the second turn never reached the gateway
    assert t.hub.active_run_for(CHAT) == first["run_id"]
    assert t.hub.start("elsewhere", "console-0000000000000abc")["status"] == "starting"

    t.bridge.streams[first["run_id"]] = [[ev("run.completed", 0, output="Done.")]]
    t.starter.run_all()
    assert t.hub.active_run_for(CHAT) is None
    assert t.hub.start("three", CHAT)["run_id"] == "run_3"


def test_hub_raises_runs_unsupported_without_start_run():
    events = RecordingEvents()
    hub = RunHub(ChatOnlyBridge(), events, start_thread=Starter())

    with pytest.raises(RunsUnsupported):
        hub.start("hi", None)

    assert hub.list(active_only=False) == [] and events.published == []


async def test_hub_replays_full_history_to_late_subscriber():
    """Review focus 1: a reload mid-run re-attaches and gets every step so far, then the live ones."""
    bridge = LiveBridge()
    hub = RunHub(bridge, RecordingEvents(), poll_s=0)  # the default starter: the consumer runs in its own thread
    run_id = hub.start("check the build", CHAT)["run_id"]
    bridge.feed(started(seq=0), completed(seq=1, preview="17:22"))
    early = hub.subscribe(run_id)
    so_far = [await next_event(early) for _ in range(3)]

    late = hub.subscribe(run_id)  # the reload
    replayed = [await next_event(late) for _ in range(3)]
    bridge.feed(started(seq=2, call_id="toolu_02", tool="read_file", preview="docs/TODO.md"), ev("run.completed", 3, output="Clean."))
    rest_late, rest_early = await drain(late), await drain(early)

    assert [name for name, _ in so_far] == ["status", "step", "step"] and replayed == so_far
    assert [name for name, _ in rest_late] == ["step", "done"] and rest_early == rest_late
    assert [data["seq"] for _, data in so_far + rest_late] == [0, 1, 2, 3, 4]
    assert rest_late[-1][1]["reply"] == "Clean."


async def test_two_subscribers_get_identical_sequences():
    bridge = LiveBridge()
    hub = RunHub(bridge, RecordingEvents(), poll_s=0)
    run_id = hub.start("go", CHAT)["run_id"]
    first, second = asyncio.create_task(drain(hub.subscribe(run_id))), asyncio.create_task(drain(hub.subscribe(run_id)))
    await asyncio.sleep(0.01)

    bridge.feed(started(seq=0), ev("message.interim", 1, text="checking"), completed(seq=2), {**APPROVAL, "seq": 3},
                completed(seq=4, call_id="toolu_02"), ev("run.completed", 5, output="ok"))
    a, b = await asyncio.wait_for(asyncio.gather(first, second), 3)

    assert a == b
    assert [data["seq"] for _, data in a] == list(range(len(a))) and len(a) == 9
    assert [name for name, _ in a] == ["status", "step", "step", "step", "status", "approval", "status", "step", "done"]


async def test_after_skips_seen_events():
    t = make_hub()
    run_id = t.hub.start("go", CHAT)["run_id"]
    t.bridge.streams[run_id] = [[started(seq=0), completed(seq=1), ev("run.completed", 2, output="ok")]]
    t.starter.run_all()

    seen = await drain(t.hub.subscribe(run_id, after=1))

    assert [(name, data["seq"]) for name, data in seen] == [("step", 2), ("done", 3)]
    assert await drain(t.hub.subscribe(run_id, after=3)) == []  # nothing new: it ends at once
    assert [data["seq"] for _, data in await drain(t.hub.subscribe(run_id))] == [0, 1, 2, 3]


async def test_reconnect_dedupes_hermes_seq():
    """Review focus 2: the gateway stream drops mid-run; Hermes replays the run on each reconnect."""
    t = make_hub()
    run_id = t.hub.start("go", CHAT)["run_id"]
    t.bridge.streams[run_id] = [
        [started(seq=0), BridgeUnavailable("orchestrator unreachable at http://127.0.0.1:8643: connection reset")],
        [started(seq=0), completed(seq=1), started(seq=2, call_id="toolu_02")],  # ends without a terminal event
        [started(seq=0), completed(seq=1), started(seq=2, call_id="toolu_02"), completed(seq=3, call_id="toolu_02"),
         ev("run.completed", 4, output="Done.")],
    ]

    t.starter.run_all()

    events = await drain(t.hub.subscribe(run_id))
    assert t.bridge.connects[run_id] == 3 and t.bridge.polls == {}
    assert [(name, data.get("id")) for name, data in events] == [
        ("status", None), ("step", "toolu_01"), ("step", "toolu_01"), ("step", "toolu_02"), ("step", "toolu_02"), ("done", None)]
    assert [data["seq"] for _, data in events] == [0, 1, 2, 3, 4, 5]
    detail = t.hub.detail(run_id)
    assert [s["status"] for s in detail["steps"]] == ["ok", "ok"] and detail["reply"] == "Done." and detail["last_seq"] == 5


def test_stream_loss_falls_back_to_status_poll():
    t = make_hub()
    run_id = t.hub.start("go", CHAT)["run_id"]
    lost = BridgeUnavailable("orchestrator unreachable at http://127.0.0.1:8643: timed out")
    t.bridge.streams[run_id] = [[started(seq=0), lost], [lost], [lost], [lost]]  # the first connection and 3 reconnects
    usage = {"input_tokens": 66000, "output_tokens": 12, "total_tokens": 66012}
    t.bridge.statuses[run_id] = [{"status": "running"}, {"status": "running"},
                                 {"status": "completed", "output": "Done.", "usage": usage, "session_id": CHAT}]
    t.clock.now = 1795123500.0

    t.starter.run_all()

    assert t.bridge.connects[run_id] == 4 and t.bridge.polls[run_id] == 3
    detail = t.hub.detail(run_id)
    assert (detail["status"], detail["reply"], detail["ended_at"], detail["active"]) == ("completed", "Done.", 1795123500.0, False)
    assert t.events.published == [("chat", "run")] * 3  # started, running, ended

    failed = t.hub.start("again", CHAT)["run_id"]
    t.bridge.streams[failed] = [[lost]] * 4
    t.bridge.statuses[failed] = [{"status": "failed", "error": "provider overloaded"}]
    t.starter.run_all()
    assert (t.hub.detail(failed)["status"], t.hub.detail(failed)["error"]) == ("failed", "provider overloaded")


def test_unknown_run_after_loss_is_lost():
    t = make_hub()
    run_id = t.hub.start("go", CHAT)["run_id"]
    t.bridge.streams[run_id] = [[started(seq=0), RunRefused(404, f"Run not found: {run_id}")]]
    t.bridge.statuses[run_id] = [RunRefused(404, f"Run not found: {run_id}")]

    t.starter.run_all()

    detail = t.hub.detail(run_id)
    assert (detail["status"], detail["active"]) == ("lost", False) and detail["error"]
    assert t.bridge.connects[run_id] == 1  # a stream Hermes no longer has is not retried: its status decides
    assert t.hub.active_run_for(CHAT) is None


def test_poll_gives_up_when_the_gateway_stays_unreachable():
    t = make_hub()
    run_id = t.hub.start("go", CHAT)["run_id"]
    down = BridgeUnavailable("orchestrator unreachable at http://127.0.0.1:8643: connection refused")
    t.bridge.streams[run_id] = [[down]] * 4
    t.bridge.statuses[run_id] = [down]

    t.starter.run_all()

    assert t.hub.detail(run_id)["status"] == "lost" and t.bridge.polls[run_id] == 30


def test_stop_calls_bridge_and_rejects_finished_run():
    t = make_hub()
    run_id = t.hub.start("go", CHAT)["run_id"]

    assert t.hub.stop(run_id) == {"run_id": run_id, "status": "stopping"}

    assert t.bridge.stopped == [run_id]
    assert t.hub.detail(run_id)["status"] == "stopping" and t.hub.detail(run_id)["last_seq"] == 0
    assert t.events.published == [("chat", "run")] * 2
    t.bridge.streams[run_id] = [[started(seq=0), ev("run.cancelled", 1)]]
    t.starter.run_all()
    assert t.hub.detail(run_id)["status"] == "cancelled"  # a stopping run stays stopping until Hermes ends it
    with pytest.raises(RunFinished):
        t.hub.stop(run_id)
    with pytest.raises(KeyError):
        t.hub.stop("run_nope")
    assert t.bridge.stopped == [run_id]

    other = t.hub.start("again", CHAT)["run_id"]
    t.bridge.stop_error = RunRefused(502, "Bad gateway")
    with pytest.raises(RunRefused):
        t.hub.stop(other)
    assert t.hub.detail(other)["status"] == "starting"  # a refused stop changes nothing


def test_retention_drops_runs_older_than_two_hours_and_keeps_newest_100():
    t = make_hub()  # the contract's defaults: 2 h, newest 100
    old = t.hub.start("old", None)["run_id"]
    t.bridge.streams[old] = [[ev("run.completed", 0, ts=t.clock.now, output="ok")]]
    t.starter.run_all()
    ended = t.hub.detail(old)["ended_at"]

    t.clock.now = ended + 7200
    assert old in [r["run_id"] for r in t.hub.list(active_only=False)]
    t.clock.now = ended + 7201
    assert old not in [r["run_id"] for r in t.hub.list(active_only=False)]

    working = t.hub.start("still working", "console-00000000000000ff")["run_id"]
    t.starter.targets.clear()  # its consumer never runs: it stays active, and it is the oldest run left
    finished = []
    for n in range(101):
        t.clock.now += 1
        run_id = t.hub.start(f"turn {n}", None)["run_id"]
        t.bridge.streams[run_id] = [[ev("run.completed", 0, ts=t.clock.now, output="ok")]]
        finished.append(run_id)
    t.starter.run_all()

    ids = [r["run_id"] for r in t.hub.list(active_only=False)]
    assert len(ids) == 100
    assert ids[0] == finished[-1] and ids[-1] == working  # newest first; an active run is never dropped
    assert finished[0] not in ids and finished[1] not in ids and finished[2] in ids
    assert [r["run_id"] for r in t.hub.list(active_only=True)] == [working]


def test_summary_current_is_newest_running_step():
    run = state()
    assert summarize(run)["current"] is None
    apply_event(run, started(seq=0))
    apply_event(run, started(seq=1, call_id="toolu_02", tool="read_file", preview="docs/TODO.md"))

    assert summarize(run)["current"] == "read_file: docs/TODO.md"
    assert summarize(run)["step_count"] == 2
    apply_event(run, completed(seq=2, call_id="toolu_02"))
    assert summarize(run)["current"] == "terminal: date +%H:%M"
    apply_event(run, started(seq=3, call_id="toolu_03", preview="x" * 200))
    assert len(summarize(run)["current"]) == 160 and summarize(run)["current"].endswith("…")
    apply_event(run, started(seq=4, call_id="toolu_04", tool="todo", preview=""))
    assert summarize(run)["current"] == "todo"
    apply_event(run, ev("run.cancelled", 5))
    assert summarize(run)["current"] is None  # a finished run works on nothing


def test_hub_lists_runs_newest_first_and_filters_active():
    t = make_hub()
    first = t.hub.start("one", "console-0000000000000aaa")["run_id"]
    t.clock.now += 5
    second = t.hub.start("two", "console-0000000000000bbb")["run_id"]
    t.bridge.streams[first] = [[ev("run.completed", 0, output="ok")]]
    t.starter.targets.pop(1)  # the second one keeps working
    t.starter.run_all()

    assert [r["run_id"] for r in t.hub.list(active_only=False)] == [second, first]
    assert [r["run_id"] for r in t.hub.list(active_only=True)] == [second]
    assert t.hub.detail("run_nope") is None
