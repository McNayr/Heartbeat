"""Pluggable orchestrator bridge behind ``POST /api/chat``, ``POST /api/chat/stream`` and
``POST /api/chat/approval``.

``NullBridge`` is installed by default and makes the endpoints answer
``503 {"error": "orchestrator not configured"}``. Real bridges (see ``docs/ORCHESTRATOR.md``):

* ``HermesApiBridge`` — the Hermes ``orchestrator`` profile's OpenAI-compatible API server
  (``API_SERVER_ENABLED=true`` in that profile's ``.env``, served by its own gateway on
  127.0.0.1). Conversation continuity rides on the ``X-Hermes-Session-Id`` header. Its
  ``chat_stream`` relays the server's streaming Chat Completions as live progress, including the
  turn's dangerous-command approvals, which ``approve`` answers (``POST /v1/runs/{id}/approval``).
  Its Runs calls (``start_run``, ``run_events``, ``run_status``, ``stop_run``) carry the run hub of
  ``chat_runs.py``, and its Sessions calls (``list_sessions``, ``session_messages``, ``get_session``)
  the chat history of ``chat_sessions.py``.
* ``HermesCliBridge`` — fallback: ``hermes --profile orchestrator -z <message>`` (plus
  ``--resume <session>`` after the first turn), session id recovered read-only from the
  profile's ``state.db``. No streaming: ``astream_chat`` sends its reply as one ``done`` event.

Select one with ``HEARTBEAT_CONSOLE_BRIDGE=heartbeat_console.orchestrator:HermesApiBridge``
(a dotted ``module:Class`` path; the class is instantiated without arguments and reads its
settings from the environment) or pass an instance to ``create_app(bridge=...)``.
"""

from __future__ import annotations

import asyncio
import http.client
import importlib
import json
import logging
import os
import shutil
import socket
import sqlite3
import subprocess
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from collections.abc import AsyncGenerator, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Protocol, runtime_checkable

logger = logging.getLogger(__name__)


class BridgeUnavailable(RuntimeError):
    """Raised by ``chat`` when no orchestrator is reachable."""


class ApprovalNotPending(BridgeUnavailable):
    """Raised by ``approve`` when Hermes has no pending approval for that run (already answered,
    timed out, or the turn ended)."""


class ApprovalUnsupported(BridgeUnavailable):
    """Raised by ``approve`` of a bridge that cannot answer Hermes approvals (only ``HermesApiBridge`` can)."""


class RunRefused(BridgeUnavailable):
    """Raised by the Runs and Sessions calls of ``HermesApiBridge`` when the gateway answers with an HTTP
    error: ``status`` is that status (404: it does not know the run or session) and the message is Hermes'
    own error text, which the Console shows as is. A ``BridgeUnavailable``, so existing handlers still
    catch it."""

    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status


APPROVAL_CHOICES = ("once", "session", "always", "deny")  # the answers POST /v1/runs/{id}/approval takes


ChatEvent = tuple[str, dict[str, Any]]  # one POST /api/chat/stream event: (progress|delta|approval|done|error, data)


@runtime_checkable
class OrchestratorBridge(Protocol):
    """A bridge may also offer ``chat_stream(message, session_id) -> Iterator[ChatEvent]`` and
    ``approve(run_id, choice, *, request_id=None, execution_generation=None) -> dict`` (see
    ``HermesApiBridge``); they are deliberately not protocol members, so chat-only bridges still load
    (``load_bridge``'s isinstance check), stream as one ``done`` event via ``astream_chat``, and make
    ``POST /api/chat/approval`` answer 503."""

    name: str

    def available(self) -> bool: ...

    def chat(self, message: str, session_id: str | None = None) -> dict[str, Any]:
        """Return ``{"reply": str, "session_id": str}``; raise ``BridgeUnavailable`` if down."""
        ...


class NullBridge:
    name = "null"

    def available(self) -> bool:
        return False

    def chat(self, message: str, session_id: str | None = None) -> dict[str, Any]:
        raise BridgeUnavailable("orchestrator not configured")

    def approve(self, run_id: str, choice: str, **prompt: Any) -> dict[str, Any]:
        raise ApprovalUnsupported("orchestrator not configured")


