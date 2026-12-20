"""Herdr socket client + source, tested against recorded responses and a fake Unix socket server."""

from __future__ import annotations

import json
import os
import socket
import socketserver
import threading
from pathlib import Path

import pytest

from heartbeat_console.sources import herdr as hd

FIXTURE = json.loads((Path(__file__).parent / "fixtures" / "herdr" / "responses.json").read_text())
HC_FIXTURE = json.loads((Path(__file__).parent / "fixtures" / "herdr" / "hc_responses.json").read_text())


class HcReplayTransport:
    """Replays recorded herdr-core (hc) JSON-RPC responses keyed by method (+ terminal for reads)."""

    def __init__(self, down: bool = False):
        self.down = down
        self.calls: list[dict] = []

    def __call__(self, request: dict) -> dict:
        if self.down:
            raise hd.HerdrUnavailable("hc socket not found: /nope/default.sock")
        self.calls.append(request)
        method, params = request["method"], request.get("params", {})
        if method == "server.status":
            key = "server_status"
        elif method == "terminal.list":
            key = "terminal_list_all"
        elif method == "terminal.read":
            key = {"t4": "terminal_read_t4", "t2": "terminal_read_t2"}.get(params.get("terminal"), "error_not_found")
        elif method == "terminal.get":
            match = next((t for t in HC_FIXTURE["terminal_list_all"]["result"]["terminals"] if t["address"] == params.get("terminal")), None)
            if match is None:
                key = "error_not_found"
            else:
                return {"id": request["id"], "jsonrpc": "2.0", "result": json.loads(json.dumps(match))}
        else:
            return {"id": request["id"], "jsonrpc": "2.0", "error": {"code": -32601, "message": "unknown method", "data": {"kind": "method_not_found"}}}
        response = json.loads(json.dumps(HC_FIXTURE[key]))
        response["id"] = request["id"]
        return response


def _dual(hc_down: bool = False, legacy_key: str = "agent_list_two_agents", legacy_down: bool = False) -> hd.HerdrSource:
    legacy = hd.HerdrClient(socket_path="/nope/herdr.sock") if legacy_down else hd.HerdrClient(transport=ReplayTransport(agents_key=legacy_key))
    return hd.HerdrSource(client=legacy, hc=hd.HcClient(transport=HcReplayTransport(down=hc_down)))


def test_resolve_hc_socket_path_honours_env_then_session_then_runtime_dir():
    assert hd.resolve_hc_socket_path({"HC_SOCKET_PATH": "/x/core.sock"}) == Path("/x/core.sock")
    assert hd.resolve_hc_socket_path({"HC_SESSION": "work", "XDG_RUNTIME_DIR": "/run/user/7"}) == Path("/run/user/7/herdr-core/work.sock")
    assert hd.resolve_hc_socket_path({"XDG_RUNTIME_DIR": "/run/user/7"}) == Path("/run/user/7/herdr-core/default.sock")


def test_hc_client_call_unwraps_jsonrpc_results_and_errors():
    client = hd.HcClient(transport=HcReplayTransport())
    status = client.call("server.status")
    assert status["version"] == "0.1.18" and status["live"] == 4
    with pytest.raises(hd.HerdrError) as exc:
        client.call("terminal.get", {"terminal": "t999"})
    assert exc.value.code == "not_found" and 't999' in exc.value.message


