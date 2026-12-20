"""Event hub + Herdr listener thread, orchestrator bridge loader, /proc process lister."""

from __future__ import annotations

import os
import threading
import time

import pytest

from heartbeat_console import procs
from heartbeat_console.events import EventHub, HerdrListener
from heartbeat_console.orchestrator import NullBridge, load_bridge
from heartbeat_console.sources.herdr import HerdrUnavailable


class RecordingHub(EventHub):
    def __init__(self):
        super().__init__(poll_interval=0.01)
        self.published: list[tuple[str, str]] = []
        self.got = threading.Event()

    def publish(self, kind: str, reason: str = "poll") -> None:  # noqa: D401
        self.published.append((kind, reason))
        self.got.set()


def test_herdr_listener_publishes_agents_refresh_per_event_and_board_for_workspace_events():
    hub = RecordingHub()
    calls = {"n": 0}

    def subscribe():
        calls["n"] += 1
        yield {"event": "pane_agent_status_changed", "data": {}}
        yield {"event": "workspace_created", "data": {}}
        raise HerdrUnavailable("gone")

    listener = HerdrListener(hub, subscribe, retry_s=0.05)
    listener.start()
    assert hub.got.wait(2.0)
    deadline = time.monotonic() + 2.0
    while calls["n"] < 2 and time.monotonic() < deadline:
        time.sleep(0.02)
    listener.stop()
    assert calls["n"] >= 2  # reconnected after the failure
    assert hub.published[:3] == [("agents", "herdr"), ("agents", "herdr"), ("board", "herdr")]


def test_herdr_listener_survives_unavailable_server_and_stops_cleanly():
    hub = RecordingHub()

    def subscribe():
        raise HerdrUnavailable("socket not found")
        yield  # pragma: no cover

    listener = HerdrListener(hub, subscribe, retry_s=0.02)
    listener.start()
    time.sleep(0.1)
    listener.stop()
    listener._thread.join(timeout=2.0)
    assert not listener._thread.is_alive()
    assert hub.published == []


def test_load_bridge_falls_back_to_null_bridge_for_bad_specs():
    assert isinstance(load_bridge(None), NullBridge)
    assert isinstance(load_bridge("nonsense"), NullBridge)
    assert isinstance(load_bridge("no.such.module:Thing"), NullBridge)
    assert isinstance(load_bridge("heartbeat_console.orchestrator:BridgeUnavailable"), NullBridge)  # not a bridge
    assert isinstance(load_bridge("heartbeat_console.orchestrator:NullBridge"), NullBridge)


def test_list_processes_finds_current_python_process_with_cwd():
    me = os.getpid()
    found = [p for p in procs.list_processes(None) if p["pid"] == me]
    assert len(found) == 1
    assert found[0]["cwd"] == os.getcwd()
    assert "python" in found[0]["name"].lower() or "pytest" in found[0]["cmdline"]


def test_list_processes_filters_by_name():
    assert procs.list_processes(["definitely-not-a-real-process-name"]) == []
    named = procs.list_processes(["python", "python3", "python3.14"])
    assert any(p["pid"] == os.getpid() for p in named)


@pytest.mark.parametrize("names", [None, ["python3"]])
def test_list_processes_never_raises(names):
    assert isinstance(procs.list_processes(names), list)
