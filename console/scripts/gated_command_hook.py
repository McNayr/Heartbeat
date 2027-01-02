#!/usr/bin/env python3
"""Hermes `pre_tool_call` hook: writes down the tool calls that need the CEO's yes. It only logs; it stops nothing.

Hermes sends one JSON object per call on stdin: {tool_name, tool_input, session_id, cwd, profile}. A call that falls
under a gate below becomes one line in gated-commands.jsonl (mode 600), in the company folder when there is one, else
in ~/.config/heartbeat-console (HEARTBEAT_GATE_LOG overrides):
{at, mode: "log", profile, tool, gates, preview, session, cwd}; secrets in the preview are hidden, best effort.

It prints nothing and exits 0 whatever happens: Hermes reads output as a directive and exit code 2 as "block". So
its entry in config.yaml must name this file itself: `python3 <file>` exits 2 once the file is gone, and would then
block every command. scripts/install_gated_command_hook.py writes the entry; docs/TRUST_GUARD.md has the rest.

The gates are the CEO's list: remote or production, accounts and secrets, deleting data, the default Hermes profile,
sudo with packages and system units, staff changes, messages in his name, security testing, and loosening a gate.
They are read off the command line, so this misses what a script does inside, what a browser or the desktop is
driven to do, and money, which no command line names. What it could not read is logged too, beside the gates it did find:
`unknown: folder` (a `cd`), `unknown: file` (one that is written), `unknown: command` (its name holds a variable, or it is
nested too deep), `unknown: input` (not text) or `unknown: call` (all of it, also when reading it took over READ_SECONDS or
a text is longer than MAX_READ). Without another gate, a line with one of the last two shows `not read` and no part of the
input, except that after one of those two limits the start of a command or of code follows. A patch that is too long keeps
its gates, and its line names its files. Text typed into a running program
(`process_manage`) is never shown, also not beside another gate.
The guide lists what is not read and not logged either. Stdlib only.
"""

from __future__ import annotations

import ast
import functools
import importlib.util
import json
import os
import re
import shlex
import signal
import sys
from pathlib import Path
from typing import Any, Callable, Iterator, NoReturn, TypeVar

T = TypeVar("T")

READ_SECONDS = 5  # for finding the gates. Hermes gives the whole hook 10, then lets the call through with no line
PREVIEW_CHARS = 200  # of a command in the log
PREVIEW_SECONDS = 2  # for showing the start of what was not read, after READ_SECONDS may be used up
MAX_READ = 1_000_000  # characters of one text. The alarm cannot interrupt `ast.parse`, so a longer one is not read (of a patch: only the files it names)
HERMES_READS = r"(status|config (show|path)|profile list|hooks (list|ls))"  # what anyone may run on the default profile

