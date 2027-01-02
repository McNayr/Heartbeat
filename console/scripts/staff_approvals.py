#!/usr/bin/env python3
"""Avery answers the approval prompts of staff jobs, by a written policy (CEO directive, 2027-01-01).

  staff_approvals.py ls [--json]                  every blocked staff job: who, what they want to run, the verdict
  staff_approvals.py decide <terminal> [--json]   apply the policy to one of them

A staff job is an open dispatch.py job with an `employee`, in a terminal that still carries that job's labels
(by=orchestrator). Any other terminal, the CEO's own sessions included, is refused before its screen is read.

Verdicts, from config/staff-approval-policy.json:
  deny      a CEO hard gate. Answers `deny`.
  allow     every part of the command is on the allow list, with listed options, inside the job's worktree, and within
            the limits of this script (READS, WRITES, AllowRules._limits), which the policy cannot widen. Answers `once`.
  escalate  everything else, and every doubt. Nothing is sent: it goes to Master Control, and the job stays blocked in
            the Console's "waiting for you" list.
Only `once` and `deny` are ever sent, through approve.py with --expect set to the whole panel that was judged. The
panel must still be that same panel when approve.py looks again, and the key must be tied to that prompt's status
stamp (can_pin). approve.py's hc client cannot do that yet, so until it can, `decide` sends nothing at all.

The command is read, never run. What a panel cannot show for certain is never allowed: a cut-off command, another
program's prompt (Claude Code's own dialogs), a panel that is not right above Hermes' input line, or a line break that
could hide a second command. A wrapped command is judged in every way it can be read, and the verdicts must agree.

Every `decide` leaves a line in approvals.jsonl in the company folder (company.py's company_dir()), refusals and
errors too, and one more before a key goes out. When that line cannot be written, nothing is sent.

Exit codes: 0 done (ls) or answered (decide) · 1 error · 2 usage · 3 left for Master Control · 4 nothing sent (not
waiting, or the prompt changed) · 5 refused (not a staff job) · 8 key sent, but the prompt still shows.
HC_BIN names the hc binary. Stdlib only. See docs/STAFF_APPROVALS.md.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import io
import itertools
import json
import os
import re
import sys
import time
import unicodedata
from pathlib import Path
from typing import Any, Callable, Iterator, TextIO
from urllib.parse import urlsplit


def _load(name: str) -> Any:
    """A sibling script as a module (they are stdlib-only programs, not a package)."""
    path = Path(__file__).resolve().with_name(f"{name}.py")
    spec = importlib.util.spec_from_file_location(f"heartbeat_staff_{name}", path)
    if spec is None or spec.loader is None:
        raise ImportError(f"cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


approve = _load("approve")
dispatch = _load("dispatch")
company = _load("company")

POLICY_PATH = Path(__file__).resolve().parents[1] / "config" / "staff-approval-policy.json"
LOG_NAME = "approvals.jsonl"
BY = "avery"
CHOICE_FOR = {"allow": "once", "deny": "deny"}  # the only two answers this script can give
PREVIEW = 120
MAX_READINGS = 256
MAX_DEPTH = 3
STATUS_CHARS = 200  # the Console shows this much of a status message (sources/herdr.py ACTIVITY_MAX_CHARS)

EXIT_OK, EXIT_ERROR, EXIT_USAGE, EXIT_ESCALATED, EXIT_NOT_SENT, EXIT_REFUSED, EXIT_UNCONFIRMED = 0, 1, 2, 3, 4, 5, 8
REASONS = {EXIT_ERROR: "error", EXIT_USAGE: "usage", EXIT_ESCALATED: "escalated", EXIT_NOT_SENT: "not_sent",
           EXIT_REFUSED: "refused", EXIT_UNCONFIRMED: "unconfirmed"}


class Problem(Exception):
    def __init__(self, code: int, message: str) -> None:
        super().__init__(message)
        self.code, self.message = code, message


class Verdict:
    def __init__(self, verdict: str, rule: str, reason: str) -> None:
        self.verdict, self.rule, self.reason = verdict, rule, reason


def escalate(rule: str, reason: str) -> Verdict:
    return Verdict("escalate", rule, hide(" ".join(reason.split())))  # the reason is logged and may quote the command


# --------------------------------------------------------------------------- the policy file

CHECKS = ("remote_url", "reset_hard", "delete_outside", "write_outside")


class Policy:
    """The checked policy. Anything malformed is an error: a broken policy answers nothing."""

    def __init__(self, doc: Any, path: Path) -> None:
        self.path = path
        try:
            if doc["version"] != 1:
                raise ValueError("version must be 1")
            self.allow_env = {str(n) for n in doc.get("allow_env", [])}
            self.never_touch = [re.compile(p) for p in doc.get("never_touch", [])]
            self.deny = [self._deny(r) for r in doc["deny"]]
            self.allow = [self._allow(r) for r in doc["allow"]]
        except (KeyError, TypeError, ValueError, AttributeError, re.error) as exc:
            raise Problem(EXIT_ERROR, f"the policy {path} is not usable ({type(exc).__name__}: {exc}); nothing is answered") from exc

    @staticmethod
    def _commands(rule: dict[str, Any]) -> list[list[str]]:
        commands = [c.split() for c in rule["commands"]]
        if not commands or not all(commands):
            raise ValueError(f"rule {rule['id']} has an empty command")
        return commands

    def _deny(self, rule: dict[str, Any]) -> dict[str, Any]:
        if not rule.get("commands") and not rule.get("paths"):
            raise ValueError(f"deny rule {rule['id']} names no commands or paths")
        if rule.get("check") not in (None, *CHECKS):
            raise ValueError(f"deny rule {rule['id']} has an unknown check {rule['check']!r}")
        return {"id": str(rule["id"]), "reason": str(rule["reason"]), "check": rule.get("check"),
                "commands": self._commands(rule) if rule.get("commands") else [],
                "args": re.compile(rule["args"]) if rule.get("args") else None,
                "paths": [str(p) for p in rule.get("paths", [])], "branches": set(rule.get("branches", []))}

    def _allow(self, rule: dict[str, Any]) -> dict[str, Any]:
        return {"id": str(rule["id"]), "reason": str(rule["reason"]), "commands": self._commands(rule),
                "options": [re.compile(p) for p in rule.get("options", [])], "text_options": set(rule.get("text_options", [])),
                "operands": rule.get("operands") != "none", "writes": rule.get("writes") is True}


def load_policy() -> Policy:
    try:
        doc = json.loads(POLICY_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise Problem(EXIT_ERROR, f"cannot read the policy {POLICY_PATH}: {exc}; nothing is answered") from exc
    return Policy(doc, POLICY_PATH)


# --------------------------------------------------------------------------- places


def home_dir() -> str:
    return os.path.realpath(os.path.expanduser("~"))


def is_inside(path: str | None, root: str | None) -> bool:
    return path is not None and root is not None and (path == root or path.startswith(root.rstrip("/") + "/"))


def expand(word: str) -> str | None:
    """`word` with ~ and $HOME filled in; None when it still depends on something the text does not show."""
    text = word.replace("${HOME}", home_dir()).replace("$HOME", home_dir())
    if text == "~" or text.startswith("~/"):
        text = home_dir() + text[1:]
    return None if text.startswith("~") or "$" in text or "`" in text else text


def resolve(base: str, word: str) -> str | None:
    """Where `word` points from `base`, links followed."""
    text = expand(word)
    return None if text is None else os.path.realpath(os.path.join(base, text))


def resolve_entry(base: str, word: str) -> str | None:
    """Like resolve, but a link itself (what rm deletes) is not followed."""
    text = expand(word)
    if text is None:
        return None
    path = os.path.join(base, text)
    head, tail = os.path.split(path)
    return os.path.realpath(path) if tail in ("", ".", "..") else os.path.join(os.path.realpath(head), tail)


def git_top(folder: str) -> str | None:
    return next((str(p) for p in (Path(folder), *Path(folder).parents) if (p / ".git").exists()), None)


def git_folder(top: str) -> Path:
    """The checkout's own git folder: .git itself, or what a worktree's .git file names."""
    git = Path(top) / ".git"
    return Path(top) / git.read_text(encoding="utf-8").strip().removeprefix("gitdir:").strip() if git.is_file() else git


def current_branch(folder: str) -> str | None:
    """The checked-out branch of the repository holding `folder`, from its HEAD file; None when unknown."""
    top = git_top(folder)
    if top is None:
        return None
    try:
        head = (git_folder(top) / "HEAD").read_text(encoding="utf-8").strip()
    except (OSError, UnicodeDecodeError):
        return None
    return head.removeprefix("ref: refs/heads/") if head.startswith("ref: refs/heads/") else None


SYSTEM_GIT_CONFIG = "/etc/gitconfig"
CONFIG_SECTION = re.compile(r'\[\s*([A-Za-z0-9.-]+)(?:\s+"(?:[^"\\]|\\.)*")?\s*\]')
CONFIG_KEY = re.compile(r"([A-Za-z][A-Za-z0-9-]*)\s*(?:=.*)?")
# All a repository may set. Many other settings name a program that git runs, and a new git version can add more.
REPOSITORY_KEYS = re.compile(
    r"core\.(?:repositoryformatversion|filemode|bare|logallrefupdates|ignorecase|precomposeunicode|symlinks|autocrlf|safecrlf|eol|abbrev|quotepath)"
    r"|remote\.(?:url|pushurl|fetch|push|tagopt|prune|gh-resolved)|user\.(?:name|email)|extensions\.(?:worktreeconfig|objectformat)"
    r"|branch\.(?:remote|pushremote|merge|rebase|description|autosetupmerge|autosetuprebase|sort|gh-merge-base|vscode-merge-base)"
    r"|push\.(?:default|autosetupremote|followtags)|pull\.(?:rebase|ff)|fetch\.(?:prune|prunetags|parallel)"
    r"|color\.(?:ui|branch|diff|status)|init\.defaultbranch|advice\.detachedhead")
# The user's own settings are outside the job's reach, but these make git run something for, or from, the worktree.
USER_KEYS_THAT_RUN = re.compile(r"core\.(?:hookspath|fsmonitor|worktree)|filter\..*|diff\.(?:external|command|textconv)|include(?:if)?\..*")


def config_keys(path: Path) -> list[str]:
    """The settings in a git config file as `section.key`, without the subsection. ValueError when a line is not clear."""
    try:
        text = path.read_bytes().decode("utf-8")  # read_text would turn a lone \r into a new line, which git does not
    except FileNotFoundError:
        return []
    if re.search(r"\r(?!\n)", text):
        raise ValueError(f"{path} has a carriage return inside a line")
    keys, section = [], ""
    for line in text.split("\n"):
        line = line.strip()
        head = CONFIG_SECTION.match(line)
        if head:
            section, line = head[1].partition(".")[0].lower(), line[head.end() :].strip()
        if not line or line[0] in "#;":
            continue
        key = CONFIG_KEY.fullmatch(line)
        if key is None or not section or line.endswith("\\"):
            raise ValueError(f"{path} has a line that is not clear")
        keys.append(f"{section}.{key[1].lower()}")
    return keys


def git_problem(job: Job) -> str | None:
    """Why git in this worktree could run a program nobody has looked at, or None. Read from files, without git."""
    try:
        own, shared = git_folder(job.root), job.repository
        if (own / (own / "commondir").read_text(encoding="utf-8").strip()).resolve() != shared.resolve():
            return "the worktree takes its git settings from another place"
        hooks = shared / "hooks"
        if hooks.exists() and any(not name.endswith(".sample") for name in os.listdir(hooks)):
            return "the repository has git hooks, which git would run"
        for path in (shared / "config", own / "config.worktree"):
            odd = next((k for k in config_keys(path) if not REPOSITORY_KEYS.fullmatch(k)), None)
            if odd:
                return f"the repository's git settings hold {odd[:40]}, which could run a program"
        settings = os.environ.get("XDG_CONFIG_HOME") or os.path.join(home_dir(), ".config")
        for path in (Path(SYSTEM_GIT_CONFIG), Path(home_dir(), ".gitconfig"), Path(settings, "git/config")):
            odd = next((k for k in config_keys(path) if USER_KEYS_THAT_RUN.fullmatch(k)), None)
            if odd:
                return f"the user's git settings hold {odd[:40]}, which could run a program"
    except (OSError, ValueError):
        return "the git settings cannot be read for certain"
    return None


class Job:
    """A staff job and the folder it may work in: the git worktree holding its cwd, else the cwd. `repository` is the
    .git folder of the repository when that folder is a worktree made by `git worktree add`, else None."""

    def __init__(self, meta: dict[str, Any]) -> None:
        self.meta = meta
        self.name, self.employee = str(meta["name"]), str(meta["employee"])
        self.read_only = meta.get("mode") == "ask"
        cwd = meta.get("cwd")
        self.cwd = os.path.realpath(cwd) if isinstance(cwd, str) and os.path.isabs(cwd) else "/"
        top = git_top(self.cwd)
        self.root = next((p for p in (top, self.cwd) if p is not None and not self._too_wide(p)), None)
        checkout = approve.trust.checkout_of(Path(self.cwd))
        linked = checkout is not None and checkout.linked and str(checkout.root) == self.root and not is_inside(str(checkout.git), self.root)
        self.repository = checkout.git if linked else None

    @staticmethod
    def _too_wide(path: str) -> bool:
        home = home_dir()
        return is_inside(home, path) or is_inside(path, os.path.join(home, ".hermes"))


# --------------------------------------------------------------------------- reading a shell command (never running it)


class Segment:
    """One simple command: its words with quotes removed, and its redirects as (operator, target)."""

    def __init__(self) -> None:
        self.words: list[str] = []
        self.redirects: list[tuple[str, str]] = []


class Parsed:
    """`doubts` holds every construct whose effect the text alone does not show; any doubt rules out allow."""

    def __init__(self) -> None:
        self.segments: list[Segment] = []
        self.doubts: list[str] = []
        self.nested: list[str] = []  # the text after "$(" or a backtick inside double quotes, for the deny rules


def parse(text: str) -> Parsed:
    parsed, seg = Parsed(), Segment()
    buf: list[str] = []
    in_word, redirect = False, None
    i, n = 0, len(text)

    def doubt(what: str) -> None:
        if what not in parsed.doubts:
            parsed.doubts.append(what)

    def end_word() -> None:
        nonlocal buf, in_word, redirect
        if in_word:
            word = "".join(buf)
            if redirect is not None:
                seg.redirects.append((redirect, word))
                redirect = None
            else:
                seg.words.append(word)
        buf, in_word = [], False

    def end_segment() -> None:
        nonlocal seg, redirect
        end_word()
        if redirect is not None:
            doubt("has a redirect without a target")
            redirect = None
        if seg.words or seg.redirects:
            parsed.segments.append(seg)
        seg = Segment()

    while i < n:
        c = text[i]
        if c == "'":
            close = text.find("'", i + 1)
            if close < 0:
                doubt("has an unclosed quote")
                close = n
            buf.append(text[i + 1 : close])
            in_word, i = True, close + 1
        elif c == '"':
            in_word, i = True, i + 1
            while i < n and text[i] != '"':
                if text[i] == "\\" and i + 1 < n and text[i + 1] in '$`"\\\n':
                    buf.append("" if text[i + 1] == "\n" else text[i + 1])
                    i += 2
                    continue
                if text[i] in "$`":
                    doubt("uses $ or backtick substitution")
                    if text[i] == "`" or text.startswith("$(", i):
                        parsed.nested.append(text[i + (1 if text[i] == "`" else 2) :])
                buf.append(text[i])
                i += 1
            if i >= n:
                doubt("has an unclosed quote")
            i += 1
        elif c == "\\":
            if i + 1 >= n:
                doubt("ends in a backslash")
            elif text[i + 1] != "\n":
                buf.append(text[i + 1])
                in_word = True
            i += 2
        elif c in " \t":
            end_word()
            i += 1
        elif c in "\n;|" or (c == "&" and not text.startswith("&>", i)):
            double = text[i : i + 2]
            if c == "&" and double != "&&":
                doubt("runs something in the background")
            end_segment()
            i += 2 if double in ("&&", "||", ";;", "|&") else 1
        elif c in "<>&":
            if in_word and "".join(buf).isdigit():
                buf, in_word = [], False  # a file descriptor number: 2>
            end_word()
            if redirect is not None:
                doubt("has a redirect without a target")
            op = next(o for o in ("&>>", "&>", "<<<", "<<", "<&", "<>", "<(", "<", ">>", ">&", ">|", ">(", ">") if text.startswith(o, i))
            if op in ("<(", ">("):
                doubt("uses process substitution")
                end_segment()
            else:
                redirect = op
            i += len(op)
        elif c in "()`":
            doubt("uses a subshell or substitution")
            end_segment()
            i += 1
        elif c == "#" and not in_word:
            doubt("has a comment")
            while i < n and text[i] != "\n":
                i += 1
        else:
            if c == "$":
                doubt("uses $ or backtick substitution")
            elif c in "*?[":
                doubt("uses a wildcard")
            elif c in "{}":
                doubt("uses braces")
            buf.append(c)
            in_word, i = True, i + 1
    end_segment()
    return parsed


ASSIGNMENT = re.compile(r"[A-Za-z_]\w*\+?=.*", re.DOTALL)
SHELL_WORDS = {"!", "{", "}", "if", "then", "else", "elif", "do", "while", "until", "time"}
SHELLS = {"bash", "sh", "zsh", "dash", "fish", "ksh"}
INTERPRETERS = SHELLS | {"python", "python3", "node"}
WRAPPERS = INTERPRETERS | {"env", "nohup", "time", "command", "builtin", "exec", "xargs", "nice", "ionice", "timeout", "setsid",
                           "stdbuf", "npx", "bunx", "uv", "uvx", "poetry", "run"}


def command_views(words: list[str]) -> Iterator[list[str]]:
    """The command, then the command inside each wrapper (env, xargs, timeout, python script.py …)."""
    words = list(words)
    while words and (ASSIGNMENT.fullmatch(words[0]) or words[0] in SHELL_WORDS):
        words.pop(0)
    while words:
        yield words
        program = os.path.basename(words[0])
        if program not in WRAPPERS:
            return
        words = words[1:]
        if program in INTERPRETERS and words and re.fullmatch(r"-[a-z]*[ce]", words[0]):
            return  # what follows is code, not a command (shells: DenyRules._inner reads it)
        while words and (words[0].startswith("-") or ASSIGNMENT.fullmatch(words[0]) or re.fullmatch(r"\d+[smhd]?", words[0])):
            words = words[1:]


def strip_git_options(words: list[str], base: str) -> tuple[list[str], str]:
    """`git -C DIR -c k=v commit …` as `git commit …` and the folder it works in."""
    rest = words[1:]
    while rest and rest[0].startswith("-"):
        if rest[0] in ("-C", "-c", "--git-dir", "--work-tree") and len(rest) > 1:
            if rest[0] in ("-C", "--work-tree"):
                base = resolve(base, rest[1]) or base
            rest = rest[2:]
        else:
            rest = rest[1:]
    return ["git", *rest], base


# --------------------------------------------------------------------------- deny

LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}
BARE_HOST = re.compile(r"[\w-]+(\.[\w-]+)+(:\d+)?([/?].*)?")
SAFE_DEVICES = {"/dev/null", "/dev/stdout", "/dev/stderr"}
LAST_IS_TARGET = {"cp", "install", "ln"}


def _operands(words: list[str]) -> list[str]:
    return [w for w in words[1:] if w and not w.startswith("-")]


def _remote_url(words: list[str]) -> bool:
    for before, word in zip(words, words[1:]):
        url = re.search(r"\w+://.*", word)
        if url is not None:
            try:
                host = urlsplit(url.group()).hostname
            except ValueError:
                return True
            if host not in LOCAL_HOSTS:
                return True
        elif not word.startswith("-") and not before.startswith("-") and BARE_HOST.fullmatch(word):
            if re.split(r"[:/?]", word)[0] not in LOCAL_HOSTS:
                return True
    return False


def _written(words: list[str]) -> list[str]:
    """The operands a file-writing command writes to."""
    program, operands = os.path.basename(words[0]), _operands(words)
    if program == "dd":
        return [w[3:] for w in words if w.startswith("of=")]
    if program == "sed":
        in_place = any(re.match(r"-[a-zA-Z]*i|--in-place", w) for w in words[1:])
        return operands[1:] if in_place else []
    if program in LAST_IS_TARGET:
        for i, w in enumerate(words):
            if w == "-t" and i + 1 < len(words):
                return [words[i + 1]]
            if w.startswith("--target-directory="):
                return [w.partition("=")[2]]
        return operands[-1:] if len(operands) > 1 else []
    return operands


class DenyRules:
    def __init__(self, policy: Policy, job: Job) -> None:
        self.policy, self.job = policy, job

    def find(self, text: str, base: str, depth: int = 0) -> dict[str, Any] | None:
        """The first hard gate the command touches, looking inside substitutions and `bash -c` strings too."""
        if depth > MAX_DEPTH:
            return None
        parsed = parse(text)
        for seg in parsed.segments:
            hit = self._segment(seg, base, depth)
            if hit is not None:
                return hit
            if seg.words[:1] == ["cd"] and len(seg.words) == 2:
                base = resolve(base, seg.words[1]) or base
        for inner in parsed.nested:
            hit = self.find(inner, base, depth + 1)
            if hit is not None:
                return hit
        return None

    def _segment(self, seg: Segment, base: str, depth: int) -> dict[str, Any] | None:
        for view in command_views(seg.words):
            words, where = view, base
            if os.path.basename(view[0]) == "git":
                words, where = strip_git_options(view, base)
            plain = [os.path.basename(words[0]), *_operands(words)]
            for rule in self.policy.deny:
                if any(plain[: len(c)] == c for c in rule["commands"]) and self._applies(rule, words, where):
                    return rule
            inner = self._inner(view)
            hit = self.find(inner, base, depth + 1) if inner else None
            if hit is not None:
                return hit
        for op, target in seg.redirects:
            if ">" in op and not (op == ">&" and re.fullmatch(r"\d+|-", target)) and self._outside(resolve(base, target)):
                rule = next((r for r in self.policy.deny if r["check"] == "write_outside"), None)
                if rule is not None:
                    return rule
        words = self._without_message(seg.words) + [t for _op, t in seg.redirects]
        return next((r for r in self.policy.deny if r["paths"] and any(self._touches(r["paths"], w, base) for w in words)), None)

    @staticmethod
    def _inner(words: list[str]) -> str | None:
        program = os.path.basename(words[0])
        if program == "eval":
            return " ".join(words[1:])
        if program in SHELLS:
            return next((words[i + 1] for i, w in enumerate(words[:-1]) if re.fullmatch(r"-[a-z]*c", w)), None)
        return None

    @staticmethod
    def _without_message(words: list[str]) -> list[str]:
        """A commit message is text: naming a path in it touches nothing."""
        if words[:1] != ["git"] or "commit" not in words:
            return words
        return [w for before, w in zip(["", *words], words) if before not in ("-m", "-am", "--message") and not w.startswith("--message=")]

    @staticmethod
    def _touches(paths: list[str], word: str, base: str) -> bool:
        pieces = [p for p in {word, *re.split(r"[=:,]", word)} if "/" in p or p.startswith(("~", ".", "$"))]  # path-like words
        for path in paths:
            full = os.path.realpath(home_dir() + path[1:])
            if any(is_inside(resolve(base, piece), full) for piece in pieces):
                return True
            homes = rf"(?:~|\$HOME|\$\{{HOME\}}|{re.escape(home_dir())}|/home/[^/\s'\"]+)"
            if re.search(homes + re.escape(path[1:]) + r"(?![\w-])", word):
                return True  # inside a longer text, such as python -c "open('…')"
        return False

    def _outside(self, path: str | None) -> bool:
        return path is not None and path not in SAFE_DEVICES and not is_inside(path, self.job.root)

    def _applies(self, rule: dict[str, Any], words: list[str], base: str) -> bool:
        check = rule["check"]
        if rule["args"] is not None and not any(rule["args"].fullmatch(w) for w in words[1:]):
            return False
        if check == "remote_url":
            return _remote_url(words)
        if check == "reset_hard":
            branch = current_branch(base)
            return "--hard" in words and (branch is None or branch in rule["branches"])
        if check == "delete_outside":
            found = [resolve_entry(base, w) for w in _operands(words)]
            return any(p is not None and (p == self.job.root or self._outside(p)) for p in found)
        if check == "write_outside":
            if words[0] == "git":
                return self._outside(base)
            # the target as typed for devices (/dev/stdout is a link), else resolved
            return any(w not in SAFE_DEVICES and self._outside(resolve(base, w)) for w in _written(words))
        return True


# --------------------------------------------------------------------------- allow


class NotAllowed(Exception):
    pass


# The limits of this script. The policy can allow less than this, never more: tests, builds, linters and make run code
# that the job can write, and there is no sandbox to run it in.
READS = {"git status", "git diff", "git log", "git show", "cat", "ls", "wc", "pwd", "stat", "echo", "head", "tail", "grep", "rg", "sort", "diff", "find"}
WRITES = {"git add", "git commit"}
MAIN_BRANCHES = {"main", "master"}
SUMMARIES = {"--stat", "--name-only", "--name-status", "--numstat", "--shortstat"}  # git output without file contents
MAX_ENTRIES = 200_000  # files and folders looked at in one worktree
# Files that may hold secrets, besides the policy's never_touch. A folder with such a name counts as well.
PROTECTED = re.compile(
    r"\.envrc|.*\.env|secrets?(?:\..*)?|.*service[-_]?account.*\.json|.*credentials.*\.json|\.git-credentials|\.pgpass|\.htpasswd"
    r"|tokens?\.json|.*\.(?:kdbx|jks|keystore|ppk|gpg|asc)|\.(?:ssh|aws|gnupg|docker|kube)", re.IGNORECASE)


def prints_history(verb: str, rest: list[str]) -> bool:
    """Whether `git <verb>` can print what files hold outside the worktree: in a commit, or in the index. A secret file
    deleted since, or on another branch, is not in the worktree, so looking through the worktree does not find it."""
    if verb == "show":
        return True  # `git log --stat` shows a commit without its contents
    patch = any(re.fullmatch(r"-p|-U\d+|--check", w) for w in rest)
    if verb == "log":
        return patch or "--all" in rest
    before = rest[: rest.index("--")] if "--" in rest else rest  # after "--" come paths, also when they look like options
    return verb == "diff" and (patch or "-n" in before or SUMMARIES.isdisjoint(before))  # -n takes the next word, be it "--" or --stat


class AllowRules:
    def __init__(self, policy: Policy, job: Job, agent_cwd: str) -> None:
        self.policy, self.job = policy, job
        self.starts = list(dict.fromkeys([job.cwd, agent_cwd]))
        self._seen: tuple[bool, str | None] | None = None

    def check(self, text: str) -> list[dict[str, Any]]:
        """The allow rules covering every part of the command; NotAllowed (with why) when one part is not covered."""
        parsed = parse(text)
        if parsed.doubts:
            raise NotAllowed(f"the command {parsed.doubts[0]}")
        if not parsed.segments:
            raise NotAllowed("there is no command to check")
        bases, rules = self.starts, []  # a cd may fail, so paths must stay inside from every folder it could be in
        for seg in parsed.segments:
            for op, target in seg.redirects:
                to_fd = op in (">&", "<&") and re.fullmatch(r"\d+|-", target)
                if not to_fd and not (">" in op and target == "/dev/null"):
                    raise NotAllowed("the command redirects to or from a file")
            if seg.words[:1] == ["cd"]:
                if len(seg.words) != 2 or seg.words[1].startswith("-"):
                    raise NotAllowed("the command changes folder in a way that is not clear")
                if ".." in seg.words[1].split("/"):  # a shell drops "link/.." from the text; _path follows the link first
                    raise NotAllowed("the command changes folder with .., which a shell and this script read differently after a link")
                moved = [self._path(b, seg.words[1]) for b in bases]
                bases = list(dict.fromkeys(bases + moved))
            else:
                rules.append(self._segment(seg.words, bases))
        if not rules:
            raise NotAllowed("the command only changes folder")
        return rules

    def _path(self, base: str, word: str) -> str:
        path = resolve(base, word)
        if path is None or not is_inside(path, self.job.root):
            raise NotAllowed(f"{word[:60]} is outside the job's worktree")
        return path

    def _check_word(self, word: str, bases: list[str]) -> None:
        """Every path a word could name (also after = : ,) stays inside, and is not a secrets file."""
        for piece in {word, *re.split(r"[=:,]", word)} - {""}:
            names = {os.path.basename(piece.rstrip("/"))}
            for base in bases:  # the names on the way to the file it really is, links followed
                names.update(os.path.relpath(self._path(base, piece), self.job.root).split("/"))
            if ".git" in names or any(map(self._protected, names)):
                raise NotAllowed(f"{piece[:60]} may hold secrets")

    def _protected(self, name: str) -> bool:
        return PROTECTED.fullmatch(name) is not None or any(p.fullmatch(name) for p in self.policy.never_touch)

    def _look_through(self) -> tuple[bool, str | None]:
        """(whether another git repository sits in the worktree, the name of a file in it that may hold secrets)."""
        if self._seen is None:
            def unreadable(exc: OSError) -> None:
                raise NotAllowed("a part of the worktree cannot be read")

            nested, secret, count = False, None, 0
            for folder, folders, files in os.walk(self.job.root, onerror=unreadable):
                count += len(folders) + len(files)
                if count > MAX_ENTRIES:
                    raise NotAllowed("the worktree is too big to look through")
                for name in (*folders, *files):
                    if name == ".git":
                        nested = nested or folder != self.job.root
                    elif secret is None and self._protected(name):
                        secret = name
                folders[:] = [f for f in folders if f != ".git"]
            self._seen = nested, secret
        return self._seen

    def _limits(self, command: str, rest: list[str], bases: list[str]) -> None:
        """What holds whatever the policy says."""
        program, _, verb = command.partition(" ")
        if command in WRITES and self.job.read_only:
            raise NotAllowed("the job is read-only and the command can write")
        if program == "git":
            if any(git_top(b) != self.job.root for b in bases):
                raise NotAllowed("git would work in another repository inside the worktree")
            problem = git_problem(self.job)
            if problem:
                raise NotAllowed(problem)
            if self._look_through()[0]:
                raise NotAllowed("the worktree holds another git repository, and git may follow its settings")
            if prints_history(verb, rest):
                raise NotAllowed("the command can print files from git history or the index, and nobody has checked those for secrets")
        if command == "diff" and (any(re.match(r"-[a-zA-Z]*r", w) for w in rest)
                                  or any(os.path.isdir(self._path(b, w)) for w in rest if not w.startswith("-") for b in bases)):
            raise NotAllowed("diff on a folder follows the links in it, also out of the worktree")
        if command == "git commit":
            if not {"-m", "-am", "--message"} & set(rest):
                raise NotAllowed("git commit without a message opens an editor")
            branch = current_branch(self.job.root)
            if branch is None or branch in MAIN_BRANCHES:
                raise NotAllowed(f"the commit would go to {branch or 'an unknown branch'}")
        reads_all = (program == "git" and verb != "status") or program in ("rg", "diff")
        if reads_all or program == "grep" and any(re.match(r"-[a-zA-Z]*r", w) for w in rest):
            secret = self._look_through()[1]
            if secret:
                raise NotAllowed(f"the command reaches files it does not name, and {secret[:60]} may hold secrets")

    def _segment(self, words: list[str], bases: list[str]) -> dict[str, Any]:
        words = list(words)
        while words and ASSIGNMENT.fullmatch(words[0]):
            name = words.pop(0).partition("=")[0]
            if name not in self.policy.allow_env:
                raise NotAllowed(f"the command sets {name[:40]}")
        if not words:
            raise NotAllowed("the command only sets variables")
        if words[0] == "git":
            words, bases = self._git(words, bases)
        if "/" in words[0]:  # a file's name does not say what it is: ./black can be a link to ssh, or any script
            raise NotAllowed(f"{words[0][:60]} is a program given by its path, and its name does not say what it runs")
        why = None
        for rule in self.policy.allow:
            for command in rule["commands"]:
                if words[: len(command)] != command:
                    continue
                name, rest = " ".join(command), words[len(command) :]
                if name not in READS | WRITES:
                    raise NotAllowed(f"{name[:60]} can run code that the job wrote, and there is no sandbox for it")
                try:
                    self._arguments(rule, rest, bases)
                    self._limits(name, rest, bases)
                    return rule
                except NotAllowed as exc:
                    why = why or str(exc)
        raise NotAllowed(why or f"{' '.join(words[:2])[:60]} is not on the allow list")

    def _git(self, words: list[str], bases: list[str]) -> tuple[list[str], list[str]]:
        rest = words[1:]
        while rest and rest[0] in ("-C", "--no-pager"):
            if rest[0] == "-C":
                if len(rest) < 2:
                    raise NotAllowed("git -C names no folder")
                bases = [self._path(b, rest[1]) for b in bases]
                rest = rest[2:]
            else:
                rest = rest[1:]
        return ["git", *rest], bases

    def _arguments(self, rule: dict[str, Any], rest: list[str], bases: list[str]) -> None:
        if rule["writes"] and self.job.read_only:
            raise NotAllowed("the job is read-only and the command can write")
        i = 0
        while i < len(rest):
            word = rest[i]
            if word in rule["text_options"] and "--" not in rest[:i]:  # after "--" it is a file name, and so is the next word
                if i + 1 >= len(rest):
                    raise NotAllowed(f"{word} has no value")
                i += 2
                continue
            if word.startswith("-") and word != "-":  # also after "--": npm hands those options on
                if not any(p.fullmatch(word) for p in rule["options"]):
                    raise NotAllowed(f"the option {word[:60]} is not on the allow list")
                if "=" in word:
                    self._check_word(word.partition("=")[2], bases)
            elif not rule["operands"]:
                raise NotAllowed(f"{word[:60]} is not on the allow list")
            else:
                self._check_word(word, bases)
            i += 1


# --------------------------------------------------------------------------- the prompt and its verdict


HINT_ROW = re.compile(r"↑/↓ to select\b.*|─+")  # what Hermes paints between its panel and its input line
INPUT_ROW = re.compile(r"⚠\ufe0f?\s*❯")
ROWS_BELOW_INPUT = 3


def _squash(text: str) -> str:
    return "".join(text.split())


class Prompt:
    """One approval panel as it was judged. `stamp` is hc's status_ms from before the screen was read."""

    def __init__(self, panel: Any, screen: str, msg: Any, stamp: Any) -> None:
        self.rows: list[str] = panel.rows
        self.command: str = panel.command
        self.msg = msg if isinstance(msg, str) else None
        self.stamp = stamp
        lines = screen.splitlines()
        title = next(i for i in range(len(lines) - 1, -1, -1) if approve.TITLE_MARK in (approve._row_content(lines[i]) or ""))
        # the real title sits right under the box's top border; a command that prints the title text does not
        self.whole = title > 0 and lines[title - 1].strip().startswith("╭")
        self.live = self._above_input(lines[title:])
        self.cut = any(r.startswith("… (") for r in panel.rows) or "…" in self.command or self.command.rstrip().endswith("...")
        last = max(i for i, r in enumerate(panel.rows) if approve.CHOICE_ROW.match(r))
        self.description = " ".join(r for r in panel.rows[last + 1 :] if r) or None
        # hc's message is "<description>: <command>", all of it; anything else there means the screen and hc are not in step
        self.in_step = self.msg is not None and _squash(self.msg) == _squash(f"{self.description or ''}:{self.command}")

    @staticmethod
    def _above_input(lines: list[str]) -> bool:
        """Whether the panel is the last thing above Hermes' own input line; a panel drawn in some output is not."""
        bottom = next(i for i, line in enumerate(lines) if line.strip().startswith("╰"))
        below = [line.strip() for line in lines[bottom + 1 :] if line.strip()]
        at = next((i for i, row in enumerate(below) if INPUT_ROW.fullmatch(row)), None)
        return at is not None and all(HINT_ROW.fullmatch(row) for row in below[:at]) and len(below) - at - 1 <= ROWS_BELOW_INPUT


