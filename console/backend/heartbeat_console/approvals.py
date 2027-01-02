"""POST /api/agents/{terminal}/approval: answer a Hermes approval prompt in an hc terminal.

The Console's approval buttons land here. The work is done by ``scripts/approve.py --json``, the
same script the orchestrator runs, so every check (the terminal is blocked on a permission prompt,
the panel on its screen offers the choice, ``expect`` is on it) lives in one place. The script runs
in a subprocess, in a worker thread (never on the event loop), for at most ``TIMEOUT_S`` seconds.

Its exit code becomes the HTTP status; the body is always the script's result object
``{ok, terminal, choice, key, state_after, error, reason, offered}``:

* 0 answered -> 200
* 3 not waiting for an approval, 4 choice not offered, 5 no approval panel on screen,
  6 ``expect`` not on the panel -> 409 (nothing was sent)
* 2 bad arguments (and a bad choice / terminal id, refused here before anything runs) -> 400
* 7 hc failed -> 502
* 8 key sent, but the terminal still showed the prompt after the wait -> 504; also 504 when the
  script did not finish in time (the key may have been sent: check the pane)
* 9 not allowed for this caller -> 403; also 403 for ``session`` and ``always``, refused here
* no result from the script -> 502

Who answered: guard.py lets only the Console's own page change anything, so an answer is the CEO's (``--by=ceo``),
unless the program at the other end of the connection is an agent's: one that sends the page's Origin itself, or a
browser an agent started. ``calling_agent`` reads that program's environment from /proc. Without /proc (macOS) it asks
lsof and ps (mac_caller.py), and there a caller it cannot tell about is ``untraced``, not the CEO; he can still answer
with scripts/approve.py in his own terminal. On Windows the page's word stands. The rest of this paragraph is about
/proc. When it shows no agent's mark, its parents' are read, nearest first: Chromium blanks its own
environment, and the marks are on what started it. A program whose parents have ended has no agent above it any more and
counts as the CEO's, as does every case where nothing can be told: refusing those would lock him out. A caller with no
open socket there (it hung up before it was looked up), or whose request carries
``X-Forwarded-For``, is ``untraced`` and may only deny. A socket that is open but whose owner cannot be read (another
user's program, a sandboxed browser) keeps the page's word. What an agent may answer is approve.py's rule: the orchestrator ``once`` or
``deny``, but only ``deny`` to her own prompt, so the script is told which terminal asks (``--from``); every other agent
only ``deny``. ``record_chat_answer`` applies the same rule, and the same log, to ``POST /api/chat/approval``, where
every prompt is the orchestrator's own.

Both routes take ``once`` or ``deny`` only. ``session`` and ``always`` are a standing yes to commands nobody has seen yet:
the Console sends neither, whoever asks, the CEO included. It records the attempt as refused when the log can be written
and, for the chat, a chat bridge is there: without one the answer is 503 and no line. approve.py itself still takes them
from a person in his own shell.

The app does not include ``router``: its own route at that path (app.py, ``agent_approval``) calls ``answer_approval`` and
takes the chat gateway's key out of the result. Including ``router`` there could bring back a route that does not. Only
tests include it, to try this module alone.
"""

from __future__ import annotations

import importlib.util
import ipaddress
import json
import os
import re
import subprocess
import sys
from functools import lru_cache, partial
from pathlib import Path
from typing import Any, Callable

from fastapi import APIRouter, Depends, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from . import mac_caller, unixtools
from .lane_actions import output_end

PROC = Path("/proc")
SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "approve.py"
TIMEOUT_S = 20.0
CHOICES = ("once", "deny")  # what the Console sends; approve.py's STANDING answers are refused (not_allowed)
BAD_CHOICE = f"choice must be one of: {', '.join(CHOICES)}"
TERMINAL_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:@-]{0,63}$")  # hc ids and names; never an option
STATUS_BY_EXIT = {0: 200, 2: 400, 3: 409, 4: 409, 5: 409, 6: 409, 7: 502, 8: 504, 9: 403}
VIA = "console"
UNTRACED = "untraced"  # stands for an agent when the caller left no open socket to look at
BROWSER_HINT = "If it happens again, open the Console in Chrome or Firefox started from the Dock"
TERMINAL_HINT = ("An approval in a terminal can also be answered in your own: python3 scripts/approve.py <terminal> once "
                 "(or deny), in the Console's folder")
LOOKS = 3  # reads of the socket tables before a socket counts as gone: one read of /proc/net is not atomic
PARENTS = 32  # how far up a caller's parents are looked at; a browser is a few processes below what started it

