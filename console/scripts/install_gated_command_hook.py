#!/usr/bin/env python3
"""Put the log-only hook scripts/gated_command_hook.py into the Hermes profiles the company uses (docs/TRUST_GUARD.md).

  install_gated_command_hook.py                  say what would change, change nothing
  install_gated_command_hook.py --apply          add it
  install_gated_command_hook.py --remove         take it out again
  install_gated_command_hook.py --check          exit 0 when it is in place everywhere, 1 when it is not
  --profile NAME (repeatable)                    default: orchestrator (ORCHESTRATOR_PROFILE), worker-a and worker-b

In each profile's home it writes two files: a marked `hooks:` block at the end of config.yaml (a copy of the old file
stays beside it), and the approval of that exact command in shell-hooks-allowlist.json. Without the approval the next
session in that profile would open on Hermes' yes/no question, which takes the first line of a job's task for the
answer. Every profile is checked before any is changed.

It refuses the default profile, a config.yaml that already has hooks (it prints the entry to add by hand), and to run
from a git worktree: the hook would be gone with it. A session picks the hook up when it starts, a gateway within
about 30 seconds. Stdlib only. Exit codes: 0 done or in place, 1 not in place or an error, 5 refused, 64 usage.
"""

from __future__ import annotations

import argparse
import contextlib
import fcntl
import importlib.util
import json
import os
import re
import shlex
import shutil
import stat
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Iterator, NoReturn

EVENT = "pre_tool_call"
MATCHER = "terminal|execute_code|browser_exec|process_manage|read_file|write_file|patch|manage_connections|(connectors|mcp)__.+"
HOOK = Path(__file__).resolve().with_name("gated_command_hook.py")
COMMAND = shlex.quote(str(HOOK))  # the file itself: `python3 <file>` exits 2 when the file is gone, which Hermes reads as "block"
BLOCK = f"""# >>> heartbeat: log gated commands (scripts/install_gated_command_hook.py --remove takes this out)
hooks:
  {EVENT}:
    - matcher: {json.dumps(MATCHER)}
      command: {json.dumps(COMMAND)}
      timeout: 10
# <<< heartbeat: log gated commands
"""
ALLOWLIST = "shell-hooks-allowlist.json"


class Problem(Exception):
    def __init__(self, code: int, message: str) -> None:
        super().__init__(message)
        self.code = code


def _trust() -> Any:
    spec = importlib.util.spec_from_file_location("heartbeat_trust", HOOK.with_name("trust.py"))
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _utc(when: datetime) -> str:
    return when.isoformat().replace("+00:00", "Z")


def read_approvals(home: Path) -> dict[str, Any]:
    """Hermes' list of approved hooks, as it is on disk."""
    try:
        data = json.loads((home / ALLOWLIST).read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        return {"approvals": []}
    except (OSError, ValueError) as exc:
        raise Problem(5, f"{home / ALLOWLIST} cannot be read ({exc}): nothing was changed") from exc
    if not isinstance(data, dict) or not isinstance(data.get("approvals"), list):
        raise Problem(5, f"{home / ALLOWLIST} is not Hermes' list of approvals: nothing was changed")
    return data


def _ours(entry: Any) -> bool:
    return isinstance(entry, dict) and entry.get("event") == EVENT and entry.get("command") == COMMAND


def replace(path: Path, text: str) -> None:
    """Write a file in one step, with the mode it had; a link stays a link."""
    path = path.resolve()
    mode = stat.S_IMODE(path.stat().st_mode) if path.exists() else 0o600
    tmp = path.with_name(f".{path.name}.gated-hook")
    with os.fdopen(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600), "w", encoding="utf-8") as fh:
        fh.write(text)
        os.fchmod(fh.fileno(), mode)
    os.replace(tmp, path)


@contextlib.contextmanager
def approvals(home: Path) -> Iterator[dict[str, Any]]:
    """Change the approvals under the lock Hermes takes for the same file."""
    with open(home / f"{ALLOWLIST}.lock", "a+", encoding="utf-8") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        data = read_approvals(home)
        yield data
        replace(home / ALLOWLIST, json.dumps(data, indent=2, sort_keys=True) + "\n")


def in_place(home: Path) -> bool:
    """Hermes may have rewritten config.yaml without our marks, so the command itself is what counts."""
    return str(HOOK) in (home / "config.yaml").read_text(encoding="utf-8") and any(map(_ours, read_approvals(home)["approvals"]))