def test_hc_terminals_map_to_contract_rows_with_additive_fields():
    src = _dual(legacy_key="agent_list_empty")
    payload = src.agents()
    assert payload["available"] is True and payload["error"] is None
    assert payload["backend"] == "hc"
    rows = {a["id"]: a for a in payload["agents"] if a["backend"] == "hc"}
    # live terminals first (most recent activity first), finished ones last
    assert [a["id"] for a in payload["agents"] if a["backend"] == "hc"] == ["t7", "t4", "t2", "t6"]
    t4 = rows["t4"]
    assert t4["name"] == "hermes-bag / improvement-plan"  # hc name is null → the herdr-app `where` label
    assert t4["program"] == "hermes" and t4["kind"] == "hermes"  # launched as bash, hermes is the foreground program
    assert t4["role"] == "agent"
    assert t4["status"] is None and t4["state"] == "unknown"  # hermes reports no OSC 7501 status: never guessed
    assert t4["lifecycle"] == "live"
    assert t4["where"] == "hermes-bag / improvement-plan" and t4["workspace"] == "hermes-bag" and t4["tab"] == "improvement-plan"
    assert t4["pane"] == "t4" and t4["cwd"] == "/home/fakeuser/Projects/hermes-bag"
    assert t4["parent"] is None and t4["children"] == ["t6", "t7"]
    assert t4["started_at"] == hd.util.epoch_to_iso(1794007692861 / 1000)
    assert t4["last_active_at"] == t4["started_at"]
    # screen tail: decorative box-drawing rules are dropped, so the prompt + status bar remain
    assert t4["last_output"] == ["❯ Ask anything, or type / for commands…", t4["last_output"][1]]
    assert t4["last_output"][1].startswith(" ☤ claude-fable-5-1")
    t6 = rows["t6"]
    assert t6["name"] == "review" and t6["kind"] == "claude" and t6["program"] == "claude"  # no foreground: argv[0]
    assert t6["status"] == "done" and t6["state"] == "done" and t6["lifecycle"] == "finished"
    assert t6["parent"] == "t4" and t6["children"] == []
    assert t6["last_active_at"] == hd.util.epoch_to_iso(1794008400000 / 1000)  # finished_ms wins over status_ms
    assert t6["last_output"] == []  # terminal.read not_found → []
    t7 = rows["t7"]
    assert t7["status"] == "blocked" and t7["state"] == "blocked" and t7["role"] == "agent" and t7["where"] is None
    assert t7["workspace"] == "" and t7["cwd"] == "/home/fakeuser/Projects/heartbeat-console/frontend"


def _hc_with_terminals(mutate) -> hd.HerdrSource:
    """Dual source whose hc ``terminal.list`` replays the fixture after ``mutate(terminals)``."""
    listing = json.loads(json.dumps(HC_FIXTURE["terminal_list_all"]))
    mutate(listing["result"]["terminals"])

    class Transport(HcReplayTransport):
        def __call__(self, request: dict) -> dict:
            if request["method"] == "terminal.list":
                self.calls.append(request)
                return {**json.loads(json.dumps(listing)), "id": request["id"]}
            return super().__call__(request)

    legacy = hd.HerdrClient(transport=ReplayTransport(agents_key="agent_list_two_agents"))
    return hd.HerdrSource(client=legacy, hc=hd.HcClient(transport=Transport()))


def test_hc_0_1_19_status_objects_map_to_their_state():
    # herdr-core 0.1.19 reports a terminal's OSC 7501 status as an object
    # ({"app", "msg", "state"}); 0.1.18 sent the bare state string. The set lookup
    # raised TypeError on the dict, and /api/agents answered 500 for every source.
    def to_objects(terminals):
        for t in terminals:
            if isinstance(t.get("status"), str):
                t["status"] = {"app": "claude", "msg": "Reviewing the diff", "state": t["status"]}

    payload = _hc_with_terminals(to_objects).agents()
    assert payload["backends"]["hc"] == {"available": True, "error": None}
    rows = {a["id"]: a for a in payload["agents"] if a["backend"] == "hc"}
    assert rows["t6"]["status"] == "done" and rows["t6"]["state"] == "done"
    assert rows["t7"]["status"] == "blocked" and rows["t7"]["state"] == "blocked" and rows["t7"]["role"] == "agent"
    assert rows["t4"]["status"] is None and rows["t4"]["state"] == "unknown"


def test_hc_status_object_with_an_unknown_state_is_not_guessed():
    row = hd.HerdrSource._map_terminal({"address": "t9", "argv": ["bash"], "status": {"app": "x", "state": "thinking"}})
    assert row["status"] is None and row["state"] == "unknown"