# Each pattern is matched against one simple command, as `program argument argument`: the program without its folder.
GATES = [(gate, re.compile(pattern, re.I if gate == "delete" else 0)) for gate, pattern in (
    ("remote", r"^(ssh|scp|sftp|mosh|sshfs|ansible(-playbook)?|cloudflared|ngrok|vercel|netlify|wrangler|flyctl|fly|heroku|twine upload)\b"),
    ("remote", r"^(git push|(npm|pnpm|yarn|cargo) publish|(docker|podman) push|(hf|huggingface-cli) upload|tailscale (funnel|serve|up|down|set))\b"),
    ("remote", r"^(kubectl (apply|create|delete|edit|patch|replace|scale|set|exec|rollout|drain)|helm (install|upgrade|uninstall|rollback)|(terraform|tofu) (apply|destroy|import))\b"),
    ("remote", r"^gh ((pr|issue|release|repo|workflow|run|gist|label|secret|variable) (?!list\b|view\b|status\b|diff\b|checks\b|watch\b|download\b|checkout\b|clone\b)\w"
               r"|api\b.*\s(-X|--method)[ =]?(POST|PUT|PATCH|DELETE)|api\b.*\s(-f|-F|--field|--raw-field|--input)\b)"),
    ("remote", r"^(curl|wget|xh)\b.*\s(-X ?|--request[ =]|--method[ =])(POST|PUT|PATCH|DELETE)\b|^curl\b.*\s(-d|--data\S*|--json|-F|--form\S*|-T|--upload-file)\b|^wget\b.*\s--post-"),
    ("remote", r"^rsync\b.*\s([\w.@-]+:\S|rsync://)|(\s--[\w-]+[ =]|\s-\w ?)\[?(0\.0\.0\.0|::)(\]|:|\s|$)"),  # the second: a server others can reach
    ("accounts", r"^(passwd|chpasswd|chage|useradd|usermod|userdel|groupadd|gpasswd|visudo|ssh-keygen|ssh-copy-id|ssh-add|secret-tool|keyctl|pass|gopass|op|bw|rbw)\b"),
    ("accounts", r"^(gh|claude|codex|agy|hermes|gcloud|aws|az|npm|docker|podman|hf|huggingface-cli|tailscale|vercel|wrangler)( auth)? (login|logout|refresh|token|switch|setup-\w+)\b"),
    ("accounts", r"^gpg\b.*\s--(export-secret|import|gen|full-gen|quick-gen|delete|edit-key)"),
    ("delete", r"^(rm|rmdir|shred|unlink|srm|truncate|wipefs|blkdiscard|mkfs\S*)\b|^dd\b.*\sof=|^find\b.*\s(-delete\b|-exec(dir)? (rm|rmdir|shred|unlink)\b)"),
    ("delete", r"^git (reset\b.*\s--hard\b|clean\b(?!.*\s(-\w*n|--dry-run))|branch\b.*\s(-\w*(?-i:D)\w*|--delete --force)(\s|$)|stash (drop|clear)\b|worktree remove\b|checkout\b.*\s--\s"
               r"|restore\b(?!.*\s--staged)|filter-branch\b|reflog expire\b|update-ref -d\b)"),
    ("delete", r"^(docker|podman) ((volume|image|container|network|system|builder) (rm|prune)|rm|rmi|compose down\b.*\s(-v|--volumes))\b"),
    ("delete", r"^(sqlite3|duckdb|psql|mysql|mariadb)\b.*\b(drop (table|database|schema|index|view)|truncate table|delete from)\b"),
    ("system", r"^(sudo|doas|pkexec|run0|su|reboot|shutdown|poweroff|halt)\b|^(pacman|yay|paru)\b.*\s(-(S(?![a-z]*[silgp])|R|U)|--(sync|remove|upgrade)\b)|^(yay|paru)$"),
    ("system", r"^(apt|apt-get|dnf|yum|zypper|brew|flatpak|snap) ([\w-]+ )*(install|remove|purge|update|upgrade|uninstall|autoremove|full-upgrade|dist-upgrade)\b|^makepkg\b.*\s-\w*i"),
    ("system", r"^(npm|pnpm|yarn)\b.*\s(-g|--global)(\s|$)|^crontab\b(?!.*\s-l)|^omarchy[- ](update|pkg|install|remove|reinstall)"),
    ("system", r"^systemctl\b.*\s(start|stop|restart|try-restart|reload|enable|disable|mask|unmask|kill|edit|link|daemon-reload|set-property|isolate|reboot|poweroff|suspend)(\s|$)"),
    ("default-profile", rf"^hermes\b.*\s(-p|--profile)[ =](?i:default)\b(?! {HERMES_READS})|^hermes update\b"),  # without a profile: main_agent()
    ("staff", r"^company\.py (hire|fire|pause|resume|init|rename|found)\b"),
    ("messages", r"^himalaya\b.*\s(send|reply|forward|write)(\s|$)|^(sendmail|msmtp|mail|mailx|mutt|neomutt|swaks|telegram-send)\b|^hermes ([^ ]+ )*?send\b|^signal-cli\b.*\ssend\b"),
    ("messages", r"^x-cli\b.*\s(post|reply|quote|dm|delete|like|retweet|follow)\b"),
    ("security-testing", r"^(nmap|masscan|zmap|rustscan|sqlmap|hydra|medusa|nikto|gobuster|feroxbuster|ffuf|wfuzz|dirb|wpscan|nuclei|msfconsole|msfvenom|bettercap|ettercap|aireplay-ng)\b"),
    ("trust-files", r"^approve\.py\b.*\s(session|always)(\s|$)|^dispatch\.py clear\b|^install_gated_command_hook\.py\b.*\s--(apply|remove)\b"),
)]
UNGUARDED = {"--dangerously-skip-permissions", "--dangerously-bypass-approvals-and-sandbox", "--yolo", "--accept-hooks"}
SECRET_FILE = re.compile(r"(^|[/=@])(\.env(\.(?!example|sample|template|dist)[\w.-]+)?|\.netrc|\.pgpass|auth\.json|credentials(\.json|\.toml)?|id_(rsa|ed25519|ecdsa|dsa)|[\w.-]+\.(pem|p12|pfx|kdbx))$")
DEFAULT_PROFILE_FILES = {"config.yaml", ".env", "auth.json", "SOUL.md", "shell-hooks-allowlist.json"}
CODE_DELETES = re.compile(r"\b(shutil\.rmtree|os\.(remove|unlink|rmdir|removedirs))\(|\.(unlink|rmdir|rmtree)\(")