def _gaps(rows: list[str], msg: str | None) -> list[tuple[str, ...]]:
    """What each row break can stand for. The panel wraps a command and shows real line breaks the same way; the
    status message ("<description>: <command>") settles a wrap inside a word, but may show a line break as a space."""
    unknown = [("", " ", "\n")] * (len(rows) - 1)
    lengths = [len("".join(r.split())) for r in rows]
    if msg is None or not "".join(msg.split()).endswith("".join("".join(rows).split())):
        return unknown
    marks = [i for i, c in enumerate(msg) if not c.isspace()][-sum(lengths) :]
    gaps: list[tuple[str, ...]] = []
    at = 0
    for length in lengths[:-1]:
        at += length
        between = msg[marks[at - 1] + 1 : marks[at]]
        gaps.append(("\n",) if "\n" in between else (" ", "\n") if between else ("",))
    return gaps


def readings(command: str, msg: str | None) -> list[str] | None:
    """Every text the panel's command rows can stand for; None when there are too many to check."""
    rows = command.split("\n")
    gaps = _gaps(rows, msg)
    total = 1
    for gap in gaps:
        total *= len(gap)
    if total > MAX_READINGS:
        return None
    return [rows[0] + "".join(g + r for g, r in zip(combo, rows[1:])) for combo in itertools.product(*gaps)]