# ----------------------------------------------------------------------------- shared helpers
DEFAULT_PROFILE = "orchestrator"
DEFAULT_API_URL = "http://127.0.0.1:8643"
APPROVAL_TIMEOUT = 15.0  # seconds for POST /v1/runs/{id}/approval: a click, not a turn
RUNS_TIMEOUT = 30.0  # seconds for a Runs / Sessions call (start, status, stop, history): Hermes answers at once
RUN_EVENTS_TIMEOUT = 60.0  # socket timeout on a run's event stream: only a dead link is silent this long (keepalive ~10 s)
MESSAGES_PAGE = 500  # rows per GET /api/sessions/{id}/messages page (Hermes' cap)
MESSAGES_MAX_PAGES = 200  # 100k rows: a bound on a gateway that keeps answering full pages


def default_profile_home(profile: str = DEFAULT_PROFILE) -> Path:
    root = Path(os.environ.get("HERMES_HOME") or (Path.home() / ".hermes"))
    # HERMES_HOME may already point at a profile home; profiles live under the default root.
    if root.name == profile and root.parent.name == "profiles":
        return root
    return root / "profiles" / profile


def read_api_key(path: Path | str | None) -> str | None:
    """Bearer key from a key file. A plain file holds the key itself; a dotenv-style file (the
    profile's ``.env``) is searched for ``API_SERVER_KEY=``. ``None`` when missing/empty."""
    if not path:
        return None
    try:
        text = Path(path).read_text(encoding="utf-8")
    except OSError:
        return None
    lines = [ln.strip() for ln in text.splitlines() if ln.strip() and not ln.lstrip().startswith("#")]
    for line in lines:
        if line.startswith("API_SERVER_KEY="):
            value = line.partition("=")[2].strip().strip("'\"")
            return value or None
    if len(lines) == 1 and "=" not in lines[0]:
        return lines[0]
    return None


