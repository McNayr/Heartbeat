#!/usr/bin/env python3
"""Who is asking, and the files that decide what staff may do (docs/TRUST_GUARD.md). Not a command: scripts/dispatch.py
and scripts/approve.py use it.

Who is asking: `caller(env)` names the agent whose shell an environment belongs to, from the marks every runtime leaves
on the commands it starts; None means no agent: a person, or a service.

Trust files: the company folder, the register AUTONOMY.md, the scripts that enforce the rules, SOUL files, hooks, Hermes'
approval settings, the standing checks, the checks file. `why_not` says why a job that can write may not start in a
folder: it holds trust files and is a live checkout, not a git worktree, or it is the live company folder. `begin` hashes
them all before a job, `finish` again after it:

  tampered  a live one changed and nothing explains it. Explained means: a log (*.jsonl) only grew (the
            ledger: by rows company.py accepts), the file is as a commit has it, a persona is what company.py builds
            (or is gone with its `fired` row), or a SOUL file equals the committed copy. The roster, org.json, is
            explained by one thing only: company.py's ledger rows lead from the old file to the new one, hash by hash.
  flagged   the job changed some in its own worktree: fine, and it gets a Security review.
  unknown   the check could not run, or the record cannot be read: that freezes every department. Never read as clean.

The record of a job is <jobs>/.trust/<name>.json, outside its folder. `review` adds a Security review to it, and to
every other record it covers: one incident marks every job that was running.

These checks stop mistakes and staff one-shots, and make the rest visible. They do not stop a process set on hiding:
everything here runs as one Unix user. Stdlib only.
"""

from __future__ import annotations

import contextlib
import fcntl
import hashlib
import json
import os
import re
import shutil
import signal
import stat
import subprocess
import time
from collections import deque
from datetime import datetime
from itertools import islice
from pathlib import Path
from typing import Any, Callable, Iterator, Mapping, NamedTuple, TextIO

CEO = "ceo"  # --by ceo: the operator himself (the Console's buttons pass it)
NAME_RE = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,46}[a-z0-9])?$")  # who: a staff slug, an agent's name, ceo, cli

# What each runtime sets on the commands it starts. HERMES_TURN_LINEAGE is on everything a Hermes turn starts; its code
# tool drops the other two. HERMES_HOME only names the profile: a service may be configured with it. HC_TERMINAL_ID is
# no mark: the operator's own shell in an hc terminal has one.
MARKERS = {
    "CLAUDECODE": "claude-code", "CODEX_THREAD_ID": "codex", "CODEX_SANDBOX": "codex", "CODEX_CI": "codex",
    "ANTIGRAVITY_AGENT": "agy", "HERMES_SESSION_ID": "hermes", "HERMES_TURN_LINEAGE": "hermes", "AI_AGENT": "",
}


def caller(env: Mapping[str, str] | None = None) -> str | None:
    """The agent this environment belongs to (`orchestrator`, `worker-a`, `claude-code` ...), or None."""
    env = os.environ if env is None else env
    marks = [(mark, name) for mark, name in MARKERS.items() if env.get(mark)]
    if not marks:
        return None
    name = marks[0][1] or re.sub(r"[^a-z0-9]+", "-", env["AI_AGENT"].lower()).strip("-")[:40].strip("-") or "agent"
    if name in ("hermes", "hermes-agent"):
        home = Path(env.get("HERMES_HOME") or "")
        name = home.name if home.parent.name == "profiles" and NAME_RE.match(home.name) else "hermes"
    return f"{name}-agent" if name in (CEO, "cli") else name  # a profile called `ceo` is still an agent


def orchestrator() -> str:
    """The Hermes profile of the one agent that may approve once, and record the CISO's reviews."""
    return os.environ.get("ORCHESTRATOR_PROFILE") or "orchestrator"


def without_marks(env: Mapping[str, str]) -> dict[str, str]:
    """`env` for a child that answers for someone else: the Console's service may itself run in an agent's shell."""
    return {key: value for key, value in env.items() if key not in MARKERS}


def hermes_root() -> Path:
    """The Hermes home of the default profile, also when this runs as another profile."""
    home = Path(os.environ.get("HERMES_HOME") or Path.home() / ".hermes").expanduser()
    return home.parent.parent if home.parent.name == "profiles" else home


# --------------------------------------------------------------------------- the logs


def log_path(name: str, company: Path) -> Path:
    """Where a log of who did what lives: the company folder when there is one, else the Console's own folder."""
    return (company if company.is_dir() else Path.home() / ".config" / "heartbeat-console") / name


def open_log(path: Path) -> TextIO:
    """A log to append to, for its owner's eyes only."""
    path.parent.mkdir(parents=True, exist_ok=True)
    return os.fdopen(os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW, 0o600), "a", encoding="utf-8")


def write_row(log: TextIO, **row: Any) -> None:
    log.write(json.dumps({"at": _now(), **row}, ensure_ascii=False) + "\n")
    log.flush()


SECRETS = [
    (re.compile(r"(?i)((?:token|passw(?:or)?d|secret|api[_-]?key|authorization)[\"']?\s*[=:\s]\s*[\"']?)(?:(?:is|was|are|were)(?:[ \t]*[=:][ \t]*|[ \t]+)[\"']?(?=[a-z!@#$%^*_+.~?-]*[0-9])(?!-|[a-z0-9!@#$%^*_+.~?-]*(?:token|pass|pwd|secret|key|auth|cookie|credential|bearer|identified|mysql|mariadb|mongo|curl|docker|podman|helm|openssl|redis|sqlcmd|ldap|zip|7z|http|login|echo|printf|sudo|stdin|(?-i:-[a-zA-Z]*S)|(?<![a-z])(?:oc|az|aws)(?![a-z])))(?=[a-z0-9!@#$%^*_+.~?-]+(?![^\s\"'])))?(?:(?:bearer|basic)\s+)?[^\s\"']+"), r"\1[hidden]"),
    (re.compile(r"(?i)(bearer\s+)\S+"), r"\1[hidden]"),
    (re.compile(r"(://)[^/\s@]+@"), r"\1[hidden]@"),
]


def redact(text: str) -> str:
    """Hides what looks like a secret, in any text: the Console's tool calls use it too (tool_calls.py). For a command,
    `hide` below finds more, and hides some harmless words as well."""
    for pattern, repl in SECRETS:
        text = pattern.sub(repl, text)
    return text


HIDDEN = "[hidden]"
_VALUE = r"(?:\"[^\"]*\"?|'[^']*'?|[^\s\"']+)+"
_NAME = r"(?<![\w-])[\w-]*(?:key|token|secret|passw(?:or)?d|passphrase|pass|pwd|credentials?)"
_USER = r"(?:^|\s)(?:-[a-zA-Z]*[uU]|--(?:proxy-)?user)[=\s]*"