def check_can_add(home: Path, text: str) -> None:
    if BLOCK not in text and re.search(r"^[\"']?hooks[\"']?\s*:", text, re.M):
        raise Problem(5, f"{home / 'config.yaml'} already has hooks. Nothing was changed; add this entry to them by hand:\n{BLOCK}")
    if re.search(r"^(\.\.\.|---)\s*$", text.lstrip().removeprefix("---"), re.M):
        raise Problem(5, f"{home / 'config.yaml'} has more than one YAML document: add this by hand\n{BLOCK}")


def add(home: Path, text: str, stamp: str) -> None:
    with approvals(home) as data:  # first, so that no session meets the hook without its approval
        if not any(map(_ours, data["approvals"])):
            data["approvals"].append({"event": EVENT, "command": COMMAND, "approved_at": _utc(datetime.now(tz=UTC)),
                                      "script_mtime_at_approval": _utc(datetime.fromtimestamp(HOOK.stat().st_mtime, tz=UTC))})
    if BLOCK not in text:
        shutil.copy2(home / "config.yaml", home / f"config.yaml.before-gated-hook-{stamp}")
        replace(home / "config.yaml", text + ("" if text.endswith("\n") or not text else "\n") + BLOCK)


def remove(home: Path, text: str, stamp: str) -> None:
    if BLOCK in text:
        shutil.copy2(home / "config.yaml", home / f"config.yaml.before-gated-hook-{stamp}")
        replace(home / "config.yaml", text.replace(BLOCK, ""))
    elif str(HOOK) in text:
        raise Problem(5, f"{home / 'config.yaml'} names the hook, but not as this script wrote it: take that entry out by hand")
    with approvals(home) as data:
        data["approvals"] = [entry for entry in data["approvals"] if not _ours(entry)]


def homes(names: list[str] | None) -> list[Path]:
    root = _trust().hermes_root()
    wanted = names if names is not None else [os.environ.get("ORCHESTRATOR_PROFILE", "orchestrator"), "worker-a", "worker-b"]
    found = []
    for name in dict.fromkeys(wanted):
        if name == "default" or not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,63}", name):
            raise Problem(5, f"not a profile this script may change: {name!r} (the default profile is the CEO's)")
        home = root / "profiles" / name
        if (home / "config.yaml").is_file():
            found.append(home)
        elif names is not None:
            raise Problem(1, f"no Hermes profile {name} in {root / 'profiles'}")
    if not found:
        raise Problem(1, f"none of {', '.join(wanted)} is a Hermes profile in {root / 'profiles'}")
    return found


class _Parser(argparse.ArgumentParser):
    def error(self, message: str) -> NoReturn:
        self.print_usage(sys.stderr)
        self.exit(64, f"{self.prog}: {message}\n")


def main(argv: list[str] | None = None) -> int:
    parser = _Parser(description="Add the log-only gated-command hook to the company's Hermes profiles.")
    action = parser.add_mutually_exclusive_group()
    for name, text in (("apply", "add it"), ("remove", "take it out"), ("check", "only say whether it is in place")):
        action.add_argument(f"--{name}", action="store_true", help=text)
    parser.add_argument("--profile", action="append", help="a profile other than default (repeatable)")
    args = parser.parse_args(argv)
    try:
        found = homes(args.profile)
        if args.check:
            missing = [home.name for home in found if not in_place(home)]
            print(f"not in place: {', '.join(missing)}" if missing else f"in place: {', '.join(home.name for home in found)}")
            return 1 if missing else 0
        texts = {home: (home / "config.yaml").read_text(encoding="utf-8") for home in found}
        if not args.remove:
            checkout = _trust().checkout_of(HOOK.parent)
            if checkout and checkout.linked:
                raise Problem(5, f"{HOOK} is in a git worktree and would be gone with it: run the one in the live checkout {checkout.main}")
            if not os.access(HOOK, os.X_OK):
                raise Problem(1, f"{HOOK} is not executable")
        for home, text in texts.items():
            read_approvals(home)
            if not args.remove:
                check_can_add(home, text)
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        for home, text in texts.items():
            done = in_place(home)
            if args.remove:
                remove(home, text, stamp)
                print(f"{home.name}: {'removed' if done else 'was not in place'}")
            elif args.apply:
                add(home, text, stamp)
                print(f"{home.name}: {'already in place' if done else 'added'}")
            else:
                print(f"{home.name}: {'already in place' if done else 'would be added'} ({home / 'config.yaml'}, {ALLOWLIST})")
        if not args.remove and not args.apply:
            print(f"\n{BLOCK}\nNothing was changed. Run it again with --apply to add this.")
        elif args.apply and not all(map(in_place, found)):
            raise Problem(1, "written, but not found again when read back")
        return 0
    except Problem as exc:
        print(exc, file=sys.stderr)
        return exc.code
    except OSError as exc:
        print(f"{type(exc).__name__}: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