def test_hc_status_object_message_becomes_the_row_activity():
    # 0.1.19's status object carries what the agent says it is doing; 0.1.18's bare string did not.
    row = hd.HerdrSource._map_terminal(
        {"address": "t9", "argv": ["hermes"], "status": {"app": "hermes", "msg": "  Running the test suite \n", "state": "working"}}
    )
    assert row["activity"] == "Running the test suite" and row["state"] == "working"
    assert hd.HerdrSource._map_terminal({"address": "t9", "status": "working"})["activity"] is None
    assert hd.HerdrSource._map_terminal({"address": "t9", "status": {"state": "idle", "msg": "  "}})["activity"] is None
    assert hd.HerdrSource._map_terminal({"address": "t9", "status": {"state": "idle", "msg": 42}})["activity"] is None


def test_hc_blocked_status_kind_becomes_the_row_blocked_kind():
    # hc keeps the OSC 7501 `kind` (permission / question / auth) of a blocked report; the
    # Console offers approval buttons only for a permission block.
    row = hd.HerdrSource._map_terminal(
        {"address": "t9", "argv": ["hermes"], "status": {"app": "hermes", "kind": "permission", "msg": "recursive delete: rm -rf build", "state": "blocked"}}
    )
    assert row["blocked_kind"] == "permission" and row["state"] == "blocked"
    assert hd.HerdrSource._map_terminal({"address": "t9", "status": {"state": "blocked", "kind": "question"}})["blocked_kind"] == "question"


def test_hc_blocked_kind_is_null_unless_a_blocked_report_names_one():
    def kind_of(status):
        return hd.HerdrSource._map_terminal({"address": "t9", "argv": ["hermes"], "status": status})["blocked_kind"]

    assert kind_of({"state": "blocked", "kind": None}) is None
    assert kind_of({"state": "blocked"}) is None
    assert kind_of({"state": "blocked", "kind": "  "}) is None
    assert kind_of({"state": "blocked", "kind": 7}) is None
    assert kind_of("blocked") is None  # hc 0.1.18's bare string carries no kind
    assert kind_of({"state": "working", "kind": "permission"}) is None  # a kind only means something while blocked
    assert kind_of(None) is None


def test_hc_rows_and_detail_carry_blocked_kind():
    def blocked_on_permission(terminals):
        for t in terminals:
            if t["address"] == "t7":
                t["status"] = {"app": "codex", "kind": "permission", "msg": "Allow edit to app.py?", "state": "blocked"}

    src = _hc_with_terminals(blocked_on_permission)
    rows = {a["id"]: a for a in src.agents()["agents"]}
    assert rows["t7"]["blocked_kind"] == "permission" and rows["t7"]["activity"] == "Allow edit to app.py?"
    assert rows["t4"]["blocked_kind"] is None
    detail = src.agent("t7")
    assert detail is not None and detail["blocked_kind"] == "permission"


def test_an_hc_listing_the_source_cannot_map_marks_hc_unavailable_and_keeps_legacy_rows():
    # The next hc schema change must cost the hc rows, not every agent in the Console.
    def parent_as_object(terminals):
        for t in terminals:
            if t.get("parent"):
                t["parent"] = {"address": t["parent"]}

    payload = _hc_with_terminals(parent_as_object).agents()
    assert payload["backends"]["hc"]["available"] is False
    assert payload["backends"]["hc"]["error"].startswith("hc response not understood")
    assert payload["backends"]["legacy"] == {"available": True, "error": None}
    assert payload["agents"] and all(a["backend"] == "legacy" for a in payload["agents"])


def test_hc_rows_come_before_legacy_rows_and_both_backends_are_reported():
    payload = _dual().agents()
    assert payload["backend"] == "hc"
    assert payload["backends"] == {"hc": {"available": True, "error": None}, "legacy": {"available": True, "error": None}}
    assert [(a["id"], a["backend"]) for a in payload["agents"]] == [
        ("t7", "hc"), ("t4", "hc"), ("t2", "hc"), ("t6", "hc"),
        ("w3:p1", "legacy"), ("w3:p2", "legacy"), ("w2:p1", "legacy"), ("w3:p4", "legacy"),
    ]
    assert [a["id"] for a in _dual().agents(limit=5)["agents"]] == ["t7", "t4", "t2", "t6", "w3:p1"]