# ----------------------------------------------------------------------------- API-server bridge
class HermesApiBridge:
    """``POST /v1/chat/completions`` on the orchestrator profile's API server.

    Env: ``ORCHESTRATOR_API_URL`` (default ``http://127.0.0.1:8643``), ``ORCHESTRATOR_API_KEY_FILE``
    (default ``<profile home>/.env``, dotenv-aware), ``ORCHESTRATOR_PROFILE`` (default
    ``orchestrator``), ``ORCHESTRATOR_TIMEOUT`` seconds per turn (default 600).
    """

    name = "hermes-api"

    def __init__(
        self,
        url: str | None = None,
        key_file: Path | str | None = None,
        *,
        profile: str | None = None,
        timeout: float | None = None,
        session_key: str = "heartbeat-console",
    ):
        self.profile = profile or os.environ.get("ORCHESTRATOR_PROFILE") or DEFAULT_PROFILE
        self.url = (url or os.environ.get("ORCHESTRATOR_API_URL") or DEFAULT_API_URL).rstrip("/")
        self.key_file = Path(key_file or os.environ.get("ORCHESTRATOR_API_KEY_FILE") or (default_profile_home(self.profile) / ".env"))
        self.timeout = float(timeout if timeout is not None else os.environ.get("ORCHESTRATOR_TIMEOUT") or 600.0)
        self.session_key = session_key

    # -- availability -------------------------------------------------------------------------
    def available(self) -> bool:
        if not read_api_key(self.key_file):
            return False
        try:
            req = urllib.request.Request(f"{self.url}/health", method="GET")
            with urllib.request.urlopen(req, timeout=min(self.timeout, 3.0)) as resp:
                return 200 <= resp.status < 300
        except (urllib.error.URLError, socket.timeout, OSError, ValueError):
            return False

    # -- chat ---------------------------------------------------------------------------------
    def _key(self) -> str:
        key = read_api_key(self.key_file)
        if not key:
            raise BridgeUnavailable(f"orchestrator API key not found in {self.key_file}")
        return key

    def _completion_request(self, message: str, session_id: str | None, *, stream: bool) -> tuple[urllib.request.Request, str]:
        key = self._key()
        sid = session_id or f"console-{uuid.uuid4().hex[:16]}"
        payload = {
            "model": self.profile,
            "messages": [{"role": "user", "content": message}],
            "stream": stream,
        }
        headers = {
            "Authorization": f"Bearer {key}",
            "Content-Type": "application/json",
            "X-Hermes-Session-Id": sid,
            "X-Hermes-Session-Key": self.session_key,
        }
        req = urllib.request.Request(
            f"{self.url}/v1/chat/completions", data=json.dumps(payload).encode(), headers=headers, method="POST"
        )
        return req, sid

    @contextmanager
    def _transport_errors(self) -> Iterator[None]:
        """HTTP errors / unreachable server / unreadable body -> ``BridgeUnavailable``."""
        try:
            yield
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")[:300]
            raise BridgeUnavailable(f"orchestrator API answered HTTP {exc.code}: {detail}") from exc
        except (urllib.error.URLError, socket.timeout, OSError, ValueError) as exc:
            raise BridgeUnavailable(f"orchestrator unreachable at {self.url}: {exc}") from exc

    def chat(self, message: str, session_id: str | None = None) -> dict[str, Any]:
        req, sid = self._completion_request(message, session_id, stream=False)
        with self._transport_errors():
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                body = json.loads(resp.read().decode("utf-8", errors="replace") or "{}")
        return {"reply": _completion_text(body), "session_id": sid}

    def chat_stream(self, message: str, session_id: str | None = None) -> Iterator[ChatEvent]:
        """``chat`` with ``"stream": true`` — same request, session headers and timeout (here capping the
        whole turn): a ``progress`` line per started tool / approval wait / Hermes status line (an approval
        wait also yields an ``approval`` event, see ``_approval``), a ``delta`` per reply chunk as Hermes
        sends it, then ``done`` with the reply ``chat`` would have returned.
        Raises ``BridgeUnavailable`` like ``chat``, and also when the turn fails without a reply or the
        stream ends before ``[DONE]``."""
        req, sid = self._completion_request(message, session_id, stream=True)
        deadline = time.monotonic() + self.timeout  # keepalives arrive every 10 s and must not extend the turn
        parts: list[str] = []
        finish_reason = failure = None
        frames = _SseFrames()
        with self._transport_errors(), urllib.request.urlopen(req, timeout=self.timeout) as resp:
            for raw in resp:
                if time.monotonic() > deadline:
                    raise BridgeUnavailable(f"orchestrator turn exceeded the {self.timeout:g} s timeout")
                frame = frames.feed(raw.decode("utf-8", errors="replace"))
                if frame is None:
                    continue
                event, data = frame
                if data == "[DONE]":
                    break
                payload = json.loads(data)
                if event != "message":  # Hermes extensions: tool progress, approvals, status lines
                    if progress := _progress(event, payload):
                        yield ("progress", progress)
                    if event == "approval.request":
                        yield ("approval", _approval(payload))
                    continue
                choice = (payload.get("choices") or [{}])[0] or {}
                text = (choice.get("delta") or {}).get("content")
                if isinstance(text, str) and text:  # role / reasoning / finish chunks carry no reply text
                    parts.append(text)
                    yield ("delta", {"text": text})
                finish_reason = choice.get("finish_reason") or finish_reason
                failure = (payload.get("error") or {}).get("message") or failure  # a failed turn's finish chunk
            else:
                raise BridgeUnavailable("orchestrator stream ended before the turn finished (no [DONE])")
        reply = "".join(parts)
        if finish_reason == "error" and not reply.strip():  # the case non-streaming Hermes answers with 502
            raise BridgeUnavailable(f"orchestrator turn failed: {failure or 'no reply'}")
        yield ("done", {"reply": _reply_text(reply, finish_reason), "session_id": sid})

    # -- approvals ----------------------------------------------------------------------------
    def approve(
        self, run_id: str, choice: str, *, request_id: str | None = None, execution_generation: int | None = None
    ) -> dict[str, Any]:
        """Answer a streaming turn's pending approval (an ``approval`` event of ``chat_stream``):
        ``POST {url}/v1/runs/{run_id}/approval {"choice": ...}`` with the chat's Bearer key (Hermes scopes
        the run to that key). ``request_id`` / ``execution_generation`` from the event name the exact
        prompt; a gateway with a session authority refuses an answer without both.

        Returns ``{"run_id", "choice", "resolved": True}``. Raises ``ApprovalNotPending`` when Hermes has
        nothing to answer (409, 404 for a run it no longer knows, or a 200 ``already_resolved``), else
        ``BridgeUnavailable`` like ``chat``. Waits at most ``APPROVAL_TIMEOUT`` s.
        """
        body: dict[str, Any] = {"choice": choice}
        if request_id:
            body["request_id"] = request_id
        if execution_generation is not None:
            body["execution_generation"] = execution_generation
        req = urllib.request.Request(
            f"{self.url}/v1/runs/{urllib.parse.quote(run_id, safe='')}/approval",
            data=json.dumps(body).encode(),
            headers={"Authorization": f"Bearer {self._key()}", "Content-Type": "application/json"},
            method="POST",
        )
        with self._transport_errors():
            try:
                with urllib.request.urlopen(req, timeout=min(self.timeout, APPROVAL_TIMEOUT)) as resp:
                    answer = json.loads(resp.read().decode("utf-8", errors="replace") or "{}")
            except urllib.error.HTTPError as exc:
                if exc.code in (404, 409):
                    detail = exc.read().decode("utf-8", errors="replace")[:300]
                    raise ApprovalNotPending(f"no pending approval for run {run_id}: HTTP {exc.code}: {detail}") from exc
                raise
        if answer.get("status") == "already_resolved":  # session authority: answered in the meantime
            raise ApprovalNotPending(f"the approval for run {run_id} was already answered")
        return {"run_id": run_id, "choice": choice, "resolved": True}

    # -- runs (the Console's run hub, chat_runs.py) ------------------------------------------------
    def start_run(self, message: str, session_id: str | None = None) -> dict[str, Any]:
        """Start a turn on the gateway's Runs API: ``POST /v1/runs {"input", "session_id"}`` with the Bearer
        key and ``X-Hermes-Session-Key`` (as ``chat``). Hermes admits the run and answers 202 at once; the
        turn then runs on the gateway whoever watches it. A new chat gets a ``console-<16 hex>`` id, so it
        lands in the Console's history. Returns ``{"run_id", "session_id"}``; errors as ``_runs_errors``."""
        sid = session_id or new_console_session_id()
        answer = self._runs_call("POST", "/v1/runs", {"input": message, "session_id": sid}, session_key=True)
        run_id = answer.get("run_id")
        if not isinstance(run_id, str) or not run_id:
            raise BridgeUnavailable("orchestrator accepted the run without a run id")
        return {"run_id": run_id, "session_id": sid}

    def run_events(self, run_id: str) -> Iterator[dict[str, Any]]:
        """``GET /v1/runs/{id}/events``: each SSE frame's JSON payload, in order (its ``event`` field is the
        type; Hermes adds ``run_id``, ``seq`` and ``timestamp``). Comments (``: keepalive``) and non-JSON data
        are skipped. Each call replays the run from its first event while Hermes still buffers it, so a
        reconnecting reader de-duplicates by ``seq``. The socket timeout (``RUN_EVENTS_TIMEOUT``) only catches
        a dead link: a run waiting on an approval stays quiet for minutes, with keepalives."""
        req = self._runs_request("GET", f"/v1/runs/{_path_part(run_id)}/events", accept="text/event-stream")
        frames = _SseFrames()
        with self._runs_errors(), urllib.request.urlopen(req, timeout=RUN_EVENTS_TIMEOUT) as resp:
            for raw in resp:
                frame = frames.feed(raw.decode("utf-8", errors="replace"))
                if frame is None:
                    continue
                try:
                    payload = json.loads(frame[1])
                except ValueError:  # not a run event (a future frame kind): nothing to apply
                    continue
                if isinstance(payload, dict):
                    yield payload

    def run_status(self, run_id: str) -> dict[str, Any]:
        """``GET /v1/runs/{id}``: Hermes' pollable status (``status``, ``session_id``, ``output``, ``usage``,
        ``pending_controls``, ...), what the hub reads when it lost the event stream."""
        return self._runs_call("GET", f"/v1/runs/{_path_part(run_id)}")

    def stop_run(self, run_id: str) -> dict[str, Any]:
        """``POST /v1/runs/{id}/stop``: Hermes stops the turn at its next safe point (``{"status": "stopping"}``);
        the run's stream then ends with ``run.cancelled``."""
        return self._runs_call("POST", f"/v1/runs/{_path_part(run_id)}/stop", {})

    # -- sessions (the Console's chat history, chat_sessions.py) -----------------------------------
    def list_sessions(self, limit: int = 50, offset: int = 0) -> dict[str, Any]:
        """One page of ``GET /api/sessions`` (Hermes orders it by last activity and leaves subagent children
        out): ``{"data": [session], "has_more": bool}``."""
        query = urllib.parse.urlencode({"limit": limit, "offset": offset})
        answer = self._runs_call("GET", f"/api/sessions?{query}")
        return {"data": [s for s in answer.get("data") or [] if isinstance(s, dict)], "has_more": bool(answer.get("has_more"))}

    def session_messages(self, session_id: str) -> list[dict[str, Any]]:
        """Every row of ``GET /api/sessions/{id}/messages``, oldest first. Hermes' default page is the latest
        500 rows, so this asks ``order=oldest`` explicitly and follows the ``pagination`` object (its
        ``limit`` is what Hermes granted, which may be less than asked) until a short page."""
        rows: list[dict[str, Any]] = []
        for _ in range(MESSAGES_MAX_PAGES):
            query = urllib.parse.urlencode({"limit": MESSAGES_PAGE, "offset": len(rows), "order": "oldest"})
            answer = self._runs_call("GET", f"/api/sessions/{_path_part(session_id)}/messages?{query}")
            page = [row for row in answer.get("data") or [] if isinstance(row, dict)]
            rows += page
            granted = (answer.get("pagination") or {}).get("limit")
            if not page or len(page) < (granted if isinstance(granted, int) and granted > 0 else MESSAGES_PAGE):
                break
        return rows

    def get_session(self, session_id: str) -> dict[str, Any]:
        """``GET /api/sessions/{id}``: the session object (``id``, ``title``, ``started_at``, counts, ...)."""
        session = self._runs_call("GET", f"/api/sessions/{_path_part(session_id)}").get("session")
        if not isinstance(session, dict):
            raise BridgeUnavailable("orchestrator answered without the session")
        return session

    def _runs_request(
        self, method: str, path: str, body: dict[str, Any] | None = None, *, accept: str = "application/json", session_key: bool = False
    ) -> urllib.request.Request:
        headers = {"Authorization": f"Bearer {self._key()}", "Accept": accept}
        if session_key:
            headers["X-Hermes-Session-Key"] = self.session_key
        data = None
        if body is not None:
            data = json.dumps(body).encode()
            headers["Content-Type"] = "application/json"
        return urllib.request.Request(f"{self.url}{path}", data=data, headers=headers, method=method)

    def _runs_call(self, method: str, path: str, body: dict[str, Any] | None = None, *, session_key: bool = False) -> dict[str, Any]:
        """One JSON call of the Runs / Sessions API, capped at ``RUNS_TIMEOUT`` (never a turn's 600 s)."""
        req = self._runs_request(method, path, body, session_key=session_key)
        with self._runs_errors(), urllib.request.urlopen(req, timeout=min(self.timeout, RUNS_TIMEOUT)) as resp:
            answer = json.loads(resp.read().decode("utf-8", errors="replace") or "{}")
        if not isinstance(answer, dict):
            raise BridgeUnavailable(f"orchestrator answered {path.split('?')[0]} with {type(answer).__name__}, not an object")
        return answer

    @contextmanager
    def _runs_errors(self) -> Iterator[None]:
        """``_transport_errors`` for the Runs and Sessions calls: an HTTP error answer becomes ``RunRefused``
        with Hermes' error text (the run hub tells a 404 from the rest), anything else ``BridgeUnavailable``.
        Both texts reach the browser, so the key is scrubbed from them (a proxy may echo the request)."""
        try:
            yield
        except urllib.error.HTTPError as exc:
            try:
                detail = exc.read().decode("utf-8", errors="replace")
            except (OSError, http.client.HTTPException):
                detail = ""
            raise RunRefused(exc.code, self._scrub(_hermes_error_text(exc.code, detail))) from exc
        except (urllib.error.URLError, socket.timeout, OSError, ValueError, http.client.HTTPException) as exc:
            raise BridgeUnavailable(self._scrub(f"orchestrator unreachable at {self.url}: {exc}")) from exc

    def _scrub(self, text: str) -> str:
        key = read_api_key(self.key_file)
        return text.replace(key, "[redacted]") if key else text