SHELLS = {"bash", "sh", "zsh", "dash", "fish", "ssh"}
WRAPPERS = {"sudo", "doas", "env", "nohup", "nice", "ionice", "time", "timeout", "command", "builtin", "exec", "xargs", "setsid", "stdbuf", "watch", "npx", "uvx", "flock", "systemd-run",
            "then", "do", "else", "if", "elif", "while", "until", "!", "{"}
GIT_VALUE_OPTIONS = {"-C", "-c", "--git-dir", "--work-tree", "--namespace"}
_UV_VALUE_OPTIONS = ("-C -b -f -i -P -p -w --build-constraints --constraints --directory --env-file --extra --from --group --index --index-url --only-group --package --project "
                     "--python --with --with-editable --with-requirements")
# The options of a wrapper or an interpreter whose value may be the next word: the command comes after that. `env -S` and
# `flock -c` are not among them: their value is the command.
WRAPPER_VALUE_OPTIONS = {program: set(options.split()) for program, options in {
    "sudo": "-C -D -g -h -p -R -r -T -t -U -u --close-from --chdir --group --host --prompt --chroot --role --command-timeout --type --other-user --user",
    "doas": "-a -C -u",
    "env": "-a -C -u --argv0 --chdir --unset",
    "nice": "-n --adjustment",
    "ionice": "-c -n -p -P -u --class --classdata --pid --pgid --uid",
    "time": "-f -o --format --output",
    "timeout": "-k -s --kill-after --signal",
    "exec": "-a",
    "xargs": "-a -d -E -I -L -n -P -s --arg-file --delimiter --max-args --max-chars --max-procs --process-slot-var",
    "stdbuf": "-e -i -o --error --input --output",
    "watch": "-n -q -s --interval --equexit --shotsdir",
    "npx": "-p -w --package --workspace",
    "uvx": f"-c {_UV_VALUE_OPTIONS}",
    "uv": _UV_VALUE_OPTIONS,  # uv run
    "flock": "-E -w --conflict-exit-code --timeout --wait",
    "systemd-run": ("-C -E -H -M -p -u --background --capsule --description --gid --host --job-mode --machine --nice --on-active --on-boot --on-calendar --on-startup --on-unit-active "
                    "--on-unit-inactive --path-property --property --service-type --setenv --slice --socket-property --timer-property --uid --unit --working-directory"),
    "python": "-W -X --check-hash-based-pycs",
    "bash": "-O -o --init-file --rcfile",
    "sh": "-o",
}.items()}
INTERPRETER = re.compile(r"(python|bash|sh)[\d.]*")
NUMBER = re.compile(r"[\d.]+[smhd]?")
VARIABLE = re.compile(r"[$`]")  # the shell fills in something here that the hook does not know
# A line with one of these may run a part of itself in another shell, or not at all.
MAY_NOT_RUN = re.compile(r"[()|&]|\b(then|do|else|function|coproc)\b")
# An option of `env`, joined to its value, that takes HERMES_HOME away: -i (also among other letters), -, -u HERMES_HOME.
DROPS_HOME = re.compile(r"-|--ignore-environment|-[0v]*i.*|-[0v]*uHERMES_HOME|--unset=?HERMES_HOME", re.S)
PUNCTUATION = ";&|()<>\n"
# A here-document. Its text is only a command when an interpreter reads it; otherwise it is prose.
HEREDOC = re.compile(r"^(?P<head>[^\n]*?)(?<!<)<<(?!<)-?[ \t]*(['\"]?)(?P<tag>[A-Za-z_]\w*)\2(?P<rest>[^\n]*)\n(?P<body>.*?)(?:^[ \t]*(?P=tag)[ \t]*$|\Z)", re.S | re.M)


