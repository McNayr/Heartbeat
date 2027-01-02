"""Who holds the other end of a loopback connection, where there is no /proc (macOS). Nothing here has run on a Mac.

approvals.py asks /proc this on Linux. Here lsof names the processes that hold the socket, and ps gives each one's
parent and environment. The rule is stricter than on Linux: **when it cannot tell, the caller is not the CEO.** lsof
shows only this user's processes, and macOS does not show every process's environment, so the Console's page is taken
for the CEO's only when the holder and every parent up to launchd showed an environment without an agent's mark.
"""

from __future__ import annotations

import ipaddress
import re
from typing import Callable, Mapping

from . import unixtools

# where `ps -E` starts the next variable: values may hold spaces, so a space alone ends nothing
_NEXT_VARIABLE = re.compile(r" (?=[A-Za-z_][A-Za-z0-9_]*=)")

Ip = ipaddress.IPv4Address | ipaddress.IPv6Address
End = tuple[Ip, int]


def _end(text: str, ip: Callable[[str], Ip]) -> End:
    """(address, port) of one side of an lsof name: `127.0.0.1:53111` or `[::1]:53111`."""
    host, _, port = text.rpartition(":")
    return ip(host.strip("[]")), int(port)


def holders(output: str, wanted: list[End], ip: Callable[[str], Ip]) -> list[int]:
    """The processes in `lsof -Fpn` output that hold the socket whose own end is wanted[0] and far end wanted[1]."""
    found: list[int] = []
    pid = 0
    for line in output.splitlines():
        if line.startswith("p"):
            pid = int(line[1:]) if line[1:].isdigit() else 0
        elif line.startswith("n") and "->" in line and pid:
            try:
                ends = [_end(side, ip) for side in line[1:].split("->", 1)]
            except ValueError:
                continue
            if ends == wanted and pid not in found:
                found.append(pid)
    return found


def _ps(pid: int, *options: str) -> str | None:
    out = unixtools.run([unixtools.ps(), *options, "-p", str(pid)])
    return None if out is None else out.strip("\n")


def environment(pid: int) -> dict[str, str] | None:
    """The environment of a process, or None when ps shows none: it ended, is another user's, or macOS hides it. `ps -E`
    prints it after the command, so the command is read alone first and taken off: an argument is not a variable."""
    command = _ps(pid, "-ww", "-o", "command=")
    both = _ps(pid, "-E", "-ww", "-o", "command=")
    if not command or not both or not both.startswith(command + " "):
        return None
    env: dict[str, str] = {}
    for item in _NEXT_VARIABLE.split(both[len(command) + 1:]):
        name, equals, value = item.partition("=")
        if equals and (value or not env.get(name)):  # text inside a value can read as an empty variable
            env[name] = value
    return env or None


def parent(pid: int) -> int:
    """The parent of a process; 0 when ps cannot say."""
    out = (_ps(pid, "-o", "ppid=") or "").strip()
    return int(out) if out.isdigit() else 0


def agent_above(pid: int, caller: Callable[[Mapping[str, str]], str | None], most: int) -> tuple[str | None, str | None, bool]:
    """(agent, its hc terminal, whole): the agent marked on this process or on the nearest of at most `most` parents.
    `whole` says that every process up to launchd was seen and none was marked."""
    seen: set[int] = set()
    unseen = False
    while pid > 1 and pid not in seen and len(seen) <= most:
        seen.add(pid)
        env = environment(pid)
        if env is None:
            unseen = True  # a mark further up still names the agent
        elif agent := caller(env):
            return agent, env.get("HC_TERMINAL_ID"), False
        pid = parent(pid)
    return None, None, pid == 1 and not unseen