def new_console_session_id() -> str:
    """A new Console chat id: ``console-<16 hex>`` (the Console's history keeps only these)."""
    return f"console-{uuid.uuid4().hex[:16]}"


def _path_part(value: str) -> str:
    """A run or session id as one URL path segment (``/`` and ``..`` cannot reach another endpoint)."""
    return urllib.parse.quote(value, safe="")


def _hermes_error_text(status: int, body: str) -> str:
    """The text of a Hermes error answer: ``{"error": {"message"}}`` (its OpenAI-style envelope), ``{"error":
    "..."}`` or ``{"message"}``; else the status and the start of the body."""
    try:
        payload = json.loads(body)
    except ValueError:
        payload = None
    if isinstance(payload, dict):
        error = payload.get("error")
        for text in (error.get("message") if isinstance(error, dict) else error, payload.get("message")):
            if isinstance(text, str) and text.strip():
                return text.strip()[:300]
    flat = " ".join(body.split())[:300]
    return f"orchestrator API answered HTTP {status}: {flat}" if flat else f"orchestrator API answered HTTP {status}"


def _progress(event: str, payload: dict[str, Any]) -> dict[str, str] | None:
    """A Hermes extension frame -> a ``progress`` line ``{tool, preview}``, or ``None`` (nothing to show).

    * ``hermes.tool.progress`` — a tool started (its ``label`` is the preview); ``completed`` frames
      are dropped.
    * ``approval.request`` — a streaming turn routes dangerous-command approvals to the stream and
      waits ``approvals.timeout`` for ``POST /v1/runs/{id}/approval`` (an ``approval`` event follows).
    * ``hermes.status`` — why the stream is quiet (provider wait, retry, compaction).
    """
    if event == "hermes.tool.progress" and payload.get("status") == "running":
        tool = str(payload.get("tool") or "")
        label = str(payload.get("label") or "")
        return {"tool": tool, "preview": "" if label == tool else _one_line(label)}
    if event == "approval.request":
        command = str(payload.get("command") or payload.get("description") or "a flagged action")
        return {"tool": "approval", "preview": _one_line(f"{command} (waiting for approval)")}
    if event == "hermes.status" and (status := _one_line(str(payload.get("text") or ""))):
        return {"tool": "status", "preview": status}
    return None