@functools.cache
def _load(name: str) -> Any:
    """A script beside this one, as a module; only when needed, since this runs before every command."""
    spec = importlib.util.spec_from_file_location(f"heartbeat_{name}", Path(__file__).resolve().parent / f"{name}.py")
    assert spec is not None and spec.loader is not None, name
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# --------------------------------------------------------------------------- reading a shell line


def simple_commands(text: str) -> Iterator[tuple[list[str], list[str]]]:
    """(words, the files it writes by redirection) of each simple command in a shell line."""
    lexer = shlex.shlex(text, posix=True, punctuation_chars=PUNCTUATION)
    lexer.whitespace, lexer.whitespace_split, lexer.commenters = " \t\r", True, ""
    words: list[str] = []
    writes: list[str] = []
    redirect, comment = "", False
    try:
        for token in lexer:
            if token and set(token) <= set(PUNCTUATION):
                redirect = token if set(token) & set("<>") and not set(token) & set(";|()\n") else ""
                if not redirect:
                    yield words, writes
                    words, writes = [], []
                    comment = comment and "\n" not in token
            elif comment or token.startswith("#") and not redirect:
                comment = True
            elif redirect:
                if ">" in redirect:
                    writes.append(token)
                redirect = ""
            else:
                words.append(token)
        yield words, writes
    except ValueError:  # a quote that never closes: read it roughly
        for part in re.split(r"[;&|()\n]+", text):
            yield part.split(), []


def _length(program: str, option: str) -> int:
    """How many words this option of a wrapper or interpreter is: 2 when its value is the next word, as in `-u bob`,
    `-nu bob`, `--user bob` and, shortened, `--us bob`; 1 for `-ubob`, `--user=bob` and for a word that is no option."""
    interpreter = INTERPRETER.fullmatch(program)
    takes = WRAPPER_VALUE_OPTIONS.get(interpreter[1] if interpreter else program, set())
    if not re.match(r"-\w", option):
        return 1 + (re.match(r"--\w", option) is not None and any(known.startswith(option) for known in takes))
    first = next((n for n, letter in enumerate(option) if f"-{letter}" in takes), None)
    return 1 + (first == len(option) - 1)


def peel(words: list[str], home: str | None = None) -> Iterator[tuple[list[str], str | None]]:
    """The command, and each one inside it that a wrapper (sudo, env, xargs) or an interpreter (python3 x.py) runs, each
    with the HERMES_HOME it gets: `home` is the one that holds before these words, "" stands for one taken away."""
    while words:
        while words and re.match(r"^\w+=", words[0]):
            home = _home(words[:1], home)
            words = words[1:]
        if not words:
            return
        yield words, home
        program = os.path.basename(words[0])
        if program == "uv" and words[1:2] == ["run"]:
            words = words[1:]
        elif program not in WRAPPERS and not INTERPRETER.fullmatch(program):
            return
        rest = words[1:]
        if program == "systemd-run" and "--scope" not in rest:
            home = ""  # a unit gets the environment of systemd, not the agent's
        operand = program in ("timeout", "flock")  # the time or the lock file, which comes before the command
        while rest and (rest[0].startswith("-") or rest[0] == "{}" or re.match(r"\w+=", rest[0]) or NUMBER.fullmatch(rest[0])):
            if program not in WRAPPERS and (rest[0] in ("-m", "-") or re.fullmatch(r"-\w*c", rest[0])):
                return  # to an interpreter, what follows is code, a module or its arguments
            operand = operand and not NUMBER.fullmatch(rest[0])
            option = rest[: _length(program, rest[0])]
            # Also read from the value on, as before the options were known: no gate is lost to a wrong table. A variable
            # there names no gate, and is not taken for a command that could not be read.
            if len(option) > 1 and not VARIABLE.search(os.path.basename(option[1])):
                yield rest[1:], home
            home = "" if program == "env" and DROPS_HOME.fullmatch("".join(option)) else _home(option, home)
            rest = rest[len(option) :]
        if operand and rest:
            yield rest, home  # read from here on too: no gate is lost when this is the command after all
            rest = rest[1:]
        words = rest


# --------------------------------------------------------------------------- which gates