def test_legacy_backend_is_the_fallback_when_hc_is_down():
    payload = _dual(hc_down=True).agents()
    assert payload["available"] is True and payload["error"] is None
    assert payload["backend"] == "legacy"
    assert payload["backends"]["hc"] == {"available": False, "error": "hc socket not found: /nope/default.sock"}
    assert [a["id"] for a in payload["agents"]] == ["w3:p1", "w3:p2", "w2:p1", "w3:p4"]
    assert all(a["backend"] == "legacy" for a in payload["agents"])


def test_both_backends_down_is_unavailable_with_both_errors():
    payload = _dual(hc_down=True, legacy_down=True).agents()
    assert payload["available"] is False and payload["agents"] == [] and payload["backend"] is None
    assert "hc:" in payload["error"] and "legacy:" in payload["error"]
    assert payload["backends"]["legacy"]["available"] is False


def test_hc_agent_detail_uses_the_screen_as_transcript_tail():
    src = _dual()
    detail = src.agent("t4")
    assert detail is not None and detail["backend"] == "hc" and detail["program"] == "hermes"
    assert detail["children"] == ["t6", "t7"]
    assert [m["role"] for m in detail["transcript_tail"]] == ["system"] * 5  # 6 screen lines minus 1 pure box-drawing rule
    assert all("─" * 20 not in m["text"] or any(c.isalnum() for c in m["text"]) for m in detail["transcript_tail"])
    assert detail["transcript_tail"][-1]["text"].startswith(" ☤ claude-fable-5-1")
    assert detail["last_output"] == [m["text"] for m in detail["transcript_tail"][-2:]]
    assert src.agent("w3:p1")["backend"] == "legacy"  # legacy ids still resolve
    assert src.agent("t999") is None


def test_available_when_either_backend_answers():
    assert _dual().available() is True
    assert _dual(hc_down=True).available() is True
    assert _dual(legacy_down=True).available() is True
    assert _dual(hc_down=True, legacy_down=True).available() is False


class ReplayTransport:
    """Replays recorded responses keyed by method (and optional pane id)."""

    def __init__(self, agents_key: str = "agent_list_two_agents"):
        self.agents_key = agents_key
        self.calls: list[dict] = []

    def __call__(self, request: dict) -> dict:
        self.calls.append(request)
        method, params = request["method"], request.get("params", {})
        key = {
            "ping": "ping",
            "workspace.list": "workspace_list",
            "tab.list": "tab_list",
            "pane.list": "pane_list",
            "agent.list": self.agents_key,
        }.get(method)
        if method == "pane.read":
            key = "pane_read_w3p1" if params.get("pane_id") == "w3:p1" else ("pane_read" if params.get("pane_id") == "w2:p1" else "error_not_found")
        if key is None:
            key = "error_bad_method"
        response = json.loads(json.dumps(FIXTURE[key]))
        response["id"] = request["id"]
        return response


def test_resolve_socket_path_honours_env_then_session_then_default(tmp_path: Path):
    cfg = tmp_path / "herdr"
    assert hd.resolve_socket_path({"HERDR_SOCKET_PATH": "/x/y.sock"}, cfg) == Path("/x/y.sock")
    assert hd.resolve_socket_path({"HERDR_SESSION": "work"}, cfg) == cfg / "sessions" / "work" / "herdr.sock"
    assert hd.resolve_socket_path({}, cfg) == cfg / "herdr.sock"


def test_client_call_returns_result_and_raises_structured_errors():
    client = hd.HerdrClient(transport=ReplayTransport())
    pong = client.call("ping")
    assert pong["type"] == "pong" and pong["version"] == "0.9.5"
    with pytest.raises(hd.HerdrError) as exc:
        client.call("pane.read", {"pane_id": "w99:p99", "source": "recent"})
    assert exc.value.code == "pane_not_found"
    with pytest.raises(hd.HerdrError) as exc2:
        client.call("nope.method")
    assert exc2.value.code == "invalid_request"