def _rows(word: str) -> str:
    """A pattern for `word` that also finds it split over rows. For words of letters and hyphens only."""
    return r"\n*".join(word)


_ECHO_WORD = rf"(?:{_rows('echo')}|{_rows('printf')})"
_SUDO_S = r"-\n*(?:[a-zA-Z]\n*)*S"
_Rules = list[tuple[re.Pattern[str], str]]


def _command_rules(before_value: str, sudo_reads: str) -> _Rules:
    """The rules for a command. `before_value` may stand between a secret's name and its value, and is hidden with it;
    `sudo_reads` are the options by which sudo reads a password from a pipe."""
    return [(re.compile(pattern, flags), rf"\1{HIDDEN}") for pattern, flags in (
        (r"(-----BEGIN [A-Z ]*PRIVATE KEY).*", re.DOTALL),
        (r"((?:authorization|cookie|x-[\w-]*(?:key|token|secret))\s*:\s*)[^\"'\n]+", re.IGNORECASE),  # a header, to its end
        (rf"({_USER}([\"'])[^:\"']*:)(?:(?!\2).)*", re.DOTALL),  # curl -u "name:two words"
        (rf"({_USER}[^\s:\"'-][^\s:\"']*:){_VALUE}", 0),
        (rf"({_NAME}(?:_?(?:id|base64|value|\d+))?[\"']?\s*[=:]\s*){before_value}{_VALUE}", re.IGNORECASE),  # STRIPE_KEY=x, --pass=x
        (rf"((?<![\w-])--?(?:[\w-]*(?:key|token|secret|passw(?:or)?d|passphrase|pass|pwd|credentials?|auth))\s+){before_value}{_VALUE}", re.IGNORECASE),
        (rf"(\b(?:mysql[\w-]*|mariadb[\w-]*|sshpass|mongo\w*|7z\w*|login)\b[^\n;|&]*?\s-[a-zA-Z]*?p\s*){_VALUE}", 0),
        (rf"(\bredis-cli\b[^\n;|&]*?\s-a\s*){_VALUE}", 0),
        (rf"(\bldap\w+\b[^\n;|&]*?\s-[a-zA-Z]*?w\s*){_VALUE}", 0),
        (rf"(\b(?:sqlcmd|zip|unzip)\b[^\n;|&]*?\s-[a-zA-Z]*?P\s*){_VALUE}", 0),
        # echo or printf into a program that reads a password. A panel can break a row anywhere, so this crosses rows
        (rf"(\b{_ECHO_WORD}\s+)[^|]+(?=\|[^|]*(?:{_rows('--password-stdin')}|\b{_rows('sudo')}\s[^|]*{sudo_reads}))", 0),
        (r"((?<![A-Za-z0-9]))(?:[spr]k-[\w-]{8,}|[spr]k_(?:live|test)_\w{8,}|gh[pousr]_\w{8,}|github_pat_\w{8,}|glpat-[\w-]{8,}|npm_\w{16,}"
         r"|xox[a-z]-[\w-]{8,}|hf_\w{16,}|A[KS]IA[0-9A-Z]{12,}|AIza[\w-]{20,}|eyJ[\w-]{10,}(?:\.[\w-]+)*)", 0),
    )]


COMMAND_SECRETS = _command_rules("", _SUDO_S)
# The same rules, reaching further. The echo rule also runs first here: another rule can hide the word it looks for, as in
# `--password -stdin` on two rows.
_WIDER = _command_rules(r"(?:(?:bearer|basic|token)\s+)?", rf"(?:{_SUDO_S}|{_rows('--stdin')})")
WIDER_SECRETS = [_WIDER[-2], *_WIDER]


def _apply(rules: _Rules, text: str) -> str:
    for pattern, repl in rules:
        text = pattern.sub(repl, text)
    return redact(text)


def hide(text: str) -> str:
    """`redact` for a command and for what quotes one. Best effort: the log is private to the user (mode 600) as well.

    A rule that reaches further can take the word that another goes by, so the text is read with both sets. Where both
    hide something and differ, everything from the first thing either of them hid is left out."""
    narrow, wide = _apply(COMMAND_SECRETS, text), _apply(WIDER_SECRETS, text)
    if narrow in (text, wide):
        return wide
    return f"{min((masked.partition(HIDDEN)[0] for masked in (narrow, wide)), key=lambda start: len(_squash(start)))}{HIDDEN} (and all after it)"


def _squash(text: str) -> str:
    return "".join(text.split())


def shown_command(command: str | None) -> str | None:
    """A command (or a description) as it may be shown. The panel can wrap in the middle of a secret, so once a command
    of several rows holds one, all that follows its start is hidden."""
    if command is None or "\n" not in command:
        return None if command is None else hide(command)
    found = []
    for joint in ("\n", ""):
        text = command.replace("\n", joint)
        masked = hide(text)
        if masked != text:
            found.append(masked.partition(HIDDEN)[0])
    return f"{min(found, key=lambda start: len(_squash(start)))}{HIDDEN} (and all after it)" if found else command


# What preview() and shown_part() read of a command, in characters. The slowest rule (`mysql`) takes time with the cube
# of what it reads.
PREVIEW_READ = 1000
UNREAD = "[rest not read]"
_ECHO = re.compile(rf"{_ECHO_WORD}(?=\s)")  # also when split over rows


def _head(command: str) -> str:
    """The start of a long command, up to where no rule's verdict hangs on what follows. It ends before a space, so no
    token or address is cut in two. The `echo` rule looks for a pipe to `sudo` or `--password-stdin`, which can come much
    later: when the command names either anywhere, nothing after the first `echo` or `printf` is kept. That search is the
    only thing that reads all of it, and its time grows with the length alone."""

    def to_space(text: str) -> str:
        return text[: max(text.rfind(" "), text.rfind("\t"), 0)]

    head = to_space(command[: PREVIEW_READ + 1])
    joined = command.replace("\n", "")
    echo = _ECHO.search(head) if "sudo" in joined or "--password-stdin" in joined else None
    if echo:
        end = echo.end()
        head = head[:end] if head[end] in " \t" else to_space(head[:end])
    return head


def _marked(text: str) -> str:
    """What was read of a long command, as shown: nothing after what is hidden in it, then UNREAD."""
    before, hidden, _ = text.partition(HIDDEN)
    return f"{before}{hidden} {UNREAD}".lstrip()


def shown_part(command: str | None) -> str | None:
    """`shown_command`, reading no more than `preview` does: a long text is cut and marked as it is there."""
    if command is None or len(command) <= PREVIEW_READ:
        return shown_command(command)
    return _marked(shown_command(_head(command)) or "")