def guarded(path: Path) -> str | None:
    """The gate for writing this file, or None. OSError when a folder that decides it may not be listed."""
    trust = _load("trust")
    if path.name in DEFAULT_PROFILE_FILES and path.parent == trust.hermes_root():
        return "default-profile"
    if trust.in_force(path):
        return "trust-files"
    # `in_force` also says no when it could not list the folder, or the company folder around `staff`.
    for folder in (path.parent, path.parent.parent)[: 2 if path.parent.name == "staff" else 1]:
        try:
            os.listdir(folder)
        except (FileNotFoundError, NotADirectoryError):
            pass  # no folder, so no trust file in it
    return None


def _at(cwd: Path, word: str) -> Path:
    return Path(os.path.normpath(cwd / os.path.expandvars(os.path.expanduser(word))))


def _not_known(word: str) -> bool:
    """Whether a path still holds a variable, a command or a `~user` that the hook cannot fill in. Looked at before `..` is
    worked out, which can take the variable away."""
    path = os.path.expandvars(os.path.expanduser(word))
    return path.startswith("~") or VARIABLE.search(path) is not None


def of_files(files: list[str], cwd: Path) -> set[str]:
    """The gates for writing these files. One that cannot be looked up is unknown, and costs no other gate: a zero byte in
    its folder raises ValueError."""
    found: set[str | None] = set()
    for file in files:
        try:
            if _not_known(file):
                found.add("unknown: file")
            found.add(guarded(_at(cwd, file)))
        except Exception:  # noqa: BLE001 - whatever went wrong, this file was not checked
            found.add("unknown: file")
    return {gate for gate in found if gate}


def _written(program: str, rest: list[str]) -> list[str]:
    """The files a command changes, among its arguments."""
    files = [word for word in rest if not word.startswith("-")]
    if program in ("cp", "install", "ln"):
        return files[-1:]
    in_place = program in ("sed", "perl") and any(re.match(r"-\w*i|--in-place", word) for word in rest)
    return files if in_place or program in ("tee", "mv", "rm", "truncate", "chmod", "chown", "patch") else []


def _only_this_machine(text: str) -> bool:
    hosts = re.findall(r"https?://(?:[^/\s@]*@)?(\[[^\]]*\]|[^/\s:]+)", text) or re.findall(r"\b(?:\d{1,3}\.){3}\d{1,3}\b|\blocalhost\b", text)
    return bool(hosts) and all(host in ("localhost", "[::1]") or host.startswith("127.") for host in hosts)


def _home(words: list[str], home: str | None) -> str | None:
    """The last HERMES_HOME= among these words, else the one that held before them. None: the line names none."""
    return next((word.partition("=")[2] for word in reversed(words) if word.startswith("HERMES_HOME=")), home)


def _builtin(words: list[str]) -> tuple[str, list[str]]:
    """(the shell builtin these words may be, its arguments), without what can stand before it."""
    start = next((n for n, word in enumerate(words) if not re.match(r"\w+=|(then|do|else|\{|command|builtin)$", word)), len(words))
    return "".join(words[start : start + 1]), words[start + 1 :]


def _declares(words: list[str]) -> bool:
    """Whether this is an `export`, `declare` or `typeset` of variables, also of bare names: `export FOO BAR=1`."""
    name, args = _builtin(words)
    return name in ("export", "declare", "typeset") and all(re.match(r"\w+=|-?\w+$|--$", word) for word in args)


def _sets_home_again(words: list[str], line: str) -> bool:
    """Whether this export surely reaches the commands after it on the line, so that it can end an `unset HERMES_HOME`.
    `export -n` and a `declare` do not hand the variable on."""
    name, args = _builtin(words)
    return name == "export" and _declares(words) and not any(re.match(r"-\w", word) for word in args) and not MAY_NOT_RUN.search(line)


def _unsets_home(words: list[str]) -> bool:
    """Whether this is `unset HERMES_HOME`. `unset -f` is about a function of that name."""
    name, args = _builtin(words)
    return name == "unset" and "HERMES_HOME" in args and not any(re.match(r"-\w*f", word) for word in args)


def main_agent(rest: list[str], home: str | None, cwd: Path) -> bool:
    """Whether `hermes`, with these arguments and a HERMES_HOME set on the line, may change the default profile: it names
    no profile, and that home is not surely a profile's folder. An empty one is ~/.hermes to Hermes, and where a variable
    leads is not known. Without HERMES_HOME on the line it is the agent's own profile."""
    if home is None or any(re.match(r"(-p|--profile)(=|$)", word) for word in rest) or re.match(HERMES_READS, " ".join(rest)):
        return False
    try:
        folder = _at(cwd, home.strip())
    except ValueError:  # a zero byte in `~user`: that user cannot be looked up, so where it leads is not known
        return True
    return not home.strip() or "$" in str(folder) or "`" in str(folder) or folder.parent.name != "profiles"