def test_source_maps_agents_to_contract_shape():
    transport = ReplayTransport()
    src = hd.HerdrSource(client=hd.HerdrClient(transport=transport))
    payload = src.agents()
    assert payload["available"] is True and payload["error"] is None
    # detected agents first, then the remaining panes (w3:p1 is both: the agent row wins)
    assert [a["id"] for a in payload["agents"]] == ["w3:p1", "w3:p2", "w2:p1", "w3:p4"]
    assert [a["role"] for a in payload["agents"]] == ["agent", "agent", "pane", "pane"]
    first = dict(payload["agents"][0])
    assert first.pop("started_at") and first.pop("last_active_at")  # additive, process-local timestamps
    assert first == {
        "id": "w3:p1",
        "name": "reviewer",
        "kind": "claude",
        "state": "working",
        "workspace": "console",
        "tab": "1",
        "pane": "w3:p1",
        "cwd": "/home/fakeuser/Projects/heartbeat-console",
        "last_output": ["$ uv run pytest -q", "....", "4 passed in 0.12s"],
        "role": "agent",
        "backend": "legacy",
    }
    second = payload["agents"][1]
    assert second["name"] == "Codex" and second["kind"] == "codex" and second["state"] == "blocked"
    assert second["last_output"] == []  # pane.read not_found degrades to empty
    assert second["cwd"] == "/home/fakeuser/Projects/heartbeat-console/frontend"


def test_source_with_no_detected_agents_still_surfaces_every_pane():
    src = hd.HerdrSource(client=hd.HerdrClient(transport=ReplayTransport(agents_key="agent_list_empty")))
    payload = src.agents()
    assert payload["available"] is True and payload["error"] is None
    assert src.available() is True
    rows = {a["id"]: a for a in payload["agents"]}
    assert list(rows) == ["w2:p1", "w3:p1", "w3:p4"]
    assert all(a["role"] == "pane" for a in rows.values())
    shell = dict(rows["w3:p1"])
    shell.pop("started_at"), shell.pop("last_active_at")
    assert shell == {
        "id": "w3:p1",
        "name": "fakeuser@Beacon:~/Projects/heartbeat-console",  # terminal title: no agent name exists
        "kind": "shell",
        "state": "unknown",
        "workspace": "console",
        "tab": "1",
        "pane": "w3:p1",
        "cwd": "/home/fakeuser/Projects/heartbeat-console",
        "last_output": ["....", "4 passed in 0.12s"],  # panes keep the last 2 non-empty lines
        "role": "pane",
        "backend": "legacy",
    }
    assert rows["w2:p1"]["workspace"] == "~" and rows["w2:p1"]["last_output"] == ["~ ❯"]
    # a pane Herdr already detected an agent in (but has not listed under agent.list) keeps its fields
    assert rows["w3:p4"]["kind"] == "hermes" and rows["w3:p4"]["state"] == "idle" and rows["w3:p4"]["name"] == "hermes"


def test_agents_limit_caps_agents_and_panes_together():
    src = hd.HerdrSource(client=hd.HerdrClient(transport=ReplayTransport()))
    assert [a["id"] for a in src.agents(limit=3)["agents"]] == ["w3:p1", "w3:p2", "w2:p1"]
    assert [a["id"] for a in src.agents(limit=1)["agents"]] == ["w3:p1"]


def test_pane_rows_are_dropped_when_pane_list_fails_but_agents_remain():
    base = ReplayTransport()

    def transport(request):
        if request["method"] == "pane.list":
            return {"id": request["id"], "error": {"code": "invalid_request", "message": "nope"}}
        return base(request)

    payload = hd.HerdrSource(client=hd.HerdrClient(transport=transport)).agents()
    assert payload["available"] is True
    assert [a["id"] for a in payload["agents"]] == ["w3:p1", "w3:p2"]


def test_agent_detail_works_for_a_pane_without_a_detected_agent():
    src = hd.HerdrSource(client=hd.HerdrClient(transport=ReplayTransport()))
    detail = src.agent("w2:p1")
    assert detail is not None
    assert detail["role"] == "pane" and detail["kind"] == "shell" and detail["state"] == "unknown"
    assert detail["last_output"] == ["~ ❯"]
    assert [m["text"] for m in detail["transcript_tail"]] == ["~ ❯"]
    detected = src.agent("w3:p1")
    assert detected is not None and detected["role"] == "agent"  # the detected agent still wins for shared pane ids