def _approval(payload: dict[str, Any]) -> dict[str, Any]:
    """An ``approval.request`` frame -> the ``approval`` event: what the Console shows (the command and
    description arrive redacted) and what ``HermesApiBridge.approve`` must echo. ``run_id`` is the
    completion id; ``request_id`` / ``execution_generation`` name the exact prompt (a gateway with a
    session authority answers only ``{request_id, execution_generation, choice}``)."""
    return {
        "run_id": str(payload.get("run_id") or ""),
        "command": str(payload.get("command") or ""),
        "description": str(payload.get("description") or ""),
        "choices": [str(choice) for choice in payload.get("choices") or []],
        "pattern_key": payload.get("pattern_key") or None,
        "request_id": payload.get("request_id") or None,
        "execution_generation": payload.get("execution_generation"),
        "timeout_s": payload.get("timeout_s"),
    }


class _SseFrames:
    """Incremental ``text/event-stream`` parser: ``feed`` one line; a blank line completing a frame
    returns ``(event, data)`` (comments such as ``: keepalive`` and data-less frames return nothing)."""

    def __init__(self) -> None:
        self.event = ""
        self.data: list[str] = []

    def feed(self, line: str) -> tuple[str, str] | None:
        line = line.rstrip("\r\n")
        if not line:
            frame = (self.event or "message", "\n".join(self.data)) if self.data else None
            self.event, self.data = "", []
            return frame
        if line.startswith(":"):
            return None
        field, _, value = line.partition(":")
        value = value.removeprefix(" ")
        if field == "event":
            self.event = value
        elif field == "data":
            self.data.append(value)
        return None