def of_command(words: list[str], cwd: Path, depth: int, home: str | None = None) -> set[str]:
    program, rest = os.path.basename(words[0]), words[1:]
    if program == "git":  # its subcommand comes after its own options
        while rest and rest[0].startswith("-"):
            rest = rest[2 if rest[0] in GIT_VALUE_OPTIONS else 1 :]
    text = " ".join([program, *rest])
    found = {gate for gate, pattern in GATES if pattern.search(text)}
    if found & {"remote", "security-testing"} and _only_this_machine(text):
        found -= {"remote", "security-testing"}
    if program == "hermes" and main_agent(rest, home, cwd):
        found.add("default-profile")
    if UNGUARDED & set(rest):
        found.add("trust-files")
    if any(SECRET_FILE.search(word) for word in rest):
        found.add("accounts")
    if VARIABLE.search(program):
        found.add("unknown: command")
    found |= of_files(_written(program, rest), cwd)
    flag = next((n for n, word in enumerate(rest) if re.fullmatch(r"-\w*c", word) or program == "flock" and word == "--command"), None)
    if program == "ssh":  # a new login does not get the agent's HERMES_HOME
        found |= in_shell(" ".join(rest[1:]), cwd, depth + 1, "")
    elif program == "eval":
        found |= in_shell(" ".join(rest), cwd, depth + 1, home)
    elif flag is not None and flag + 1 < len(rest) and (program in SHELLS or program == "flock" or program.startswith("python")):
        found |= (in_code if program.startswith("python") else in_shell)(rest[flag + 1], cwd, depth + 1, home)
    return found


def in_shell(text: str, cwd: Path, depth: int = 0, home: str | None = None) -> set[str]:
    """The gates a shell line falls under. `home` is the HERMES_HOME that what runs this line has set."""
    found: set[str] = set()
    if not text.strip():
        return found
    if depth > 4:
        return {"unknown: command"}
    if "<<" in text:
        for match in HEREDOC.finditer(text):
            reader = [words for words, _writes in simple_commands(match["head"]) if words][-1:]
            runs = [run for words in reader for run in peel(words, home)]
            programs = {os.path.basename(command[0]) for command, _its_home in runs}
            inside = "" if "ssh" in programs else runs[-1][1] if runs else home
            if programs & SHELLS:
                found |= in_shell(match["body"], cwd, depth + 1, inside)
            elif any(program.startswith("python") for program in programs):
                found |= in_code(match["body"], cwd, depth + 1, inside)
        text = HEREDOC.sub(lambda match: f"{match['head']}{match['rest']}\n", text)
    for words, writes in simple_commands(text):
        if words[:1] == ["cd"] and len(words) > 1:
            try:
                if words[1].startswith("-") or _not_known(words[1]):  # `cd -`, or an option before the folder
                    found.add("unknown: folder")
                cwd = _at(cwd, words[1])
            except ValueError:  # a zero byte in `~user`: the folder is not known, and the rest of the line still counts
                found.add("unknown: folder")
        if any(re.match(r"HERMES_(ACCEPT_HOOKS|YOLO\w*)=", word) for word in words):
            found.add("trust-files")
        found |= of_files(writes, cwd) | {"accounts" for file in writes if SECRET_FILE.search(file)}
        for command, its_home in peel(words, home):
            found |= of_command(command, cwd, depth, its_home)
        for word in words:  # "$(a command)" inside quotes
            if word.count("`") % 2:  # `a command` without quotes: it was split into words, and is not read
                found.add("unknown: command")
            for inner in re.findall(r"\$\((.+)\)|`([^`]+)`", word, re.S) if "$(" in word or "`" in word else ():
                found |= in_shell(inner[0] or inner[1], cwd, depth + 1, home)
        if all(re.match(r"\w+=|(then|do|else|export|declare|typeset|-\w+)$", word) for word in words):
            home = _home(words, home)  # set on its own, so it holds for the rest of the line
        elif _declares(words) and main_agent([], named := _home(words, home), cwd):
            home = named  # only when it may be the main agent's: a profile's home here takes no gate away
        elif home == "" and _sets_home_again(words, text):
            home = _home(_builtin(words)[1], home)  # one that stands before `export` holds for that command only
        elif _unsets_home(words):
            home = ""  # Hermes then uses its default home
    return found