def shown_output(text: str) -> str:
    """``shown_part`` for the text of another program. ``str()`` of an answer and JSON, broken or not yet read, hold a
    line break, a tab or a carriage return as a backslash and a letter, after which a key is not seen: what is left is
    read again with real breaks. The earlier readings stay, since with real breaks some rules reach less far."""
    shown = shown_part(text) or ""
    body = shown.removesuffix(f" {UNREAD}")  # not read twice: a second cut could fall inside the mark
    mark = shown[len(body):]
    # `\n` first, without the others: a tab read as a break can part a rule's words from a value on the same row
    for printed in (("\\n",), ("\\n", "\\t", "\\r")):
        real = body
        for escape in printed:
            real = real.replace(escape, "\n")
        if real != body:
            again = shown_command(real) or ""
            if again != real:  # else the text stays as it was: a Windows path holds these letters too
                body = again
    return body + mark


def preview(command: str, limit: int = 120) -> str:
    """One line of a command for a log, with what looks like a secret hidden (best effort: the logs are mode 600 too, and
    a bare key with no label and no known form is not found). It hides all that `redact` or `shown_command` hides: where
    the two differ, everything from the first thing either of them hid is left out. One rule can take the label that the
    other needs, as in `--key --token <value>`.

    A command over PREVIEW_READ characters is read in part (`_head`) and marked UNREAD. What follows anything hidden in
    that part is left out too: a row that was not read may have made `shown_command` hide all of it."""
    cut = len(command) > PREVIEW_READ
    if cut:
        command = _head(command)
    flat = " ".join(command.split())
    plain, shown = redact(flat), shown_command(command)
    strict = flat if shown == command else " ".join(shown.split())
    if strict == flat:
        text = plain
    elif plain in (flat, strict):
        text = strict
    else:
        text = f"{min((masked.partition(HIDDEN)[0] for masked in (plain, strict)), key=lambda start: len(_squash(start)))}{HIDDEN} (and all after it)"
    if cut:
        text = _marked(text)
    return text[: limit - 1] + "…" if len(text) > limit else text


# --------------------------------------------------------------------------- output of other programs, within a limit

HIDE_SECONDS = 10.0  # how long hiding may take
TRUST_RULES = "the rules of scripts/trust.py"


def _hiding_too_slow(signum: int, frame: object) -> None:
    raise TimeoutError


def within_limit(work: Callable[[], str]) -> str:
    """What `work`, which hides secrets, returns, or "output unknown" and never the text it was hiding.

    Some rules take far longer than the text is long, and a caller can hold a lock meanwhile, so `work` is stopped
    after HIDE_SECONDS. The limit is a SIGALRM, which only the main thread can set: elsewhere nothing is shown. It is
    unblocked meanwhile, as whatever started the script may have blocked it. The SIGALRM handler, mask and timer that
    were there before are put back; that timer waits while this one runs."""
    timer = signal.getitimer(signal.ITIMER_REAL)  # read first: it is put back also when ours cannot be set
    started = time.monotonic()
    try:
        handler = signal.signal(signal.SIGALRM, _hiding_too_slow)
    except ValueError:  # not in the main thread
        return "(output unknown, not shown: scripts/trust.py cannot limit the hiding outside the main thread)"
    mask: set[signal.Signals] | None = None  # the signals that were blocked
    try:
        try:
            mask = signal.pthread_sigmask(signal.SIG_BLOCK, set())  # read first: a pending alarm rings on unblocking
            timer = signal.setitimer(signal.ITIMER_REAL, HIDE_SECONDS)  # what is left now, before anything can ring
            signal.pthread_sigmask(signal.SIG_UNBLOCK, {signal.SIGALRM})
            return work()
        finally:
            signal.setitimer(signal.ITIMER_REAL, 0)
    except Exception as exc:  # noqa: BLE001 - never the output, nor an error message that could quote it
        return f"(output unknown, not shown: {TRUST_RULES} failed, {type(exc).__name__})"
    finally:
        signal.signal(signal.SIGALRM, signal.SIG_DFL if handler is None else handler)  # None: not set from Python
        if mask is not None:  # before the old timer runs again: it must not ring where it was blocked
            signal.pthread_sigmask(signal.SIG_SETMASK, mask)
        if timer[0]:  # a zero would clear it, so one that is overdue gets a moment
            signal.setitimer(signal.ITIMER_REAL, max(timer[0] - (time.monotonic() - started), 1e-6), timer[1])


def hidden_output(output: str) -> str:
    """A check's output with what looks like a secret hidden, with no time limit: call `shown_check_output`. Private
    keys go first, from the whole output, as a label before a header would take it for its value: each through its END
    line, or all that follows when there is none. Each line is then read on its own by shown_output, whose limit is then
    per line and leaves the end of the output in place; then all of it once more by the rules that cross lines.

    An END line still left has lost its header to the cut of the output, so all through it is hidden. What follows it is
    shown only as the reading of the whole output ends, since a rule that starts before that line may hide part of it."""

    def read(text: str) -> str:
        return hide("\n".join(shown_output(line) for line in text.splitlines()))

    output = re.sub(r"-----BEGIN [A-Z ]*PRIVATE KEY.*?(?:-----END [A-Z ]*PRIVATE KEY(?: BLOCK)?-----|\Z)",
                    HIDDEN, output, flags=re.DOTALL)
    key_end = re.match(r".*-----END [A-Z ]*PRIVATE KEY(?: BLOCK)?-----", output, flags=re.DOTALL)
    if key_end is None:
        return read(output)
    rest = read(output[key_end.end():])
    return HIDDEN + rest if read(output).endswith(rest) else HIDDEN


def shown_check_output(output: str) -> str:
    """All of a check's output as it may be shown, within the limit. The caller cuts the result, never `output`: a cut
    could part a secret from what gives it away. Colour codes are the caller's to take out first, for the same reason."""
    return within_limit(lambda: hidden_output(output))


def hidden_said(said: str) -> str:
    """What git said, with what looks like a secret hidden, within the limit. The caller cuts the result, never
    `said`."""
    return within_limit(lambda: hide(said))


# --------------------------------------------------------------------------- checkouts

HERE = Path(__file__).resolve().parents[1]  # the checkout these scripts run from: live, whatever git calls it


class Checkout(NamedTuple):  # not a dataclass: those need the module in sys.modules, and every script here loads this by path
    root: Path  # the folder with .git in it
    git: Path  # the repository's .git, shared by its worktrees
    linked: bool  # made by `git worktree add`; False for the main checkout (and for a submodule)

    @property
    def main(self) -> Path:
        return self.git.parent if self.linked else self.root


def checkout_of(folder: Path) -> Checkout | None:
    """The git checkout `folder` is in, read from its files: no git program, which would run what its config names.

    Any .git counts here, also an empty folder. What refuses or watches goes by this, and would look at less without it:
    Codex, for one, may take settings from a .codex up to there. `repository_of` is for who asks if changes can be undone."""
    for root in (folder, *folder.parents):
        dot = root / ".git"
        if dot.is_dir():
            return Checkout(root, dot, False)
        if dot.is_file():
            shared = _shared_git(dot)
            return Checkout(root, shared or dot, shared is not None)
    return None