Runner = Callable[[list[str], float], "subprocess.CompletedProcess[str]"]
Address = tuple[str, int]  # (IP address, port)


class ApprovalRequest(BaseModel):
    choice: str | None = None
    expect: str | None = None


class NotAllowed(Exception):
    """This caller may not give this answer."""


@lru_cache(maxsize=1)
def _script() -> Any:
    """scripts/approve.py as a module: who may answer what, and the log of answers, live there."""
    spec = importlib.util.spec_from_file_location("heartbeat_approve", SCRIPT)
    assert spec is not None and spec.loader is not None, SCRIPT
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def is_answer(choice: str | None) -> bool:
    """Whether this is an answer Hermes knows, also one the Console refuses; anything else is a bad request."""
    return choice in CHOICES or choice in _script().STANDING


def not_allowed(choice: str, agent: str | None, hers: bool = False) -> str | None:
    """Why this caller (None: the CEO) may not give this answer through the Console, or None: approve.py's rule, and no
    standing yes from anyone."""
    script = _script()
    refusal = script.not_allowed(choice, agent or script.CEO, hers=hers)
    if refusal is None and choice in script.STANDING:
        return f"The Console gives no standing permission, so {choice!r} was not sent. Choose once or deny."
    return refusal and refusal + _untraced_hint(agent, hers)


def _untraced_hint(agent: str | None, hers: bool = False) -> str:
    """What a person can do who was refused as untraced where there is no /proc; otherwise nothing. The orchestrator's
    own prompt (`hers`) is in the chat, which approve.py cannot answer."""
    if agent != UNTRACED or PROC.is_dir():
        return ""
    return f". {BROWSER_HINT}" + ("" if hers else f". {TERMINAL_HINT}")


def _ip(host: str | bytes) -> ipaddress.IPv4Address | ipaddress.IPv6Address:
    """An address as one value however it is written: an IPv4-mapped IPv6 address is its IPv4 address."""
    address = ipaddress.ip_address(host)
    return getattr(address, "ipv4_mapped", None) or address


def _row_end(column: str) -> tuple[ipaddress.IPv4Address | ipaddress.IPv6Address, int]:
    """(address, port) of a /proc/net/tcp or tcp6 column; the address is 32-bit words, each in this machine's byte order."""
    host, _, port = column.rpartition(":")
    raw = bytes.fromhex(host)
    if sys.byteorder == "little":
        raw = b"".join(raw[i:i + 4][::-1] for i in range(0, len(raw), 4))
    return _ip(raw), int(port, 16)


def _read_socket_tables(client: Address, server: Address) -> str | None:
    """One read of the socket tables for the client's end of this connection: its inode; "" when no program holds it (no
    row, or inode 0), None when a table could not be read. Both addresses and both ports must match: another program can
    have the same port at another loopback address."""
    try:
        wanted = [(_ip(host), port) for host, port in (client, server)]
    except ValueError:  # not an IP address, so no socket has it
        return ""
    unread = False
    for table in ("/proc/net/tcp", "/proc/net/tcp6"):
        try:
            rows = Path(table).read_text(encoding="ascii").splitlines()[1:]
        except FileNotFoundError:  # no IPv6 here
            continue
        except OSError:
            unread = True
            continue
        for row in rows:
            fields = row.split()
            if fields[9] != "0" and [_row_end(column) for column in fields[1:3]] == wanted:
                return fields[9]
    return None if unread else ""


def _socket_inode(client: Address, server: Address) -> str | None:
    """``_read_socket_tables``, read up to ``LOOKS`` times before a socket counts as gone."""
    for _ in range(LOOKS):
        inode = _read_socket_tables(client, server)
        if inode != "":
            break
    return inode


def _environment(pid: int) -> dict[str, str]:
    """The environment a process started with, as far as it still shows it; {} when it ended or may not be read."""
    try:
        raw = Path(f"/proc/{pid}/environ").read_bytes().decode("utf-8", "replace")
    except OSError:
        return {}
    return dict(item.split("=", 1) for item in raw.split("\0") if "=" in item)


def _parent(pid: int) -> int:
    """The parent of a process; 0 when it has ended or cannot be read."""
    try:
        stat = Path(f"/proc/{pid}/stat").read_bytes()
        return int(stat.rpartition(b")")[2].split()[1])  # the name before ")" may hold spaces and brackets
    except (OSError, ValueError, IndexError):
        return 0


