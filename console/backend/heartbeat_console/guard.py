"""Host and Origin checks: only the Console's own page and local tools reach it.

The Console binds 127.0.0.1, yet a web page open in the operator's browser can still get at it two ways:

* a cross-site POST: any site can send a form or a fetch to http://127.0.0.1:8787 (Pause, Fire, a verdict, an
  approval); the browser will not show that page the answer, but the change is made;
* DNS rebinding: a hostile domain re-resolves to 127.0.0.1, so its pages read the Console as their own site.

So every request must name one of the Console's own addresses as Host (`Settings.host_allowlist()`: 127.0.0.1,
localhost and [::1] on its port, and on the Vite ports only where HEARTBEAT_CONSOLE_DEV_PORTS names them, which the
live Console's must not); a rebinding page sends its own domain. A request that
changes something (POST, PUT, PATCH, DELETE, a websocket) must also come from one of its own origins
(`Settings.origin_allowlist()`): its Origin header, else its Referer's origin, and with neither it is refused. Any
request that carries an Origin must carry an allowed one. Local scripts keep working: they read with Host
127.0.0.1:8787 and send no Origin.

A page's headers are its own word: a local agent can send them too. So `AgentGuard` refuses every change from an
agent, or from a caller that cannot be traced (approvals.calling_agent), except on the two approval routes, which have
their own rule for what such a caller may answer. A route added later is covered without doing anything. A browser is
refused when it, or a parent still running, shows an agent's mark in `/proc`. That is not every browser an agent started:
Hermes' own browser tool is open wherever the Hermes process did not start with a mark. Without /proc (macOS) lsof and
ps are asked instead, and a caller they cannot tell about is untraced, so refused (mac_caller.py).

`SecurityHeaders` puts a Content-Security-Policy on every answer: no page may frame the Console (a framed button takes
a stolen click as the CEO's), and the page loads pictures from nowhere but itself (a remote picture in an agent's text
would carry data out).

A refusal is 403 JSON `{ok: false, error, message, reason}` with reason `host_not_allowed`, `origin_not_allowed`,
`origin_missing` or `agent_not_allowed` (a refused websocket is closed with code 1008). Plain ASGI middlewares, so
streams pass through untouched.
"""

from __future__ import annotations

import logging
import re
from typing import Iterable
from urllib.parse import urlsplit

from starlette.concurrency import run_in_threadpool
from starlette.datastructures import Headers, MutableHeaders
from starlette.requests import HTTPConnection
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from . import approvals

logger = logging.getLogger(__name__)

UNSAFE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})
POLICY_VIOLATION = 1008  # the websocket close code for a refused handshake
# blob: and data: never leave the browser; media (the voice replies' blob: URLs), scripts and styles are not restricted
CONTENT_SECURITY_POLICY = "frame-ancestors 'none'; img-src 'self' data: blob:"
# the routes that judge an agent's answer themselves (approvals.py): it may deny, the orchestrator may answer once
APPROVAL_PATHS = re.compile(r"/api/chat/approval|/api/agents/[^/]+/approval")


def origin_of(url: str | None) -> str | None:
    """`scheme://host[:port]` of an Origin or Referer value, lowercase; None for `null`, or without scheme or host."""
    try:
        parts = urlsplit((url or "").strip())
        host, port = parts.hostname, parts.port
    except ValueError:  # a malformed port or IPv6 literal
        return None
    if not parts.scheme or not host:
        return None
    host = f"[{host}]" if ":" in host else host
    return f"{parts.scheme.lower()}://{host}" + (f":{port}" if port is not None else "")