def _one_line(text: str, limit: int = 160) -> str:
    """A progress preview: whitespace collapsed to one line, at most ``limit`` characters."""
    flat = " ".join(text.split())
    return flat if len(flat) <= limit else flat[: limit - 1].rstrip() + "…"


def _completion_text(body: dict[str, Any]) -> str:
    choices = body.get("choices") or []
    if not choices:
        return ""
    choice = choices[0] or {}
    message = choice.get("message") or {}
    content = message.get("content")
    if isinstance(content, list):  # OpenAI "parts" shape
        content = "".join(part.get("text", "") for part in content if isinstance(part, dict))
    return _reply_text(content or "", choice.get("finish_reason"))


def _reply_text(content: str, finish_reason: Any) -> str:
    """The reply as the Console shows it: the stripped text, plus a note when the turn ended in
    ``error`` / ``cancelled`` (shared by ``chat`` and ``chat_stream``)."""
    text = content.strip()
    if finish_reason in {"error", "cancelled"}:
        note = f"[orchestrator turn ended with finish_reason={finish_reason}]"
        text = f"{text}\n\n{note}" if text else note
    return text


# ----------------------------------------------------------------------------- CLI fallback bridge
class HermesCliBridge:
    """Fallback transport: ``hermes --profile <p> [--resume <sid>] -z <message>`` as a subprocess.

    ``-z`` prints only the final reply and records a ``source='oneshot'`` session in the profile's
    ``state.db``; the first turn's session id is recovered from there (read-only) so later turns can
    ``--resume`` it. Limitations (documented in ``docs/ORCHESTRATOR.md``): ``-z`` auto-bypasses
    command approvals, every turn pays CLI start-up, and two first-turns at the same instant could
    mis-attribute a session id.

    Env: ``ORCHESTRATOR_PROFILE`` (default ``orchestrator``), ``ORCHESTRATOR_HERMES_CMD`` (default
    ``hermes`` on PATH), ``ORCHESTRATOR_TIMEOUT`` seconds per turn (default 600).
    """

    name = "hermes-cli"

    def __init__(
        self,
        profile: str | None = None,
        *,
        profile_home: Path | str | None = None,
        hermes_cmd: str | None = None,
        runner=None,
        timeout: float | None = None,
    ):
        self.profile = profile or os.environ.get("ORCHESTRATOR_PROFILE") or DEFAULT_PROFILE
        self.profile_home = Path(profile_home) if profile_home else default_profile_home(self.profile)
        self.hermes_cmd = hermes_cmd or os.environ.get("ORCHESTRATOR_HERMES_CMD") or "hermes"
        self.timeout = float(timeout if timeout is not None else os.environ.get("ORCHESTRATOR_TIMEOUT") or 600.0)
        self._run = runner or self._subprocess_runner

    @staticmethod
    def _subprocess_runner(cmd: list[str], timeout: float) -> subprocess.CompletedProcess:
        env = {k: v for k, v in os.environ.items() if k != "HERMES_HOME"}  # the profile picks its own home
        return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, check=False, env=env)

    def available(self) -> bool:
        return bool(shutil.which(self.hermes_cmd)) and (self.profile_home / "config.yaml").is_file()

    def chat(self, message: str, session_id: str | None = None) -> dict[str, Any]:
        cmd = [self.hermes_cmd, "--profile", self.profile]
        if session_id:
            cmd += ["--resume", session_id]
        cmd += ["-z", message]
        known = set() if session_id else self._oneshot_session_ids()
        try:
            proc = self._run(cmd, self.timeout)
        except (OSError, subprocess.SubprocessError) as exc:
            raise BridgeUnavailable(f"orchestrator CLI failed: {exc}") from exc
        if proc.returncode != 0:
            detail = (proc.stderr or proc.stdout or "").strip()[-300:]
            raise BridgeUnavailable(f"orchestrator CLI exit {proc.returncode}: {detail}")
        sid = session_id or self._newest_oneshot_session(exclude=known) or ""
        return {"reply": (proc.stdout or "").strip(), "session_id": sid}

    def approve(self, run_id: str, choice: str, **prompt: Any) -> dict[str, Any]:
        raise ApprovalUnsupported("the hermes -z bridge cannot answer approvals (they need HermesApiBridge)")

    # -- state.db (read-only) ------------------------------------------------------------------
    def _oneshot_session_ids(self) -> set[str]:
        return {row[0] for row in self._query("SELECT id FROM sessions WHERE source = 'oneshot'")}

    def _newest_oneshot_session(self, exclude: set[str]) -> str | None:
        rows = self._query("SELECT id FROM sessions WHERE source = 'oneshot' ORDER BY started_at DESC")
        for (sid,) in rows:
            if sid not in exclude:
                return sid
        return rows[0][0] if rows else None

    def _query(self, sql: str) -> list[tuple]:
        db = self.profile_home / "state.db"
        if not db.is_file():
            return []
        try:
            con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
            try:
                return list(con.execute(sql))
            finally:
                con.close()
        except sqlite3.Error:
            return []