def _agent_above(pid: int) -> tuple[str | None, str | None]:
    """The agent marked on this process or on the nearest of its parents, and the hc terminal of the process so marked.
    Init is not a parent that says anything: it adopts the processes whose own have ended."""
    seen: set[int] = set()
    while pid and pid not in seen and len(seen) <= PARENTS:
        seen.add(pid)
        env = _environment(pid)
        agent = _script().trust.caller(env)
        if agent:
            return agent, env.get("HC_TERMINAL_ID")
        pid = _parent(pid)
        if pid == 1:
            break
    return None, None


def agent_at(client_port: int, server_port: int, client_host: str = "127.0.0.1",
             server_host: str = "127.0.0.1") -> tuple[str | None, str | None]:
    """The agent whose program holds the client's end of this loopback connection, or started the one that does, and the
    hc terminal the marked process runs in, if any. (None, None): no agent's. (UNTRACED, None): no program holds it any more."""
    client, server = (client_host, client_port), (server_host, server_port)
    if not PROC.is_dir():
        return _agent_at_without_proc(client, server)
    inode = _socket_inode(client, server)
    if inode is None:
        return None, None
    if not inode:
        return UNTRACED, None
    for fd in Path("/proc").glob("[0-9]*/fd/*"):
        try:
            if os.readlink(fd) != f"socket:[{inode}]":
                continue
        except OSError:  # it ended meanwhile, or it is another user's
            continue
        agent, terminal = _agent_above(int(fd.parent.parent.name))
        if agent:
            return agent, terminal
    # No agent seen. That counts only while the socket is still open: a caller that closed it during the search above
    # (or whose program was ending) was not looked at.
    if _socket_inode(client, server) == "":
        return UNTRACED, None
    return None, None


def _agent_at_without_proc(client: Address, server: Address) -> tuple[str | None, str | None]:
    """``agent_at`` with lsof and ps. (None, None) only when every holder of the socket and all its parents were seen
    and none is marked; anything that cannot be told is (UNTRACED, None)."""
    try:
        wanted = [(_ip(host), port) for host, port in (client, server)]
    except ValueError:
        return UNTRACED, None
    ask = [unixtools.lsof(), "-nP", f"-iTCP:{client[1]}", "-sTCP:ESTABLISHED", "-Fpn"]
    for _ in range(LOOKS):
        pids = mac_caller.holders(unixtools.run(ask) or "", wanted, _ip)
        if pids:
            break
    whole = bool(pids)
    for pid in pids:
        agent, terminal, seen = mac_caller.agent_above(pid, _script().trust.caller, PARENTS)
        if agent:
            return agent, terminal
        whole = whole and seen
    return (None, None) if whole else (UNTRACED, None)


def calling_agent(request: Request) -> tuple[str | None, str | None]:
    """The agent that sent this request and its hc terminal; (None, None): the Console's page; (UNTRACED, None): a
    caller that cannot be looked up (see the module docstring)."""
    server = request.scope.get("server")
    if not request.client or not server or not server[1] or sys.platform == "win32":
        return None, None
    # A forwarded address is the sender's word: uvicorn puts it, port and all, in place of the caller's own, so it can
    # name the CEO's connection. The header stays on the request however the server was started.
    if "x-forwarded-for" in request.headers:
        return UNTRACED, None
    return agent_at(request.client.port, server[1], request.client.host, server[0])


def record_chat_answer(request: Request, answer: dict[str, Any], send: Callable[[], Any]) -> Any:
    """``send()`` the answer to the orchestrator's own prompt, on record: the log is open before it goes out, and its
    line says who gave it. ``answer`` is {run_id, request_id, choice}. Raises NotAllowed, or OSError when it cannot
    be recorded, which says whether the answer went out. ``send``'s own errors pass through."""
    script, (agent, _terminal) = _script(), calling_agent(request)
    try:
        log = script.open_log(request.app.state.settings.company_dir)
    except script.Refusal as exc:
        raise OSError(exc.message) from exc
    sent = False
    try:
        with log:
            by = agent or script.CEO
            write = partial(script.trust.write_row, log, **answer, by=by, claimed=None, via=VIA)
            refusal = not_allowed(answer["choice"], agent, hers=True)
            if refusal:
                write(outcome="refused", error=refusal)
                raise NotAllowed(refusal)
            try:
                result = send()
            except Exception as exc:
                write(outcome="error", error=str(exc)[:300])
                raise
            sent = True
            write(outcome="answered", error=None)
            return result
    except OSError as exc:
        if sent:
            raise OSError(f"the answer {answer['choice']!r} went out, but is not recorded: {exc.strerror or exc}") from exc
        raise