def repository_of(folder: Path) -> Checkout | None:
    """`checkout_of`, but only when there is a repository behind its .git: a HEAD file, and the folders objects and refs,
    without which git takes none for one. Else None, also when a whole repository lies further up: the stricter answer.
    Never use it to decide what is refused or watched."""
    found = checkout_of(folder)
    if found is None:
        return None
    git = found.git
    try:
        if not git.is_dir():  # a .git file that is no linked worktree's, such as a submodule's
            git = found.root / _read_text(git).strip().removeprefix("gitdir:").strip()
        whole = (git / "HEAD").is_file() and (git / "objects").is_dir() and (git / "refs").is_dir()
    except (OSError, ValueError):
        return None
    return found if whole else None


def _shared_git(dot: Path) -> Path | None:
    """The repository of a linked worktree. Git points both ways, from the worktree's .git file to
    <repo>/.git/worktrees/<name> and back; a file that only claims to be a worktree's has no pointer back."""
    try:
        own = (dot.parent / _read_text(dot).strip().removeprefix("gitdir:").strip()).resolve()
        back = (own / _read_text(own / "gitdir").strip()).resolve()
    except (OSError, ValueError):
        return None
    return own.parent.parent if own.parent.name == "worktrees" and back == dot.resolve() else None


# --------------------------------------------------------------------------- which files

SCRIPTS = frozenset({
    "dispatch.py", "company.py", "approve.py", "lanes.py", "staff_approvals.py", "merge_gate.py", "sandbox_checks.py",
    "parallel_tests.py", "trust.py", "standing_checks.py", "gated_command_hook.py", "install_gated_command_hook.py", "handoff.py",
    "permission_check.py", "staff_message.py",
    "routine_check.py",  # what it lets through skips the orchestrator's reading
    "vault_brain.py", "vault_sync.py",  # the Heartbeat workspace's: the Console runs them inside itself (vault.py)
})
SKIPPED_DIRS = frozenset({"node_modules", "__pycache__", "venv"})  # and hidden ones, but for:
HIDDEN_DIRS = frozenset({".claude", ".codex", ".githooks", ".husky"})
MAX_ENTRIES = 200_000  # files and folders looked at below one folder


class TooBig(Exception):
    pass


def _top(folder: Path) -> bool:
    """The top of a checkout, or of the Console's code, which can sit inside one."""
    return (folder / ".git").exists() or (folder / "scripts" / "dispatch.py").is_file()


def codex_home() -> Path:
    """The person's own Codex folder. A .codex anywhere else belongs to a project."""
    return Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex").expanduser().resolve()


def _rule(path: Path, beside: set[str], codex: Path | None = None) -> bool | None:
    """True: a trust file no job may start over in a live checkout. False: one that is only watched (a project's own
    autonomy profile, agent settings and hooks, the Console's guard). None: neither, such as a copy of one in a
    folder of notes: nothing reads it there."""
    name, folder = path.name, path.parent.name
    if name in SCRIPTS and folder == "scripts" or name == "staff-approval-policy.json":
        return True
    # the Console's alone: these names are common, so only beside its dispatch.py
    if (name in ("runtimes.py", "policy.py") and folder == "scripts" or name in ("runtimes.json", "policy.example.json") and folder == "config") and (
            path.parent.parent / "scripts" / "dispatch.py").is_file():
        return True
    if "standing-checks" in path.parts and path.suffix != ".md" or name == "checks.json" and folder == "heartbeat-console":
        return True
    if name == "SOUL.md":  # in a Hermes home or profile, or at the top of a checkout
        return True if "config.yaml" in beside or ".git" in beside else None
    if name.endswith(".SOUL.md"):  # the reference copies the profiles are installed from
        return True if any(_top(parent) for parent in path.parents[:4]) else None
    if name == "AUTONOMY.md":
        if ".git" in beside or (path.parent / "company" / "org.json").is_file():
            return True  # the register
        return False if folder == "docs" and _top(path.parents[1]) else None
    if folder == "heartbeat_console" and name in ("guard.py", "approvals.py", "approval_risks.py", "approval_risks.json"):
        return False  # permission_check.py takes from the last two which saved permission may stay
    if folder == ".claude" and re.fullmatch(r"settings.*\.json", name):
        return False
    if ".codex" in path.parts:
        own = codex or codex_home()
        if own not in (path, *path.parents) and not (name == ".codex" and Path(os.path.realpath(path)) == own):  # nor a link to it
            return False
    return False if {".githooks", ".husky"} & set(path.parts) or "/.claude/hooks/" in path.as_posix() else None


def _in_company(folder: Path, names: set[str]) -> bool:
    """Whether a folder with these names in it is a company folder, or the staff folder of one."""
    def company(names: set[str]) -> bool:
        return "org.json" in names and bool(names & {"ledger.jsonl", "staff"})
    return company(names) or folder.name == "staff" and company(set(os.listdir(folder.parent)))


def _rule_for(path: Path, beside: set[str], company: bool, codex: Path | None = None) -> bool | None:
    return True if company and path.suffix in (".json", ".jsonl", ".md") else _rule(path, beside, codex)


def in_force(path: Path) -> bool:
    """Whether a path is a trust file that counts now: any but the copies in a job's worktree."""
    try:
        beside = set(os.listdir(path.parent))
        if _rule_for(path, beside, _in_company(path.parent, beside)) is None:
            return False
    except OSError:
        return False
    checkout = checkout_of(path.parent)
    return not (checkout and checkout.linked and checkout.root != HERE)


def _check_scripts(checks: Path) -> Iterator[Path]:
    """The files that the commands in a standing-checks file name; they run from the top of its checkout."""
    try:
        commands = [c for row in json.loads(_read_text(checks))["checks"] for c in row["probe"].get("commands", [])]
        top = checkout_of(checks.parent)
        yield from sorted({top.root / word for command in commands for word in command if top and (top.root / word).is_file()})
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return