def in_code(code: str, cwd: Path, depth: int = 0, home: str | None = None) -> set[str]:
    """The gates a piece of Python falls under: its strings and lists of strings are read as commands."""
    found = {"delete"} if CODE_DELETES.search(code) else set()
    if depth > 4:
        return found | {"unknown: command"}
    try:
        nodes = list(ast.walk(ast.parse(code)))
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return found | in_shell(code, cwd, depth + 1, home)
    for node in nodes:
        if isinstance(node, (ast.List, ast.Tuple)):
            words = [e.value for e in node.elts if isinstance(e, ast.Constant) and isinstance(e.value, str)]
            found |= in_shell(shlex.join(words), cwd, depth + 1, home) if len(words) > 1 else set()
        elif isinstance(node, ast.Constant) and isinstance(node.value, str) and " " in node.value:
            found |= in_shell(node.value, cwd, depth + 1, home)
    return found


def of_connector(tool: str) -> set[str]:
    verbs = set(re.split(r"[^a-z]+", re.sub(r"([a-z])([A-Z])", r"\1_\2", tool.split("__")[-1]).lower()))
    if verbs & {"send", "reply", "forward", "post", "publish", "share", "invite", "comment"}:
        return {"messages"}
    changes = {"create", "update", "delete", "remove", "add", "insert", "upload", "move", "copy", "write", "edit", "patch", "merge", "set", "run", "trigger", "execute", "archive"}
    return {"remote"} if verbs & changes else set()


class TooLong(Exception):
    """A text the hook would have to read is over MAX_READ characters."""


def gates_of(payload: dict[str, Any]) -> tuple[list[str], str]:
    """(the gates a tool call falls under, what it was about to do). A part that is missing or no text is unknown, and costs
    no gate of the other parts. TooLong when a part is over MAX_READ, but for a patch: that is `unknown: call` beside the
    gates of the files it names. The content of a written file is not read, so its length does not matter."""
    name, given = payload.get("tool_name"), payload.get("tool_input")
    tool = str(name or "")
    args = given if isinstance(given, dict) else {}
    cwd = Path(str(args.get("workdir") or payload.get("cwd") or "/"))
    readable = bool(name) and isinstance(name, str) and (given is None or isinstance(given, dict))
    unread: set[str] = set() if readable else {"unknown: input"}

    def text(key: str, needed: bool = False) -> str:
        value = args.get(key)
        if isinstance(value, str):
            if len(value) > MAX_READ:
                raise TooLong(f"`{key}` is over {MAX_READ} characters")
            return value
        if needed or value is not None:
            unread.add("unknown: input")
        return ""

    found: set[str] = set()
    what = tool
    if tool == "terminal":
        what = text("command", needed=True)
        found = in_shell(what, cwd)
    elif tool in ("execute_code", "browser_exec"):  # both run any Python
        what = text("code", needed=True)
        found = in_code(what, cwd)
    elif tool == "process_manage":
        what = text("data")
        found = in_shell(what, cwd)
    elif tool in ("write_file", "patch", "read_file"):
        patch = args.get("patch")
        oversized = isinstance(patch, str) and len(patch) > MAX_READ
        # Also of an oversized patch: this search takes time with its length alone, and nothing else here reads a patch.
        files = [*filter(None, [text("path")]), *re.findall(r"^\*\*\* (?:Add|Update|Delete) File: (.+)$", patch if oversized else text("patch"), re.M)]
        cwd = Path(str(args.get("cwd") or cwd))
        found = {"accounts" for file in files if SECRET_FILE.search(file)}
        if tool != "read_file":
            found |= of_files([file.strip() for file in files], cwd)
        what = " ".join(files)
        if oversized:
            unread.add("unknown: call")
            what = f"not read: TooLong: {what}" if files else "not read: TooLong"
        elif not files:
            unread.add("unknown: input")
    elif tool == "manage_connections":
        found = set() if text("action") in ("", "status", "display") else {"accounts"}
        what = f"{text('action')} {json.dumps(args.get('connectors'))}"
    elif tool.startswith(("connectors__", "mcp__")):
        found = of_connector(tool)
    return sorted(found | unread), what