def _odd_characters(text: str) -> bool:
    return any((c.isspace() and c not in " \n") or (c != "\n" and unicodedata.category(c).startswith("C")) for c in text)


def judge(prompt: Prompt, job: Job, policy: Policy, agent_cwd: Any) -> Verdict:
    """First whether this is the live prompt (a deny is a key press too), then the deny rules, then the doubts that rule
    out allow, then the allow list; else Master Control gets it."""
    if not prompt.whole:
        return escalate("unclear", "the top of the approval panel is not on the screen")
    if not prompt.live:
        return escalate("unclear", "the panel is not right above Hermes' input line, so it may not be the live prompt")
    if prompt.msg is None or not prompt.msg.strip():
        return escalate("unclear", "hc reports no message, so the panel may be an old one")
    if not prompt.in_step:
        return escalate("unclear", "the panel does not show the command that hc reports")
    texts = readings(prompt.command, prompt.msg)
    hits = [DenyRules(policy, job).find(t, job.cwd) for t in texts or []]
    if hits and all(hits):
        return Verdict("deny", hits[0]["id"], hits[0]["reason"])  # type: ignore[index]
    if any(hits):
        return escalate("unclear", "a line break on the panel may hide a command on the CEO's hard gates")
    if not prompt.command.strip():
        return escalate("unclear", "the panel shows no command")
    if prompt.cut:
        return escalate("cut-off", "the panel does not show the whole command")
    if texts is None:
        return escalate("unclear", "the command spans too many lines to check")
    if _odd_characters(prompt.command):
        return escalate("unclear", "the command has invisible or unusual characters")
    if job.root is None:
        return escalate("job-folder", "the job's folder is the home folder, above it, or in ~/.hermes")
    if job.repository is None:
        return escalate("job-folder", "the job's folder is not a worktree made by git worktree add")
    if is_inside(os.path.realpath(policy.path), job.root):
        return escalate("policy-in-reach", "the job's worktree holds the policy in use, so the job could change it")
    if not isinstance(agent_cwd, str) or not os.path.isabs(agent_cwd):
        return escalate("outside", "hc does not say which folder the agent is working in")
    if not is_inside(os.path.realpath(agent_cwd), job.root):
        return escalate("outside", "the agent is working outside the job's worktree")
    try:
        rules_now = AllowRules(policy, job, os.path.realpath(agent_cwd))
        found = [rules_now.check(t) for t in texts]
    except NotAllowed as exc:
        return escalate("unknown", str(exc))
    rules = list({r["id"]: r for r in found[0]}.values())
    return Verdict("allow", "+".join(r["id"] for r in rules), "; ".join(dict.fromkeys(r["reason"] for r in rules)))


