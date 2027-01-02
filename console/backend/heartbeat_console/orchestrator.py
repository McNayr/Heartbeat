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
import re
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
from collections.abc import AsyncGenerator, Callable, Iterator
from contextlib import contextmanager
from functools import lru_cache
from pathlib import Path
from typing import Any, Protocol, runtime_checkable

from . import approval_risks
from .sources.hermes import log_error

logger = logging.getLogger(__name__)


class BridgeUnavailable(RuntimeError):
    """Raised by ``chat`` when no orchestrator is reachable. ``maybe_sent``: the message may have reached the
    orchestrator before this failed, so sending it again could run it twice."""

    def __init__(self, *args: object, maybe_sent: bool = False) -> None:
        super().__init__(*args)
        self.maybe_sent = maybe_sent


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
    profile's ``.env``) is searched for ``API_SERVER_KEY=``. ``None`` when missing/empty. Raises ``ValueError`` as
    ``_read_key`` does."""
    if not path:
        return None
    try:
        return _read_key(Path(path))
    except OSError:
        return None


def default_key_file(profile: str) -> Path:
    return Path(os.environ.get("ORCHESTRATOR_API_KEY_FILE") or (default_profile_home(profile) / ".env"))


def gateway_key() -> str | None:
    """The key the chat uses, to take it out of texts that come from elsewhere (``tool_calls.without_gateway_key``).
    ``None`` when there is no key file, or no key in it. Raises ``OSError`` or ``ValueError`` when the file is there but
    cannot be read: then nobody knows what to hide."""
    path = default_key_file(os.environ.get("ORCHESTRATOR_PROFILE") or DEFAULT_PROFILE)
    try:
        info = path.stat()
    except (FileNotFoundError, NotADirectoryError):
        return None
    return _key_of_file(path, info.st_mtime_ns, info.st_size, info.st_ino)


@lru_cache(maxsize=4)
def _key_of_file(path: Path, *_version: int) -> str | None:
    """Read once per version of the file: masking asks for the key with every text."""
    return _read_key(path)


def _read_key(path: Path) -> str | None:
    """The key in the file. A byte that is not UTF-8 elsewhere in it does not matter once the key is found. In the key it
    does, and raises ``ValueError``: a key read wrong would not be found in the texts it must be taken out of. So does one
    anywhere in a file where no key is found (UTF-16, or a damaged name): that file may hold a key."""
    text = path.read_text(encoding="utf-8-sig", errors="surrogateescape")
    key = _key_in(text)
    # what such a byte is read as; and NUL, which UTF-16 without its mark is full of
    if any(char == "\0" or "\udc80" <= char <= "\udcff" for char in key or text):
        raise ValueError("the key file is damaged or not UTF-8")
    return key


def _key_in(text: str) -> str | None:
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
        self.key_file = Path(key_file or default_key_file(self.profile))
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
        except (urllib.error.URLError, socket.timeout, OSError, ValueError, http.client.HTTPException):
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
        """HTTP errors / unreachable server / unreadable body -> ``BridgeUnavailable``. The text reaches the
        browser, so the key is scrubbed from it (``_hermes_error_detail`` says in which order).

        ``maybe_sent`` is unset only where the request did not get through: a 4xx refuses it, ``URLError``
        is how urllib says that connecting or sending failed, and ``InvalidURL`` comes before both."""
        try:
            yield
        except urllib.error.HTTPError as exc:
            detail, _ = _hermes_error_detail(_error_body(exc), self._scrub)
            text = _with_detail(f"orchestrator API answered HTTP {exc.code}", detail)
            raise BridgeUnavailable(text, maybe_sent=exc.code >= 500) from exc
        except (urllib.error.URLError, socket.timeout, OSError, ValueError) as exc:
            text = self._scrub(f"orchestrator unreachable at {self.url}: {exc}")
            raise BridgeUnavailable(text, maybe_sent=not isinstance(exc, urllib.error.URLError)) from exc
        except http.client.HTTPException as exc:  # the type only: BadStatusLine quotes the line the gateway sent
            text = self._scrub(f"orchestrator unreachable at {self.url}: {type(exc).__name__}")
            raise BridgeUnavailable(text, maybe_sent=not isinstance(exc, http.client.InvalidURL)) from exc

    def chat(self, message: str, session_id: str | None = None) -> dict[str, Any]:
        req, sid = self._completion_request(message, session_id, stream=False)
        with self._transport_errors():
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                body = json.loads(resp.read().decode("utf-8", errors="replace") or "{}")
        return {"reply": _completion_text(_answer_object(body, "the chat"), self._scrub), "session_id": sid}

    def chat_stream(self, message: str, session_id: str | None = None) -> Iterator[ChatEvent]:
        """``chat`` with ``"stream": true`` — same request, session headers and timeout (here capping the
        whole turn): a ``progress`` line per started tool / approval wait / Hermes status line (an approval
        wait also yields an ``approval`` event, see ``_approval``), a ``delta`` per reply chunk as Hermes
        sends it, then ``done`` with the reply ``chat`` would have returned. The key is scrubbed from all of
        them; a chunk's ending that could be the start of the key waits for the next chunk (``_DeltaScrub``).
        Raises ``BridgeUnavailable`` like ``chat``, and also when the turn fails without a reply or the
        stream ends before ``[DONE]``."""
        req, sid = self._completion_request(message, session_id, stream=True)
        deadline = time.monotonic() + self.timeout  # keepalives arrive every 10 s and must not extend the turn
        key = read_api_key(self.key_file)  # once per stream, not per chunk
        deltas = _DeltaScrub(key)
        parts: list[str] = []  # as Hermes sent them: the reply is scrubbed as a whole
        finish_reason = failure = None
        frames = _SseFrames()
        with self._transport_errors(), urllib.request.urlopen(req, timeout=self.timeout) as resp:
            for raw in resp:
                if time.monotonic() > deadline:
                    raise BridgeUnavailable(f"orchestrator turn exceeded the {self.timeout:g} s timeout", maybe_sent=True)
                frame = frames.feed(raw.decode("utf-8", errors="replace"))
                if frame is None:
                    continue
                event, data = frame
                if data == "[DONE]":
                    break
                payload = json.loads(data)
                if event != "message":  # Hermes extensions: tool progress, approvals, status lines
                    payload = _without_key(payload, key)  # before _progress cuts the preview
                    if progress := _progress(event, payload):
                        yield ("progress", progress)
                    if event == "approval.request":
                        yield ("approval", _approval(payload))
                    continue
                choice = (payload.get("choices") or [{}])[0] or {}
                text = (choice.get("delta") or {}).get("content")
                if isinstance(text, str) and text:  # role / reasoning / finish chunks carry no reply text
                    parts.append(text)
                    if shown := deltas.feed(text):
                        yield ("delta", {"text": shown})
                finish_reason = choice.get("finish_reason") or finish_reason
                failure = (payload.get("error") or {}).get("message") or failure  # a failed turn's finish chunk
            else:
                raise BridgeUnavailable("orchestrator stream ended before the turn finished (no [DONE])", maybe_sent=True)
        reply = _without_key("".join(parts), key)
        if finish_reason == "error" and not reply.strip():  # the case non-streaming Hermes answers with 502
            raise BridgeUnavailable(self._scrub(f"orchestrator turn failed: {failure or 'no reply'}"), maybe_sent=True)
        if rest := deltas.end():
            yield ("delta", {"text": rest})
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
                    # saved in the approvals log (approvals.record_chat_answer), so scrubbed
                    detail, _ = _hermes_error_detail(_error_body(exc), self._scrub)
                    raise ApprovalNotPending(_with_detail(f"no pending approval for run {run_id}: HTTP {exc.code}", detail)) from exc
                raise
        if _answer_object(answer, "the approval").get("status") == "already_resolved":  # session authority: answered in the meantime
            raise ApprovalNotPending(f"the approval for run {run_id} was already answered")
        return {"run_id": run_id, "choice": choice, "resolved": True}

    # -- runs (the Console's run hub, chat_runs.py) ------------------------------------------------
    def start_run(self, message: str, session_id: str | None = None) -> dict[str, Any]:
        """Start a turn on the gateway's Runs API: ``POST /v1/runs {"input", "session_id"}`` with the Bearer
        key and ``X-Hermes-Session-Key`` (as ``chat``). Hermes admits the run and answers 202 at once; the
        turn then runs on the gateway whoever watches it. A new chat gets a ``console-<16 hex>`` id, so it
        lands in the Console's history. Returns ``{"run_id", "session_id", "message"}``, the message without the
        key, for the hub to show and save (Hermes gets it as written); errors as ``_runs_errors``."""
        sid = session_id or new_console_session_id()
        answer = self._runs_call("POST", "/v1/runs", {"input": message, "session_id": sid}, session_key=True)
        run_id = answer.get("run_id")
        if not isinstance(run_id, str) or not run_id:
            raise BridgeUnavailable("orchestrator accepted the run without a run id")
        return {"run_id": run_id, "session_id": sid, "message": self._scrub(message)}

    def run_events(self, run_id: str) -> Iterator[dict[str, Any]]:
        """``GET /v1/runs/{id}/events``: each SSE frame's JSON payload, in order (its ``event`` field is the
        type; Hermes adds ``run_id``, ``seq`` and ``timestamp``). Comments (``: keepalive``) and non-JSON data
        are skipped. Each call replays the run from its first event while Hermes still buffers it, so a
        reconnecting reader de-duplicates by ``seq``. The socket timeout (``RUN_EVENTS_TIMEOUT``) only catches
        a dead link: a run waiting on an approval stays quiet for minutes, with keepalives.
        The run hub shows and saves these texts, so the key is scrubbed from all of them."""
        req = self._runs_request("GET", f"/v1/runs/{_path_part(run_id)}/events", accept="text/event-stream")
        key = read_api_key(self.key_file)  # once per stream, not per event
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
                    yield _without_key(payload, key)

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
        """One JSON call of the Runs / Sessions API, capped at ``RUNS_TIMEOUT`` (never a turn's 600 s). The key is
        scrubbed from every text of the answer: the Console shows them, and saves a run's."""
        req = self._runs_request(method, path, body, session_key=session_key)
        with self._runs_errors(), urllib.request.urlopen(req, timeout=min(self.timeout, RUNS_TIMEOUT)) as resp:
            answer = json.loads(resp.read().decode("utf-8", errors="replace") or "{}")
        return self._scrub(_answer_object(answer, path.split("?")[0]))

    @contextmanager
    def _runs_errors(self) -> Iterator[None]:
        """``_transport_errors`` for the Runs and Sessions calls: an HTTP error answer becomes ``RunRefused``
        with Hermes' error text (the run hub tells a 404 from the rest), anything else ``BridgeUnavailable``.
        Both texts reach the browser, so the key is scrubbed from them (a proxy may echo the request)."""
        try:
            yield
        except urllib.error.HTTPError as exc:
            raise RunRefused(exc.code, _hermes_error_text(exc.code, _error_body(exc), self._scrub)) from exc
        except (urllib.error.URLError, socket.timeout, OSError, ValueError) as exc:
            raise BridgeUnavailable(self._scrub(f"orchestrator unreachable at {self.url}: {exc}")) from exc
        except http.client.HTTPException as exc:  # the type only, as in _transport_errors
            raise BridgeUnavailable(self._scrub(f"orchestrator unreachable at {self.url}: {type(exc).__name__}")) from exc

    def _scrub(self, value: Any) -> Any:
        """A text or JSON value without the key (``_without_key``). Opens the key file on every call."""
        return _without_key(value, read_api_key(self.key_file))


REDACTED = "[redacted]"
CUT_KEY_MIN = 8  # this many leading characters of the key count as the key, cut short, where a text was cut
# Where a text was cut: before "..." or "…" or at its end. White space may come first, and the cut may fall inside a JSON
# escape. All of it as it is or as JSON escapes, which have more backslashes in JSON inside JSON.
_ESCAPE_CUT = r"(?:\\++(?:u[0-9a-fA-F]{0,3})?)?"
_BEFORE_CUT = _ESCAPE_CUT + r"(?:\s|\\++[nrt])*" + _ESCAPE_CUT
_CUT_MARK = re.compile(_BEFORE_CUT + r"(?:\.\.\.|…|\\+u2026)")
_CUT_HERE = re.compile(_BEFORE_CUT + r"(?:\.\.\.|…|\\+u2026|\Z)")
_MAYBE_CUT = re.compile(_BEFORE_CUT + r"\.{0,2}\Z")  # the text so far ends where a cut mark could still follow
# In a text that is JSON, a string's closing quote is its end too. An escaped quote is not: it can quote the piece in a
# sentence.
_CLOSING_QUOTE = r'(?:\s|\\++[nrt])*+"\s*'
_JSON_CUT = re.compile(_CLOSING_QUOTE + r"(?:[,:}\]]|\Z)")
_JSON_CUT_INSIDE = re.compile(_CLOSING_QUOTE + r"[,:}\]]")  # the text goes on, so its end says nothing
_MAYBE_JSON_CUT = re.compile(_CLOSING_QUOTE + r"\Z")


def _without_key(value: Any, key: str | None) -> Any:
    """``value`` with ``key`` replaced in every string of it, nested ones and the names in objects included. So is the
    key cut short, at a string's end or before ``...`` or ``…`` (the gateway cuts long texts, and may add line breaks
    before the dots and a quote or words after them), and the key in JSON escapes: a string can itself be JSON that the
    Console reads later (tool results and arguments). In such JSON the key cut short before a closing quote goes too."""
    if not key:
        return value
    if isinstance(value, str):
        return _text_without_key(value, key, in_json=_starts_json(value))
    if isinstance(value, dict):
        return {_without_key(name, key): _without_key(item, key) for name, item in value.items()}
    if isinstance(value, list):
        return [_without_key(item, key) for item in value]
    return value


def _starts_json(text: str) -> bool:
    return text.lstrip().startswith(("{", "["))


def _text_without_key(text: str, key: str, *, in_json: bool, more: bool = False) -> str:
    """``_without_key`` of one text. ``in_json``: it is JSON, or a part of it. ``more``: the text goes on, so its end is
    not a cut."""
    cut_here, json_cut = (_CUT_MARK, _JSON_CUT_INSIDE) if more else (_CUT_HERE, _JSON_CUT)
    text = text.replace(key, REDACTED)
    head, rest = _key_patterns(key)
    out: list[str] = []
    copied = at = 0
    while found := head.search(text, at):
        end, cut = found.end(), None  # cut: the last place where the key ends, whole or cut short
        for char in rest:
            # before each character: a dot can be the key's own or the cut's
            if cut_here.match(text, end) or (in_json and json_cut.match(text, end)):
                cut = end
            if (following := char.match(text, end)) is None:
                break
            end = following.end()
        else:
            cut = end
        if cut is None:
            at = found.start() + 1
        else:
            out += [text[copied:found.start()], REDACTED]
            copied = at = cut
    return "".join(out) + text[copied:]


@lru_cache(maxsize=4)
def _key_patterns(key: str) -> tuple[re.Pattern[str], list[re.Pattern[str]]]:
    """The key's first ``CUT_KEY_MIN`` characters as one pattern, and each later one as its own: every character as it
    is or as a JSON escape, a single quote also as Python escapes it in a list that it writes out."""
    chars = []
    for char in key:
        forms = [re.escape(char), rf"\\u(?i:{ord(char):04x})"]
        if char in "\"\\/'":  # JSON's short escapes, and Python's \'
            forms.insert(0, re.escape("\\" + char))
        chars.append(f"(?:{'|'.join(forms)})")
    return re.compile("".join(chars[:CUT_KEY_MIN])), [re.compile(char) for char in chars[CUT_KEY_MIN:]]


def _key_start(text: str, key: str, *, in_json: bool) -> int:
    """Where the longest ending of ``text`` begins that could be the start of the key, or the key cut short with its cut
    mark still to come; ``len(text)`` when there is none. The whole key is not in ``text``. ``in_json`` as in
    ``_text_without_key``."""
    at = text.find(key[:CUT_KEY_MIN])
    while at >= 0:
        for size in range(CUT_KEY_MIN, len(key)):
            if _MAYBE_CUT.match(text, at + size) or (in_json and _MAYBE_JSON_CUT.match(text, at + size)):
                return at
            if not text.startswith(key[size], at + size):
                break
        at = text.find(key[:CUT_KEY_MIN], at + 1)
    for size in range(min(CUT_KEY_MIN - 1, len(key) - 1, len(text)), 0, -1):
        if text.endswith(key[:size]):
            return len(text) - size
    return len(text)


class _DeltaScrub:
    """Takes the key out of a reply that arrives in chunks: ``feed`` returns what can be shown now and holds back only
    an ending that could be the start of the key, with the white space, dots and closing JSON quote after it that could
    mark a cut; ``end`` returns what is still held when the reply is complete."""

    def __init__(self, key: str | None) -> None:
        self.key = key
        self.held = ""
        self.in_json: bool | None = None  # whether the reply is JSON; None until its first character that is not white space

    def feed(self, text: str) -> str:
        if not self.key:
            return text
        if self.in_json is None and text.strip():
            self.in_json = _starts_json(text)
        in_json = bool(self.in_json)
        text = (self.held + text).replace(self.key, REDACTED)
        start = _key_start(text, self.key, in_json=in_json)
        self.held = text[start:]
        return _text_without_key(text[:start], self.key, in_json=in_json, more=True)

    def end(self) -> str:
        return _text_without_key(self.held, self.key, in_json=bool(self.in_json)) if self.key else ""


def new_console_session_id() -> str:
    """A new Console chat id: ``console-<16 hex>`` (the Console's history keeps only these)."""
    return f"console-{uuid.uuid4().hex[:16]}"


def _path_part(value: str) -> str:
    """A run or session id as one URL path segment (``/`` and ``..`` cannot reach another endpoint)."""
    return urllib.parse.quote(value, safe="")


def _error_body(exc: urllib.error.HTTPError) -> str:
    """The body of an HTTP error answer; empty when it breaks off, so that the status still gets out."""
    try:
        return exc.read().decode("utf-8", errors="replace")
    except (OSError, http.client.HTTPException):
        return ""


def _answer_object(answer: Any, what: str) -> dict[str, Any]:
    """The JSON of a 200 answer, which must be an object; ``what`` names the call in the error."""
    if not isinstance(answer, dict):
        raise BridgeUnavailable(f"orchestrator answered {what} with {type(answer).__name__}, not an object")
    return answer


def _with_detail(text: str, detail: str) -> str:
    return f"{text}: {detail}" if detail else text


def _hermes_error_detail(body: str, scrub: Callable[[Any], Any]) -> tuple[str, bool]:
    """What a Hermes error answer says, and whether that is its own message: ``{"error": {"message"}}`` (its
    OpenAI-style envelope), ``{"error": "..."}`` or ``{"message"}``; else the start of the body. ``scrub`` takes the
    key out after the JSON is read (an escaped key would not match) and before the cut (nor would half a key)."""
    try:
        payload = scrub(json.loads(body))
        body = json.dumps(payload)
    except ValueError:  # not JSON
        payload = None
    except RecursionError:  # nested too deep to read, so an escaped key could not be scrubbed
        payload, body = None, ""
    if isinstance(payload, dict):
        error = payload.get("error")
        for text in (error.get("message") if isinstance(error, dict) else error, payload.get("message")):
            if isinstance(text, str) and text.strip():
                # JSON can hold half a surrogate pair, which cannot be sent to the page as UTF-8
                return text.strip()[:300].encode("utf-8", errors="replace").decode("utf-8"), True
    return scrub(" ".join(body.split()))[:300], False


def _hermes_error_text(status: int, body: str, scrub: Callable[[Any], Any]) -> str:
    """Hermes' own message (``_hermes_error_detail``), else the status and the start of the body."""
    detail, own = _hermes_error_detail(body, scrub)
    return detail if own else _with_detail(f"orchestrator API answered HTTP {status}", detail)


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
        # Session-authority prompts (e.g. protected instruction files) name the prompt `prompt_id` on the Runs
        # event stream (session_api_turn.observe_api_controls); the gateway then accepts only that id as request_id.
        "request_id": payload.get("request_id") or payload.get("prompt_id") or None,
        "execution_generation": payload.get("execution_generation"),
        "timeout_s": payload.get("timeout_s"),
        "explain": approval_risks.explain_request(payload, approval_risks.MASTER_CONTROL),  # plain words; None when unknown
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


def _completion_text(body: dict[str, Any], scrub: Callable[[Any], Any]) -> str:
    """The reply of a chat completion. ``scrub`` takes the key out of the joined text (a key can be split across the
    parts of a reply), before the note is added (a key cut short is found at the end of the text)."""
    choices = body.get("choices") or []
    if not choices:
        return ""
    choice = choices[0] or {}
    message = choice.get("message") or {}
    content = message.get("content")
    if isinstance(content, list):  # OpenAI "parts" shape
        content = "".join(part.get("text", "") for part in content if isinstance(part, dict))
    return _reply_text(scrub((content or "").strip()), choice.get("finish_reason"))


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
        except (OSError, subprocess.SubprocessError) as exc:  # the type only: a timeout quotes the command, message and all
            # OSError: the command never started. Anything later, a timeout above all, may have had the message.
            raise BridgeUnavailable(f"orchestrator CLI failed: {type(exc).__name__}", maybe_sent=not isinstance(exc, OSError)) from exc
        if proc.returncode != 0:  # the code only: its output can hold anything
            raise BridgeUnavailable(f"orchestrator CLI exit {proc.returncode}", maybe_sent=True)
        sid = session_id or self._newest_oneshot_session(exclude=known) or ""
        reply = _without_key((proc.stdout or "").strip(), read_api_key(self.profile_home / ".env"))
        return {"reply": reply, "session_id": sid}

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
    then exactly one terminal ``done`` or ``error`` (bridge failures become ``error``). An ``error`` carries
    ``"maybe_sent": true`` when the message may have reached the orchestrator: the turn had shown an event,
    the bridge says so (``BridgeUnavailable.maybe_sent``), or nobody knows (it ended with no reply, or broke).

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

    def fail(error: str, maybe_sent: bool) -> None:
        emit(("error", {"error": error, **({"maybe_sent": True} if maybe_sent else {})}))

    def pump() -> None:
        finished = False
        started = False  # the turn showed something, so the message got there
        try:
            for event in _bridge_events(bridge, message, session_id):
                finished = finished or event[0] in ("done", "error")
                started = started or event[0] in ("progress", "delta", "approval")
                if started and event[0] == "error":  # a bridge's own ``error``, not through ``fail``
                    event = ("error", {**event[1], "maybe_sent": True})
                emit(event)
            if not finished:
                fail("orchestrator stream ended without a reply", True)
        except BridgeUnavailable as exc:
            fail(str(exc) or "orchestrator not configured", started or exc.maybe_sent)
        except Exception as exc:  # noqa: BLE001 — a bridge bug must still end the stream readably
            log_error(logger, "orchestrator chat stream failed", exc)
            # the type only: the error's text can quote the gateway's reply
            fail(f"orchestrator stream failed: {type(exc).__name__}", True)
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