def trust_files(folder: Path, codex: Path | None = None) -> Iterator[tuple[Path, bool]]:
    """(path, whether it refuses a job) of every trust file at or below `folder`, nearest first. Links are not
    followed, and a git worktree further down is somebody's job, not part of this folder. `codex`: the person's own
    Codex folder, when not the one of this process (codex_home)."""
    queue, seen = deque([folder]), 0
    while queue:
        here = queue.popleft()
        try:
            entries = sorted(os.scandir(here), key=lambda e: e.name)
            beside = {e.name for e in entries}
            company = _in_company(here, beside)
        except OSError:
            continue
        seen += len(entries)
        if seen > MAX_ENTRIES:
            raise TooBig(f"{folder} is too big to look through for trust files (over {MAX_ENTRIES} entries)")
        if here != folder and ".git" in beside and (here / ".git").is_file() and _shared_git(here / ".git"):
            continue
        for entry in entries:
            path = here / entry.name
            if entry.is_dir(follow_symlinks=False):
                if entry.name == ".codex" and path.resolve() == (codex or codex_home()):
                    continue  # sessions and history: Codex writes there all the time
                if entry.name not in SKIPPED_DIRS and (not entry.name.startswith(".") or entry.name in HIDDEN_DIRS):
                    queue.append(path)
                continue
            rule = _rule_for(path, beside, company, codex)
            if rule is not None:
                yield path, rule
            if entry.name == "checks.json" and here.name == "standing-checks":
                yield from ((script, True) for script in _check_scripts(path) if folder in script.parents)


def why_not(cwd: Path, company: Path) -> str | None:
    """Why a job that can write may not start in `cwd` (resolved), or None."""
    company = company.resolve()
    if company.is_dir() and (cwd == company or company in cwd.parents or cwd in company.parents):
        return f"{cwd} holds the live company folder {company}: only the company's scripts write there. Give the job its project's folder, in a git worktree"
    checkout = checkout_of(cwd)
    if checkout and checkout.linked and checkout.root != HERE:
        return None  # its changes are flagged for a Security review instead
    try:
        held = [str(path.relative_to(cwd)) for path in islice((path for path, refuse in trust_files(cwd) if refuse), 4)]
    except TooBig as exc:
        return f"{exc}: give the job its project's folder"
    if not held:
        return None
    names = ", ".join(held[:3]) + (" and more" if len(held) > 3 else "")
    return (f"{cwd} is not a git worktree and holds trust files ({names}): they decide what staff may do, so no job that can write starts over them. "
            "Give it a worktree (git worktree add <folder> -b <branch>); changes to them there get a Security review")


# --------------------------------------------------------------------------- before and after

OWN = "in the job's own worktree"
HOOK_SETTINGS = {  # files of which only what registers a hook counts
    "config": re.compile(r"(?im)^\s*(?:hookspath|fsmonitor)\s*=.*$"),
    "config.yaml": re.compile(r"(?ms)^hooks(?:_auto_accept)?:.*?(?=^[^\s-]|\Z)"),
}
# The top-level block of a Hermes config.yaml that says when Hermes asks before a risky command. Read as text, since YAML
# is not in the stdlib: a block pulled in by an anchor, or a file written as one {...}, is not seen. What "always" saves is
# in command_allowlist, left out on purpose: the CEO's own answer would freeze departments. permission_check.py lists it.
APPROVALS = re.compile(r"""(?ms)^\ufeff?(["']?)approvals\1[ \t]*:.*?(?=^[^\s#-]|\Z)""")


def _approval_settings(config: str) -> str:
    """The approvals block of a config.yaml, without its blank lines and comment lines; "" when there is none."""
    lines = "\n".join(block[0] for block in APPROVALS.finditer(config)).split("\n")
    return "\n".join(line.rstrip() for line in lines if line.strip() and not line.lstrip().startswith("#"))


def places(cwd: Path, company: Path, workspace: Path) -> dict[str, Any]:
    """Where a job's trust files are. Read from the environment once, at the start: hc runs the job, and so the check
    after it, with the login session's environment."""
    checkout = checkout_of(cwd)
    own = checkout.root if checkout and checkout.linked and checkout.root != HERE else None
    runtimes = os.environ.get("HEARTBEAT_RUNTIMES_CONFIG")  # another file than config/runtimes.json (runtimes.py)
    return {
        "runtimes": str(Path(runtimes).expanduser().absolute()) if runtimes else None,
        "codex": str(codex_home()),  # the check after the job may run where CODEX_HOME says something else
        "own": str(own) if own else None,
        "live": list(dict.fromkeys(str(p) for p in (HERE, workspace, checkout.main if checkout else cwd))),
        "company": str(company.resolve()),
        "hermes": str(hermes_root()),
        "checks": str(Path.home() / ".config" / "heartbeat-console" / "checks.json"),
        "approvals": True,  # missing for a job from before these settings were watched: it has no hash to compare with
    }


