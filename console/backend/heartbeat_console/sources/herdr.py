"""Herdr source — two backends behind one contract shape.

**Primary: herdr-core (``hc`` 0.1.18)**, the current-generation runtime behind herdr-app. JSON-RPC 2.0,
one message per line, over its Unix socket (``$XDG_RUNTIME_DIR/herdr-core/<session>.sock``; the schema
is ``hc schema`` / ``rpc.discover``, protocol generation 1):

* request  ``{"jsonrpc": "2.0", "id": 1, "method": "terminal.list", "params": {"all": true}}`` + ``\\n``
* success  ``{"jsonrpc": "2.0", "id": 1, "result": {...}}``
* error    ``{"jsonrpc": "2.0", "id": 1, "error": {"code": -32000, "message": "...", "data": {"kind": "not_found", "hint": "..."}}}``
* ``events.subscribe`` answers with a snapshot (``{"channel", "seq", "terminals"}``) and then pushes
  ``{"jsonrpc": "2.0", "method": "event", "params": {"type", "terminal", "seq", "data"}}`` notifications.

Only ``server.status``, ``terminal.list``, ``terminal.get``, ``terminal.read`` (``lines: 0`` = the screen
only, so no scroll input is ever sent to the operator's full-screen apps) and ``events.subscribe`` are used.

**Fallback: the legacy ``herdr`` 0.9.5 server** (protocol 22, see ``docs/reference/herdr-api.schema.json``):

* request  ``{"id": "...", "method": "agent.list", "params": {}}`` + ``\\n``
* success  ``{"id": "...", "result": {"type": "agent_list", "agents": [...]}}``
* error    ``{"id": "...", "error": {"code": "pane_not_found", "message": "..."}}``
* ``events.subscribe`` answers ``{"result": {"type": "subscription_started"}}`` and then keeps
  the connection open, pushing ``{"event": "...", "data": {...}}`` lines.

Legacy socket path resolution: ``HERDR_SOCKET_PATH`` → ``HERDR_SESSION`` → ``~/.config/herdr/herdr.sock``.
hc socket path resolution: ``HC_SOCKET_PATH`` → ``$XDG_RUNTIME_DIR/herdr-core/${HC_SESSION:-default}.sock``.
Every failure degrades to ``available=false`` + an error string; ``available`` is true when either backend answers.
"""

from __future__ import annotations

import json
import os
import socket
import time
import uuid
from pathlib import Path
from typing import Any, Callable, Iterator, Mapping

from .. import approval_risks, util

DEFAULT_CONFIG_DIR = Path.home() / ".config" / "herdr"
DEFAULT_TIMEOUT = 2.0
LAST_OUTPUT_LINES = 20
PANE_OUTPUT_LINES = 2  # rows for plain panes / hc terminals only carry a short tail
TRANSCRIPT_TAIL = 40
AGENT_STATES = {"working", "blocked", "done", "idle", "unknown", "error"}  # `error` is hc-only (additive)
PANE_KIND_FALLBACK = "shell"
DEFAULT_SUBSCRIPTIONS = [
    {"type": "pane.agent_detected"},
    {"type": "pane.created"},
    {"type": "pane.closed"},
    {"type": "pane.exited"},
    {"type": "workspace.created"},
    {"type": "workspace.closed"},
]

# herdr-core (hc)
HC_STATUSES = {"idle", "working", "done", "blocked", "error"}  # OSC 7501 reports; plain programs report none
HC_LIFECYCLES = {"live", "finished"}
# Errors from a terminal.list shape this source does not understand (hc 0.1.19 turned
# `status` into an object): they mark hc unavailable instead of failing /api/agents.
HC_SCHEMA_ERRORS = (TypeError, ValueError, KeyError, AttributeError)
ACTIVITY_MAX_CHARS = 200  # an agent's status message, as the row's `activity`
SHELL_PROGRAMS = {"bash", "zsh", "fish", "sh", "dash", "nu", "pwsh", "ksh", "tcsh", "csh"}
# `herdr agent start --kind` vocabulary (0.9.5) — programs that are coding agents.
AGENT_PROGRAMS = {
    "pi", "claude", "codex", "gemini", "cursor", "devin", "agy", "cline", "omp", "mastracode", "opencode",
    "copilot", "kimi", "kiro", "droid", "amp", "grok", "hermes", "kilo", "qodercli", "qwen", "letta", "maki", "muse",
}

