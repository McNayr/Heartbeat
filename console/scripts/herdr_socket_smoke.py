#!/usr/bin/env python3
"""Herdr socket API smoke test (stdlib only).

Proves a raw NDJSON round-trip over the Herdr Unix socket and one pushed event.
Safe: creates nothing; only reads state and echoes one line into the first pane
of the `console` workspace (or the first pane it finds).

Usage:
    python3 scripts/herdr_socket_smoke.py            # default socket
    HERDR_SOCKET_PATH=/path/to/herdr.sock python3 scripts/herdr_socket_smoke.py

Observed shapes (herdr 0.9.5, protocol 22) are documented in docs/HERDR.md.
"""
import json
import os
import socket
import sys
import time

SOCK = os.environ.get("HERDR_SOCKET_PATH", os.path.expanduser("~/.config/herdr/herdr.sock"))


def connect(timeout=5.0):
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    s.settimeout(timeout)
    s.connect(SOCK)
    return s


def request(method, params=None, req_id=None):
    """One request per connection; response echoes the id. Returns the parsed line."""
    req_id = req_id or "smoke_" + method.replace(".", "_")
    with connect() as s:
        s.sendall((json.dumps({"id": req_id, "method": method, "params": params or {}}) + "\n").encode())
        line = s.makefile("rb").readline()
    if not line:
        raise RuntimeError(f"{method}: connection closed without response")
    resp = json.loads(line)
    if "error" in resp:
        raise RuntimeError(f"{method}: {json.dumps(resp['error'])}")
    return resp["result"]


def main():
    if not os.path.exists(SOCK):
        print(f"herdr socket not found: {SOCK} (is `herdr server` running?)")
        return 2
    print(f"socket: {SOCK}")

    pong = request("ping")
    print(f"ping -> version={pong['version']} protocol={pong['protocol']}")

    ws = request("workspace.list")["workspaces"]
    print("workspace.list ->", [(w["workspace_id"], w["label"], w["agent_status"]) for w in ws])
    if not ws:
        print("no workspaces; nothing more to probe")
        return 0
    target = next((w for w in ws if w["label"] == "console"), ws[0])
    wid = target["workspace_id"]

    panes = request("pane.list", {"workspace_id": wid})["panes"]
    print(f"pane.list({wid}) ->", [(p["pane_id"], p["agent_status"], p["foreground_cwd"]) for p in panes])
    pid = panes[0]["pane_id"]

    read = request("pane.read", {"pane_id": pid, "source": "recent_unwrapped", "lines": 20})["read"]
    tail = [ln for ln in read["text"].splitlines() if ln.strip()][-3:]
    print(f"pane.read({pid}) -> revision={read['revision']} truncated={read['truncated']} tail={tail}")

    agents = request("agent.list")["agents"]
    print("agent.list ->", [(a.get("name"), a.get("pane_id"), a.get("agent_status")) for a in agents] or "[] (no agents)")

    snap = request("session.snapshot")["snapshot"]
    print("session.snapshot ->", {k: (len(v) if isinstance(v, list) else v) for k, v in snap.items()})

    # Long-lived subscription: ack first, then pushed events {"event": ..., "data": {...}}.
    marker = f"HERDR-SMOKE-{int(time.time())}"
    sub = connect(timeout=8.0)
    sub.sendall((json.dumps({
        "id": "smoke_sub",
        "method": "events.subscribe",
        "params": {"subscriptions": [
            {"type": "pane.output_matched", "pane_id": pid, "source": "recent_unwrapped",
             "match": {"type": "substring", "value": marker}},
        ]},
    }) + "\n").encode())
    f = sub.makefile("rb")
    ack = json.loads(f.readline())
    print("events.subscribe ->", ack.get("result", ack))
    request("pane.send_input", {"pane_id": pid, "text": f"echo {marker}\n"})
    try:
        ev = json.loads(f.readline())
        print(f"event -> event={ev['event']} matched_line={ev['data'].get('matched_line')!r}")
        # NB: filtered events use dotted names ("pane.output_matched"); lifecycle events
        # use snake_case ("tab_created", "pane_updated"). Accept both spellings.
        ok = ev["event"].replace(".", "_") == "pane_output_matched"
    except socket.timeout:
        print("event -> none within 8s")
        ok = False
    sub.close()
    print("RESULT:", "OK" if ok else "FAILED")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