def _read(path: Path) -> bytes | None:
    """The bytes of a regular file, also through a link; None when there is none. It never waits: opening a named pipe
    the usual way hangs until somebody writes to it."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
    except OSError:
        return None
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            return None
        with open(fd, "rb", closefd=False) as fh:
            return fh.read()
    except OSError:
        return None
    finally:
        os.close(fd)


def _read_text(path: Path) -> str:
    """`_read` for a caller that takes an OSError for no file."""
    data = _read(path)
    if data is None:
        raise FileNotFoundError(path)
    return data.decode("utf-8")


def _content(path: Path) -> bytes | None:
    """What counts of a trust file: its bytes, and of a linked .codex where it points, which is also what git stores."""
    if path.name == ".codex" and path.is_symlink():
        try:
            return os.fsencode(os.readlink(path))
        except OSError:
            return None
    return _read(path)


NO_FILE = "not a regular file"  # in the place of a hash


def _no_file(path: Path) -> bool:
    """Whether what is there is neither a file nor a folder: a named pipe, a socket, a device."""
    try:
        mode = os.stat(path).st_mode
    except OSError:
        return False
    return not (stat.S_ISREG(mode) or stat.S_ISDIR(mode))


def snapshot(where: dict[str, Any]) -> dict[str, list[Any]]:
    """{path: [sha256, size]} of every trust file in `where`; [NO_FILE, 0] for a pipe or the like in the place of one."""
    found: dict[str, list[Any]] = {}

    def add(path: Path, key: str | None = None, data: bytes | None = None) -> None:
        data = _content(path) if data is None else data
        if data is not None:
            found[key or str(path)] = [hashlib.sha256(data).hexdigest(), len(data)]
        elif _no_file(path):
            found[key or str(path)] = [NO_FILE, 0]

    def add_hook_settings(path: Path) -> None:
        data = _read(path)
        text = "\n".join(HOOK_SETTINGS[path.name].findall((data or b"").decode("utf-8", "replace"))).strip()
        if text or data is None:
            add(path, f"{path} (hooks)", text.encode() or None)

    def add_approval_settings(path: Path) -> None:  # a pipe in its place is reported by add_hook_settings
        text = _approval_settings((_read(path) or b"").decode("utf-8", "replace"))
        if text:
            add(path, f"{path} (approvals)", text.encode())

    # `_linked` needs the ledger hashed before org.json, so that a roster change in between shows as a later row. In a
    # company folder the order of names sees to that. Without an org.json the folder is not known for one: hence this line,
    # or all its older rows would count as new.
    add(Path(where["company"]) / "ledger.jsonl")
    codex = Path(where["codex"]) if where.get("codex") else None  # None: a job from before it was recorded
    for root in (where["company"], *where["live"], *([where["own"]] if where["own"] else [])):
        for path, _refuse in trust_files(Path(root), codex):
            add(path)
        checkout = checkout_of(Path(root))
        if checkout and checkout.git.is_dir():
            for path in sorted((checkout.git / "hooks").glob("*")):
                if path.suffix != ".sample":
                    add(path)
            add_hook_settings(checkout.git / "config")
    hermes = Path(where["hermes"])
    for home in (hermes, *sorted((hermes / "profiles").glob("*"))):
        add(home / "SOUL.md")
        add(home / "shell-hooks-allowlist.json")
        add_hook_settings(home / "config.yaml")
        if where.get("approvals"):
            add_approval_settings(home / "config.yaml")
    add(Path(where["checks"]))
    if where.get("runtimes"):
        add(Path(where["runtimes"]))
    return found


def _git(root: Path, *args: str) -> str | None:
    """A git plumbing command's output, or None when it failed. Nothing the repository's config names is run, and
    `git replace` is not followed: it could show a changed file as committed."""
    env = {**{k: v for k, v in os.environ.items() if not k.startswith("GIT_")}, "GIT_NO_REPLACE_OBJECTS": "1"}
    command = [shutil.which("git") or "/usr/bin/git", "--literal-pathspecs", "-c", "core.fsmonitor=false", *args]
    try:
        done = subprocess.run(command, cwd=root, env=env, capture_output=True, text=True, timeout=10, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout.strip() if done.returncode == 0 else None


def _commit_of(path: Path, gone: bool) -> str | None:
    """The commit that left this file as it is now (or removed it), or None: it is not what HEAD has."""
    checkout = checkout_of(path.parent)
    if checkout is None:
        return None
    name = path.relative_to(checkout.root).as_posix()
    blob = _git(checkout.root, "rev-parse", "--verify", "--quiet", f"HEAD:{name}")
    if not gone:
        data = _content(path)
        if blob is None or data is None:
            return None
        algorithm = hashlib.sha1 if len(blob) == 40 else hashlib.sha256
        if algorithm(b"blob %d\0" % len(data) + data).hexdigest() != blob:
            return None
    elif blob is not None:
        return None
    return _git(checkout.root, "rev-list", "-1", "--abbrev-commit", "HEAD", "--", name) or None  # never committed: none


def _only_grew(path: Path, old: list[Any] | None) -> bool:
    data = _read(path)
    return data is not None and (old is None or hashlib.sha256(data[: old[1]]).hexdigest() == old[0])


def _ledger_row(line: bytes) -> dict[str, Any] | None:
    """A line of the ledger as its event; None when there is none to read."""
    try:
        row = json.loads(line.decode("utf-8"))
    except (ValueError, RecursionError):  # RecursionError: nested too deep
        return None
    return row if isinstance(row, dict) else None


LEDGER_WAIT = 0.2  # seconds: a row is one short write


def _read_ledger(ledger: Path, old: list[Any] | None) -> bytes:
    """The ledger's bytes. When what was added has no line ending yet, somebody may be writing it: wait, and read once more."""
    data = _read(ledger) or b""
    if len(data) > (old[1] if old else 0) and not data.endswith(b"\n"):
        time.sleep(LEDGER_WAIT)
        data = _read(ledger) or b""
    return data


def _accepted(line: bytes, stages: tuple[str, ...]) -> bool:
    """Whether company.py takes a line of the ledger for a row. One verdict with a stage it does not know, and it
    records no verdict at all."""
    row = _ledger_row(line)
    return row is not None and not (row.get("event") == "reviewed" and "stage" in row and row["stage"] not in stages)


def _added_rows_read(ledger: Path, old: list[Any] | None, stages: tuple[str, ...]) -> bool:
    """Whether a ledger that only grew did so by whole rows. Read from the start of the line the growth begins in: a row
    written onto an unfinished one is lost with it. Growth that begins by ending that line leaves it as it was, so it is
    not read. No bare carriage return: some readers of the ledger end a line there and some do not, and company.py never
    writes one."""
    data, size = _read_ledger(ledger, old), old[1] if old else 0
    added = data[size if data[size : size + 1] == b"\n" else data.rfind(b"\n", 0, size) + 1 :]
    return added.endswith(b"\n") and b"\r" not in added and all(_accepted(line, stages) for line in added.split(b"\n") if line.strip())


def _explained_log(path: Path, old: list[Any] | None, stages: tuple[str, ...]) -> bool:
    return path.suffix == ".jsonl" and _only_grew(path, old) and (path.name != "ledger.jsonl" or _added_rows_read(path, old, stages))


Rows = list[tuple[int, dict[str, Any]]]


def _roster_rows(company: Path, before: dict[str, list[Any]]) -> Rows:
    """The rows added to the ledger since, but for verdicts, each with the place in the ledger where it ends."""
    ledger = company / "ledger.jsonl"
    old = before.get(str(ledger))
    if not _only_grew(ledger, old):
        return []
    rows, at = [], old[1] if old else 0
    for line in _read_ledger(ledger, old)[at:].split(b"\n"):
        row = _ledger_row(line)
        if row and row.get("event") not in (None, "reviewed"):
            rows.append((at + len(line), row))
        at += len(line) + 1
    return rows


def _linked(rows: Rows, start: str | None, now: str | None, seen: int) -> list[str] | None:
    """The roster changes by company.py that lead from `start` to `now`, the hashes of org.json when the job started and
    when the guard looked (None: no file). Empty: nothing changed. None: somebody else changed it, also when it is back
    on `start`. Every row of a roster save names the hash it loaded and the one it wrote, and each must go on from the
    row before it: a broken chain stays broken. `seen` is the ledger's size when the guard looked."""
    at, path, last = start, [], None
    for end, row in rows:
        if "org_before" not in row or not isinstance(row.get("org_after"), str):
            continue  # not a roster save
        if end > seen and at == now:
            break  # written after the guard looked
        if last is not None and row["org_before"] != last:
            return None  # changed by hand between two rows
        last = row["org_after"]
        if row["org_before"] == at:
            at = last
            path.append(f"{row['event']} {row.get('slug') or ''}".strip())
        elif last != at:  # else the job started between this save and its row, or the same bytes were put back
            return None  # changed by hand before the first row
    return path if at == now and last in (None, now) else None


LOCK_WAIT, LOCK_POLL = 2.0, 0.05  # seconds; no longer: company.py fire holds its lock while it runs dispatch.py close


def _locked(fd: int) -> bool:
    """Take a shared lock, which several checks can hold at once. Gives up after about LOCK_WAIT."""
    for left in range(round(LOCK_WAIT / LOCK_POLL), -1, -1):
        try:
            fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
            return True
        except OSError:
            if left:
                time.sleep(LOCK_POLL)
    return False