Transport = Callable[[dict[str, Any]], dict[str, Any]]


class HerdrError(Exception):
    """Structured API error (``code`` + ``message``)."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(f"{code}: {message}")
        self.code = code
        self.message = message


class HerdrUnavailable(Exception):
    """The server could not be reached (missing socket, refused, timeout, bad framing)."""


def resolve_socket_path(env: Mapping[str, str] | None = None, config_dir: Path | None = None) -> Path:
    env = os.environ if env is None else env
    config_dir = config_dir or DEFAULT_CONFIG_DIR
    explicit = env.get("HERDR_SOCKET_PATH")
    if explicit:
        return Path(explicit).expanduser()
    session = env.get("HERDR_SESSION")
    if session:
        return config_dir / "sessions" / session / "herdr.sock"
    return config_dir / "herdr.sock"


def resolve_hc_socket_path(env: Mapping[str, str] | None = None) -> Path:
    """herdr-core socket: ``HC_SOCKET_PATH`` → ``$XDG_RUNTIME_DIR/herdr-core/${HC_SESSION:-default}.sock``."""
    env = os.environ if env is None else env
    explicit = env.get("HC_SOCKET_PATH")
    if explicit:
        return Path(explicit).expanduser()
    runtime = env.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}"
    return Path(runtime) / "herdr-core" / f"{env.get('HC_SESSION') or 'default'}.sock"


def _connect_unix(path: Path, timeout: float, label: str) -> socket.socket:
    if not path.exists():
        raise HerdrUnavailable(f"{label} socket not found: {path}")
    sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    sock.settimeout(timeout)
    try:
        sock.connect(str(path))
    except OSError as exc:
        sock.close()
        raise HerdrUnavailable(f"{label} socket {path}: {exc.strerror or exc}") from exc
    return sock


def _read_json_line(sock: socket.socket, buffer: bytearray, label: str) -> dict[str, Any] | None:
    """Next newline-delimited JSON object (blank lines skipped); ``None`` when the peer closes."""
    while True:
        newline = buffer.find(b"\n")
        if newline >= 0:
            raw = bytes(buffer[:newline])
            del buffer[: newline + 1]
            if not raw.strip():
                continue
            try:
                obj = json.loads(raw)
            except ValueError as exc:
                raise HerdrUnavailable(f"{label} sent invalid JSON: {exc}") from exc
            return obj if isinstance(obj, dict) else None
        try:
            chunk = sock.recv(65536)
        except socket.timeout as exc:
            raise HerdrUnavailable(f"{label} socket read timed out") from exc
        except OSError as exc:
            raise HerdrUnavailable(f"{label} socket read failed: {exc}") from exc
        if not chunk:
            return None
        buffer.extend(chunk)


class HerdrClient:
    def __init__(
        self,
        socket_path: Path | str | None = None,
        timeout: float = DEFAULT_TIMEOUT,
        transport: Transport | None = None,
    ) -> None:
        self.socket_path = Path(socket_path) if socket_path else resolve_socket_path()
        self.timeout = timeout
        self._transport = transport  # test seam: replaces the socket round-trip

    # ------------------------------------------------------------------ transport
    def _connect(self) -> socket.socket:
        return _connect_unix(self.socket_path, self.timeout, "herdr")

    @staticmethod
    def _read_line(sock: socket.socket, buffer: bytearray) -> dict[str, Any] | None:
        return _read_json_line(sock, buffer, "herdr")

    def _roundtrip(self, request: dict[str, Any]) -> dict[str, Any]:
        if self._transport is not None:
            return self._transport(request)
        sock = self._connect()
        try:
            sock.sendall((json.dumps(request) + "\n").encode("utf-8"))
            response = self._read_line(sock, bytearray())
        except OSError as exc:
            raise HerdrUnavailable(f"herdr socket write failed: {exc}") from exc
        finally:
            sock.close()
        if response is None:
            raise HerdrUnavailable("herdr closed the connection without a response")
        return response

    # ------------------------------------------------------------------ API
    def call(self, method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        request = {"id": f"hc_{uuid.uuid4().hex[:12]}", "method": method, "params": params or {}}
        response = self._roundtrip(request)
        if "error" in response and response["error"]:
            err = response["error"] if isinstance(response["error"], dict) else {}
            raise HerdrError(str(err.get("code") or "error"), str(err.get("message") or response["error"]))
        result = response.get("result")
        if not isinstance(result, dict):
            raise HerdrUnavailable("herdr response without result")
        return result

    def subscribe(
        self, subscriptions: list[dict[str, Any]] | None = None, max_events: int | None = None, timeout: float | None = None
    ) -> Iterator[dict[str, Any]]:
        """Open a long-lived subscription; yields pushed ``{"event", "data"}`` objects.

        Raises ``HerdrUnavailable`` when the connection cannot be made and ``HerdrError`` when the
        server rejects the subscription (or reports ``events_lost``).
        """
        sock = self._connect()
        sock.settimeout(timeout if timeout is not None else None)
        buffer = bytearray()
        try:
            request = {"id": f"sub_{uuid.uuid4().hex[:8]}", "method": "events.subscribe", "params": {"subscriptions": subscriptions or DEFAULT_SUBSCRIPTIONS}}
            sock.sendall((json.dumps(request) + "\n").encode("utf-8"))
            ack = self._read_line(sock, buffer)
            if ack is None:
                raise HerdrUnavailable("herdr closed the subscription before acknowledging it")
            if ack.get("error"):
                err = ack["error"] if isinstance(ack["error"], dict) else {}
                raise HerdrError(str(err.get("code") or "error"), str(err.get("message") or ack["error"]))
            count = 0
            while max_events is None or count < max_events:
                event = self._read_line(sock, buffer)
                if event is None:
                    return
                if event.get("error"):
                    err = event["error"] if isinstance(event["error"], dict) else {}
                    raise HerdrError(str(err.get("code") or "error"), str(err.get("message") or event["error"]))
                if "event" in event:
                    count += 1
                    yield event
        except OSError as exc:
            raise HerdrUnavailable(f"herdr subscription failed: {exc}") from exc
        finally:
            sock.close()


class HcClient:
    """herdr-core (``hc``) JSON-RPC 2.0 client: one request per connection, one message per line."""

    def __init__(
        self,
        socket_path: Path | str | None = None,
        timeout: float = DEFAULT_TIMEOUT,
        transport: Transport | None = None,
    ) -> None:
        self.socket_path = Path(socket_path) if socket_path else resolve_hc_socket_path()
        self.timeout = timeout
        self._transport = transport  # test seam: replaces the socket round-trip
        self._seq = 0

    def _request(self, method: str, params: dict[str, Any] | None) -> dict[str, Any]:
        self._seq += 1
        return {"jsonrpc": "2.0", "id": self._seq, "method": method, "params": params or {}}

    @staticmethod
    def _raise_error(response: dict[str, Any]) -> None:
        raw = response.get("error")
        if not raw:
            return
        err: dict[str, Any] = raw if isinstance(raw, dict) else {"message": str(raw)}
        data: dict[str, Any] = err["data"] if isinstance(err.get("data"), dict) else {}
        raise HerdrError(str(data.get("kind") or err.get("code") or "error"), str(err.get("message") or err))

    def _roundtrip(self, request: dict[str, Any]) -> dict[str, Any]:
        if self._transport is not None:
            return self._transport(request)
        sock = _connect_unix(self.socket_path, self.timeout, "hc")
        try:
            sock.sendall((json.dumps(request) + "\n").encode("utf-8"))
            response = _read_json_line(sock, bytearray(), "hc")
        except OSError as exc:
            raise HerdrUnavailable(f"hc socket write failed: {exc}") from exc
        finally:
            sock.close()
        if response is None:
            raise HerdrUnavailable("hc closed the connection without a response")
        return response

    def call(self, method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        response = self._roundtrip(self._request(method, params))
        self._raise_error(response)
        result = response.get("result")
        if not isinstance(result, dict):
            raise HerdrUnavailable("hc response without result")
        return result

    def subscribe(
        self, params: dict[str, Any] | None = None, max_events: int | None = None, timeout: float | None = None
    ) -> Iterator[dict[str, Any]]:
        """``events.subscribe``: skips the snapshot response, then yields each fact change as
        ``{"event": "terminal.<type>", "terminal": ..., "seq": ..., "data": {...}}``."""
        sock = _connect_unix(self.socket_path, self.timeout, "hc")
        sock.settimeout(timeout if timeout is not None else None)
        buffer = bytearray()
        try:
            sock.sendall((json.dumps(self._request("events.subscribe", params)) + "\n").encode("utf-8"))
            ack = _read_json_line(sock, buffer, "hc")
            if ack is None:
                raise HerdrUnavailable("hc closed the subscription before acknowledging it")
            self._raise_error(ack)
            count = 0
            while max_events is None or count < max_events:
                message = _read_json_line(sock, buffer, "hc")
                if message is None:
                    return
                self._raise_error(message)
                params_ = message.get("params") if isinstance(message.get("params"), dict) else None
                if message.get("method") == "event" and params_ is not None:
                    count += 1
                    yield {
                        "event": f"terminal.{params_.get('type') or 'changed'}",
                        "terminal": params_.get("terminal"),
                        "seq": params_.get("seq"),
                        "data": params_.get("data") if isinstance(params_.get("data"), dict) else {},
                    }
        except OSError as exc:
            raise HerdrUnavailable(f"hc subscription failed: {exc}") from exc
        finally:
            sock.close()


def _clean(screen: str) -> str:
    """A screen without the chat gateway's key, before its rows are split. Raises ``tool_calls.RedactionUnavailable``."""
    from .. import tool_calls  # here, because tool_calls imports the sources

    return tool_calls.screen_without_gateway_key(screen)