# --------------------------------------------------------------------------- staff terminals


def staff_job(facts: dict[str, Any]) -> Job | None:
    """The open staff job this terminal belongs to, or None (the CEO's sessions, other jobs, reused addresses)."""
    for _folder, meta in dispatch.all_jobs(dispatch.jobs_root()):
        employee = meta.get("employee")
        if (isinstance(employee, str) and employee and not meta.get("closed_at") and meta.get("address")
                and meta["address"] == facts.get("address") and dispatch.is_ours(meta, facts)):
            return Job(meta)
    return None


def is_blocked(facts: dict[str, Any]) -> bool:
    return facts.get("state") != "finished" and approve._status(facts)[0] == "blocked"


def look(terminal: str, facts: dict[str, Any], job: Job, policy: Policy, hc: Any) -> tuple[dict[str, Any], Prompt | None]:
    """One blocked staff terminal: the row `ls` shows and `decide` acts on, and the panel it was read from."""
    _state, kind, msg, stamp = approve._status(facts)
    raw = facts.get("status")
    app = raw.get("app") if isinstance(raw, dict) else None
    prompt = None
    if app != "hermes" or job.meta.get("runtime") not in dispatch.SESSION_ONLY:  # the runtimes that are Hermes profiles
        verdict = escalate("not-hermes", "the prompt is not known to be Hermes' own, and a key means something else in another program")
    elif kind != "permission":
        verdict = escalate("not-an-approval", f"the job waits on a {str(kind or 'nameless').strip()[:20]} prompt, not an approval")
    else:
        screen = hc.read(terminal)
        panel = approve.parse_panel(screen)
        if panel is None:
            verdict = escalate("no-panel", "no Hermes approval panel on the screen (Claude Code's own prompts cannot be answered here)")
        else:
            prompt = Prompt(panel, screen, msg, stamp)
            foreground = facts.get("foreground")
            verdict = judge(prompt, job, policy, foreground.get("cwd") if isinstance(foreground, dict) else None)
            if verdict.verdict in CHOICE_FOR and not can_pin(hc, prompt):  # here, so that `ls` never shows an ALLOW that `decide` holds
                verdict = escalate("no-safe-key", f"the policy says {verdict.verdict} ({verdict.rule}), but hc cannot yet press a key for this prompt only")
    shown = msg if isinstance(msg, str) and msg.strip() else None
    row = {"terminal": facts.get("address"), "job": job.name, "employee": job.employee,
           "description": shown_part((prompt.description if prompt else None) or shown),
           "command": shown_part(prompt.command) if prompt else None,
           "verdict": verdict.verdict, "rule": verdict.rule, "reason": verdict.reason,
           "prompt_sha256": sha256(shown.strip()[:STATUS_CHARS]) if shown else None}
    return row, prompt