@contextlib.contextmanager
def _roster_at_rest(company: Path) -> Iterator[bool]:
    """Waits for a roster change in progress, and lets none begin meanwhile: company.py holds <company>/.lock from before
    its first write until after its ledger row. False when that takes too long, or there is no lock file to open."""
    try:
        fd = os.open(company / ".lock", os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError:
        yield False
        return
    try:
        yield _locked(fd)
    finally:
        os.close(fd)  # drops the lock too


def _as_built(company: Any, folder: Path, path: Path, new: list[Any] | None) -> bool | None:
    """Whether a persona file, `new` in the snapshot, is what `company.py build` writes from the roster; None when it is
    nobody's now. The file is not read again: company.py may have written over what the snapshot saw."""
    if _no_file(folder / "org.json"):
        return False  # company.py would wait on a pipe
    try:
        org = company.load_org(folder)
        seats = [seat for seat in org["seats"] if (seat.get("holder") or {}).get("slug") == path.stem and path.parent.name == "staff"]
        texts = (company.persona_file_text(org, seat).encode() for seat in seats)
        return any(new is not None and new[0] == hashlib.sha256(text).hexdigest() for text in texts) if seats else None
    except Exception:  # noqa: BLE001 - a roster that cannot be read builds nothing
        return False


def compare(where: dict[str, Any], before: dict[str, list[Any]], roster_script: Any) -> list[dict[str, Any]]:
    """What changed since `before`: {path, before, after, why}; `why` is None for a live change nothing explains. The
    roster is judged by the ledger even when its hash is the same, since a recorded change may have been undone by hand.
    `roster_script` is company.py, as a module. What looks unexplained in the company folder may be a roster change in
    progress: it is judged once more, from the same snapshot, when that is over."""
    after, company = snapshot(where), Path(where["company"])
    org, ledger = str(company / "org.json"), str(company / "ledger.jsonl")

    def by_company(key: str, rows: Rows) -> str | None:
        """What company.py did to a file of the company; None when that explains nothing, "" when the roster is unchanged."""
        if key == org:
            path = _linked(rows, before.get(org, [None])[0], after.get(org, [None])[0], after.get(ledger, [None, 0])[1])
            return None if path is None else f"company.py: {', '.join(path)}" if path else ""
        built = _as_built(roster_script, company, Path(key), after.get(key))
        if built:
            return "as company.py builds it"
        if built is None and key not in after:  # a row explains that somebody's persona is gone, never what a file says
            for _end, row in rows:
                if row["event"] == "fired" and key == str(company / "staff" / f"{row.get('slug')}.md"):
                    return f"company.py: fired {Path(key).stem}"
        return None

    roster = _roster_rows(company, before)
    changes, in_doubt = [], []
    for key in sorted({*before, *after, org}):
        old, new, path = before.get(key), after.get(key), Path(key)
        if key != org and (old == new or _explained_log(path, old, roster_script.STAGES)):
            continue
        why = None
        if key == org:  # before the other reasons: no commit explains a roster
            why = by_company(key, roster)
            if why == "":
                continue
        elif where["own"] and path.is_relative_to(where["own"]):
            why = OWN
        elif commit := _commit_of(path, gone=new is None):
            why = f"commit {commit}"
        elif company in path.parents and path.suffix != ".jsonl":
            why = by_company(key, roster)
        elif new and path.name == "SOUL.md":
            twins = (Path(k) for k, v in after.items() if k.endswith(".SOUL.md") and v[0] == new[0])
            why = next((f"same as the committed {twin.name}" for twin in twins if _commit_of(twin, gone=False)), None)
        changes.append({"path": key, "before": old[0] if old else None, "after": new[0] if new else None, "why": why})
        if why is None and company in path.parents and path.suffix != ".jsonl":
            in_doubt.append(changes[-1])
    if in_doubt:
        with _roster_at_rest(company) as at_rest:
            if at_rest:
                roster = _roster_rows(company, before)
                for change in in_doubt:
                    change["why"] = by_company(change["path"], roster)
    return [change for change in changes if change["why"] != ""]


# --------------------------------------------------------------------------- a job's record


def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def record_path(jobs: Path, name: str) -> Path:
    return jobs / ".trust" / f"{name}.json"


UNREADABLE = "its trust record could not be read"


def load(jobs: Path, name: str) -> dict[str, Any] | None:
    """A job's record; None when there is none, as for a job from before these records. One that is there but cannot be
    read as this job's is `unknown`, with `unreadable` set: it may have held a mark, so it never passes for none."""
    path = record_path(jobs, name)
    try:
        os.lstat(path)
    except FileNotFoundError:
        return None
    except OSError:
        pass  # something is in the way: the reading below fails too
    try:
        rec = json.loads(_read_text(path))
        if rec["job"] == name:
            open_changes(rec)  # raises when its changes or reviews make no sense
            return rec
    except (OSError, ValueError, LookupError, TypeError, AttributeError, RecursionError):
        pass
    return {"job": name, "state": "unknown", "error": UNREADABLE, "unreadable": True}


def save(jobs: Path, name: str, rec: dict[str, Any]) -> None:
    path = record_path(jobs, name)
    path.parent.mkdir(mode=0o700, exist_ok=True)
    tmp = path.with_suffix(f".{os.getpid()}.tmp")  # its own: a pipe left under a fixed name would hang the write
    tmp.write_text(json.dumps(rec, indent=1) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def begin(jobs: Path, name: str, mode: str, where: dict[str, Any], employee: str | None, department: str | None) -> None:
    rec = {"job": name, "mode": mode, "employee": employee, "department": department, "started_at": _now(), "places": where}
    try:
        rec["before"] = snapshot(where)
    except TooBig as exc:
        rec["not_hashed"] = str(exc)
    save(jobs, name, rec)


def _state(changes: list[dict[str, Any]]) -> str:
    whys = {c["why"] for c in changes}
    return "tampered" if None in whys else "flagged" if OWN in whys else "clean"


LATE = "checked late: the change may have come after the job ended"
NEVER_CHECKED = "never checked"


def unchecked(rec: dict[str, Any] | None) -> bool:
    """Whether a check is still to come. None can for a record that cannot be read: it has lost how the files were."""
    return rec is not None and not rec.get("checked_at") and not rec.get("unreadable")


def last_checked(rec: dict[str, Any] | None) -> bool:
    """Whether the run that had the go-ahead made the job's last check, and that check could compare."""
    return bool(rec and rec.get("last_check_at"))


def failed_check(rec: dict[str, Any]) -> str | None:
    """The error of a failed check that no later one makes up for: that of an `unknown` record, or the one kept beside a
    later state (`earlier_error`). What was put back before the later check is not known, whoever reviewed the changes."""
    return rec.get("error") if rec.get("state") == "unknown" else rec.get("earlier_error")


def finish(jobs: Path, name: str, roster_script: Any, again: bool = False, late: bool = False, last: bool = False,
           keep_unknown: bool = False) -> dict[str, Any] | None:
    """Check a job's trust files and record what changed; `again` when an earlier check does not count as the last: for a
    session, for the check a run makes at its own end, and for a run that ended without an exit code or without its last
    check. What was seen once stays on record, also when it was put back. `late`: the job was over before this check, so a
    change first seen now is recorded as `late`: it may have come after the job. `last`: the run that had the go-ahead makes
    this check at its end; once it has compared, the record says so (`last_check_at`). `keep_unknown`: an `unknown` on record
    does not turn clean or flagged, since the check that failed may have been the last. It can turn tampered, and the error
    then stays on the record as `earlier_error`, for `mark`, `clear` and the handoff. None for a job from before these
    records. A record that cannot be read is left as it is, for Security."""
    rec = load(jobs, name)
    if rec is None or rec.get("unreadable") or rec.get("checked_at") and not again:
        return rec
    seen, doubt = rec.get("changes") or [], failed_check(rec) if keep_unknown else None
    try:
        if "before" not in rec:
            raise TooBig(rec.get("not_hashed"))
        known = {(c["path"], c["after"]) for c in seen}
        marked = {(c["path"], c["after"]) for c in seen if c["why"] is None}  # a state explained once may come back by hand
        new = [c for c in compare(rec["places"], rec["before"], roster_script)
               if (c["path"], c["after"]) not in (marked if c["why"] is None else known)]
        rec["changes"] = seen + [{**c, "late": True} if late else c for c in new]
        rec["state"] = _state(rec["changes"])
        for key in ("error", "earlier_error"):
            rec.pop(key, None)
        if doubt and rec["state"] == "tampered":
            rec["earlier_error"] = doubt
        elif doubt:
            rec.update(state="unknown", error=doubt)
        if last:
            rec["last_check_at"] = _now()
    except Exception as exc:  # noqa: BLE001 - a check that cannot run is unknown, never clean
        rec.update(state="unknown", changes=seen, error=f"{type(exc).__name__}: {exc}")
    rec["checked_at"] = _now()
    save(jobs, name, rec)
    return rec


def open_changes(rec: dict[str, Any]) -> list[dict[str, Any]]:
    """The changes that need a Security review and have none."""
    covered = {tuple(pair) for review in rec.get("reviews") or [] for pair in review["covers"]}
    return [c for c in rec.get("changes") or [] if c["why"] in (None, OWN) and (c["path"], c["after"]) not in covered]


def frozen(jobs: Path, department: str | None) -> dict[str, Any] | None:
    """The record of a job that freezes this department's edit jobs: a live trust file changed while it ran, and no
    Security review has covered that yet. An ask job only reads: it keeps its mark and freezes nobody. A record that
    cannot be read says neither what it marked nor whose job it was, so it freezes every department."""
    for path in sorted(jobs.glob(".trust/*.json")) if department else []:
        rec = load(jobs, path.stem)
        if rec and rec.get("unreadable"):
            return rec
        if rec and rec.get("department") == department and rec.get("mode") != "ask" and any(c["why"] is None for c in open_changes(rec)):
            return rec
    return None


def review(jobs: Path, name: str, by: str, via: str, note: str,
           ready: Callable[[str, dict[str, Any]], bool] = lambda _job, _rec: True) -> list[str]:
    """Record a Security review of a job, and of every other job whose open changes are all among the same ones
    (never the reviewer's own, nor one that is not `ready`: its last check is still to come). Returns the jobs it covered.
    For a record that cannot be read it covers that job only."""
    rec = load(jobs, name) or {}
    covers = [[c["path"], c["after"]] for c in rec.get("changes") or [] if c["why"] in (None, OWN)]
    entry = {"by": by, "via": via, "at": _now(), "note": note, "covers": covers}
    if rec.get("unreadable"):
        _replace_unreadable(jobs, name, entry)
        return [name]
    done = []
    for job in (name, *(p.stem for p in sorted(jobs.glob(".trust/*.json")) if p.stem != name)):
        other = load(jobs, job)
        if other is None:
            continue
        still = [[c["path"], c["after"]] for c in open_changes(other)]
        if job == name or still and other.get("employee") != by and all(pair in covers for pair in still) and ready(job, other):
            other.setdefault("reviews", []).append(entry)
            save(jobs, job, other)
            done.append(job)
    return done


def _replace_unreadable(jobs: Path, name: str, entry: dict[str, Any]) -> None:
    """Puts a new record with this review in the place of one that cannot be read. The state stays `unknown`, and the old
    one is kept beside it under a name that is no record's."""
    path = record_path(jobs, name)
    kept = path.with_name(f"{name}.unreadable-{time.time_ns()}")
    os.rename(path, kept)
    try:
        save(jobs, name, {"job": name, "state": "unknown", "error": UNREADABLE, "not_hashed": UNREADABLE, "kept": kept.name,
                          "checked_at": entry["at"], "reviews": [entry]})
    except BaseException:  # no review on record: the freeze stays
        os.rename(kept, path)
        raise


def files_of(changes: list[dict[str, Any]]) -> tuple[list[str], list[str]]:
    """(the files these changes are in, those of them that were only ever seen late). One seen changed in time is not
    late, whatever a late check finds in it after that."""
    timely = {c["path"] for c in changes if not c.get("late")}
    files = list(dict.fromkeys(c["path"] for c in changes))
    return files, [path for path in files if path not in timely]


def mark(rec: dict[str, Any] | None, over: bool = False) -> dict[str, Any] | None:
    """What a reader must know about a job: {state, files, reviewed_by, error, earlier_error, late, late_files}; None when
    there is nothing to say. A job that is `over` without a check is `unknown`: its run.sh could not check, or its `close`
    was stopped before it came to that. `error` belongs to the state; `earlier_error` is of a failed check before it."""
    if over and unchecked(rec):
        return {"state": "unknown", "files": [], "reviewed_by": None, "error": NEVER_CHECKED, "earlier_error": None,
                "late": False, "late_files": []}
    if rec is None or rec.get("state") in (None, "clean"):
        return None
    reviews = rec.get("reviews") or []
    decides = None if rec["state"] == "tampered" else OWN  # the `why` of the changes the state comes from
    files, late_files = files_of([c for c in rec.get("changes") or [] if c["why"] in (None, OWN)])
    return {
        "state": rec["state"], "files": files,
        "reviewed_by": reviews[-1]["by"] if reviews and not open_changes(rec) else None, "error": rec.get("error"),
        "earlier_error": rec.get("earlier_error"),
        "late": any(c.get("late", False) for c in rec.get("changes") or [] if c["why"] == decides), "late_files": late_files,
    }