# ----------------------------------------------------------------------------- streaming
async def astream_chat(bridge: OrchestratorBridge, message: str, session_id: str | None = None) -> AsyncGenerator[ChatEvent, None]:
    """``POST /api/chat/stream`` events as ``(name, data)``: ``progress`` / ``delta`` / ``approval`` /
    then exactly one terminal ``done`` or ``error`` (bridge failures become ``error``).

    The (blocking) bridge runs in its own thread, never on the event loop, and is always drained to
    its end: a client that goes away mid-turn does not cut the orchestrator's turn short, the same as
    a ``POST /api/chat`` whose caller left.
    """
    loop = asyncio.get_running_loop()
    queue: asyncio.Queue[ChatEvent | None] = asyncio.Queue()
    gone = threading.Event()  # the consumer left: keep draining the bridge, stop handing events over

    def emit(item: ChatEvent | None) -> None:
        if gone.is_set():
            return
        try:
            loop.call_soon_threadsafe(queue.put_nowait, item)
        except RuntimeError:  # the event loop is closed (server shutdown)
            gone.set()

    def pump() -> None:
        finished = False
        try:
            for event in _bridge_events(bridge, message, session_id):
                finished = finished or event[0] in ("done", "error")
                emit(event)
            if not finished:
                emit(("error", {"error": "orchestrator stream ended without a reply"}))
        except BridgeUnavailable as exc:
            emit(("error", {"error": str(exc) or "orchestrator not configured"}))
        except Exception as exc:  # noqa: BLE001 — a bridge bug must still end the stream readably
            logger.exception("orchestrator chat stream failed")
            emit(("error", {"error": f"orchestrator stream failed: {type(exc).__name__}: {exc}"}))
        finally:
            emit(None)

    threading.Thread(target=pump, name="console-chat-stream", daemon=True).start()
    try:
        while (event := await queue.get()) is not None:
            yield event
    finally:
        gone.set()


def _bridge_events(bridge: OrchestratorBridge, message: str, session_id: str | None) -> Iterator[ChatEvent]:
    """The bridge's own ``chat_stream`` when it has one; otherwise one ``done`` from ``chat()``."""
    chat_stream = getattr(bridge, "chat_stream", None)
    if callable(chat_stream):
        yield from chat_stream(message, session_id)
        return
    yield ("done", bridge.chat(message, session_id))


# ----------------------------------------------------------------------------- loader
def load_bridge(spec: str | None) -> OrchestratorBridge:
    """``module.path:ClassName`` -> instance; anything unset/invalid -> ``NullBridge``."""
    if not spec or ":" not in spec:
        return NullBridge()
    module_name, _, class_name = spec.partition(":")
    try:
        module = importlib.import_module(module_name)
        factory = getattr(module, class_name)
        bridge = factory()
    except Exception:  # noqa: BLE001 — a misconfigured bridge must not take the API down
        return NullBridge()
    return bridge if isinstance(bridge, OrchestratorBridge) else NullBridge()
