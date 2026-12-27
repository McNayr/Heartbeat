#!/usr/bin/env python3
"""Run Claude Code, Codex and Antigravity (agy) jobs end to end in hc (herdr-core) terminals.

The Heartbeat Console orchestrator hands work to another runtime with this one script. Every job gets
its own hc terminal (visible in herdr-app, labelled by=orchestrator) and a job dir that keeps the task,
the report and the exit code after the terminal is gone.

  dispatch.py start <runtime> --cwd DIR (--task TEXT | --task-file FILE) [--mode ask|edit|session]
              [--name NAME] [--project SLUG] [--lane SLUG] [--model M] [--as STAFF] [--report-to-parent] [--json]
  dispatch.py ls [--all] [--json]
  dispatch.py wait <name> [--timeout SECONDS] [--json]       (default 150 s; 0 = check once)
  dispatch.py result <name> [--lines N] [--json]             (default 200; 0 = everything)
  dispatch.py close <name> [--json]

Runtimes: claude (alias claude-code), codex, agy (aliases antigravity, gemini), worker-a and worker-b
(session mode only). Modes:
  ask (default)  one non-interactive, read-only run; its stdout is the report
                 claude -p --permission-mode default --allowedTools <read-only set> [--model M] < task.md
                 codex exec -s read-only -C <cwd> --skip-git-repo-check -o <job>/last.md [-m M] - < task.md
                 agy -p "$(cat task.md)" --print-timeout 0 --mode plan [--model M]
                 (headless agy starts in Auto mode, which edits files and runs commands a reviewer agent
                 approves; plan mode reads files and changes nothing. A run that still ends with no answer
                 exits 0 with the reason on stderr, shown by result)
  edit           the same run, allowed to change files under --cwd (claude --permission-mode acceptEdits,
                 codex -s workspace-write, agy --mode accept-edits)
  session        the heartbeat-<runtime> template in a terminal the operator can watch and steer; the agent
                 ends its reply with a short final report, which `result` reads off the screen. A runtime
                 that has not trusted the folder yet opens on its trust dialog (blocked) and hc does not type
                 the task into a dialog: once the operator has answered it, close the job and start it again.
Permission prompts show as `blocked` (wait exits 3); this script never presses keys or sends text to a
terminal, and never touches a terminal it did not start.

Job dir: ~/.hermes/cache/dispatch/<name>/ (HEARTBEAT_DISPATCH_DIR overrides): task.md (the prompt as sent),
run.sh (one-shot modes: stdout -> report.md, stderr -> stderr.log, both also on screen, exit code -> exit,
last line `DISPATCH-EXIT <code>`), report.md, stderr.log, exit, last.md (codex), meta.json. Job dirs are
never deleted; `close` kills and removes the terminal and marks the job closed.

Staff jobs: --as <slug> gives the job to a member of the company's staff (scripts/company.py roster lists
them). Their persona (a preamble naming them, their title, manager and loyalty, then their catalog agent file)
goes before the task, the job folder records `employee`, and the Console's Office view shows them at work. A
claude ask or edit run uses the persona's model unless --model says otherwise. Paused or departed staff, the
orchestrator herself and unknown names are refused before anything starts.

A staff ask or edit run opens on screen, as a new tab named "<first name> · <short job>" (40 characters at most)
without taking focus: herdr-app do tab.new --space <id> --name <tab> --folder <cwd> --argv <cmd> --focus false in
its project's Herdr space (the Console's GET /api/lanes/<lane or project>: pins first, then names), else in a space
called "Office" (space.new the first time, then reused). The tab's terminal gets the job's labels (by=orchestrator,
runtime, mode, project, lane, job=<name>) and is the job's terminal from then on; the result says where it opened
(placement: project_space | office_space | background, tab). When the Herdr window is not running, or herdr-app
refuses the tab, the job runs as a background terminal as below. Session jobs and --report-to-parent jobs always
do (a tab has no parent to notify). herdr-app is $HERDR_APP_BIN, else on PATH, else ~/.local/bin/herdr-app; the
Console is $HEARTBEAT_CONSOLE_URL, else http://127.0.0.1:8787 (scripts/lanes.py's rules).

Caps on live jobs: codex 3, agy 3, worker-a 1, worker-b 1, claude none.
Names: --name, else <runtime>-<project or cwd folder>-<4 hex>, sanitised to [a-z0-9_-]{1,32}.

Exit codes: 0 ok (wait: done) · 1 error (hc failed, unknown or gone job, agent error) · 2 still running
(wait) · 3 blocked: needs the operator (wait) · 4 over the runtime's cap (start) · 5 refused (name in use;
close of anything this script did not start) · 64 usage. --json prints one object: ok, error, reason
(running, blocked, cap, refused, usage, error, hc_error) and the command's fields.
HC_BIN names the hc binary (default: hc on PATH, else ~/.local/bin/hc). Stdlib only.
"""

from __future__ import annotations

import argparse
import contextlib
import copy
import importlib.util
import json
import math
import os
import re
import secrets
import shlex
import shutil
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, TextIO

RUNTIMES = {
    "claude": "claude", "claude-code": "claude",
    "codex": "codex",
    "agy": "agy", "antigravity": "agy", "gemini": "agy",
    "worker-a": "worker-a", "worker-b": "worker-b",
}
TEMPLATES = {
    "claude": "heartbeat-claude-code", "codex": "heartbeat-codex", "agy": "heartbeat-antigravity",
    "worker-a": "heartbeat-worker-a", "worker-b": "heartbeat-worker-b",
}
BINARIES = {"claude": "claude", "codex": "codex", "agy": "agy"}  # one-shot modes run these directly
SESSION_ONLY = ("worker-a", "worker-b")
MODES = ("ask", "edit", "session")
CAPS = {"codex": 3, "agy": 3, "worker-a": 1, "worker-b": 1}  # live jobs per runtime; claude has none

# Read-only tools for one-shot Claude Code runs (print mode denies everything else without asking).
CLAUDE_READ_ONLY_TOOLS = (
    "Read", "Grep", "Glob", "LS",
    "Bash(git log:*)", "Bash(git status:*)", "Bash(git diff:*)", "Bash(git show:*)", "Bash(ls:*)", "Bash(wc:*)",
)


def agy_mode(mode: str) -> str:
    """agy's --mode for a one-shot run. Headless -p runs start in Auto mode, where file edits and the commands a
    reviewer agent deems safe run without asking (agy 1.5.11, 2026-11-18: an ask run ran `find | sort`). The old
    fix, the session setting "agentMode": "" (Default mode), stopped working in agy 1.6.4: Default mode also
    denies read_file in headless runs, so an ask run ended with no answer (2026-12-26). Plan mode reads files and
    changes nothing, and answered the same question. Ask runs use plan; edit runs use accept-edits."""
    return "accept-edits" if mode == "edit" else "plan"


ASK_FOOTER = (
    "Answer first, then the evidence it rests on (files, commands, output). "
    "This is a read-only run: do not create, change or delete any file."
)
EDIT_FOOTER = (
    "Answer first (what you changed), then the evidence (files changed, commands run and their results). "
    "Change files under {cwd} only."
)
SESSION_FOOTER = (
    "When you finish, end your reply with a short final report: what you did, what you verified, "
    "what you could not verify, files changed, next step. Then stop and wait for instructions."
)
# Headless agy cannot ask for approval, so a shell command ends a one-shot run with no answer.
AGY_HINT = (
    "Work with your file tools only (read, list, search, and edit when the task allows it). Do not run any "
    "shell command: in this run every shell command is denied and ends the run without an answer."
)