class HerdrSource:
    """Dual-backend Herdr source: herdr-core (``hc``) rows first, legacy ``herdr`` rows as fallback."""

    def __init__(
        self,
        client: HerdrClient | None = None,
        now: Callable[[], float] | None = None,
        hc: HcClient | None = None,
    ) -> None:
        self.client = client or HerdrClient()  # legacy herdr 0.9.5 socket
        self.hc = hc or HcClient()  # herdr-core socket (resolved from HC_SOCKET_PATH / XDG_RUNTIME_DIR)
        self._now = now or time.time
        # The legacy server reports no timestamps; remember when this process first saw a pane and
        # when its revision/state last changed (process-local best effort). hc has real timestamps.
        self._seen: dict[str, dict[str, Any]] = {}

    def _stamp(self, agent: dict[str, Any], info: dict[str, Any]) -> None:
        marker = (info.get("revision"), info.get("state_change_seq"), info.get("agent_status"))
        now_iso = util.epoch_to_iso(self._now())
        entry = self._seen.get(agent["id"])
        if entry is None:
            entry = {"started_at": now_iso, "last_active_at": now_iso, "marker": marker}
            self._seen[agent["id"]] = entry
        elif entry["marker"] != marker:
            entry["marker"] = marker
            entry["last_active_at"] = now_iso
        agent["started_at"] = entry["started_at"]
        agent["last_active_at"] = entry["last_active_at"]

    def hc_available(self) -> bool:
        try:
            self.hc.call("server.status")
            return True
        except (HerdrUnavailable, HerdrError, OSError):
            return False

    def legacy_available(self) -> bool:
        try:
            self.client.call("ping")
            return True
        except (HerdrUnavailable, HerdrError, OSError):
            return False

    def available(self) -> bool:
        return self.hc_available() or self.legacy_available()

    # ------------------------------------------------------------------ herdr-core (hc)
    @staticmethod
    def _ms_iso(ms: Any) -> str | None:
        return util.epoch_to_iso(ms / 1000) if isinstance(ms, (int, float)) and ms > 0 else None

    @staticmethod
    def _map_terminal(t: dict[str, Any]) -> dict[str, Any]:
        """One hc terminal (``terminal.list`` / ``terminal.get`` facts) → contract row + additive fields."""
        address = str(t.get("address") or "")
        fg_raw, argv_raw, labels_raw = t.get("foreground"), t.get("argv"), t.get("labels")
        fg: dict[str, Any] = fg_raw if isinstance(fg_raw, dict) else {}
        argv: list[Any] = argv_raw if isinstance(argv_raw, list) else []
        labels: dict[str, Any] = labels_raw if isinstance(labels_raw, dict) else {}
        program = fg.get("name") or (os.path.basename(str(argv[0])) if argv else None) or None
        kind = PANE_KIND_FALLBACK if program in SHELL_PROGRAMS else (program or "unknown")
        # hc 0.1.18 sent the OSC 7501 state as a string; 0.1.19 sends {"app", "msg", "state"}.
        status_raw = t.get("status")
        status_val = status_raw.get("state") if isinstance(status_raw, dict) else status_raw
        status = status_val if isinstance(status_val, str) and status_val in HC_STATUSES else None
        msg = status_raw.get("msg") if isinstance(status_raw, dict) else None
        activity = (msg.strip()[:ACTIVITY_MAX_CHARS] or None) if isinstance(msg, str) else None
        # What a blocked program waits for (OSC 7501 `kind`: permission / question / auth), when it said.
        status_kind = status_raw.get("kind") if isinstance(status_raw, dict) else None
        blocked_kind = (status_kind.strip() or None) if status == "blocked" and isinstance(status_kind, str) else None
        where = labels.get("where") if isinstance(labels.get("where"), str) else None
        workspace, _, tab = where.partition(" / ") if where else ("", "", "")
        lifecycle = t.get("state") if t.get("state") in HC_LIFECYCLES else "live"
        created = t.get("created_ms")
        last_ms = max((v for v in (created, t.get("status_ms"), t.get("finished_ms")) if isinstance(v, (int, float))), default=None)
        return {
            "id": address,
            "name": t.get("name") or where or t.get("title") or program or address,
            "kind": kind,
            "state": status or "unknown",  # contract enum; hc's own status is never guessed from the screen
            "workspace": workspace.strip(),
            "tab": tab.strip(),
            "pane": address,
            "cwd": fg.get("cwd") or t.get("cwd"),
            "last_output": [],
            "role": "agent" if (status is not None or program in AGENT_PROGRAMS) else "pane",
            "backend": "hc",
            "program": program,
            "status": status,
            "activity": activity,  # the agent's own status message (hc 0.1.19+), else None
            "blocked_kind": blocked_kind,  # permission | question | auth while blocked, when the program said; else None
            # the approval it waits on in plain words (approval_risks.py); None when it waits on none, or an unknown kind
            "explain": approval_risks.explain_pane(activity, blocked_kind, program) if status == "blocked" else None,
            "lifecycle": lifecycle,
            "where": where,
            "parent": t.get("parent") or None,
            "children": [],
            "started_at": HerdrSource._ms_iso(created),
            "last_active_at": HerdrSource._ms_iso(last_ms),
        }

    def _hc_rows(self) -> list[dict[str, Any]]:
        """Every hc terminal (finished ones included), live first, most recent activity first."""
        result = self.hc.call("terminal.list", {"all": True})
        terminals = [t for t in result.get("terminals", []) if isinstance(t, dict) and t.get("address")]
        rows = [self._map_terminal(t) for t in terminals]
        by_id = {row["id"]: row for row in rows}
        for row in rows:
            parent = by_id.get(row["parent"]) if row["parent"] else None
            if parent is not None:
                parent["children"].append(row["id"])
        for row in rows:
            row["children"].sort()
        live = sorted((r for r in rows if r["lifecycle"] == "live"), key=lambda r: r["last_active_at"] or "", reverse=True)
        finished = sorted((r for r in rows if r["lifecycle"] != "live"), key=lambda r: r["last_active_at"] or "", reverse=True)
        return live + finished

    @staticmethod
    def _decorative(line: str) -> bool:
        """Box-drawing rules (``────``, ``══``, ``┌┐``…) and whitespace only: no information for a tail."""
        return all(ch.isspace() or 0x2500 <= ord(ch) <= 0x257F for ch in line)

    def _hc_screen(self, address: str) -> list[str]:
        """Non-empty, non-decorative lines of the terminal's visible screen (``lines: 0`` → no scroll input is sent)."""
        try:
            result = self.hc.call("terminal.read", {"terminal": address, "lines": 0})
        except (HerdrError, HerdrUnavailable):
            return []
        text = result.get("text")
        if not isinstance(text, str):
            return []
        return [ln.rstrip() for ln in _clean(text).splitlines() if ln.strip() and not self._decorative(ln)]

    # ------------------------------------------------------------------ legacy helpers
    def _labels(self) -> tuple[dict[str, str], dict[str, str]]:
        workspaces: dict[str, str] = {}
        tabs: dict[str, str] = {}
        try:
            for ws in self.client.call("workspace.list").get("workspaces", []):
                if isinstance(ws, dict) and ws.get("workspace_id"):
                    workspaces[ws["workspace_id"]] = str(ws.get("label") or ws.get("workspace_id"))
        except (HerdrError, HerdrUnavailable):
            pass
        try:
            for tab in self.client.call("tab.list").get("tabs", []):
                if isinstance(tab, dict) and tab.get("tab_id"):
                    tabs[tab["tab_id"]] = str(tab.get("label") or tab.get("tab_id"))
        except (HerdrError, HerdrUnavailable):
            pass
        return workspaces, tabs

    def _last_output(self, pane_id: str, lines: int = LAST_OUTPUT_LINES, keep: int | None = None) -> list[str]:
        """Last ``keep`` (default ``lines``) non-empty lines of the pane's recent output."""
        try:
            result = self.client.call("pane.read", {"pane_id": pane_id, "source": "recent", "lines": lines, "strip_ansi": True})
        except (HerdrError, HerdrUnavailable):
            return []
        read = result.get("read") if isinstance(result.get("read"), dict) else {}
        text = read.get("text") if isinstance(read, dict) else None
        if not isinstance(text, str):
            return []
        out = [ln.rstrip() for ln in _clean(text).splitlines() if ln.strip()]
        return out[-(keep or lines) :]

    @staticmethod
    def _map_agent(info: dict[str, Any], workspaces: dict[str, str], tabs: dict[str, str]) -> dict[str, Any]:
        pane_id = str(info.get("pane_id") or "")
        state = str(info.get("agent_status") or "unknown")
        if state not in AGENT_STATES:
            state = "unknown"
        return {
            "id": pane_id,
            "name": info.get("name") or info.get("display_agent") or info.get("title") or info.get("agent") or pane_id,
            "kind": info.get("agent") or "unknown",
            "state": state,
            "workspace": workspaces.get(str(info.get("workspace_id")), str(info.get("workspace_id") or "")),
            "tab": tabs.get(str(info.get("tab_id")), str(info.get("tab_id") or "")),
            "pane": pane_id,
            "cwd": info.get("cwd") or info.get("foreground_cwd"),
            "last_output": [],
            "role": "agent",
        }

    @staticmethod
    def _map_pane(info: dict[str, Any], workspaces: dict[str, str], tabs: dict[str, str]) -> dict[str, Any]:
        """A pane without an ``agent.list`` entry: Herdr's PaneInfo fields (``agent`` /
        ``agent_status`` are present once Herdr detected something, else null/unknown)."""
        pane_id = str(info.get("pane_id") or "")
        state = str(info.get("agent_status") or "unknown")
        if state not in AGENT_STATES:
            state = "unknown"
        return {
            "id": pane_id,
            "name": info.get("label")
            or info.get("title")
            or info.get("display_agent")
            or info.get("agent")
            or info.get("terminal_title_stripped")
            or info.get("terminal_title")
            or pane_id,
            "kind": info.get("agent") or PANE_KIND_FALLBACK,
            "state": state,
            "workspace": workspaces.get(str(info.get("workspace_id")), str(info.get("workspace_id") or "")),
            "tab": tabs.get(str(info.get("tab_id")), str(info.get("tab_id") or "")),
            "pane": pane_id,
            "cwd": info.get("cwd") or info.get("foreground_cwd"),
            "last_output": [],
            "role": "pane",
        }

    def _agent_infos(self) -> list[dict[str, Any]]:
        result = self.client.call("agent.list")
        agents = result.get("agents", [])
        return [a for a in agents if isinstance(a, dict)]

    def _pane_infos(self) -> list[dict[str, Any]]:
        """Every pane of every workspace (``pane.list`` without ``workspace_id``); [] on error."""
        try:
            result = self.client.call("pane.list")
        except (HerdrError, HerdrUnavailable):
            return []
        panes = result.get("panes", [])
        return [p for p in panes if isinstance(p, dict) and p.get("pane_id")]

    def _rows(self) -> list[tuple[dict[str, Any], dict[str, Any]]]:
        """Legacy backend: (info, mapped row) for detected agents first, then the panes Herdr lists no agent for."""
        infos = self._agent_infos()
        workspaces, tabs = self._labels()
        rows = [(info, self._map_agent(info, workspaces, tabs)) for info in infos]
        seen = {row["id"] for _, row in rows}
        for info in self._pane_infos():
            if str(info["pane_id"]) in seen:
                continue
            rows.append((info, self._map_pane(info, workspaces, tabs)))
        for _, row in rows:
            row["backend"] = "legacy"
        return rows

    @staticmethod
    def _sorted(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        agents = sorted((r for r in rows if r["role"] == "agent"), key=lambda a: a["last_active_at"] or "", reverse=True)
        panes = sorted((r for r in rows if r["role"] != "agent"), key=lambda a: a["last_active_at"] or "", reverse=True)
        return agents + panes

    @staticmethod
    def _error_text(exc: Exception) -> str:
        if isinstance(exc, HerdrError):
            return f"api error {exc.code}"  # the server's message can quote a terminal's name
        return str(exc)

    # ------------------------------------------------------------------ public
    def agents(self, limit: int = 50, screens: bool = True) -> dict[str, Any]:
        """Both backends' rows. ``screens=False`` reads no terminal's text: every ``last_output`` is then []."""
        cap = max(1, limit)
        backends: dict[str, dict[str, Any]] = {}
        agents: list[dict[str, Any]] = []

        # hc first: every terminal of the current-generation runtime (herdr-app).
        try:
            hc_rows = self._hc_rows()
            backends["hc"] = {"available": True, "error": None}
        except (HerdrUnavailable, HerdrError) as exc:
            hc_rows = []
            backends["hc"] = {"available": False, "error": self._error_text(exc)}
        except HC_SCHEMA_ERRORS as exc:  # hc self-updates with herdr-app; its next schema change costs only the hc rows
            hc_rows = []
            backends["hc"] = {"available": False, "error": f"hc response not understood: {type(exc).__name__}"}
        for row in hc_rows[:cap]:
            if screens:
                row["last_output"] = self._hc_screen(row["id"])[-PANE_OUTPUT_LINES:]
            agents.append(row)

        # legacy herdr 0.9.5 server: detected agents, then plain panes.
        try:
            legacy_rows = self._rows()
            backends["legacy"] = {"available": True, "error": None}
        except (HerdrUnavailable, HerdrError) as exc:
            legacy_rows = []
            backends["legacy"] = {"available": False, "error": self._error_text(exc)}
        legacy: list[dict[str, Any]] = []
        for info, row in legacy_rows[: max(0, cap - len(agents))]:
            self._stamp(row, info)
            if screens:
                row["last_output"] = self._last_output(row["pane"], keep=LAST_OUTPUT_LINES if row["role"] == "agent" else PANE_OUTPUT_LINES)
            legacy.append(row)
        agents.extend(self._sorted(legacy))

        backend = "hc" if backends["hc"]["available"] else "legacy" if backends["legacy"]["available"] else None
        if backend is None:
            error = "; ".join(f"{name}: {b['error']}" for name, b in backends.items())
            return {"available": False, "error": error, "agents": [], "backend": None, "backends": backends}
        return {"available": True, "error": None, "agents": agents, "backend": backend, "backends": backends}

    def agent(self, agent_id: str) -> dict[str, Any] | None:
        now = util.now_iso()
        try:
            hc_row = next((r for r in self._hc_rows() if r["id"] == agent_id), None)
        except (HerdrUnavailable, HerdrError):
            hc_row = None
        if hc_row is not None:
            lines = self._hc_screen(agent_id)
            hc_row["last_output"] = lines[-PANE_OUTPUT_LINES:]
            hc_row["transcript_tail"] = [{"role": "system", "ts": now, "text": line} for line in lines]
            return hc_row
        try:
            rows = self._rows()
        except (HerdrUnavailable, HerdrError):
            return None
        match = next(((info, row) for info, row in rows if row["id"] == agent_id), None)
        if match is None:
            return None
        info, agent = match
        self._stamp(agent, info)
        lines = self._last_output(agent["pane"], lines=TRANSCRIPT_TAIL)
        agent["last_output"] = lines[-(LAST_OUTPUT_LINES if agent["role"] == "agent" else PANE_OUTPUT_LINES) :]
        agent["transcript_tail"] = [{"role": "system", "ts": now, "text": line} for line in lines]
        return agent

    def events(self, max_events: int | None = None, timeout: float | None = None) -> Iterator[dict[str, Any]]:
        """Fact changes for the SSE layer: hc's ``events.subscribe`` when the core answers, else the
        legacy subscription. Each item is ``{"event": "...", "data": {...}}`` (+ ``terminal``/``seq`` for hc)."""
        if self.hc_available():
            yield from self.hc.subscribe(max_events=max_events, timeout=timeout)
            return
        yield from self.client.subscribe(DEFAULT_SUBSCRIPTIONS, max_events=max_events, timeout=timeout)