def test_agents_get_process_local_started_and_last_active_timestamps():
    clock = [1000.0]
    transport = ReplayTransport()
    src = hd.HerdrSource(client=hd.HerdrClient(transport=transport), now=lambda: clock[0])
    first = {a["id"]: a for a in src.agents()["agents"]}
    assert first["w3:p1"]["started_at"] == first["w3:p1"]["last_active_at"]
    assert first["w3:p1"]["started_at"] == hd.util.epoch_to_iso(1000.0)
    clock[0] = 1060.0
    second = {a["id"]: a for a in src.agents()["agents"]}
    assert second["w3:p1"]["started_at"] == first["w3:p1"]["started_at"]
    assert second["w3:p1"]["last_active_at"] == first["w3:p1"]["last_active_at"]  # revision unchanged
    # bump the revision of w3:p1 -> last_active_at moves, started_at stays
    FIXTURE["agent_list_two_agents"]["result"]["agents"][0]["revision"] += 1
    try:
        clock[0] = 1120.0
        third = {a["id"]: a for a in src.agents()["agents"]}
    finally:
        FIXTURE["agent_list_two_agents"]["result"]["agents"][0]["revision"] -= 1
    assert third["w3:p1"]["last_active_at"] == hd.util.epoch_to_iso(1120.0)
    assert third["w3:p1"]["started_at"] == first["w3:p1"]["started_at"]
    assert third["w3:p2"]["last_active_at"] == first["w3:p2"]["last_active_at"]


def test_agent_detail_includes_transcript_tail_from_pane_output():
    src = hd.HerdrSource(client=hd.HerdrClient(transport=ReplayTransport()))
    detail = src.agent("w3:p1")
    assert detail["id"] == "w3:p1" and detail["state"] == "working"
    assert [m["role"] for m in detail["transcript_tail"]] == ["system"] * 3
    assert detail["transcript_tail"][-1]["text"] == "4 passed in 0.12s"
    assert src.agent("w9:p9") is None


def test_missing_socket_degrades_to_unavailable_with_error(tmp_path: Path):
    src = hd.HerdrSource(client=hd.HerdrClient(socket_path=tmp_path / "missing.sock"))
    payload = src.agents()
    assert payload["available"] is False and payload["agents"] == []
    assert "socket" in payload["error"].lower()
    assert src.available() is False
    assert src.agent("w1:p1") is None


class _FakeHerdrHandler(socketserver.StreamRequestHandler):
    def handle(self):
        for raw in self.rfile:
            req = json.loads(raw)
            method = req["method"]
            if method == "ping":
                resp = {"id": req["id"], "result": {"type": "pong", "version": "fake", "protocol": 22}}
            elif method == "events.subscribe":
                self.wfile.write((json.dumps({"id": req["id"], "result": {"type": "subscription_started"}}) + "\n").encode())
                self.wfile.flush()
                for i in range(2):
                    evt = {"event": "pane_agent_status_changed", "data": {"pane_id": "w1:p1", "workspace_id": "w1", "agent_status": "done", "n": i}}
                    self.wfile.write((json.dumps(evt) + "\n").encode())
                    self.wfile.flush()
                return
            else:
                resp = {"id": req["id"], "error": {"code": "invalid_request", "message": "fake"}}
            self.wfile.write((json.dumps(resp) + "\n").encode())
            self.wfile.flush()