DONE_MARK = "DISPATCH-EXIT"
DEFAULT_WAIT = 150.0  # seconds; under the usual 180 s tool timeout, so a caller can loop on exit 2
DEFAULT_LINES = 200
POLL_INTERVAL = 2.0  # between checks when hc wait comes back at once without news (an agent idle before its task)
QUICK_RETURN = 1.0
BLOCKED_GRACE = 3.0  # a block must last this long before wait reports it
STDERR_TAIL = 20
MAX_ARG_TASK = 100_000  # bytes; agy and session tasks travel as one argv element (Linux caps one at 128 KiB)
HC_TIMEOUT = 20.0
HC_RUN_TIMEOUT = 120.0  # a template start waits up to 60 s for the agent before it sends the task
HC_KILL_TIMEOUT = 60.0
NAME_RE = re.compile(r"^[a-z0-9_-]{1,32}$")
TAB_NAME_MAX = 40  # a staff job's Herdr tab: "<first name> · <short job>"
OFFICE_SPACE = "Office"  # the Herdr space for staff jobs without a project space: made once, then reused
SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{0,63}$")
MODEL_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/@\[\]=+-]{0,127}$")

EXIT_OK = 0
EXIT_ERROR = 1
EXIT_RUNNING = 2
EXIT_BLOCKED = 3
EXIT_CAP = 4
EXIT_REFUSED = 5
EXIT_USAGE = 64
REASONS = {
    EXIT_ERROR: "error", EXIT_RUNNING: "running", EXIT_BLOCKED: "blocked",
    EXIT_CAP: "cap", EXIT_REFUSED: "refused", EXIT_USAGE: "usage",
}


class HcError(Exception):
    """An hc call failed (``kind`` is hc's error kind, or unavailable / timeout / bad_output)."""

    def __init__(self, kind: str, message: str) -> None:
        super().__init__(message)
        self.kind = kind
        self.message = message


class Failure(Exception):
    """Ends a command with an exit code and a message; ``fields`` go into the --json answer."""

    def __init__(self, code: int, message: str, **fields: Any) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.fields = fields


class Usage(Exception):
    pass


# --------------------------------------------------------------------------- hc


def resolve_hc() -> str:
    return os.environ.get("HC_BIN") or shutil.which("hc") or os.path.expanduser("~/.local/bin/hc")


def _hc_error(what: str, returncode: int, stderr: str) -> HcError:
    """hc prints ``{"error": {"kind", "message", "hint"}}`` on stderr and exits non-zero."""
    try:
        err = json.loads(stderr).get("error")
    except (ValueError, AttributeError):
        err = None
    if isinstance(err, dict) and err.get("message"):
        return HcError(str(err.get("kind") or "error"), str(err["message"]))
    return HcError("error", f"{what} exited {returncode}: {stderr.strip()[:300] or 'no message'}")


class Hc:
    """The hc calls this script makes, one subprocess each (never keys, send, server or update)."""

    def __init__(self, binary: str | None = None, run: Callable[..., Any] = subprocess.run, timeout: float = HC_TIMEOUT) -> None:
        self.binary = binary or resolve_hc()
        self._run = run
        self.timeout = timeout

    def _call(self, args: list[str], timeout: float | None = None, keep_answer: bool = False, allow_empty: bool = False) -> Any:
        what = f"hc {args[0]}"
        limit = timeout or self.timeout
        try:
            done = self._run([self.binary, *args], capture_output=True, text=True, timeout=limit, stdin=subprocess.DEVNULL)
        except subprocess.TimeoutExpired as exc:
            raise HcError("timeout", f"{what} timed out after {limit:g} s") from exc
        except OSError as exc:
            raise HcError("unavailable", f"cannot run {self.binary}: {exc.strerror or exc}") from exc
        if done.returncode != 0:
            if keep_answer:  # hc wait may end non-zero with its answer on stdout
                try:
                    answer = json.loads(done.stdout)
                except ValueError:
                    answer = None
                if isinstance(answer, dict) and "reason" in answer:
                    return answer
            raise _hc_error(what, done.returncode, done.stderr or "")
        if allow_empty and not (done.stdout or "").strip():
            return {}
        try:
            return json.loads(done.stdout)
        except ValueError as exc:
            raise HcError("bad_output", f"{what} printed no JSON: {(done.stdout or '').strip()[:200]!r}") from exc

    def run(self, args: list[str]) -> Any:
        return self._call(["run", *args], timeout=HC_RUN_TIMEOUT)

    def get(self, terminal: str) -> Any:
        return self._call(["get", terminal, "--json"])

    def wait(self, terminal: str, timeout: float, output: str | None = None) -> Any:
        seconds = max(1, math.ceil(timeout))
        args = ["wait", terminal] + (["--output", output] if output else []) + ["--timeout", str(seconds), "--json"]
        return self._call(args, timeout=seconds + 30, keep_answer=True)

    def read(self, terminal: str, lines: int) -> str:
        answer = self._call(["read", terminal, "--lines", str(lines), "--json"])
        return str(answer.get("text") or "") if isinstance(answer, dict) else ""

    def kill(self, terminal: str) -> Any:
        return self._call(["kill", terminal, "--json"], timeout=HC_KILL_TIMEOUT)

    def rm(self, terminal: str) -> Any:
        return self._call(["rm", terminal, "--json"])

    def label(self, terminal: str, labels: dict[str, str]) -> Any:
        return self._call(["label", terminal, *(f"{k}={v}" for k, v in labels.items()), "--json"], allow_empty=True)


# --------------------------------------------------------------------------- the job store


def jobs_root() -> Path:
    return Path(os.environ.get("HEARTBEAT_DISPATCH_DIR") or Path.home() / ".hermes" / "cache" / "dispatch").expanduser()


