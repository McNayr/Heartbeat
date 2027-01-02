#!/usr/bin/env python3
"""Answer a Hermes approval prompt in an hc (herdr-core) terminal.

The Heartbeat Console (POST /api/agents/{terminal}/approval) and the orchestrator both answer a
session's "Dangerous Command" panel with this one script, so the checks live in one place:

  1. hc get <t> --json   the terminal must be blocked, on a "permission" prompt when it names a kind
  2. hc read <t> --json  the screen only (no scroll input): the approval panel and the options it
                         offers; with --expect, the text must be on the panel (or be the terminal's
                         current status message, the activity the Console showed, for this panel)
  3. the choice maps to the number the panel shows for it (Hermes binds 1..9, 0 to its choices;
     the key selects and submits). A choice the panel does not offer is refused.
  4. hc get again: still the same prompt, then hc keys <t> <digit>
  5. hc get until the terminal is no longer blocked (about 6 s)

No key is sent when any check fails; `hc send` (and its --force) is never used.

Who may answer what: `session` and `always` are a standing yes, and only the CEO gives one. Of the agents
(trust.caller reads the environment) only the orchestrator may answer `once`, and not her own prompt: the one in
the terminal she runs in, or in the chat. Every other agent may only `deny`, and none can answer as the CEO. Every
answer, and every refused attempt at more, is one line in approval-answers.jsonl (mode 600): {at, terminal, choice,
by, claimed, via, outcome, preview, error}. `by` is the agent whenever one asks; `claimed` is the other name it
gave, if any. outcome: answered, unconfirmed, error or refused. The log is opened before the key goes out: an
answer that cannot be recorded is not sent.

Usage: scripts/approve.py <terminal> <once|session|always|deny> [--expect TEXT] [--by WHO] [--via WHERE]
                          [--from TERMINAL] [--json]
  --by   who answers: ceo (the Console's buttons pass it) or a name in a-z, 0-9 and dashes. Default: the agent
         whose shell this is, else cli. It is not a login.
  --via  where the answer came from, such as console. Default: the agent, else cli.
  --from the hc terminal that the agent in --by runs in (the Console passes it). In an agent's own shell
         HC_TERMINAL_ID says so, whatever --from says.
  HC_BIN names the hc binary (default: hc on PATH, else ~/.local/bin/hc). HEARTBEAT_APPROVALS_LOG names the log
  (default: in the company folder when there is one, else in ~/.config/heartbeat-console).

Exit codes: 0 answered · 1 unexpected error · 2 usage · 3 not waiting for an approval ·
4 choice not offered · 5 no approval panel on screen · 6 --expect text not on the panel ·
7 hc error · 8 key sent but the terminal still shows the prompt after the wait (check the pane) ·
9 not allowed for this caller.
--json prints {ok, terminal, choice, key, state_after, error, reason, offered}; `key` is set once a
key went out. Stdlib only.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Callable, TextIO


def _load(name: str) -> Any:
    """A script beside this one, as a module (they are programs, not a package)."""
    spec = importlib.util.spec_from_file_location(f"heartbeat_{name}", Path(__file__).resolve().parent / f"{name}.py")
    assert spec is not None and spec.loader is not None, name
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


trust = _load("trust")

CHOICES = ("once", "session", "always", "deny")
STANDING = ("session", "always")  # a yes to commands nobody has seen yet: the CEO's alone
CEO, CLI = trust.CEO, "cli"
LOG_NAME = "approval-answers.jsonl"
POLL_SECONDS = 6.0
POLL_INTERVAL = 0.25
HC_TIMEOUT = 10.0  # per hc call; `hc keys` waits until nobody has typed in the terminal for ~3 s

EXIT_OK = 0
EXIT_ERROR = 1
EXIT_USAGE = 2
EXIT_NOT_WAITING = 3
EXIT_NOT_OFFERED = 4
EXIT_NO_PANEL = 5
EXIT_EXPECT_MISMATCH = 6
EXIT_HC_ERROR = 7
EXIT_UNCONFIRMED = 8
EXIT_NOT_ALLOWED = 9
REASONS = {
    EXIT_ERROR: "error",
    EXIT_USAGE: "usage",
    EXIT_NOT_WAITING: "not_waiting",
    EXIT_NOT_OFFERED: "not_offered",
    EXIT_NO_PANEL: "no_panel",
    EXIT_EXPECT_MISMATCH: "expect_mismatch",
    EXIT_HC_ERROR: "hc_error",
    EXIT_UNCONFIRMED: "unconfirmed",
    EXIT_NOT_ALLOWED: "not_allowed",
}

# The panel Hermes' classic CLI paints (hermes_cli/cli_tui_mixin.py `_get_approval_display_fragments`,
# English catalog `cli.tui.approval_*`). Another language is not guessed: no panel is found.
TITLE_MARK = "Dangerous Command"
LABELS = {
    "allow once": "once",
    "allow for this session": "session",
    "add to permanent allowlist": "always",
    "deny": "deny",
    "show full command": "view",
}
CHOICE_ROW = re.compile(r"^(?:❯\s*)?(\d)\.\s+(\S.*)$")
TERMINAL_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:@/-]{0,63}$")


class HcError(Exception):
    """An hc call failed (``kind`` is hc's error kind, or unavailable / timeout / bad_output)."""

    def __init__(self, kind: str, message: str) -> None:
        super().__init__(message)
        self.kind = kind
        self.message = message


class Refusal(Exception):
    def __init__(self, code: int, message: str, logged: str | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.logged = logged  # what the log of answers gets instead, when `message` quotes hc


def _kind(exc: HcError) -> str:
    """hc's error kind for the log of answers, never its text, which can quote a key."""
    return exc.kind if re.fullmatch(r"[a-z_]{1,32}", exc.kind) else "error"


# --------------------------------------------------------------------------- who answers, and the record of it


def not_allowed(choice: str, by: str, claimed: str | None = None, hers: bool = False) -> str | None:
    """Why this caller may not give this answer, or None. `hers`: the prompt is the orchestrator's own."""
    if claimed == CEO:
        return f"{by} cannot answer as the CEO; leave --by out and the answer is recorded as {by}'s"
    if choice == "deny" or by in (CEO, CLI):
        return None
    once = by == trust.orchestrator() and not hers
    if once and choice not in STANDING:
        return None
    whose = "the CEO" if choice in STANDING or hers else "the CEO or the orchestrator"
    where = " on the orchestrator's own prompt" if hers else ""
    return f"only {whose} may answer {choice!r}{where}; {by} may {'answer once or deny' if once else 'only deny'}"


def is_own(facts: dict[str, Any], own: str | None) -> bool:
    """Whether the answer comes from the terminal it is for, by whatever name that was called. If hc does not say: yes."""
    address = str(facts.get("address") or own)
    return own is not None and address.rpartition("/")[2] == own.rpartition("/")[2]


def answers_log(company: Path | None = None) -> Path:
    """Where answers are recorded: $HEARTBEAT_APPROVALS_LOG, else the company folder, else the Console's own."""
    if os.environ.get("HEARTBEAT_APPROVALS_LOG"):
        return Path(os.environ["HEARTBEAT_APPROVALS_LOG"]).expanduser()
    return trust.log_path(LOG_NAME, company or _load("company").company_dir())


def open_log(company: Path | None = None) -> TextIO:
    """The log, opened before anything is sent: no answer without a place to record it."""
    path = answers_log(company)
    try:
        return trust.open_log(path)
    except OSError as exc:
        raise Refusal(EXIT_ERROR, f"cannot open the log of answers {path} ({exc.strerror or exc}); nothing was sent") from exc


def resolve_hc() -> str:
    return os.environ.get("HC_BIN") or shutil.which("hc") or os.path.expanduser("~/.local/bin/hc")


def _cut(text: str, limit: int) -> str:
    """``text`` in at most ``limit`` characters, ending in "…" when some was dropped: by it the Console knows a gateway
    key that was cut short, and takes the piece out."""
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _hc_error(what: str, returncode: int, stderr: str) -> HcError:
    """hc prints ``{"error": {"kind", "message", "hint"}}`` on stderr and exits non-zero."""
    try:
        err = json.loads(stderr).get("error")
    except (ValueError, AttributeError):
        err = None
    if isinstance(err, dict) and err.get("message"):
        return HcError(str(err.get("kind") or "error"), _cut(trust.shown_output(str(err["message"])), 300))
    return HcError("error", f"{what} exited {returncode}: {_cut(trust.shown_output(stderr.strip()), 300) or 'no message'}")


class Hc:
    """The three hc calls this script makes, one subprocess each."""

    def __init__(self, binary: str | None = None, run: Callable[..., Any] = subprocess.run, timeout: float = HC_TIMEOUT) -> None:
        self.binary = binary or resolve_hc()
        self._run = run
        self.timeout = timeout

    def _json(self, *args: str) -> Any:
        what = f"hc {args[0]}"
        try:
            done = self._run([self.binary, *args], capture_output=True, text=True, timeout=self.timeout, stdin=subprocess.DEVNULL)
        except subprocess.TimeoutExpired as exc:
            raise HcError("timeout", f"{what} timed out after {self.timeout:g} s") from exc
        except OSError as exc:
            raise HcError("unavailable", f"cannot run {self.binary}: {exc.strerror or exc}") from exc
        if done.returncode != 0:
            raise _hc_error(what, done.returncode, done.stderr or "")
        try:
            return json.loads(done.stdout)
        except ValueError as exc:
            raise HcError("bad_output", f"{what} printed no JSON: {_cut(trust.shown_output((done.stdout or '').strip()), 200)!r}") from exc

    def get(self, terminal: str) -> dict[str, Any]:
        return self._json("get", terminal, "--json")

    def read(self, terminal: str) -> str:
        return str(self._json("read", terminal, "--json").get("text") or "")

    def keys(self, terminal: str, *keys: str) -> dict[str, Any]:
        return self._json("keys", "--json", terminal, *keys)


class Panel:
    """The approval panel as the screen shows it."""

    def __init__(self, options: list[tuple[str, str]], rows: list[str], command: str) -> None:
        self.options = options  # (key, choice id), in screen order
        self.rows = rows  # the text of every row under the title
        self.command = command  # the command rows (as far as the panel shows the command)

    def key_for(self, choice: str) -> str | None:
        return next((key for key, cid in self.options if cid == choice), None)

    @property
    def offered(self) -> list[str]:
        return [cid for _key, cid in self.options if cid != "view"]


def _row_content(line: str) -> str | None:
    """The text inside a panel row (``│ text │``), else None."""
    text = line.strip()
    if not text.startswith("│"):
        return None
    text = text[1:]
    if text.endswith("│"):
        text = text[:-1]
    return text.strip()


def parse_panel(screen: str) -> Panel | None:
    """The lowest approval panel on the screen (the live one sits just above the input area).

    None when there is none, when its box is not closed, or when its options are not exactly
    Hermes' numbered choices 1..N with known labels."""
    lines = screen.splitlines()
    title = next((i for i in range(len(lines) - 1, -1, -1) if TITLE_MARK in (_row_content(lines[i]) or "")), None)
    if title is None:
        return None
    rows: list[str] = []
    for line in lines[title + 1 :]:
        if line.strip().startswith("╰"):
            break
        content = _row_content(line)
        if content is None:
            return None
        rows.append(content)
    else:
        return None  # no bottom border
    options: list[tuple[str, str]] = []
    first_choice = None
    for index, row in enumerate(rows):
        match = CHOICE_ROW.match(row)
        if match and match.group(2).strip().lower() in LABELS:
            options.append((match.group(1), LABELS[match.group(2).strip().lower()]))
            first_choice = index if first_choice is None else first_choice
    expected_keys = [str(i + 1) if i < 9 else "0" for i in range(len(options))]
    if not options or [key for key, _cid in options] != expected_keys or "deny" not in {cid for _k, cid in options}:
        return None
    # The command sits between the title and the choices; "… (choose …)" / "… (command truncated …)"
    # rows are Hermes' own notes, not part of the command.
    command = [row for row in rows[:first_choice] if row and not row.startswith("… (")]
    return Panel(options, rows, "\n".join(command))


def _squash(text: str) -> str:
    """Whitespace removed: the panel wraps a command at any width and keeps or drops spaces at the wrap."""
    return "".join(text.split())


COMMAND_HEAD = 24  # characters of the panel's command that must appear in a matching status message


def expect_matches(expect: str, panel: Panel, status_msg: Any) -> bool:
    """--expect: the text is on the panel, or it is the terminal's current status message (the
    activity the Console showed: "<description>: <command>" from the program-status plugin) and
    that message names the command on the panel."""
    want = _squash(expect)
    if not want or want in _squash("".join(panel.rows)):
        return True
    msg = _squash(status_msg) if isinstance(status_msg, str) else ""
    head = _squash(panel.command)[:COMMAND_HEAD]
    return bool(msg) and want == msg and bool(head) and head in msg


def _status(facts: dict[str, Any]) -> tuple[Any, Any, Any, Any]:
    """(state, kind, msg, status_ms) of hc's status: an object since hc 0.1.19, a bare state before."""
    raw = facts.get("status")
    if isinstance(raw, dict):
        return raw.get("state"), raw.get("kind"), raw.get("msg"), facts.get("status_ms")
    return raw, None, None, facts.get("status_ms")


def _check_waiting(terminal: str, facts: dict[str, Any]) -> None:
    if facts.get("state") == "finished":
        raise Refusal(EXIT_NOT_WAITING, f"{terminal} has finished; it is not waiting for an approval")
    state, kind, _msg, _ms = _status(facts)
    if state != "blocked":
        raise Refusal(EXIT_NOT_WAITING, f"{terminal} is not waiting for an approval (status: {state or 'none reported'})")
    if isinstance(kind, str) and kind.strip() and kind.strip() != "permission":
        raise Refusal(EXIT_NOT_WAITING, f"{terminal} is blocked on a {kind.strip()} prompt, not an approval")


def _get(hc: Any, terminal: str) -> dict[str, Any]:
    try:
        facts = hc.get(terminal)
    except HcError as exc:
        if exc.kind == "not_found":
            raise Refusal(EXIT_NOT_WAITING, exc.message) from exc
        raise
    if not isinstance(facts, dict):
        raise HcError("bad_output", f"hc get {terminal} answered {type(facts).__name__}, not an object")
    return facts


class _Usage(Exception):
    pass


class _Parser(argparse.ArgumentParser):
    def error(self, message: str):  # type: ignore[override]
        raise _Usage(message)


def _parse(argv: list[str] | None) -> argparse.Namespace:
    parser = _Parser(prog="approve.py", description="Answer a Hermes approval prompt in an hc terminal.")
    parser.add_argument("terminal", help="hc terminal: t7, a name, or machine/t7")
    parser.add_argument("choice", help="once | session | always | deny")
    parser.add_argument("--expect", default=None, help="text that must be on the approval panel")
    parser.add_argument("--by", default=None, help="who answers: ceo, or a name (default: the agent running this, else cli)")
    parser.add_argument("--via", default=None, help="where the answer came from (default: the agent, else cli)")
    parser.add_argument("--from", dest="own", metavar="TERMINAL", default=None, help="the hc terminal the agent named by --by runs in")
    parser.add_argument("--json", action="store_true", help="print the result as JSON")
    args = parser.parse_args(argv)
    if args.choice not in CHOICES:
        raise _Usage(f"choice must be one of {', '.join(CHOICES)} (got {args.choice!r})")
    if not TERMINAL_RE.match(args.terminal):
        raise _Usage(f"not an hc terminal id: {args.terminal!r}")
    for option in ("by", "via"):
        value = getattr(args, option)
        if value is not None and not trust.NAME_RE.match(value):
            raise _Usage(f"--{option} takes a name in a-z, 0-9 and dashes (got {value!r})")
    if args.own is not None and not TERMINAL_RE.match(args.own):
        raise _Usage(f"--from takes an hc terminal id (got {args.own!r})")
    agent = trust.caller()
    if agent:
        args.own = os.environ.get("HC_TERMINAL_ID") or args.own
    args.claimed = args.by if agent and args.by != agent else None
    args.by = agent or args.by or CLI
    args.via = args.via or agent or CLI
    return args


class Record:
    """This call's line in the log of answers: opened before the key goes out, written once the outcome is known."""

    def __init__(self, args: argparse.Namespace) -> None:
        self.args = args
        self.log: TextIO | None = None
        self.preview: str | None = None

    def open(self, command: str | None = None) -> None:
        self.log = open_log()
        self.preview = trust.preview(command) if command else None

    def write(self, outcome: str, error: str | None) -> None:
        if self.log is None:
            return
        with self.log:
            trust.write_row(self.log, terminal=self.args.terminal, choice=self.args.choice, by=self.args.by, claimed=self.args.claimed,
                            via=self.args.via, outcome=outcome, preview=self.preview, error=error)


def _check_allowed(args: argparse.Namespace, record: Record, own: bool = False) -> None:
    refusal = not_allowed(args.choice, args.by, args.claimed, hers=own)
    if refusal:
        record.open()
        raise Refusal(EXIT_NOT_ALLOWED, refusal)


def answer(args: argparse.Namespace, hc: Any, sleep: Callable[[float], None], clock: Callable[[], float], result: dict[str, Any],
           record: Record) -> int:
    terminal, choice = args.terminal, args.choice
    _check_allowed(args, record)  # before the terminal is even looked at
    before = _get(hc, terminal)
    _check_allowed(args, record, own=is_own(before, args.own))
    _check_waiting(terminal, before)
    panel = parse_panel(hc.read(terminal))
    if panel is None:
        raise Refusal(EXIT_NO_PANEL, f"{terminal} is blocked, but no approval panel Hermes would paint is on its screen")
    result["offered"] = panel.offered
    if args.expect is not None and not expect_matches(args.expect, panel, _status(before)[2]):
        raise Refusal(EXIT_EXPECT_MISMATCH, f"the approval on {terminal}'s screen does not match the expected text (did it change?); nothing was sent")
    key = panel.key_for(choice)
    if key is None:
        raise Refusal(EXIT_NOT_OFFERED, f"{choice!r} is not offered on {terminal}'s approval prompt (offered: {', '.join(panel.offered)})")
    now = _get(hc, terminal)
    _check_waiting(terminal, now)
    if _status(now)[1:] != _status(before)[1:]:
        raise Refusal(EXIT_NOT_WAITING, f"{terminal}'s prompt changed while it was checked; nothing was sent")
    record.open(panel.command)
    result["key"] = key
    hc.keys(terminal, key)
    return _confirm(hc, terminal, before, sleep, clock, result)


def _confirm(hc: Any, terminal: str, before: dict[str, Any], sleep: Callable[[float], None], clock: Callable[[], float], result: dict[str, Any]) -> int:
    """Poll until the terminal leaves this prompt: not blocked any more, finished, or blocked on a new
    report (the next prompt). hc errors meanwhile are retried until the deadline."""
    _state, kind0, msg0, ms0 = _status(before)
    deadline = clock() + POLL_SECONDS
    last_error: HcError | None = None
    while clock() < deadline:
        sleep(POLL_INTERVAL)
        try:
            facts = hc.get(terminal)
        except HcError as exc:
            last_error = exc
            continue
        state, kind, msg, ms = _status(facts)
        if facts.get("state") == "finished":
            result.update(ok=True, state_after="finished")
            return EXIT_OK
        if state != "blocked" or (ms != ms0 and (kind, msg) != (kind0, msg0)):
            result.update(ok=True, state_after=state)
            return EXIT_OK
        result["state_after"] = state
        last_error = None
    def said(error: str | None) -> str:
        seen = f" (last hc error: {error})" if error else ""
        return f"pressed {result['key']} on {terminal}, but it still shows the prompt after {POLL_SECONDS:g} s{seen}; check the pane"

    raise Refusal(EXIT_UNCONFIRMED, said(last_error and last_error.message), logged=said(last_error and _kind(last_error)))


def main(
    argv: list[str] | None = None,
    hc: Any = None,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
    out: TextIO = sys.stdout,
    err: TextIO = sys.stderr,
) -> int:
    raw = list(sys.argv[1:] if argv is None else argv)
    as_json = "--json" in raw
    result: dict[str, Any] = {
        "ok": False, "terminal": None, "choice": None, "key": None,
        "state_after": None, "error": None, "reason": None, "offered": None,
    }
    record: Record | None = None
    logged: str | None = None  # the log's error, where it is not the result's
    try:
        args = _parse(raw)
        result.update(terminal=args.terminal, choice=args.choice)
        record = Record(args)
        code = answer(args, hc or Hc(), sleep, clock, result, record)
    except _Usage as exc:
        code, result["error"] = EXIT_USAGE, str(exc)
    except Refusal as exc:
        code, result["error"], logged = exc.code, exc.message, exc.logged
    except HcError as exc:
        sent = "; the key may have been sent, check the pane" if result["key"] else ""
        code, result["error"] = EXIT_HC_ERROR, f"hc failed: {exc.message}{sent}"
        logged = f"hc failed: {_kind(exc)}{sent}"
    except Exception as exc:  # noqa: BLE001 - a result, never a traceback, for the Console and the orchestrator
        sent = f" after pressing {result['key']}; check the pane" if result["key"] else "; nothing was sent"
        code, result["error"] = EXIT_ERROR, f"unexpected {type(exc).__name__}: {exc}{sent}"
    if record is not None:
        try:
            record.write({EXIT_OK: "answered", EXIT_NOT_ALLOWED: "refused", EXIT_UNCONFIRMED: "unconfirmed"}.get(code, "error"), logged or result["error"])
        except OSError as exc:
            what = f"pressed {result['key']} on {result['terminal']}" if result["key"] else result["error"]
            code = EXIT_ERROR
            result.update(ok=False, error=f"{what}, but this is not recorded: {exc.strerror or exc}")
    result["reason"] = REASONS.get(code)
    if as_json:
        print(json.dumps(result), file=out)
    elif code == EXIT_OK:
        print(f"{result['terminal']}: answered {result['choice']} (pressed {result['key']}); status now {result['state_after']}", file=out)
    else:
        print(f"{result['terminal'] or 'approve.py'}: {result['error']}", file=err)
    return code


if __name__ == "__main__":
    raise SystemExit(main())
