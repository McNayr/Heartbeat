"""program-status: report Hermes turn state to the terminal with OSC 7501.

The Program Status Protocol (OSC 7501, rev 0.4) lets a program tell its terminal
whether it is idle, working, done, blocked on a person, or failed. herdr-core
(`hc get <t>` -> `status`), Ghostty, Fut and Otty read it; terminals that do not
know the sequence drop it.
"""
from __future__ import annotations

import base64
import json
import os
import re
import shutil
import subprocess
import threading
import time
from pathlib import Path

ESC = b"\x1b"
OSC_PREFIX = ESC + b"]7501;"
ST = ESC + b"\\"

STATES = ("idle", "working", "done", "blocked", "error", "clear")
KINDS = ("permission", "question", "auth")
DEFAULT_MAX_MSG_CHARS = 96
APPROVAL_MSG_CHARS = 200  # "<description>: <command>" while an approval waits (the Console shows 200)
MAX_TITLE_BYTES = 192
MAX_MSG_BYTES = 2048

_WHITESPACE_RE = re.compile(r"\s+")
_CONTROL_RE = re.compile(r"[\x00-\x1f\x7f-\x9f]")


def _one_line(text: str, max_chars: int, max_bytes: int) -> str:
    text = _WHITESPACE_RE.sub(" ", text)
    text = _CONTROL_RE.sub("", text).strip()
    text = text[:max_chars]
    while len(text.encode("utf-8")) > max_bytes:
        text = text[:-1]
    return text


def _b64(text: str) -> str:
    return base64.b64encode(text.encode("utf-8")).decode("ascii")


def encode_report(state: str, *, app: str | None = "hermes", kind: str | None = None,
                  msg: str | None = None, title: str | None = None, progress: int | None = None,
                  max_msg_chars: int = DEFAULT_MAX_MSG_CHARS) -> bytes:
    """One OSC 7501 report. ``msg``/``title`` are reduced to a single line and base64-encoded;
    ``kind`` only travels with ``blocked``, ``progress`` only with ``working``/``blocked``."""
    if state not in STATES:
        raise ValueError(f"unknown program status state {state!r}")
    if kind is not None and kind not in KINDS:
        raise ValueError(f"unknown blocked kind {kind!r}")
    pairs = [f"state={state}"]
    if kind and state == "blocked":
        pairs.append(f"kind={kind}")
    if progress is not None and state in ("working", "blocked"):
        pairs.append(f"progress={max(0, min(100, int(progress)))}")
    if app:
        pairs.append(f"app={app}")
    if title:
        line = _one_line(title, max_chars=MAX_TITLE_BYTES, max_bytes=MAX_TITLE_BYTES)
        if line:
            pairs.append("title=" + _b64(line))
    if msg:
        line = _one_line(msg, max_chars=max_msg_chars, max_bytes=MAX_MSG_BYTES)
        if line:
            pairs.append("msg=" + _b64(line))
    return OSC_PREFIX + ":".join(pairs).encode("ascii") + ST


# --- which terminal does a session live in? --------------------------------------------------
#
# Hermes 0.23 runs every turn in the profile's gateway process, not in the terminal the operator
# launched; the gateway has no tty of its own. Three ways back to the client's pty, in order:
#   1. ``PROGRAM_STATUS_TTY`` in the session's frozen client env (exported by ``hermes-hb``;
#      needs ``terminal.client_env_passthrough: [PROGRAM_STATUS_TTY]`` in the profile config).
#   2. The CLI's own breadcrumb ``$HERMES_HOME/terminal-sessions/tty-dev-pts-N`` (written for
#      interactive sessions by ``hermes_cli.terminal_breadcrumbs``; nothing to configure).
#   3. ``HC_TERMINAL_ID`` in the client env -> ``hc get <id> --json`` -> the program's pid -> its
#      stdin device (herdr-core only; also needs the passthrough entry).

BREADCRUMB_PREFIX = "tty-"
_ENV_TTY = "PROGRAM_STATUS_TTY"
_ENV_HC = "HC_TERMINAL_ID"


def _is_tty_path(path: str) -> bool:
    return path.startswith("/dev/pts/") or path.startswith("/dev/tty")