class HostOriginGuard:
    """Refuses requests for another Host, and changes from another origin (see the module docstring)."""

    def __init__(self, app: ASGIApp, *, hosts: Iterable[str], origins: Iterable[str]) -> None:
        self.app = app
        self.hosts = frozenset(h.strip().lower() for h in hosts if h.strip())
        self.origins = frozenset(o for o in map(origin_of, origins) if o)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] not in ("http", "websocket"):
            await self.app(scope, receive, send)
            return
        refusal = self.refusal(scope)
        if refusal is None:
            await self.app(scope, receive, send)
            return
        reason, message = refusal
        logger.warning("guard: refused %s %s (%s): %s", scope.get("method", "WEBSOCKET"), scope.get("path"), reason, message)
        if scope["type"] == "websocket":
            await send({"type": "websocket.close", "code": POLICY_VIOLATION, "reason": reason})
            return
        await JSONResponse({"ok": False, "error": message, "message": message, "reason": reason}, status_code=403)(scope, receive, send)

    def refusal(self, scope: Scope) -> tuple[str, str] | None:
        """(reason, message) when the request must be refused, else None."""
        headers = Headers(scope=scope)
        host = (headers.get("host") or "").strip().lower()
        if host not in self.hosts:
            return ("host_not_allowed",
                    f"The Console answers only at its own address (127.0.0.1, localhost or [::1] on its port), not {host or 'no host'!r}: "
                    "a guard against web pages reaching it through DNS rebinding. Add an address with HEARTBEAT_CONSOLE_ALLOWED_HOSTS.")
        method = scope.get("method", "GET").upper()
        origin = headers.get("origin")
        if origin is not None:
            if origin_of(origin) in self.origins:
                return None
            return ("origin_not_allowed",
                    f"The Console takes requests only from its own page, not from {origin.strip() or 'an empty origin'!r}. "
                    "Add an origin with HEARTBEAT_CONSOLE_ALLOWED_ORIGINS.")
        if scope["type"] == "http" and method not in UNSAFE_METHODS:
            return None  # a read without an Origin: a local script, or the Console's own page
        referer = headers.get("referer")
        if referer is None:
            return ("origin_missing",
                    f"The Console takes changes only from its own page, and this {method if scope['type'] == 'http' else 'websocket'} "
                    "carried neither an Origin nor a Referer header.")
        if origin_of(referer) in self.origins:
            return None
        return ("origin_not_allowed",
                f"The Console takes changes only from its own page, not from {origin_of(referer) or 'an unreadable referer'!r}. "
                "Add an origin with HEARTBEAT_CONSOLE_ALLOWED_ORIGINS.")


class AgentGuard:
    """Refuses a change that an agent, or a caller that cannot be traced, asks for (see the module docstring)."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        changes = scope["type"] == "websocket" or scope["type"] == "http" and scope.get("method", "GET").upper() in UNSAFE_METHODS
        if not changes or scope["type"] == "http" and APPROVAL_PATHS.fullmatch(scope.get("path", "")):
            await self.app(scope, receive, send)
            return
        agent, _terminal = await run_in_threadpool(approvals.calling_agent, HTTPConnection(scope))
        if agent is None:
            await self.app(scope, receive, send)
            return
        logger.warning("guard: refused %s %s for %s", scope.get("method", "WEBSOCKET"), scope.get("path"), agent)
        if scope["type"] == "websocket":
            await send({"type": "websocket.close", "code": POLICY_VIOLATION, "reason": "agent_not_allowed"})
            return
        unknown = "The Console could not tell which program sent this, so nothing was changed. Try again."
        if not approvals.PROC.is_dir():  # macOS: trying again may not help, so say what does
            unknown += f" {approvals.BROWSER_HINT}. {approvals.TERMINAL_HINT}."
        message = (unknown
                   if agent == approvals.UNTRACED else
                   f"Only the CEO changes things through the Console, and this came from {agent}'s program. "
                   "A browser that an agent started counts as that agent: close all its windows, then start it yourself from the desktop. "
                   "If it is refused again, log out and in first.")
        body = {"ok": False, "error": message, "message": message, "reason": "agent_not_allowed"}
        await JSONResponse(body, status_code=403)(scope, receive, send)


class SecurityHeaders:
    """Adds the Content-Security-Policy to every answer, the guards' refusals included. An answer with a policy of its
    own (the vault's pictures: nothing may run or load) keeps it: a browser obeys both."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def add(message: Message) -> None:
            if message["type"] == "http.response.start":
                MutableHeaders(scope=message).append("Content-Security-Policy", CONTENT_SECURITY_POLICY)
            await send(message)

        await self.app(scope, receive, add)