def run_approve_script(args: list[str], timeout: float, env: dict[str, str] | None = None) -> "subprocess.CompletedProcess[str]":
    """``scripts/approve.py <args>`` with this interpreter (stdlib only), output captured."""
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args], capture_output=True, text=True, timeout=timeout, stdin=subprocess.DEVNULL, check=False, env=env
    )


def get_runner(request: Request) -> Runner:
    """Dependency: how the script is run (tests override it). It answers for whoever called the route, so the marks an
    agent's shell left on this service, if one started it, stay behind; the log goes to this Console's company."""
    env = _script().trust.without_marks(os.environ)
    settings = getattr(request.app.state, "settings", None)
    if settings is not None:
        env["HEARTBEAT_COMPANY_DIR"] = str(settings.company_dir)
    return partial(run_approve_script, env=env)


def _result(terminal: str, choice: Any, error: str, reason: str) -> dict[str, Any]:
    return {
        "ok": False, "terminal": terminal, "choice": choice, "key": None, "state_after": None,
        "error": error, "reason": reason, "offered": None,
    }


def _script_result(stdout: str) -> dict[str, Any] | None:
    """The JSON object approve.py printed (its last non-empty line), else None."""
    lines = [line for line in (stdout or "").splitlines() if line.strip()]
    if not lines:
        return None
    try:
        parsed = json.loads(lines[-1])
    except ValueError:
        return None
    return parsed if isinstance(parsed, dict) else None


def _refuse(request: Request, terminal: str, choice: str, agent: str | None, error: str) -> JSONResponse:
    """403 for an answer that is not sent, on record like approve.py's own refusals. It stays refused when the log fails."""
    script, settings = _script(), getattr(request.app.state, "settings", None)
    try:
        with script.open_log(settings.company_dir if settings is not None else None) as log:
            script.trust.write_row(log, terminal=terminal, choice=choice, by=agent or script.CEO, claimed=None, via=VIA,
                                   outcome="refused", preview=None, error=error)
    except (script.Refusal, OSError) as exc:
        error = f"{error} This attempt is not recorded: {exc}"
    return JSONResponse(_result(terminal, choice, error, "not_allowed"), status_code=403)


router = APIRouter()


@router.post("/api/agents/{terminal}/approval")
async def answer_approval(terminal: str, request: Request, body: ApprovalRequest | None = None, runner: Runner = Depends(get_runner)) -> JSONResponse:
    body = body or ApprovalRequest()
    if body.choice is None or not is_answer(body.choice):
        return JSONResponse(_result(terminal, body.choice, BAD_CHOICE, "usage"), status_code=400)
    if not TERMINAL_RE.match(terminal):
        return JSONResponse(_result(terminal, body.choice, f"not an hc terminal id: {terminal!r}", "usage"), status_code=400)
    agent, own = await run_in_threadpool(calling_agent, request)
    if body.choice not in CHOICES:  # a standing yes: refused here, so the script never gets one from the Console
        error = not_allowed(body.choice, agent) or BAD_CHOICE
        return await run_in_threadpool(_refuse, request, terminal, body.choice, agent, error)
    args = [terminal, body.choice, "--json", f"--by={agent or _script().CEO}", f"--via={VIA}"]
    if own:
        args.append(f"--from={own}")  # where the agent runs: it may not say once to its own prompt
    expect = (body.expect or "").strip()
    if expect:
        args.append(f"--expect={expect}")  # one argument: a value starting with "-" is never read as an option
    try:
        done = await run_in_threadpool(runner, args, TIMEOUT_S)
    except subprocess.TimeoutExpired:
        message = f"approve.py did not finish within {TIMEOUT_S:g} s; the key may have been sent, check the pane"
        return JSONResponse(_result(terminal, body.choice, message, "timeout"), status_code=504)
    except OSError as exc:
        return JSONResponse(_result(terminal, body.choice, f"could not run approve.py: {exc}", "script_error"), status_code=502)
    result = _script_result(done.stdout)
    if result is None:
        detail = output_end(done.stderr or done.stdout or "")
        message = f"approve.py gave no result (exit {done.returncode}): {detail}"
        return JSONResponse(_result(terminal, body.choice, message, "script_error"), status_code=502)
    if done.returncode == _script().EXIT_NOT_ALLOWED:  # approve.py knows nothing of how the Console looks callers up
        result["error"] = f"{result.get('error')}{_untraced_hint(agent)}"
    return JSONResponse(result, status_code=STATUS_BY_EXIT.get(done.returncode, 502))