# --------------------------------------------------------------------------- answering


class PinnedHc:
    """approve.py's hc client, tied to the prompt that was judged. --expect matches a part of the panel, so on its own
    it would accept "evil; git status" for "git status"; here the whole panel must be the same one. The key goes out with
    the stamp of the judged prompt, and hc must drop it when that stamp is no longer the newest (`can_pin`)."""

    def __init__(self, hc: Any, job: Job, prompt: Prompt) -> None:
        self.hc, self.job, self.prompt = hc, job, prompt
        self.sent = False  # True from the moment a key may have gone out

    def get(self, terminal: str) -> Any:
        facts = self.hc.get(terminal)
        if isinstance(facts, dict) and not self.sent:
            if not dispatch.is_ours(self.job.meta, facts):
                raise approve.Refusal(approve.EXIT_NOT_WAITING, f"{terminal} is no longer {self.job.name}'s terminal; nothing was sent")
            if facts.get("status_ms") != self.prompt.stamp:
                raise approve.Refusal(approve.EXIT_NOT_WAITING, f"{terminal} has a newer status than the prompt that was judged; nothing was sent")
        return facts

    def read(self, terminal: str) -> str:
        screen = self.hc.read(terminal)
        panel = approve.parse_panel(screen)
        if panel is not None and panel.rows != self.prompt.rows:
            raise approve.Refusal(approve.EXIT_EXPECT_MISMATCH, f"the approval on {terminal} changed after it was judged; nothing was sent")
        return screen

    def keys(self, terminal: str, *keys: str) -> Any:
        self.sent = True
        try:
            return self.hc.keys_if(terminal, self.prompt.stamp, *keys)
        except approve.HcError as exc:
            if exc.kind != "status_mismatch":
                raise
            self.sent = False
            raise approve.Refusal(approve.EXIT_NOT_WAITING, f"{terminal}'s prompt changed before the key went out; nothing was sent") from exc