def breadcrumb_tty(name: str) -> str | None:
    """``tty-dev-pts-12`` -> ``/dev/pts/12`` (the breadcrumb writer replaced ``/`` with ``-``)."""
    if not name.startswith(BREADCRUMB_PREFIX):
        return None
    parts = name[len(BREADCRUMB_PREFIX):].split("-")
    if len(parts) < 2 or parts[0] != "dev":
        return None
    return "/" + "/".join(parts)


def _breadcrumb_lookup(session_id: str, hermes_home) -> str | None:
    directory = Path(hermes_home) / "terminal-sessions"
    try:
        names = os.listdir(directory)
    except OSError:
        return None
    newest, newest_ts = None, -1.0
    for name in names:
        try:
            data = json.loads((directory / name).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(data, dict) or data.get("session_id") != session_id:
            continue
        ts = float(data.get("ts") or 0)
        if ts > newest_ts:
            newest, newest_ts = breadcrumb_tty(name), ts
    return newest


def _tty_of_pid(pid: int) -> str | None:
    for fd in (0, 1, 2):
        try:
            target = os.readlink(f"/proc/{pid}/fd/{fd}")
        except OSError:
            continue
        if _is_tty_path(target):
            return target
    return None


def _hc_terminal_tty(terminal_id: str) -> str | None:
    """The pty of an hc terminal: ``hc get <t> --json`` names the pid of the program it runs."""
    hc = shutil.which("hc") or os.path.expanduser("~/.local/bin/hc")
    try:
        done = subprocess.run([hc, "get", terminal_id, "--json"], capture_output=True, timeout=3,
                              stdin=subprocess.DEVNULL, check=False)
        facts = json.loads(done.stdout.decode("utf-8", "replace") or "{}")
    except (OSError, ValueError, subprocess.SubprocessError):
        return None
    for pid in ((facts.get("foreground") or {}).get("pid"), facts.get("pid")):
        if isinstance(pid, int) and pid > 0:
            tty = _tty_of_pid(pid)
            if tty:
                return tty
    return None


def resolve_tty(session_id: str, *, client_env, hermes_home, hc_tty=_hc_terminal_tty,
                exists=os.path.exists) -> str | None:
    env = client_env or {}
    candidate = env.get(_ENV_TTY, "")
    if candidate and exists(candidate):
        return candidate
    crumb = _breadcrumb_lookup(session_id, hermes_home)
    if crumb and exists(crumb):
        return crumb
    terminal_id = env.get(_ENV_HC, "")
    if terminal_id:
        via_hc = hc_tty(terminal_id)
        if via_hc and exists(via_hc):
            return via_hc
    return None


# --- the reporter ------------------------------------------------------------------------------

def write_to_tty(path: str, data: bytes) -> None:
    """One non-blocking write; a full or gone pty is ignored (status must never stall a turn)."""
    fd = os.open(path, os.O_WRONLY | os.O_NOCTTY | os.O_NONBLOCK)
    try:
        os.write(fd, data)
    finally:
        os.close(fd)


_NEGATIVE_TTL_SECONDS = 20.0


class Reporter:
    """Sends one report per state change to the pty of the session it belongs to."""

    def __init__(self, *, resolve, write=write_to_tty, app: str | None = "hermes"):
        self._resolve = resolve
        self._write = write
        self._app = app
        self._lock = threading.Lock()
        self._tty: dict[str, str] = {}
        self._missing: dict[str, float] = {}
        self._last: dict[str, bytes] = {}
        self._state: dict[str, str] = {}

    def _tty_for(self, session_id: str) -> str | None:
        tty = self._tty.get(session_id)
        if tty:
            return tty
        if time.monotonic() - self._missing.get(session_id, -1e9) < _NEGATIVE_TTL_SECONDS:
            return None
        tty = self._resolve(session_id)
        if tty:
            self._tty[session_id] = tty
            self._missing.pop(session_id, None)
        else:
            self._missing[session_id] = time.monotonic()
        return tty

    def report(self, session_id: str, state: str, *, kind: str | None = None, msg: str | None = None,
               title: str | None = None, max_msg_chars: int = DEFAULT_MAX_MSG_CHARS) -> bool:
        if not session_id:
            return False
        with self._lock:
            tty = self._tty_for(session_id)
            if not tty:
                return False
            data = encode_report(state, app=self._app, kind=kind, msg=msg, title=title, max_msg_chars=max_msg_chars)
            if self._last.get(session_id) == data:
                return False
            try:
                self._write(tty, data)
            except OSError:
                self._tty.pop(session_id, None)
                return False
            self._last[session_id] = data
            self._state[session_id] = state
            return True

    def state(self, session_id: str) -> str | None:
        return self._state.get(session_id)

    def forget(self, session_id: str) -> None:
        with self._lock:
            for table in (self._tty, self._missing, self._last, self._state):
                table.pop(session_id, None)


# --- Hermes hooks -> states ---------------------------------------------------------------------

_INPUT_KINDS = {"approval": "permission", "clarify": "question", "sudo": "auth"}


def _hermes_redact(text: str) -> str:
    """Hermes' own redaction for approval surfaces, forced on (secrets masked, hidden characters
    shown). Only importable inside Hermes; anywhere else the import fails and no command is sent."""
    from agent.redact import redact_approval_display  # type: ignore

    return redact_approval_display(text, force=True)


def _redacted(text: str, redact) -> str | None:
    """``redact(text)``, or None when redaction fails or leaves nothing (then the text is not sent)."""
    try:
        shown = redact(text)
    except Exception:
        return None
    return shown if isinstance(shown, str) and shown.strip() else None


def approval_message(description, command, redact=None) -> str:
    """The blocked msg while an approval waits: ``"<description>: <command>"``.

    The command (which may hold secrets) goes out only through ``redact`` (default: Hermes'
    ``redact_approval_display(..., force=True)``); when redaction fails or yields nothing, the
    message is the description alone. Hook payloads are not always redacted (the classic CLI
    redacts only with ``security.redact_secrets`` on), so the plugin never relies on that."""
    redact = redact or _hermes_redact
    raw_description = str(description or "").strip()
    desc = (_redacted(raw_description, redact) if raw_description else None) or raw_description or "Approval needed"
    raw_command = str(command or "")
    shown_command = _redacted(raw_command, redact) if raw_command.strip() else None
    return f"{desc}: {shown_command}" if shown_command else desc


def _session_of(kw) -> str:
    return str(kw.get("session_id") or kw.get("session_key") or "")


def build_hooks(reporter: Reporter, redact=None) -> dict:
    """The plugin's hook callbacks, keyed by Hermes hook name (payload keys as in hooks.md)."""
    done_msg: dict[str, str] = {}
    # Sessions whose blocked msg already is the pre_approval_request one ("<description>: <command>");
    # the approval's own on_human_input_request (the command alone) must not replace it.
    approval_reported: set[str] = set()
    # Parent session -> its live subagents (child session ids). A turn that ends while background
    # subagents still run is not done: the pane stays `working` until the last one stops.
    children: dict[str, set[str]] = {}
    in_turn: set[str] = set()
    lock = threading.Lock()

    def _background_msg(n: int) -> str:
        return f"{n} subagent{'s' if n != 1 else ''} running in the background"

    def _settle(sid: str) -> None:
        """The turn is over: `done` with its reply, or `working` while its subagents still run."""
        with lock:
            n = len(children.get(sid, ()))
        if n:
            reporter.report(sid, "working", msg=_background_msg(n))
        else:
            reporter.report(sid, "done", msg=done_msg.get(sid))

    def pre_llm_call(**kw):
        sid = _session_of(kw)
        in_turn.add(sid)
        reporter.report(sid, "working", msg=str(kw.get("user_message") or ""))
        return None  # a string return would be injected into the user message

    def post_llm_call(**kw):
        sid = _session_of(kw)
        in_turn.discard(sid)
        done_msg[sid] = str(kw.get("assistant_response") or "")
        _settle(sid)

    def on_session_end(**kw):
        sid = _session_of(kw)
        in_turn.discard(sid)
        if kw.get("failed"):
            reporter.report(sid, "error")
        elif kw.get("interrupted"):
            reporter.report(sid, "idle")
        elif kw.get("completed"):
            if reporter.state(sid) != "done":
                _settle(sid)
        with lock:
            live = bool(children.get(sid))
        if not live:
            done_msg.pop(sid, None)  # kept while subagents run: the last one's stop reports it

    def subagent_start(**kw):
        parent, child = str(kw.get("parent_session_id") or ""), str(kw.get("child_session_id") or "")
        if not parent or not child:
            return
        with lock:
            children.setdefault(parent, set()).add(child)

    def subagent_stop(**kw):
        parent, child = str(kw.get("parent_session_id") or ""), str(kw.get("child_session_id") or "")
        with lock:
            live = children.get(parent)
            if not live or child not in live:
                return
            live.discard(child)
            left = len(live)
            if not left:
                children.pop(parent, None)
        if parent in in_turn:
            return  # the parent's own turn still runs; its end reports the state
        if left:
            reporter.report(parent, "working", msg=_background_msg(left))
        else:
            reporter.report(parent, "done", msg=done_msg.pop(parent, None))

    def _drop_children(sid: str) -> None:
        with lock:
            children.pop(sid, None)

    def on_human_input_request(**kw):
        sid = _session_of(kw)
        kind = _INPUT_KINDS.get(str(kw.get("kind") or ""), "question")
        prompt = str(kw.get("prompt") or "")
        if kind == "permission":
            if sid in approval_reported and reporter.state(sid) == "blocked":
                return  # the pre_approval_request message ("<description>: <command>") stays
            # An approval prompt is the command itself: redacted like the approval message, or left out.
            prompt = (_redacted(prompt, redact or _hermes_redact) if prompt.strip() else None) or "Approval needed"
        reporter.report(sid, "blocked", kind=kind, msg=prompt)

    def on_human_input_resolved(**kw):
        sid = _session_of(kw)
        approval_reported.discard(sid)
        reporter.report(sid, "working")

    def pre_approval_request(**kw):
        sid = _session_of(kw)
        msg = approval_message(kw.get("description"), kw.get("command"), redact)
        if reporter.report(sid, "blocked", kind="permission", msg=msg, max_msg_chars=APPROVAL_MSG_CHARS) or \
                reporter.state(sid) == "blocked":
            approval_reported.add(sid)

    def post_approval_response(**kw):
        sid = _session_of(kw)
        approval_reported.discard(sid)
        reporter.report(sid, "working")

    def agent_loop_stopped(**kw):
        sid = _session_of(kw)
        in_turn.discard(sid)
        _drop_children(sid)  # an interrupt stops the subagents with the turn
        reporter.report(sid, "idle")

    def forget(**kw):
        sid = _session_of(kw)
        done_msg.pop(sid, None)
        approval_reported.discard(sid)
        in_turn.discard(sid)
        _drop_children(sid)
        reporter.forget(sid)
        for old in (kw.get("old_session_id"),):
            if old:
                approval_reported.discard(str(old))
                in_turn.discard(str(old))
                _drop_children(str(old))
                reporter.forget(str(old))

    return {
        "pre_llm_call": pre_llm_call,
        "post_llm_call": post_llm_call,
        "on_session_end": on_session_end,
        "on_human_input_request": on_human_input_request,
        "on_human_input_resolved": on_human_input_resolved,
        "pre_approval_request": pre_approval_request,
        "post_approval_response": post_approval_response,
        "agent_loop_stopped": agent_loop_stopped,
        "subagent_start": subagent_start,
        "subagent_stop": subagent_stop,
        "on_session_finalize": forget,
        "on_session_reset": forget,
        "on_session_delete": forget,
    }


def _hermes_home() -> Path:
    try:
        from hermes_constants import get_hermes_home  # type: ignore
        return Path(get_hermes_home())
    except Exception:
        return Path(os.environ.get("HERMES_HOME") or os.path.expanduser("~/.hermes"))


def _client_env() -> dict:
    """The calling session's frozen client environment (the shell that launched the CLI/TUI)."""
    try:
        from agent.session_client_env import bound_client_env  # type: ignore
        env = bound_client_env()
        if isinstance(env, dict):
            return env
    except Exception:
        pass
    try:
        from gateway.session_policy import active_policy  # type: ignore
        policy = active_policy()
        env = policy.client_env() if policy is not None else None
        return env if isinstance(env, dict) else {}
    except Exception:
        return {}


def _resolve_for_session(session_id: str) -> str | None:
    return resolve_tty(session_id, client_env=_client_env(), hermes_home=_hermes_home())


REPORTER = Reporter(resolve=_resolve_for_session)


def register(ctx) -> None:
    for name, callback in build_hooks(REPORTER).items():
        ctx.register_hook(name, callback)