class OutOfTime(BaseException):
    """A piece of work took longer than it may. Not an Exception: `of_files` goes on after any of those."""


def _out_of_time(_signum: int, _frame: Any) -> NoReturn:
    raise OutOfTime("the time limit was reached")


def _in_time(work: Callable[[], T], seconds: float) -> T:
    """What `work` returns, or OutOfTime. The alarm also ends a regular expression that is still searching. It goes off
    again every second, because Python drops an exception raised while it cleans up an object."""
    signal.signal(signal.SIGALRM, _out_of_time)
    signal.pthread_sigmask(signal.SIG_UNBLOCK, {signal.SIGALRM})  # whatever started the hook may have blocked it
    signal.setitimer(signal.ITIMER_REAL, seconds, 1)
    try:
        return work()
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, signal.SIG_IGN)  # an alarm already on its way is raised here, not while the line is written


def _complain(exc: BaseException) -> None:
    print(f"gated_command_hook: {type(exc).__name__}: {exc}", file=sys.stderr)


def _writable(value: Any) -> Any:
    """Half a character (a lone surrogate, which JSON can carry) cannot be written as UTF-8: the line would be lost."""
    return value.encode("utf-8", "replace").decode() if isinstance(value, str) else value


def _not_read(exc: BaseException, payload: dict[str, Any]) -> str:
    """The preview of a call that was not read: the name of the error and, after a limit, the start of the command or code
    with secrets hidden, so that padding behind a command does not keep it out of the log. Text typed into a running program
    is never shown. Hiding can be slow too, so it has a limit of its own, and without it the line is still written."""
    shown = f"not read: {type(exc).__name__}"
    key = {"terminal": "command", "execute_code": "code", "browser_exec": "code"}.get(str(payload.get("tool_name")))
    given = payload.get("tool_input")
    text = given.get(key) if key and isinstance(given, dict) else None
    if not isinstance(exc, (OutOfTime, TooLong)) or not isinstance(text, str):
        return shown
    try:
        return f"{shown}: {_in_time(lambda: _load('trust').preview(text, PREVIEW_CHARS - len(shown) - 2), PREVIEW_SECONDS)}"
    except (Exception, OutOfTime) as failed:  # noqa: BLE001 - the line matters more than what it shows
        signal.setitimer(signal.ITIMER_REAL, 0)  # as in main()
        _complain(failed)
        return shown


def main() -> int:
    payload: Any = None
    try:
        unread: str | None = None  # the preview of a call that was not read
        try:
            payload = json.load(sys.stdin)
            gates, what = _in_time(lambda: gates_of(payload), READ_SECONDS)
            # No part of what is typed into a running program, whatever its gates: it can be a bare password. Nor of an input
            # that was not text.
            if payload.get("tool_name") == "process_manage" or "unknown: input" in gates and all(gate.startswith("unknown: ") for gate in gates):
                what = "not read"
        except (Exception, OutOfTime) as exc:  # noqa: BLE001 - a call that was not read is unknown, not free of gates
            signal.setitimer(signal.ITIMER_REAL, 0)  # `_in_time` may have been cut short before it did this
            _complain(exc)
            payload = payload if isinstance(payload, dict) else {}
            gates, what, unread = ["unknown: call"], "", _not_read(exc, payload)
        if gates:
            trust = _load("trust")
            override = os.environ.get("HEARTBEAT_GATE_LOG")
            path = Path(override) if override else trust.log_path("gated-commands.jsonl", _load("company").company_dir())
            with trust.open_log(path) as log:
                tool = payload.get("tool_name")
                row = {"mode": "log", "profile": payload.get("profile"), "tool": tool if isinstance(tool, str) else None, "gates": gates,
                       "preview": trust.preview(what, PREVIEW_CHARS) if unread is None else unread, "session": payload.get("session_id"), "cwd": payload.get("cwd")}
                trust.write_row(log, **{key: _writable(value) for key, value in row.items()})
    except (Exception, OutOfTime) as exc:  # noqa: BLE001 - it only watches: the call goes on, and Hermes keeps this in its debug log
        signal.setitimer(signal.ITIMER_REAL, 0)  # a repeat alarm can arrive while the first is handled: that line is lost
        _complain(exc)
    return 0


if __name__ == "__main__":
    sys.exit(main())