def can_pin(hc: Any, prompt: Prompt) -> bool:
    """Whether a key can be tied to this prompt: `keys_if(terminal, status_ms, *keys)` presses only when the terminal's
    status stamp is still status_ms after hc's wait for typing to stop, and else raises HcError("status_mismatch").
    Without it a new prompt can take the key, and the number that denies this one may approve that one."""
    return callable(getattr(hc, "keys_if", None)) and isinstance(prompt.stamp, int)


def send(terminal: str, choice: str, job: Any, prompt: Any, hc: Any, sleep: Callable[[float], None],
         clock: Callable[[], float]) -> tuple[int, dict[str, Any], bool]:
    """approve.py's answer: (its exit code, its result object, whether a key may have gone out). Only `once` and `deny`
    exist here."""
    if choice not in CHOICE_FOR.values():
        raise ValueError(f"staff approvals are answered once or deny, never {choice!r}")
    out, pinned = io.StringIO(), PinnedHc(hc, job, prompt)
    argv = [terminal, choice, "--expect=" + "\n".join(prompt.rows), "--json"]
    code = approve.main(argv, hc=pinned, sleep=sleep, clock=clock, out=out, err=io.StringIO())
    return code, json.loads(out.getvalue()), pinned.sent


# --------------------------------------------------------------------------- the log

def sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8", "replace")).hexdigest()


# The rules for what looks like a secret are trust.py's: the log of answers hides by them too.
redact, hide, shown_part = approve.trust.redact, approve.trust.hide, approve.trust.shown_part


def preview(command: str | None) -> str | None:
    if command is None:
        return None
    text = " ".join((shown_part(command) or "").split())
    return text[: PREVIEW - 1] + "…" if len(text) > PREVIEW else text


def open_log() -> TextIO:
    """The company's approvals log, opened before any key goes out: no decision without a place to record it."""
    path = company.company_dir() / LOG_NAME
    try:
        return os.fdopen(os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW, 0o600), "a", encoding="utf-8")
    except OSError as exc:
        raise Problem(EXIT_ERROR, f"cannot open the log {path} ({exc.strerror or exc}); nothing was sent") from exc


def log_event(event: str, row: dict[str, Any], command: str | None) -> dict[str, Any]:
    """`intent`: written before a key goes out (sent: null). `result`: what came of it, or a decision without a key."""
    return {"at": company.now_iso(), "event": event, "job": row["job"], "employee": row["employee"], "terminal": row["terminal"],
            "command_sha256": sha256(command) if command is not None else None, "preview": preview(command),
            "verdict": row["verdict"], "rule": row["rule"], "reason": row["reason"], "sent": row["sent"], "answer": row["answer"],
            "prompt_sha256": row["prompt_sha256"], "by": BY}