@pytest.fixture
def fake_socket(tmp_path: Path, monkeypatch):
    # AF_UNIX paths are limited to ~107 bytes; bind/connect relative to a short cwd instead.
    monkeypatch.chdir(tmp_path)
    path = Path("fake.sock")
    server = socketserver.ThreadingUnixStreamServer(str(path), _FakeHerdrHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield path
    finally:
        server.shutdown()
        server.server_close()


def test_unix_socket_transport_round_trips_newline_delimited_json(fake_socket: Path):
    client = hd.HerdrClient(socket_path=fake_socket)
    assert client.call("ping")["version"] == "fake"
    with pytest.raises(hd.HerdrError):
        client.call("workspace.list")


def test_subscribe_yields_pushed_events_after_ack(fake_socket: Path):
    client = hd.HerdrClient(socket_path=fake_socket)
    events = list(client.subscribe([{"type": "pane.agent_detected"}], max_events=2))
    assert [e["event"] for e in events] == ["pane_agent_status_changed"] * 2
    assert events[1]["data"]["n"] == 1


def test_source_reports_connection_refused_when_socket_file_is_stale(tmp_path: Path, monkeypatch):
    monkeypatch.chdir(tmp_path)  # keep the AF_UNIX path short
    stale = Path("stale.sock")
    srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    srv.bind(str(stale))
    srv.close()  # file remains, nobody listens
    assert os.path.exists(stale)
    payload = hd.HerdrSource(client=hd.HerdrClient(socket_path=stale), hc=hd.HcClient(transport=HcReplayTransport(down=True))).agents()
    assert payload["available"] is False and "refused" in payload["error"].lower()


class _FakeHcHandler(socketserver.StreamRequestHandler):
    """herdr-core look-alike: JSON-RPC 2.0, one message per line; events as notifications."""

    def handle(self):
        for raw in self.rfile:
            req = json.loads(raw)
            method, rid = req["method"], req["id"]
            if method == "server.status":
                resp = {"jsonrpc": "2.0", "id": rid, "result": {"version": "fake", "live": 1}}
            elif method == "events.subscribe":
                self.wfile.write((json.dumps({"jsonrpc": "2.0", "id": rid, "result": {"channel": "c1", "seq": 5, "terminals": []}}) + "\n").encode())
                self.wfile.flush()
                for i, kind in enumerate(("created", "status")):
                    evt = {"jsonrpc": "2.0", "method": "event", "params": {"type": kind, "terminal": "t9", "seq": 6 + i, "data": {"status": "working", "n": i}}}
                    self.wfile.write((json.dumps(evt) + "\n").encode())
                    self.wfile.flush()
                return
            else:
                resp = {"jsonrpc": "2.0", "id": rid, "error": {"code": -32601, "message": "unknown", "data": {"kind": "method_not_found"}}}
            self.wfile.write((json.dumps(resp) + "\n").encode())
            self.wfile.flush()


@pytest.fixture
def fake_hc_socket(tmp_path: Path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    path = Path("hc.sock")
    server = socketserver.ThreadingUnixStreamServer(str(path), _FakeHcHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield path
    finally:
        server.shutdown()
        server.server_close()


def test_hc_client_round_trips_jsonrpc_over_the_unix_socket(fake_hc_socket: Path):
    client = hd.HcClient(socket_path=fake_hc_socket)
    assert client.call("server.status")["version"] == "fake"
    with pytest.raises(hd.HerdrError) as exc:
        client.call("terminal.list")
    assert exc.value.code == "method_not_found"


def test_hc_subscribe_skips_the_snapshot_and_yields_normalised_events(fake_hc_socket: Path):
    events = list(hd.HcClient(socket_path=fake_hc_socket).subscribe(max_events=2))
    assert [e["event"] for e in events] == ["terminal.created", "terminal.status"]
    assert events[1] == {"event": "terminal.status", "terminal": "t9", "seq": 7, "data": {"status": "working", "n": 1}}


def test_source_events_prefer_hc_and_fall_back_to_legacy(fake_hc_socket: Path, fake_socket: Path):
    both = hd.HerdrSource(client=hd.HerdrClient(socket_path=fake_socket), hc=hd.HcClient(socket_path=fake_hc_socket))
    assert [e["event"] for e in both.events(max_events=2)] == ["terminal.created", "terminal.status"]
    legacy_only = hd.HerdrSource(client=hd.HerdrClient(socket_path=fake_socket), hc=hd.HcClient(socket_path=Path("missing-hc.sock")))
    assert [e["event"] for e in legacy_only.events(max_events=2)] == ["pane_agent_status_changed"] * 2