def iso(ts: float) -> str:
    return datetime.fromtimestamp(ts, timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def parse_iso(text: Any) -> float | None:
    if not isinstance(text, str):
        return None
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def fmt_age(seconds: float | None) -> str:
    if seconds is None:
        return "?"
    s = max(0, int(seconds))
    if s < 60:
        return f"{s}s"
    if s < 3600:
        return f"{s // 60}m"
    if s < 86400:
        return f"{s // 3600}h"
    return f"{s // 86400}d"


def read_text(path: Path) -> str | None:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None


def read_meta(job: Path) -> dict[str, Any] | None:
    try:
        meta = json.loads((job / "meta.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return meta if isinstance(meta, dict) and meta.get("name") == job.name else None


def write_meta(job: Path, meta: dict[str, Any]) -> None:
    tmp = job / "meta.json.tmp"
    tmp.write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, job / "meta.json")


def read_exit(job: Path) -> int | None:
    try:
        return int((job / "exit").read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        return None


def all_jobs(root: Path) -> list[tuple[Path, dict[str, Any]]]:
    """Every job dir with a meta.json, newest first."""
    jobs = []
    if root.is_dir():
        for job in root.iterdir():
            meta = read_meta(job) if job.is_dir() else None
            if meta:
                jobs.append((job, meta))
    jobs.sort(key=lambda j: (str(j[1].get("started_at") or ""), j[0].name), reverse=True)
    return jobs


def load_job(name: str) -> tuple[Path, dict[str, Any]] | None:
    job = jobs_root() / name
    meta = read_meta(job)
    return (job, meta) if meta else None


def require_job(name: str) -> tuple[Path, dict[str, Any]]:
    loaded = load_job(name)
    if loaded is None:
        raise Failure(EXIT_ERROR, f"no dispatch job named {name} in {jobs_root()} (see dispatch.py ls --all)")
    return loaded


def is_oneshot(meta: dict[str, Any]) -> bool:
    return meta.get("mode") != "session"


def report_file(job: Path, meta: dict[str, Any]) -> Path:
    """codex: its last message (-o last.md) when it wrote one; else the captured stdout."""
    if meta.get("runtime") == "codex" and is_oneshot(meta) and (read_text(job / "last.md") or "").strip():
        return job / "last.md"
    return job / "report.md"


# --------------------------------------------------------------------------- where a job is


class State:
    """kind: running | done | idle (a session's turn is over) | blocked | error | gone | closed | unknown."""

    def __init__(self, kind: str, text: str, exit_code: int | None = None, blocked_on: dict[str, Any] | None = None, error: str | None = None) -> None:
        self.kind = kind
        self.text = text
        self.exit_code = exit_code
        self.blocked_on = blocked_on
        self.error = error


def is_ours(meta: dict[str, Any], facts: dict[str, Any]) -> bool:
    """The terminal still is this job's: hc labels carry by=orchestrator, and its name is the job's (a background
    terminal) or its job label is (a staff job's Herdr tab, whose terminal herdr-app named)."""
    labels = facts.get("labels")
    if not isinstance(labels, dict) or labels.get("by") != "orchestrator":
        return False
    return facts.get("name") == meta.get("name") or labels.get("job") == meta.get("name")


def _status(facts: dict[str, Any]) -> tuple[Any, Any, Any]:
    """(state, kind, msg) of hc's status: an object since hc 0.1.19, a bare word before."""
    raw = facts.get("status")
    if isinstance(raw, dict):
        return raw.get("state"), raw.get("kind"), raw.get("msg")
    return raw, None, None


def _turn_over(meta: dict[str, Any], facts: dict[str, Any]) -> bool:
    """A session's task is answered once hc's turn counter moved past the turn the task went in at."""
    turn = facts.get("turn")
    first = meta.get("first_turn")
    return isinstance(turn, int) and turn > (first if isinstance(first, int) else 0)


def assess(job: Path, meta: dict[str, Any], hc: Any) -> State:
    name = meta["name"]
    code = read_exit(job)
    if meta.get("closed_at"):
        return State("closed", "closed" + (f" exit={code}" if code is not None else ""), exit_code=code)
    if is_oneshot(meta) and code is not None:
        return State("done", f"done exit={code}", exit_code=code)
    address = meta.get("address")
    if not address:
        why = f": {meta['error']}" if meta.get("error") else ""
        return State("gone", "gone", error=f"{name} never got a terminal{why}")
    try:
        facts = hc.get(address)
    except HcError as exc:
        if exc.kind == "not_found":
            return State("gone", "gone", error=f"{name}'s terminal {address} is gone (removed outside dispatch.py?)")
        raise
    if not isinstance(facts, dict) or not is_ours(meta, facts):
        return State("gone", "gone", error=f"terminal {address} no longer belongs to {name} (hc reused the address)")
    if facts.get("state") == "finished":
        if is_oneshot(meta):
            code = read_exit(job)  # run.sh writes it just before it ends
            if code is not None:
                return State("done", f"done exit={code}", exit_code=code)
            how = f"signal {facts.get('signal')}" if facts.get("signal") else f"hc exit code {facts.get('exit_code')}"
            return State("gone", "gone", error=f"{name} ended without writing its exit code ({how}; killed?); see dispatch.py result {name}")
        code = facts.get("exit_code")
        return State("done", f"done exit={code if code is not None else '?'}", exit_code=code)
    word, kind, msg = _status(facts)
    if word == "blocked":
        what = " ".join(str(p) for p in (kind, msg) if p) or "a prompt"
        return State("blocked", f"blocked: {what}", blocked_on={"kind": kind, "msg": msg})
    if is_oneshot(meta):
        return State("running", "running")
    first = meta.get("first_message")
    if isinstance(first, dict) and first.get("sent") is False:
        why = first.get("reason") or "hc gave no reason"
        return State("error", "error: task not delivered", error=f"the task was not delivered to {name} ({why}); close it and start again")
    if word == "error":
        return State("error", f"error: {msg or 'no message'}", error=f"{name} reports an error: {msg or 'no message'}")
    if word in ("done", "idle") and _turn_over(meta, facts):
        return State("idle", "idle")
    return State("running", "running")


def report_label(job: Path, meta: dict[str, Any], st: State) -> str:
    if is_oneshot(meta):
        if st.exit_code is None:
            return "-"
        return "report ready" if (read_text(report_file(job, meta)) or "").strip() else "no report"
    if (read_text(job / "report.md") or "").strip() or st.kind in ("idle", "done"):
        return "report ready"
    return "-"


# --------------------------------------------------------------------------- start


class Shell(str):
    """A word that goes into run.sh as shell text (not quoted)."""


def sanitize(text: str) -> str:
    name = re.sub(r"[^a-z0-9_-]+", "-", text.lower())
    name = re.sub(r"-{2,}", "-", name).strip("-_")
    return name[:32].rstrip("-_")


def default_name(runtime: str, project: str | None, cwd: Path) -> str:
    base = sanitize(f"{runtime}-{project or cwd.name}")[:27].rstrip("-_") or runtime
    return f"{base}-{secrets.token_hex(2)}"


def _slug(value: str | None, flag: str) -> str | None:
    if value is None:
        return None
    slug = value.strip().lower()
    if not SLUG_RE.match(slug):
        raise Usage(f"{flag} must be a slug (a-z 0-9 . _ -, up to 64): {value!r}")
    return slug


def build_prompt(task: str, runtime: str, mode: str, cwd: Path) -> str:
    footer = {"ask": ASK_FOOTER, "edit": EDIT_FOOTER.format(cwd=cwd), "session": SESSION_FOOTER}[mode]
    if runtime == "agy" and mode != "session":
        footer = f"{footer}\n{AGY_HINT}"
    return f"{task}\n\n---\n{footer}"


def oneshot_command(runtime: str, mode: str, binary: str, job: Path, cwd: Path, model: str | None) -> tuple[list[str], str]:
    """The runtime's command line (words for run.sh) and what its stdin reads."""
    task = str(job / "task.md")
    if runtime == "claude":
        words = [binary, "-p", "--permission-mode", "acceptEdits" if mode == "edit" else "default",
                 "--allowedTools", ",".join(CLAUDE_READ_ONLY_TOOLS)]
        return words + (["--model", model] if model else []), task
    if runtime == "codex":
        words = [binary, "exec", "-s", "workspace-write" if mode == "edit" else "read-only", "-C", str(cwd),
                 "--skip-git-repo-check", "-o", str(job / "last.md")]
        return words + (["-m", model] if model else []) + ["-"], task
    words = [binary, "-p", Shell(f'"$(cat {shlex.quote(task)})"'), "--print-timeout", "0", "--mode", agy_mode(mode)]
    return words + (["--model", model] if model else []), "/dev/null"


def build_run_sh(name: str, runtime: str, mode: str, job: Path, cwd: Path, words: list[str], stdin: str) -> str:
    q = shlex.quote
    command = " ".join(w if isinstance(w, Shell) else q(w) for w in words)
    exit_file, report, stderr = q(str(job / "exit")), q(str(job / "report.md")), q(str(job / "stderr.log"))
    return (
        "#!/usr/bin/env bash\n"
        f"# dispatch.py job {name}: {runtime} {mode}, run once in its hc terminal.\n"
        "# stdout -> report.md and the screen, stderr -> stderr.log and the screen, exit code -> exit.\n"
        "set -o pipefail\n"
        f'cd {q(str(cwd))} || {{ echo 1 > {exit_file}; echo "{DONE_MARK} 1"; exit 1; }}\n'
        f"{{ {command} < {q(stdin)} 2>&1 1>&3 3>&- | tee {stderr} >&2 3>&-; }} 3>&1 | tee {report}\n"
        "code=$?\n"
        f'echo "$code" > {exit_file}\n'
        f'echo "{DONE_MARK} $code"\n'
        'exit "$code"\n'
    )


def hc_run_args(name: str, cwd: Path, runtime: str, mode: str, project: str | None, lane: str | None, report_to_parent: bool) -> list[str]:
    args = ["--bg", "--json", "--name", name, "--cwd", str(cwd),
            "--label", "by=orchestrator", "--label", f"runtime={runtime}", "--label", f"mode={mode}"]
    if project:
        args += ["--label", f"project={project}"]
    if lane:
        args += ["--label", f"lane={lane}"]
    args.append("--outlive-parent")
    if not report_to_parent:
        args += ["--no-parent", "--no-notify"]  # nothing is typed into the caller's terminal
    return args + ["--"]


def _live_terminal(hc: Any, name: str) -> dict[str, Any] | None:
    try:
        facts = hc.get(name)
    except HcError as exc:
        if exc.kind == "not_found":
            return None
        raise
    return facts if isinstance(facts, dict) and facts.get("state") == "live" else None


def live_jobs(root: Path, runtime: str, hc: Any) -> list[tuple[str, str]]:
    """(name, address) of this runtime's jobs whose terminal is still live."""
    holders = []
    for _job, meta in all_jobs(root):
        if meta.get("runtime") != runtime or meta.get("closed_at") or not meta.get("address"):
            continue
        try:
            facts = hc.get(meta["address"])
        except HcError as exc:
            if exc.kind == "not_found":
                continue
            raise
        if isinstance(facts, dict) and facts.get("state") == "live" and is_ours(meta, facts):
            holders.append((meta["name"], meta["address"]))
    return holders


def _read_task(args: argparse.Namespace) -> str:
    if args.task_file is not None:
        try:
            text = Path(args.task_file).expanduser().read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            raise Usage(f"cannot read --task-file {args.task_file}: {exc}") from exc
    else:
        text = args.task
    if not text.strip():
        raise Usage("the task is empty")
    return text.strip()


def load_company() -> Any:
    """scripts/company.py, the company's personnel office, as a module (stdlib only, like this script)."""
    path = Path(__file__).resolve().with_name("company.py")
    spec = importlib.util.spec_from_file_location("heartbeat_company", path)
    if spec is None or spec.loader is None:
        raise Failure(EXIT_ERROR, f"cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def staff_persona(slug: str) -> tuple[str, str | None, str]:
    """(persona text, persona model or None, their name) for a staff job, or a refusal that says why."""
    company = load_company()
    if not company.SLUG_RE.match(slug):
        raise Usage(f"--as takes a staff name such as kai-nakamura (company.py roster lists them): {slug!r}")
    try:
        org = company.load_org()
    except company.Problem as exc:
        raise Failure(EXIT_ERROR, exc.message) from exc
    if org is None:
        raise Failure(EXIT_ERROR, f"no company yet: {company.company_dir() / 'org.json'} is missing, so --as names nobody")
    seat = company.find_staff(org, slug)
    if seat is None:
        if any(a.get("slug") == slug and not a.get("rehired_at") for a in org.get("alumni", []) if isinstance(a, dict)):
            raise Failure(EXIT_REFUSED, f"{slug} has left the company; give the job to someone on staff (company.py roster)")
        raise Usage(f"nobody on staff is called {slug} (company.py roster lists the staff)")
    holder = seat["holder"]
    if holder.get("kind") == "profile":
        raise Failure(EXIT_REFUSED, f"{holder['name']} is the orchestrator profile: she hands out jobs and does not take dispatch jobs")
    if holder.get("status") == "paused":
        raise Failure(EXIT_REFUSED, f"{holder['name']} is paused by the CEO; resume them first (company.py resume {slug}) or pick someone else")
    try:
        text = company.persona_text(org, slug)
    except company.Problem as exc:
        raise Failure(EXIT_ERROR, exc.message) from exc
    model = holder.get("model")
    return text, (model if isinstance(model, str) and model and model != "inherit" else None), str(holder.get("name") or slug)


def remember_blocked(job: Path, meta: dict[str, Any]) -> None:
    """A job that waited on the operator counts once as stuck on its employee's scorecard (company.py)."""
    if not meta.get("blocked_seen"):
        meta["blocked_seen"] = True
        try:
            write_meta(job, meta)
        except OSError:
            pass


# --------------------------------------------------------------------------- staff jobs on screen: Herdr tabs

_lanes_module: Any = None


def load_lanes() -> Any:
    """scripts/lanes.py as a module: its herdr-app client and its Console client (stdlib only, like this script)."""
    global _lanes_module
    if _lanes_module is None:
        path = Path(__file__).resolve().with_name("lanes.py")
        spec = importlib.util.spec_from_file_location("heartbeat_lanes", path)
        if spec is None or spec.loader is None:
            raise Failure(EXIT_ERROR, f"cannot load {path}")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        _lanes_module = module
    return _lanes_module


def default_herdr() -> Any:
    return load_lanes().HerdrApp()


def default_console() -> Any:
    lanes = load_lanes()
    return lanes.Console(lanes.console_base(None))


def tab_name(person: str, task: str) -> str:
    """A staff job's tab: "<first name> · <short job>", cut to TAB_NAME_MAX characters with an ellipsis."""
    first = (person.split() or ["Staff"])[0]
    job = " ".join(task.split())
    name = f"{first} · {job}" if job else first
    return name if len(name) <= TAB_NAME_MAX else name[: TAB_NAME_MAX - 1].rstrip() + "…"


def _why(exc: BaseException) -> str:
    return str(getattr(exc, "message", None) or exc) or type(exc).__name__


def open_staff_tab(ctx: "Context", name: str, cwd: Path, program: list[str], project: str | None, lane: str | None) -> tuple[dict[str, Any] | None, str | None]:
    """Open a staff job as a new Herdr tab, without taking focus: in its project's space (the Console's lane row for
    `lane`, else `project`), else in the Office space (made once with space.new, then reused).

    Returns ({terminal, space_id, space_name, tab_id, name, placement}, None), or (None, why) when the job should run
    as a background terminal instead: the Herdr window is not running, or herdr-app refused the tab. A herdr-app
    call that timed out is a Failure: the tab may have opened, so nothing else may start the job a second time."""
    try:
        herdr = ctx.herdr()
        listing = herdr.ls()
    except Exception as exc:  # noqa: BLE001 - any failure here means "no window": the job runs as before
        return None, f"the Herdr window is not running ({_why(exc)}), so the job runs in a background terminal"
    spaces = [s for s in (listing.get("spaces") if isinstance(listing, dict) else None) or [] if isinstance(s, dict) and s.get("id")]
    space, placement = None, "office_space"
    key = lane or project
    if key:
        try:
            row = ctx.console().lane(key)
        except Exception:  # noqa: BLE001 - not a lane, or the Console is down: the Office space
            row = None
        found = row.get("space") if isinstance(row, dict) else None
        if isinstance(found, dict) and found.get("id"):
            space = next((s for s in spaces if s["id"] == found["id"]), None)
            if space is not None:
                placement = "project_space"
    if space is None:
        space = next((s for s in spaces if s.get("name") == OFFICE_SPACE), None)
    tail = ["--argv", json.dumps(program, ensure_ascii=False, separators=(",", ":")), "--focus", "false"]  # never --task
    if space is not None:
        command = ["tab.new", "--space", str(space["id"]), "--name", name, "--folder", str(cwd), *tail]
    else:
        command = ["space.new", "--name", OFFICE_SPACE, "--folder", str(cwd), "--tab", name, *tail]
    try:
        answer = herdr.do(command)
    except Exception as exc:  # noqa: BLE001
        if isinstance(exc.__cause__, subprocess.TimeoutExpired):
            raise Failure(EXIT_ERROR, f"herdr-app did not answer about the new tab {name!r} in time; look in Herdr before starting the job again") from exc
        return None, f"Herdr did not open a tab ({_why(exc)}), so the job runs in a background terminal"
    terminal = answer.get("terminal") if isinstance(answer, dict) else None
    if not isinstance(terminal, str) or not terminal:
        raise Failure(EXIT_ERROR, f"herdr-app opened the tab {name!r} but named no terminal ({str(answer)[:200]}); look in Herdr before starting the job again")
    space_id = answer.get("space") or (space["id"] if space is not None else None)
    space_name = space.get("name") if space is not None else OFFICE_SPACE
    return {"terminal": terminal, "space_id": space_id, "space_name": space_name, "tab_id": answer.get("tab"), "name": name,
            "placement": placement}, None


def job_labels(name: str, runtime: str, mode: str, project: str | None, lane: str | None) -> dict[str, str]:
    """The labels a staff job's tab terminal gets: a background terminal's, plus job=<name> (herdr-app named it)."""
    labels = {"by": "orchestrator", "runtime": runtime, "mode": mode}
    if project:
        labels["project"] = project
    if lane:
        labels["lane"] = lane
    labels["job"] = name
    return labels


def cmd_start(args: argparse.Namespace, ctx: "Context", result: dict[str, Any]) -> tuple[int, list[str]]:
    runtime = RUNTIMES.get(args.runtime.strip().lower())
    if runtime is None:
        raise Usage(f"unknown runtime {args.runtime!r}: use claude (claude-code), codex, agy (antigravity, gemini), worker-a or worker-b")
    mode = args.mode or ("session" if runtime in SESSION_ONLY else "ask")
    if runtime in SESSION_ONLY and mode != "session":
        raise Usage(f"{runtime} runs in session mode only (a Hermes worker profile in its template terminal)")
    cwd = Path(args.cwd).expanduser()
    if not cwd.is_dir():
        raise Usage(f"--cwd is not a directory: {args.cwd}")
    cwd = cwd.resolve()
    task = _read_task(args)
    task_title = task.splitlines()[0][:200]
    project, lane = _slug(args.project, "--project"), _slug(args.lane, "--lane")
    model = args.model
    if model is not None and mode == "session":
        raise Usage("--model is for ask and edit runs; a session runs its template's command")
    if model is not None and not MODEL_RE.match(model):
        raise Usage(f"--model does not look like a model name: {model!r}")
    employee = args.employee.strip() if args.employee is not None else None
    person = None
    if employee is not None:
        persona, persona_model, person = staff_persona(employee)
        task = f"{persona}\n\n---\n\nYour job:\n\n{task}"
        if model is None and runtime == "claude" and mode != "session":
            model = persona_model
    prompt = build_prompt(task, runtime, mode, cwd)
    if (mode == "session" or runtime == "agy") and len(prompt.encode("utf-8")) > MAX_ARG_TASK:
        raise Usage(f"the task is too long for a {runtime} {mode} run ({len(prompt.encode('utf-8'))} bytes, at most {MAX_ARG_TASK}): shorten it or point to a file in the repo")
    explicit = None
    if args.name is not None:
        explicit = sanitize(args.name)
        if not explicit:
            raise Usage(f"--name has nothing usable for an hc name (a-z 0-9 - _): {args.name!r}")
    result.update(runtime=runtime, mode=mode, cwd=str(cwd), project=project, lane=lane, model=model)
    if employee is not None:
        result["employee"] = employee

    binary = None
    if mode != "session":
        binary = shutil.which(BINARIES[runtime])
        if binary is None:
            raise Failure(EXIT_ERROR, f"{BINARIES[runtime]} is not on PATH ({os.environ.get('PATH', '')}); cannot start a {runtime} {mode} run")
    root = jobs_root()
    if explicit:
        name = explicit
        if (root / name).exists():
            raise Failure(EXIT_REFUSED, f"a job named {name} already exists in {root} (job dirs are kept); pick another --name")
        live = _live_terminal(ctx.hc, name)
        if live is not None:
            raise Failure(EXIT_REFUSED, f"a live hc terminal is already named {name} ({live.get('address')}); pick another --name")
    else:
        for _attempt in range(20):
            name = default_name(runtime, project, cwd)
            if not (root / name).exists() and _live_terminal(ctx.hc, name) is None:
                break
        else:
            raise Failure(EXIT_REFUSED, f"no free job name for {runtime} in {root}; pass --name")
    result["name"] = name

    cap = CAPS.get(runtime)
    if cap is not None:
        holders = live_jobs(root, runtime, ctx.hc)
        if len(holders) >= cap:
            held = ", ".join(f"{n} ({a})" for n, a in holders)
            raise Failure(
                EXIT_CAP,
                f"{runtime} is at its cap of {cap} live job{'s' if cap > 1 else ''}: {held}. "
                "Wait for one to finish or close it (dispatch.py close <name>).",
                holders=[n for n, _a in holders],
            )

    root.mkdir(parents=True, exist_ok=True)
    job = root / name
    try:
        job.mkdir(mode=0o700)
    except FileExistsError as exc:
        raise Failure(EXIT_REFUSED, f"a job named {name} already exists in {root}; pick another --name") from exc
    result["job_dir"] = str(job)
    (job / "task.md").write_text(prompt + "\n", encoding="utf-8")
    session = mode == "session"
    if session:
        program = [TEMPLATES[runtime], prompt]
    else:
        assert binary is not None
        words, stdin = oneshot_command(runtime, mode, binary, job, cwd, model)
        (job / "run.sh").write_text(build_run_sh(name, runtime, mode, job, cwd, words, stdin), encoding="utf-8")
        program = ["bash", str(job / "run.sh")]
    meta: dict[str, Any] = {
        "name": name, "runtime": runtime, "mode": mode, "cwd": str(cwd), "project": project, "lane": lane,
        "model": model, "address": None, "started_at": iso(ctx.now()), "closed_at": None,
        "template": TEMPLATES[runtime] if session else None, "report_to_parent": bool(args.report_to_parent),
        "first_turn": None, "first_message": None, "error": None, "employee": employee, "task": task_title,
    }
    write_meta(job, meta)

    opened = None
    if employee is not None:  # a staff job opens on screen as a Herdr tab, unless it cannot
        result.update(placement="background", tab=None)
        if not session and not args.report_to_parent:
            try:
                opened, why = open_staff_tab(ctx, tab_name(person or employee, task_title), cwd, program, project, lane)
            except Failure as exc:
                meta.update(error=exc.message, closed_at=iso(ctx.now()))
                write_meta(job, meta)
                raise
            if why:
                result["note"] = why
    if opened is not None:
        address = opened.pop("terminal")
        try:
            ctx.hc.label(address, job_labels(name, runtime, mode, project, lane))
        except HcError as exc:
            if read_exit(job) is None:  # still running, unlabelled: stop it, so no job runs that dispatch.py cannot track
                with contextlib.suppress(HcError):
                    ctx.hc.kill(address)
                meta.update(address=address, tab=opened, error=f"could not label the tab's terminal {address}: {exc.message}", closed_at=iso(ctx.now()))
                write_meta(job, meta)
                raise Failure(EXIT_ERROR, f"{meta['error']}; it was stopped, start the job again") from exc
        meta["tab"] = opened
        result.update(placement=opened["placement"], tab=opened)
    else:
        try:
            started = ctx.hc.run(hc_run_args(name, cwd, runtime, mode, project, lane, args.report_to_parent) + program)
            address = started.get("address") if isinstance(started, dict) else None
            if not isinstance(address, str) or not address:
                raise HcError("bad_output", f"hc run printed no terminal address: {str(started)[:200]}")
        except HcError as exc:
            meta.update(error=exc.message, closed_at=iso(ctx.now()))
            write_meta(job, meta)
            if exc.kind == "name_taken":
                raise Failure(EXIT_REFUSED, f"hc says the name {name} is taken: {exc.message}") from exc
            raise
    meta["address"] = result["address"] = address
    if session:  # the turn the task went in at: the task is answered once hc's turn moves past it
        first_turn = started.get("turn") if isinstance(started.get("turn"), int) else 0
        try:
            facts = ctx.hc.get(address)
        except HcError:
            facts = {}
        first = facts.get("first_message") if isinstance(facts, dict) else None
        if isinstance(first, dict):
            meta["first_message"] = first
            if isinstance(first.get("turn"), int):
                first_turn = first["turn"]
        meta["first_turn"] = first_turn
        if isinstance(first, dict) and first.get("sent") is False:
            word, kind, msg = _status(facts)
            on = f" (it is {word}: {' '.join(str(p) for p in (kind, msg) if p)})" if word == "blocked" else ""
            result["note"] = (
                f"the task was not delivered{on}: {first.get('reason') or 'hc gave no reason'}. Once the operator "
                f"has answered it in {address}, close this job (dispatch.py close {name}) and start it again"
            )
    write_meta(job, meta)
    lines = [
        f"started {name} ({address}): {runtime} {mode} in {cwd}",
        f"job dir: {job}",
        f"next: dispatch.py wait {name} · dispatch.py result {name} · dispatch.py close {name}",
    ]
    if opened is not None:
        lines.insert(1, f"on screen: Herdr tab {opened['name']!r} in the {opened['space_name']} space (focus unchanged)")
    if session:
        lines.insert(1, f"watch or steer it in herdr-app (hc attach {address}); permission prompts are the operator's")
    if result.get("note"):
        lines.append(f"note: {result['note']}")
    return EXIT_OK, lines


# --------------------------------------------------------------------------- ls


def cmd_ls(args: argparse.Namespace, ctx: "Context", result: dict[str, Any]) -> tuple[int, list[str]]:
    rows, hidden = [], 0
    for job, meta in all_jobs(jobs_root()):
        if meta.get("closed_at") and not args.all:
            hidden += 1
            continue
        try:
            st = assess(job, meta, ctx.hc)
        except HcError as exc:
            st = State("unknown", f"unknown (hc failed: {exc.message})", error=exc.message)
        if st.kind == "blocked":
            remember_blocked(job, meta)
        started = parse_iso(meta.get("started_at"))
        label = report_label(job, meta, st)
        rows.append({
            "name": meta["name"], "runtime": meta.get("runtime"), "mode": meta.get("mode"), "state": st.kind,
            "state_text": st.text, "exit_code": st.exit_code, "blocked_on": st.blocked_on, "address": meta.get("address"),
            "cwd": meta.get("cwd"), "project": meta.get("project"), "lane": meta.get("lane"), "model": meta.get("model"),
            "started_at": meta.get("started_at"), "closed_at": meta.get("closed_at"),
            "age_s": int(round(ctx.now() - started)) if started is not None else None,
            "report_ready": label == "report ready", "report": label, "job_dir": str(job),
        })
    result.update(jobs=[{k: v for k, v in r.items() if k != "report"} for r in rows], hidden_closed=hidden)
    hidden_note = f"{hidden} closed hidden (--all)" if hidden else ""
    if not rows:
        return EXIT_OK, [f"No live dispatch jobs; {hidden_note}." if hidden else "No dispatch jobs."]
    counts: dict[str, int] = {}
    for r in rows:
        counts[r["state"]] = counts.get(r["state"], 0) + 1
    summary = ", ".join(f"{n} {kind}" for kind, n in counts.items())
    lines = [f"Dispatch jobs, newest first: {summary}" + (f"; {hidden_note}" if hidden else "")]
    table = [
        (r["name"], f"{r['runtime']}/{r['mode']}", r["state_text"], fmt_age(r["age_s"]),
         f"{r['project'] or '-'}/{r['lane'] or '-'}", r["report"])
        for r in rows
    ]
    widths = [max(len(row[i]) for row in table) for i in range(5)]
    for row in table:
        lines.append("  ".join(cell.ljust(widths[i]) if i < 5 else cell for i, cell in enumerate(row)).rstrip())
    return EXIT_OK, lines


# --------------------------------------------------------------------------- wait


def wait_for(job: Path, meta: dict[str, Any], timeout: float, ctx: "Context") -> tuple[State, str | None]:
    """Until the job is done, blocked (for BLOCKED_GRACE), failed or gone, or the timeout passes."""
    deadline = ctx.clock() + timeout
    blocked_since: float | None = None
    quick = False
    while True:
        st = assess(job, meta, ctx.hc)
        if st.kind not in ("running", "blocked"):
            return st, None
        now = ctx.clock()
        if st.kind == "blocked":
            blocked_since = now if blocked_since is None else blocked_since
            if now - blocked_since >= BLOCKED_GRACE or now >= deadline:
                return st, None
            ctx.sleep(min(BLOCKED_GRACE - (now - blocked_since), deadline - now))
            continue
        blocked_since = None
        if now >= deadline:
            return st, None
        if quick:  # hc came back at once without news (an agent idle before its task): poll gently
            quick = False
            ctx.sleep(min(POLL_INTERVAL, deadline - now))
            continue
        answer = ctx.hc.wait(meta["address"], deadline - now, DONE_MARK if is_oneshot(meta) else None)
        quick = ctx.clock() - now < QUICK_RETURN
        if isinstance(answer, dict) and answer.get("reason") == "message":
            sender = f" from {answer['from']}" if answer.get("from") else ""
            return assess(job, meta, ctx.hc), f"a message{sender} arrived for the caller's terminal; stopped waiting early"


def cmd_wait(args: argparse.Namespace, ctx: "Context", result: dict[str, Any]) -> tuple[int, list[str]]:
    name = args.name
    job, meta = require_job(name)
    result["address"] = meta.get("address")
    st, note = wait_for(job, meta, args.timeout, ctx)
    if st.kind == "blocked":
        remember_blocked(job, meta)
    ready = report_label(job, meta, st) == "report ready"
    result.update(state=st.kind, state_text=st.text, exit_code=st.exit_code, blocked_on=st.blocked_on, note=note, report_ready=ready)
    if st.kind in ("done", "idle") or (st.kind == "closed" and st.exit_code is not None):
        result["outcome"] = "done"
        if st.kind == "idle":
            return EXIT_OK, [f"{name}: idle, its turn is over; the reply is on screen (dispatch.py result {name})"]
        if is_oneshot(meta) and not ready:
            return EXIT_OK, [f"{name}: {st.text}, empty report (its stderr says why: dispatch.py result {name})"]
        return EXIT_OK, [f"{name}: {st.text} (dispatch.py result {name})"]
    if st.kind == "running":
        result["outcome"] = "running"
        lines = [f"{name}: still running after {args.timeout:g} s; call dispatch.py wait {name} again"]
        return EXIT_RUNNING, lines + ([f"note: {note}"] if note else [])
    if st.kind == "blocked":
        result["outcome"] = "blocked"
        on = st.blocked_on or {}
        what = f"{on.get('kind') or 'a prompt'}: {on.get('msg') or 'no message'}"
        lines = [
            f"{name}: blocked on {what}",
            f"needs the operator: answer it in terminal {meta.get('address')} (herdr-app or hc attach {meta.get('address')}); "
            "dispatch.py never presses keys",
        ]
        first = meta.get("first_message")
        if not is_oneshot(meta) and isinstance(first, dict) and first.get("sent") is False:
            result["note"] = (
                "the task was not delivered (hc does not type into a dialog); once the operator has answered it, "
                f"close this job (dispatch.py close {name}) and start it again"
            )
            lines.append(f"note: {result['note']}")
        return EXIT_BLOCKED, lines
    result["outcome"] = "error"
    raise Failure(EXIT_ERROR, st.error or f"{name} is {st.text}")


# --------------------------------------------------------------------------- result


def head_tail(text: str, limit: int, path: Path) -> tuple[str, int, bool]:
    lines = text.rstrip("\n").splitlines() if text.strip() else []
    total = len(lines)
    if limit <= 0 or total <= limit:
        return "\n".join(lines), total, False
    head = limit // 2
    tail = limit - head
    marker = f"… {total - head - tail} lines omitted (full report: {path}) …"
    return "\n".join(lines[:head] + [marker] + lines[total - tail:]), total, True


def _clean_screen(text: str) -> str:
    return "\n".join(line.rstrip() for line in text.splitlines()).strip("\n")


def cmd_result(args: argparse.Namespace, ctx: "Context", result: dict[str, Any]) -> tuple[int, list[str]]:
    name = args.name
    job, meta = require_job(name)
    result.update(runtime=meta.get("runtime"), mode=meta.get("mode"), address=meta.get("address"))
    try:
        st = assess(job, meta, ctx.hc)
    except HcError as exc:
        st = State("unknown", f"unknown (hc failed: {exc.message})", error=exc.message)
    result.update(state=st.kind, state_text=st.text, exit_code=st.exit_code)
    lines = [f"{name}: {meta.get('runtime')} {meta.get('mode')}, {st.text}"]
    if is_oneshot(meta):
        path = report_file(job, meta)
        shown, total, truncated = head_tail(read_text(path) or "", args.lines, path)
        result.update(report_path=str(path), report=shown, report_lines=total, truncated=truncated)
        how = f", showing the first {args.lines // 2} and last {args.lines - args.lines // 2}" if truncated else ""
        lines += [f"--- report: {path} ({total} lines{how}) ---"] + ([shown] if shown else ["(empty)"])
        if st.exit_code not in (None, 0) or st.kind == "gone" or (st.exit_code is not None and not shown):
            stderr_path = job / "stderr.log"
            tail = "\n".join((read_text(stderr_path) or "").rstrip("\n").splitlines()[-STDERR_TAIL:])
            result.update(stderr_path=str(stderr_path), stderr_tail=tail)
            lines += [f"--- stderr: last {STDERR_TAIL} lines of {stderr_path} ---", tail or "(empty)"]
        return EXIT_OK, lines
    path = job / "report.md"
    text = read_text(path)
    if text is not None and text.strip():
        shown, total, truncated = head_tail(text, args.lines, path)
        result.update(report_path=str(path), report=shown, report_lines=total, truncated=truncated)
        lines += [f"--- report.md: {path} ({total} lines) ---", shown]
    address = meta.get("address")
    if address and st.kind not in ("gone", "closed"):
        try:
            screen = _clean_screen(ctx.hc.read(address, args.lines))
        except HcError:
            if result.get("report") is None:
                raise
        else:
            result["screen"] = screen
            lines += [f"--- screen: hc read {address} --lines {args.lines} ---", screen or "(empty)"]
    if result.get("report") is None and result.get("screen") is None:
        raise Failure(EXIT_ERROR, f"nothing to show for {name}: {st.error or st.text}, and it wrote no report.md")
    return EXIT_OK, lines


# --------------------------------------------------------------------------- close


def cmd_close(args: argparse.Namespace, ctx: "Context", result: dict[str, Any]) -> tuple[int, list[str]]:
    name = args.name
    loaded = load_job(name)
    if loaded is None:
        raise Failure(EXIT_REFUSED, f"no dispatch job named {name} in {jobs_root()}; dispatch.py only closes jobs it started")
    job, meta = loaded
    address = meta.get("address")
    result.update(address=address, job_dir=str(job))
    if meta.get("closed_at"):
        result.update(closed_at=meta["closed_at"], note=f"already closed at {meta['closed_at']}")
        return EXIT_OK, [f"{name} was already closed at {meta['closed_at']}; job dir kept: {job}"]
    note = None
    if not address:
        note = "it never got a terminal"
    else:
        try:
            facts = ctx.hc.get(address)
        except HcError as exc:
            if exc.kind != "not_found":
                raise
            facts, note = None, f"its terminal {address} was already gone"
        if facts is not None:
            if not isinstance(facts, dict) or not is_ours(meta, facts):
                raise Failure(
                    EXIT_REFUSED,
                    f"terminal {address} does not carry {name}'s labels (by=orchestrator, name={name}); "
                    "it is not this job's any more, so nothing was killed",
                )
            if facts.get("state") == "live":
                ctx.hc.kill(address)
                result["killed"] = True
            for attempt in range(4):
                try:
                    ctx.hc.rm(address)
                    result["removed"] = True
                    break
                except HcError as exc:
                    if exc.kind == "not_found":
                        break
                    if exc.kind != "live" or attempt == 3:
                        raise
                    ctx.sleep(1.0)  # the kill is still landing
    meta["closed_at"] = iso(ctx.now())
    write_meta(job, meta)
    result.update(closed_at=meta["closed_at"], note=note)
    if note:
        return EXIT_OK, [f"closed {name}: {note}; job dir kept: {job}"]
    done = "killed and removed" if result["killed"] else "removed (it had finished)"
    return EXIT_OK, [f"closed {name} ({address}): {done}; job dir kept: {job}"]


# --------------------------------------------------------------------------- the command line


class Context:
    def __init__(self, hc: Any, sleep: Callable[[float], None], clock: Callable[[], float], now: Callable[[], float],
                 herdr: Callable[[], Any] | None = None, console: Callable[[], Any] | None = None) -> None:
        self.hc = hc
        self.sleep = sleep
        self.clock = clock
        self.now = now
        self.herdr = herdr or default_herdr  # herdr-app (a staff job's tab); tests hand in fakes
        self.console = console or default_console  # the Console's lane rows (the project's Herdr space)


class _Parser(argparse.ArgumentParser):
    def error(self, message: str):  # type: ignore[override]
        raise Usage(message)


def _parse(argv: list[str]) -> argparse.Namespace:
    parser = _Parser(prog="dispatch.py", description="Run Claude Code, Codex and agy jobs in hc terminals (see the module docstring).")
    parser.add_argument("--json", dest="json_top", action="store_true", help=argparse.SUPPRESS)
    sub = parser.add_subparsers(dest="command", parser_class=_Parser)
    start = sub.add_parser("start", help="start a job")
    start.add_argument("runtime", help="claude | codex | agy | worker-a | worker-b (aliases claude-code, antigravity, gemini)")
    start.add_argument("--cwd", required=True, help="the folder the runtime works in")
    task = start.add_mutually_exclusive_group(required=True)
    task.add_argument("--task", help="the task text")
    task.add_argument("--task-file", help="a file holding the task")
    start.add_argument("--mode", choices=MODES, help="ask (default; read-only), edit, or session (workers: session)")
    start.add_argument("--name", help="job and hc terminal name (sanitised to a-z 0-9 - _, 32 at most)")
    start.add_argument("--as", dest="employee", help="a staff member (company.py roster): their persona goes before the task")
    start.add_argument("--project", help="Heartbeat project slug (label, default name)")
    start.add_argument("--lane", help="lane slug (label)")
    start.add_argument("--model", help="model for ask/edit runs")
    start.add_argument("--report-to-parent", action="store_true", help="let hc notify the calling terminal (default: no parent, no notes)")
    start.add_argument("--json", action="store_true")
    ls = sub.add_parser("ls", help="list jobs, newest first")
    ls.add_argument("--all", action="store_true", help="also closed jobs")
    ls.add_argument("--json", action="store_true")
    wait = sub.add_parser("wait", help="wait until a job is done, blocked or failed")
    wait.add_argument("name")
    wait.add_argument("--timeout", type=float, default=DEFAULT_WAIT, help=f"seconds (default {DEFAULT_WAIT:g}; 0 = check once)")
    wait.add_argument("--json", action="store_true")
    res = sub.add_parser("result", help="a job's report, exit code and stderr tail (sessions: the screen)")
    res.add_argument("name")
    res.add_argument("--lines", type=int, default=DEFAULT_LINES, help=f"report lines shown (default {DEFAULT_LINES}; 0 = all)")
    res.add_argument("--json", action="store_true")
    close = sub.add_parser("close", help="kill and remove a job's terminal; the job dir is kept")
    close.add_argument("name")
    close.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    if not args.command:
        raise Usage("a command is required: start, ls, wait, result or close")
    if args.command in ("wait", "result", "close") and not NAME_RE.match(args.name):
        raise Usage(f"not a dispatch job name (a-z 0-9 - _, 32 at most): {args.name!r}")
    if args.command == "wait" and not (args.timeout >= 0 and math.isfinite(args.timeout)):
        raise Usage(f"--timeout must be 0 or more seconds (got {args.timeout:g})")
    if args.command == "result" and args.lines < 0:
        raise Usage(f"--lines must be 0 or more (got {args.lines})")
    return args


BLANK: dict[str, dict[str, Any]] = {
    "start": {"name": None, "address": None, "runtime": None, "mode": None, "cwd": None, "project": None,
              "lane": None, "model": None, "job_dir": None, "note": None},
    "ls": {"jobs": [], "hidden_closed": 0},
    "wait": {"name": None, "address": None, "outcome": None, "state": None, "state_text": None, "exit_code": None,
             "blocked_on": None, "report_ready": False, "note": None},
    "result": {"name": None, "runtime": None, "mode": None, "address": None, "state": None, "state_text": None,
               "exit_code": None, "report_path": None, "report": None, "report_lines": 0, "truncated": False,
               "stderr_path": None, "stderr_tail": None, "screen": None},
    "close": {"name": None, "address": None, "killed": False, "removed": False, "closed_at": None, "job_dir": None, "note": None},
}
COMMANDS = {"start": cmd_start, "ls": cmd_ls, "wait": cmd_wait, "result": cmd_result, "close": cmd_close}


def main(
    argv: list[str] | None = None,
    hc: Any = None,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
    now: Callable[[], float] = time.time,
    out: TextIO = sys.stdout,
    err: TextIO = sys.stderr,
    herdr: Callable[[], Any] | None = None,
    console: Callable[[], Any] | None = None,
) -> int:
    raw = list(sys.argv[1:] if argv is None else argv)
    as_json = "--json" in raw
    result: dict[str, Any] = {"ok": False}
    lines: list[str] = []
    error = reason = None
    try:
        args = _parse(raw)
        as_json = bool(getattr(args, "json", False) or args.json_top)
        result.update(copy.deepcopy(BLANK[args.command]))
        if "name" in result and getattr(args, "name", None) and args.command != "start":
            result["name"] = args.name
        code, lines = COMMANDS[args.command](args, Context(hc or Hc(), sleep, clock, now, herdr, console), result)
    except Usage as exc:
        code, error = EXIT_USAGE, str(exc)
    except Failure as exc:
        code, error = exc.code, exc.message
        result.update(exc.fields)
    except HcError as exc:
        code, error, reason = EXIT_ERROR, f"hc failed: {exc.message}", "hc_error"
    except Exception as exc:  # noqa: BLE001 - an answer, never a traceback, for the orchestrator
        code, error = EXIT_ERROR, f"unexpected {type(exc).__name__}: {exc}"
    result.update(ok=code == EXIT_OK, error=error, reason=reason or REASONS.get(code))
    if as_json:
        print(json.dumps(result), file=out)
    elif error is None:
        print("\n".join(lines), file=out)
    else:
        print(f"{result.get('name') or 'dispatch.py'}: {error}", file=err)
    return code


if __name__ == "__main__":
    raise SystemExit(main())