def write_line(log: TextIO, line: dict[str, Any]) -> None:
    """On the disk when this returns, so a crash right after it loses nothing."""
    log.write(json.dumps(line, ensure_ascii=False) + "\n")
    log.flush()
    os.fsync(log.fileno())


def log_failure(terminal: str, code: int, message: str) -> str:
    """The line of a `decide` that reached no verdict; returns the message, with a note when it could not be logged.
    `job` stays null: Office and Today read a job's newest line as its last decision, and this is none."""
    row = {"job": None, "employee": None, "terminal": hide(terminal)[:64], "verdict": REASONS[code], "rule": REASONS[code],
           "reason": hide(" ".join(message.split())), "sent": False, "answer": None, "prompt_sha256": None}
    try:
        with open_log() as log:
            write_line(log, log_event("failure", row, None))
    except (Problem, OSError):
        return f"{message} (this could not be logged)"
    return message


# --------------------------------------------------------------------------- commands


def cmd_ls(hc: Any, result: dict[str, Any]) -> tuple[int, list[str]]:
    policy, rows, errors = load_policy(), [], []
    result.update(approvals=rows, errors=errors)
    for _folder, meta in dispatch.all_jobs(dispatch.jobs_root()):
        if not meta.get("employee") or meta.get("closed_at") or not meta.get("address"):
            continue
        address = str(meta["address"])
        try:
            facts = hc.get(address)
            job = staff_job(facts) if isinstance(facts, dict) else None
            if job is None or job.name != meta["name"] or not is_blocked(facts):
                continue
            rows.append(look(address, facts, job, policy, hc)[0])
        except approve.HcError as exc:
            if exc.kind != "not_found":
                errors.append(hide(f"{meta['name']}: {exc.message}"))
    lines = [f"{r['terminal']}  {r['job']}  {r['employee']}  {r['verdict'].upper()} ({r['rule']}: {r['reason']})\n"
             f"    {r['description'] or 'no description'}: {' '.join((r['command'] or 'no command shown').split())}" for r in rows]
    lines += [f"could not check {e}" for e in errors]
    return (EXIT_ERROR if errors else EXIT_OK), lines or ["No staff job is waiting for an approval."]


def cmd_decide(terminal: str, hc: Any, sleep: Callable[[float], None], clock: Callable[[], float], result: dict[str, Any]) -> tuple[int, list[str]]:
    policy = load_policy()
    try:
        facts = hc.get(terminal)
    except approve.HcError as exc:
        if exc.kind == "not_found":
            raise Problem(EXIT_NOT_SENT, exc.message) from exc
        raise
    job = staff_job(facts) if isinstance(facts, dict) else None
    if job is None:
        raise Problem(EXIT_REFUSED, f"{terminal} is not an open staff job's terminal; its prompts are not Avery's to answer")
    if not is_blocked(facts):
        raise Problem(EXIT_NOT_SENT, f"{terminal} ({job.name}) is not waiting for an approval")
    address = str(facts["address"])
    row, prompt = look(address, facts, job, policy, hc)
    command = prompt.command if prompt is not None else None
    row.update(sent=False, answer=None)
    result.update(row)
    code = EXIT_ESCALATED
    with open_log() as log:
        try:
            if row["verdict"] in CHOICE_FOR:
                write_line(log, log_event("intent", {**row, "sent": None}, command))
                sent, answer, pressed = send(address, CHOICE_FOR[row["verdict"]], job, prompt, hc, sleep, clock)
                row.update(sent=pressed, answer="answered" if sent == approve.EXIT_OK else answer["reason"])
                code = EXIT_OK if sent == approve.EXIT_OK else EXIT_UNCONFIRMED if pressed else EXIT_NOT_SENT
                result["error"] = hide(answer["error"]) if answer["error"] else None
            result.update(row)
            write_line(log, log_event("result", row, command))
        except OSError as exc:
            raise Problem(EXIT_ERROR, f"{job.name}: {row['verdict']} (sent: {row['sent']}), but the log could not be written: {exc}") from exc
    did = {EXIT_OK: f"answered {CHOICE_FOR.get(row['verdict'])}", EXIT_ESCALATED: "left for Master Control",
           EXIT_UNCONFIRMED: f"key sent, not confirmed: {result['error']}"}.get(code, f"nothing sent: {result['error']}")
    return code, [f"{address} {job.name} ({job.employee}): {row['verdict']} ({row['rule']}: {row['reason']}); {did}"]


class _Parser(argparse.ArgumentParser):
    def error(self, message: str):  # type: ignore[override]
        raise Problem(EXIT_USAGE, message)


def _parse(argv: list[str]) -> argparse.Namespace:
    parser = _Parser(prog="staff_approvals.py", description="Answer staff jobs' approval prompts by policy.")
    sub = parser.add_subparsers(dest="command", parser_class=_Parser, required=True)
    sub.add_parser("ls", help="blocked staff jobs and their verdicts").add_argument("--json", action="store_true")
    decide = sub.add_parser("decide", help="apply the policy to one blocked staff job")
    decide.add_argument("terminal")
    decide.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    if args.command == "decide" and not approve.TERMINAL_RE.match(args.terminal):
        raise Problem(EXIT_USAGE, f"not an hc terminal id: {args.terminal!r}")
    return args


def main(argv: list[str] | None = None, hc: Any = None, sleep: Callable[[float], None] = time.sleep,
         clock: Callable[[], float] = time.monotonic, out: TextIO = sys.stdout, err: TextIO = sys.stderr) -> int:
    raw = list(sys.argv[1:] if argv is None else argv)
    result: dict[str, Any] = {"ok": False, "error": None}
    lines: list[str] = []
    try:
        args = _parse(raw)
        hc = hc or approve.Hc()
        code, lines = cmd_ls(hc, result) if args.command == "ls" else cmd_decide(args.terminal, hc, sleep, clock, result)
    except Problem as exc:
        code, result["error"] = exc.code, exc.message
        result.setdefault("reason", REASONS.get(code))
    except approve.HcError as exc:
        code, result["error"] = EXIT_ERROR, f"hc failed: {exc.message}"
    except Exception as exc:  # noqa: BLE001 - an answer, never a traceback, for the orchestrator
        code, result["error"] = EXIT_ERROR, f"unexpected {type(exc).__name__}: {exc}; check the pane"
    if result["error"]:
        result["error"] = hide(result["error"])
        if raw[:1] == ["decide"] and "verdict" not in result:  # with a verdict, cmd_decide has logged it or said it could not
            result["error"] = log_failure(next((a for a in raw[1:] if not a.startswith("-")), ""), code, result["error"])
    result["ok"] = code == EXIT_OK
    result["outcome"] = "ok" if code == EXIT_OK else REASONS.get(code)
    if "--json" in raw:
        print(json.dumps(result), file=out)
    else:
        if lines:
            print("\n".join(lines), file=out)
        elif result["error"]:
            print(f"staff_approvals.py: {result['error']}", file=err)
    return code


if __name__ == "__main__":
    raise SystemExit(main())
