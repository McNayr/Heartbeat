"""Every agent's recent tool calls, one lane per agent, for GET /api/tool-calls (Activity's "All agents").

Read-only. The agents come from the sources the Console already has: Hermes sessions (the default home and every
profile), Claude Code transcripts (and the subagents filed under them) and Codex rollouts. Antigravity keeps its steps
as protobuf, which the Console does not decode, so it is named as not shown.

A call's ``status``: ``ok``, ``error``, or ``pending``: no result is recorded, so it still runs or never finished (the
transcripts do not say which). One from before the window is left out once the agent made later calls. Its duration is the time from the call to its result, so it includes any wait for an
approval.

What one request reads is bounded: transcripts touched in the last ``MAX_MINUTES``, the newest ``MAX_LANES`` of them,
the last ``TAIL_BYTES`` of each file (``HERMES_ROWS`` rows of a Hermes session), and ``MAX_CALLS`` calls per lane. A lane
that lost older calls to a limit says ``truncated``; agents beyond the cap are counted in ``lanes_left_out``.

Secrets: every text from a transcript (inputs, outputs, titles, folders, tool names) goes through the patterns in
``EXTRA`` and ``redact`` of scripts/staff_approvals.py; ids stay as they are. When that code cannot be loaded nothing is served. Masking is by pattern, so it is best effort.
The chat gateway's own key needs no pattern: it is taken out of every text, but the patterns read the text with the key
still in it (``_mask``). When the key's file is there but cannot be read, nothing is served either.
Passwords after short flags are hidden for the commands in ``_PASSWORD_FLAGS`` only, in a command line and in a list of
arguments, also one written out as text. The command must stand in that same line or list: in
``{"command": "curl", "args": [...]}`` it does not, so nothing is hidden there. The same goes for a YAML list, with
``- redis-cli``, ``- -a`` and the password on lines of their own. The old ``mongo`` shell is not in the list: its name is
mostly a container's, where -p is a port. A quoted password is hidden up to
its closing quote, over line breaks too; when that quote is missing, the next ``QUOTED_MAX`` characters and the rest of
that line are hidden (about twice that after a name, as in ``password="``, since those patterns run twice), so harmless
text after it may be hidden as well. What echo or printf pipes into ``sudo -S`` or
``--password-stdin`` is hidden from the first echo on that line up to the pipe, with any commands in between: one of them
may hold the password too. It is not hidden in a here-string, in an echo over several lines, or in a pipeline split into
list items. After a variable spliced into a quoted body
(``-d '{"id":'$ID', ...}'``) the flags are still read, also when the body goes on over line breaks; not when that rest is
longer than ``QUOTED_MAX`` or names one of the commands. ``http -a TOKEN`` is hidden when ``-A bearer`` stands before it, not
after it. A password in SQL is found behind ``'\\''``, not behind ``'"'"'``.
"""

from __future__ import annotations

import errno
import importlib.util
import json
import os
import re
import sqlite3
import stat
from collections import Counter
from contextlib import closing
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any, Callable, Iterable

from . import background_agents, office, util
from .chat_runs import readable_result
from .config import REPO_ROOT
from .orchestrator import REDACTED, _one_line, _without_key, gateway_key
from .sources import claude_code, codex
from .sources.hermes import HermesSource, _sqlite_reason
from .sources.registry import Sources

MAX_MINUTES = 60
MAX_LANES = 24
MAX_CALLS = 150  # per lane, the newest
TAIL_BYTES = 384 * 1024  # of each transcript file
HEAD_BYTES = 64 * 1024  # of a Codex rollout whose end does not name its folder
HERMES_ROWS = 400  # message rows per Hermes session
HERMES_CALLS_CHARS = 256 * 1024  # a longer tool_calls column is not read
CLIP = 32 * 1024  # a longer text keeps this much of its start and its end before masking
RUN_MAX = 200  # a longer run of blanks, =, :, > or backslashes is cut to this: the patterns are slow on them
QUOTED_MAX = 4096  # how far a quoted password is followed over line breaks
NESTED_MAX = 8  # commands quoted inside commands; deeper ones are hidden whole
TEXT_MAX = 6000  # an input or output as shown
LABEL_MAX = 160
LABEL_KEYS = ("command", "cmd", "file_path", "path", "pattern", "query", "url", "goal", "description")
CHIEF = "Master Control"

REDACTOR = REPO_ROOT / "scripts" / "staff_approvals.py"
HIDDEN = "[hidden]"
SAME_TURN_S = 60  # calls an agent sends together are written seconds apart

# What the shared patterns miss in transcripts. The pieces first. A name is only matched at its end (aws_SECRET,
# clientSECRET), so nothing here scans backwards over a long text.
_ORDINARY_KEYS = ("primary", "foreign", "sort", "partition", "cache", "query", "public", "group", "parent", "row", "unique", "dict", "object")
_NAME = (r"(?:(?:token|passw(?:or)?ds?|passphrase|(?<!\$)pwd|(?<=_)pass|(?<=--)pass|(?<=require)pass|(?-i:(?<=SSH)PASS)|secret(?:[_-]?access)?(?:[_-]?key)?s?|cookies?|authorization"
         r"|(?:api|access|private)[_-]?keys?"
         r"|(?=[_-]?key)(?<=[a-z0-9])" + "".join(f"(?<!{word})" for word in _ORDINARY_KEYS) + r"(?:[_-]key|(?-i:(?<=[a-z0-9])Key)))"
         r"(?:[_-]?(?:id|base|value|string|hash|\d+))?)")
_SPACED = r"(?:cookies?|passw(?:or)?ds?|passphrase|(?<!\$)pwd)"  # names whose value may hold spaces
_QUOTE = r"(?<!\\)\\*[\"'`]"  # also escaped, inside a string; the lookbehind reads a run of backslashes only once
_CLOSE = rf"(?:{_QUOTE})?[ \t]*"  # between a name and its = or :
# What is hidden after an opening quote `q`: the text up to the quote that closes it. A quote with more text right after
# it does not close. Without a closing quote it is the next QUOTED_MAX characters and the rest of that line: too much
# rather than too little. One line is always hidden whole, however long.
_ENDS = r"(?<!\\)(?P=q)(?![\"'\w])"
_ON_LINE = rf"(?:(?!{_ENDS})[^\n])*"
_QUOTED = rf"(?:(?!{_ENDS})[\s\S]){{0,{QUOTED_MAX}}}{_ON_LINE}"
_QUOTED_TEXT = rf"(?:(?!{_ENDS})[\s\S]){{1,{QUOTED_MAX}}}{_ON_LINE}"  # not empty
_WORD = r"(?:\\[^\n]|[^\s\"'\\]|[\"'](?=\w))+"
_BARE = rf"(?![=:> \t]*(?:{_QUOTE}|\[hidden\]))[ \t]*"  # before a value without quotes that is not hidden yet
_FLAG = rf"(?<![\w-])--?(?=\w)[\w-]{{0,40}}?{_NAME}"
_GAP = r"(?:[ \t]|\\\n)+(?![ \t])"
_KEY_START = r"(?:(?<![A-Za-z0-9])|(?<=\\[nrt]))"  # also right after an escaped line break
_LONG_RUN = re.compile(rf"[\s=:>\\]{{{RUN_MAX + 1},}}")
_PRIVATE_KEY = re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY(?: BLOCK)?-----.*?(?:-----END [A-Z ]*PRIVATE KEY(?: BLOCK)?-----|\Z)", re.DOTALL)


def _hide_url_password(found: re.Match[str]) -> str:
    password, at, host = found[2].rpartition("@")
    return f"{found[1]}{HIDDEN}@{host}" if at else found[0]


EXTRA: list[tuple[re.Pattern[str], str | Callable[[re.Match[str]], str]]] = [
    # postgres://me:password@host, where the password may hold a / or an @
    (re.compile(r"((?:postgres(?:ql)?|mysql|mariadb|rediss?|mongodb)(?:\+\w+)?://[^\s/:@\"'`]*:)([^\s\"'`]+)", re.IGNORECASE), _hide_url_password),
    *((re.compile(pattern, re.IGNORECASE), r"\g<1>" + HIDDEN) for pattern in (
        # 'Authorization: Token x': all of the quoted text, and what follows the quote stays readable
        rf"((?P<q>{_QUOTE})[\w-]{{0,40}}(?:authorization|{_SPACED})[ \t]*[=:]+{_BARE}){_QUOTED_TEXT}",
        # name = "value"
        rf"({_NAME}{_CLOSE}[=:]+>?[ \t]*(?P<q>{_QUOTE})){_QUOTED}",
        # Authorization: Token x, password: two words, password = two words: the rest of the line
        rf"((?:authorization{_CLOSE}[=:]|{_SPACED}(?:{_QUOTE})?(?:[ \t]*:|[ \t]+=))[=:]*>?{_BARE})[^\n]+",
        # name=value
        rf"({_NAME}{_CLOSE}[=:]+>?{_BARE}){_WORD}",
        # --password "value", "--password", "value", and "Authorization", "value"
        rf"((?:{_FLAG}|authorization)(?:{_QUOTE}[ \t]*,\s*|(?:{_QUOTE})?{_GAP})(?P<q>{_QUOTE})){_QUOTED}",
        # --password value
        rf"({_FLAG}{_GAP}{_BARE}){_WORD}",
        # SQL: IDENTIFIED BY 'value', up to the next such quote
        # (in a single-quoted shell text that quote is written '\'')
        rf"(identified(?:[ \t]+with[ \t]+\S{{1,60}})?[ \t]+by[ \t]+(?:password[ \t]+)?(?P<q>'\\+''|{_QUOTE}))(?:(?!(?<!\\)(?P=q))[^\n])*",
    )),
    # a line of redis.conf, also in a diff or after grep's file name and line number
    (re.compile(r"(^(?:[^\s\"'`]{0,300}[:-])?[-+# \t]{0,40}requirepass[ \t]+)\S+(?=[ \t\r]*$)", re.IGNORECASE | re.MULTILINE), r"\g<1>" + HIDDEN),
    (re.compile(r"(?i)((?:token|passw(?:or)?d|secret|key|authorization)(?:\\*[\"'])?\s*[=:]\s*\\+[\"'])[^\s\"'\\]+"), r"\1" + HIDDEN),
    (re.compile(r"\b([A-Z][A-Z0-9_]*_KEY(?:_ID)?[\"']?\s*[=:]\s*[\"']?)[^\s\"']+"), r"\1" + HIDDEN),
    # keys that are recognisable without a name beside them
    (re.compile(_KEY_START + r"(?:[spr]k-[\w-]{16,}|[spr]k_(?:live|test)_\w{16,}|gh[pousr]_\w{16,}|github_pat_\w{16,}"
                r"|gl(?:pat|dt|rt|ptt|cbt|ft|soat|agent)-[\w.-]{16,}|npm_[A-Za-z0-9]{16,}|syt_[\w=-]{16,}|xox[a-z]-[\w-]{10,}|hf_\w{16,}|A[KS]IA[0-9A-Z]{16}"
                r"|AIza[\w-]{30,})"), HIDDEN),
    # a JWT. Text that only starts like one is matched too and put back, so it is not read again from every eyJ in it
    (re.compile(_KEY_START + r"eyJ[\w-]{10,}(\.[\w-]{10,}\.[\w-]+)?"), lambda found: HIDDEN if found[1] else found[0]),
]

# Passwords after short flags. -p is a port or a path for most commands, so these rules go by the command's name.
# Where a command may start. Right after a hyphen only when that hyphen starts a line or a text (a removed line of a diff)
# or follows a number (a context line of grep: deploy.sh-11-mysql).
_FIRST_START = r"(?:(?<![\w.-])|(?<=\\[nrt])|(?<=\A-)|(?<=[\n\"'`]-)|(?<=\\[nrt]-)|(?<=\d-))"
# For the second reading also after a number and a colon (grep -n on a patch: 12:-mysql). The default of a shell variable,
# ${1:-mysql} or ${1:-docker run}, starts none; a } behind a quote is not that variable's: {"line": "12:-mysql -px"}.
_START = rf"(?:{_FIRST_START}|(?<=\d:-)(?![^\n{{}}\"'`]{{0,200}}\}}))"
_COMMANDS = (
    r"(?:(?P<mysql>mysql(?:dump|admin|import|check|show|slap|pump|sh)?|mariadb(?:-(?:dump|admin|import|check|show|slap))?)"
    r"|(?P<curl>curl)|(?P<docker>docker|podman|helm|oc|az)|(?P<sshpass>sshpass)|(?P<redis>redis-(?:cli|server))"
    r"|(?P<mongo>mongo(?:sh|dump|restore|export|import|stat|top|files))|(?P<openssl>openssl)|(?P<aws>aws)|(?P<sqlcmd>sqlcmd)"
    r"|(?P<ldap>ldap(?:search|modify|add|delete|whoami|compare|passwd))|(?P<zip>(?:un)?zip)|(?P<sevenzip>7z[azr]?)|(?P<http>https?)"
    r")(?:\.exe)?(?![\w.:/=-])")
_FIRST_COMMAND = re.compile(_FIRST_START + _COMMANDS)
_COMMAND = re.compile(_START + _COMMANDS)
# The password is the rest of the word, or the next word when nothing follows the flag. For curl and http it starts after
# the colon of user:password. mysql and 7z take it in the same word only: in `mysql -p shop`, shop is the database.
_PASSWORD_FLAGS = {
    "mysql": re.compile(r"-[ABbCcEfGgHijLnNoqrsTtUvwX]*p(?=.)", re.DOTALL),
    "curl": re.compile(r"-[#0-9aBfgGiIjJkLlMnNOpqRsSvZ]*[uU]|--(?:proxy-)?user(?:=|\Z)"),
    "login": re.compile(r"-p"),  # docker login, helm registry login, oc login, az login
    "sshpass": re.compile(r"-v*p"),
    "redis": re.compile(r"-a\Z|(?:--)?(?i:requirepass)\Z"),  # also: redis-cli config set requirepass x
    "mongo": re.compile(r"-p"),
    "openssl": re.compile(r"-pass(?:in|out)?\Z"),  # then pass:x
    "aws": re.compile(r"(?:[\w.-]*\.)?aws_(?:secret_access_key|session_token)\Z"),  # aws configure set
    "sqlcmd": re.compile(r"-P"),
    "ldap": re.compile(r"-[cLMnvxZ]*w"),
    "sevenzip": re.compile(r"-p(?=.)", re.DOTALL),  # before zip, which would read -pmyPass as flags up to the P
    "zip": re.compile(r"-[0-9aABcCDefFgGhjJklLmMnNopqrRStTuvVwWXyz]*P"),  # without letters that mostly take a value, as -d and -x
    "http": re.compile(r"-[bfFhIjSv]*a|--auth(?:=|\Z)"),
}
# For the first reading: a zip flag with more letters takes the next word, which may be another command's flag.
_FIRST_FLAGS = {**_PASSWORD_FLAGS, "zip": re.compile(r"-[0-9DjqrRTuvXy]*P")}
# A quote inside a word, as in -p"two words". It opens nothing when only brackets and commas stand between it and the
# next space or quote: then it closes a text around the command.
_OPENS = rf"(?={_QUOTE}(?![\s,()\[\]{{}};:.]{{0,8}}(?:[\s\"'`]|\\[nrt]|\Z)))"
_LIST_GAP = r"(?:\s|\\+[nrt])*"  # around the comma of a list written out as text; a line break may be written as \n
# A quoted text, to the end when nothing closes it. In a list it may end in a backslash ("C:\\", "x"), which looks like an
# escaped quote: but when a quote of the same kind stands right after the next comma, that one opens the next item.
_TEXT = rf"(?P<q>{_QUOTE})(?:[^\"'`\\]+|(?!{_ENDS}|(?P=q){_LIST_GAP},{_LIST_GAP}(?P=q))[\s\S])*(?:(?P=q))?"
# The next word of a command, after a space or a line continuation.
_ARGUMENT = re.compile(
    rf"(?:{_QUOTE})?(?:[ \t]|\\\r?\n|(?:\\\\)+\\n)+"
    rf"(?P<word>(?:(?:(?<=[\s,])|{_OPENS}){_TEXT}|\\[^\r\n]|&(?![&\s]|\Z)|[^\s\"'`\\;|&]+)+)")
# The next item of an argument list written out as text, after its comma. An item ends at its own closing quote: read like
# a word of a command it would take the comma along, and `-u",` is no flag. A number, a name or a call like str(port) is
# an item as well when a comma or the end of the list follows. The list may start after the command: spawn("curl", ["-u", ...]).
# An item that is hidden already starts no list: without that, the second reading would show [[hidden]].
_UNQUOTED = r"[^\s\"'`\\,()\[\]{}]"
_ITEM = re.compile(
    rf"(?:{_QUOTE})?{_LIST_GAP},{_LIST_GAP}(?:(?!\[hidden\])[(\[]{_LIST_GAP})?(?:[bfruBFRU]{{1,2}}(?={_QUOTE}))?"
    rf"(?P<word>{_TEXT}|\[hidden\](?={_LIST_GAP}[,)\]])|{_UNQUOTED}+(?:(?:\([^()\n]*\)|\[[^\[\]\n]*\]){_UNQUOTED}*)*(?={_LIST_GAP}[,)\]]))")
_OPENING = re.compile(_QUOTE)
_SPACE = re.compile(r"\s")
_LINE_BREAK = re.compile(r"\n")
_REST = re.compile(r"[^\s\"'`\\;|&]*")  # of a word, after a quote in it closed
_LIST_HEAD = re.compile(rf"{_QUOTE},\Z")  # after a command's name at the end of a word: ["mysql", starts a list
_BRACKET = re.compile(r"[\[(]+")  # all that stands before a command's name that starts a list without quotes: [curl, -u, ...]
# A pipe into something that reads a password from it. sudo's -S must be among its own options: `sudo pacman -S` is none.
# For the second reading the reader may stand on the next line too, and inside a quoted text (ssh me@db1 "cd /a && sudo -S
# ls"), where ; and & may come before it. Nothing here passes another pipe, and a quoted text ends at the next such quote,
# so no part of a text is read for more than one pipe, or for more than one quote of a kind.
_SUDO_STDIN = (r"sudo(?:[ \t]+(?:-[A-Za-z]*[CDghpRrTtu][ \t]+(?:\"[^\"\n]{0,200}\"|'[^'\n]{0,200}'|[^\s|]+)|-[A-Za-z-]+(?:=[^\s|]+)?)){0,6}"
               r"[ \t]+(?:-[A-Za-z]*S|--stdin)")
_FIRST_PIPED = re.compile(rf"(?<!\|)\|(?!\|)&?(?:[^\n|;&]|(?<=\\)\n){{0,{QUOTED_MAX}}}?(?:(?<![\w.-]){_SUDO_STDIN}|--password-stdin)")
_READER = rf"(?:(?:(?<![\w.-])|(?<=\|\\n)){_SUDO_STDIN}|--password-stdin)"
_PIPED = re.compile(
    rf"(?<!\|)\|(?!\|)&?(?:[ \t\r]*\n)?(?:[^\n|;&]|(?<=\\)\n){{0,{QUOTED_MAX}}}?"
    rf"(?:{_READER}|\"[^\"\n|]{{0,{QUOTED_MAX}}}?{_READER}|'[^'\n|]{{0,{QUOTED_MAX}}}?{_READER})")
_ECHOES = r"(?:echo|printf)(?:[ \t]+-[neE]+(?=[ \t]))*[ \t]+(?=\S)"
_FIRST_ECHO = re.compile(_FIRST_START + _ECHOES)
_ECHO = re.compile(_START + _ECHOES)
# httpie's -A bearer. The shared redactor hides the word after "bearer", which is mostly the flag -a here. The second reading
# needs that flag to find the token, so after the first one the redactor reads the text in parts, split at this.
_BEARER_TYPE = re.compile(r"((?<![\w-])(?:-A|--auth-type)[ \t=]*bearer)(?=\s)")
_FLAG_ITEM = re.compile(r"--?[\w-]+|authorization", re.IGNORECASE)  # a list item whose value is the next item
_SETTING_ITEM = re.compile(r"([\w.-]+)=.*", re.DOTALL)  # a list item that holds its value: --password=x, API_TOKEN=x
_redact: Callable[[str], str] | None = None


class RedactionUnavailable(RuntimeError):
    """scripts/staff_approvals.py could not be loaded, or the gateway's key not read, so nothing may be shown."""


class KeyUnreadable(RedactionUnavailable):
    """The gateway's key file is there, but its key could not be read."""


class CallUnread(RedactionUnavailable):
    """One call was asked for and what may hold it could not be read, so nobody can say it is gone. A subclass so that
    the route answers it as it does the others: 503 with this text, not stored."""


class _NotThere(FileNotFoundError):
    """A source that is not installed: nothing of it went unread."""


KEY_UNREADABLE = "the chat gateway's key file cannot be read"  # for a page that stays without the texts


# --------------------------------------------------------------------------- masking

def _redactor() -> Callable[[str], str]:
    global _redact
    if _redact is None:
        try:
            spec = importlib.util.spec_from_file_location("heartbeat_staff_approvals", REDACTOR)
            assert spec is not None and spec.loader is not None, REDACTOR
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            _redact = module.redact
        except Exception as exc:  # noqa: BLE001 - whatever is wrong with it, unmasked text must not go out
            raise RedactionUnavailable(f"tool calls are not shown: the code that hides secrets cannot be loaded ({type(exc).__name__})") from exc
    return _redact


def _key_to_hide() -> str | None:
    try:
        return gateway_key()
    except (OSError, ValueError) as exc:
        raise KeyUnreadable(f"not shown: {KEY_UNREADABLE}, so its key could not be hidden ({type(exc).__name__})") from exc


def without_gateway_key(value: Any) -> Any:
    """A text or JSON value without the chat gateway's own key, as the chat shows it (``orchestrator._without_key``)."""
    return _without_key(value, _key_to_hide())


# Where a terminal may wrap a key: the end of a row and the start of the next, with blanks and the lines of a box.
_ROW_BREAK = r"(?:[ \t\r|\u2500-\u259f]*\n[ \t\r|\u2500-\u259f]*)?"


@lru_cache(maxsize=4)
def _wrapped(key: str) -> re.Pattern[str]:
    return re.compile(_ROW_BREAK.join(map(re.escape, key)))


def screen_without_gateway_key(screen: str) -> str:
    """A terminal's text without the gateway's key, also where the key runs over several rows; the row breaks stay. For
    the text before it is split into rows: each row alone holds only a piece of such a key."""
    key = _key_to_hide()
    return _wrapped(key).sub(lambda found: REDACTED + "\n" * found[0].count("\n"), screen) if key else screen


def _clip(text: str) -> str:
    return text if len(text) <= 2 * CLIP else f"{text[:CLIP]}\n… {len(text) - 2 * CLIP} characters left out …\n{text[-CLIP:]}"


class _Arguments:
    """Reads the words of a command one by one and finds the passwords given by `_PASSWORD_FLAGS`. A command may run
    another one (docker exec db mysql ...), so every command named so far counts."""

    def __init__(self, *, first_reading: bool) -> None:
        self.first_reading = first_reading
        self.command, self.flags = (_FIRST_COMMAND, _FIRST_FLAGS) if first_reading else (_COMMAND, _PASSWORD_FLAGS)
        self.commands: set[str] = set()
        self.next: str | None = None  # whose password the next word is; "" when that word is just a flag's value
        self.last = ""  # the word before
        self.bearer = False  # http -A bearer: what -a gives is a token, not user:password (second reading only)

    def password_at(self, word: str) -> int | None:
        """Where the password in this word starts, or None when it holds none."""
        if word in ("-Abearer", "--auth-type=bearer") or (word == "bearer" and self.last in ("-A", "--auth-type")):
            self.bearer = not self.first_reading
        self.last = word
        if self.next is not None:
            name, self.next = self.next, None
            if name != "mongo" or not word.startswith("--"):  # mongosh -p --host db1 asks for the password
                return self._start(name, word, 0) if name else None
        command = next((found.lastgroup for found in self.command.finditer(word) if found.end() == len(word)), None)
        if command:
            self.commands.add(command)
        elif word == "login" and "docker" in self.commands:
            self.commands.add("login")
        if "sshpass" in self.commands and command != "sshpass":
            if word in ("-f", "-d", "-P"):
                self.next = ""
                return None
            if not word.startswith("-"):
                self.commands.discard("sshpass")  # the command it runs, whose -p is its own
        for name, flags in self.flags.items():
            flag = flags.match(word) if name in self.commands else None
            if flag and flag.end() < len(word):
                return self._start(name, word, flag.end())
            if flag:
                self.next = name
                return None
        return None

    def _start(self, name: str, word: str, at: int) -> int | None:
        if name == "openssl":  # pass:x; env:NAME and file:path hold no password
            return len("pass:") if word.startswith("pass:") and len(word) > len("pass:") else None
        if name not in ("curl", "http") or (name == "http" and self.bearer):
            return at
        colon = word.find(":", at)  # user:password; without a colon curl asks for the password
        if 0 <= colon < len(word) - 1:
            return colon + 1
        return at if colon > at else None  # key: with nothing after the colon is an API key; a lone : is no secret


def _closing(text: str, quote: str, at: int) -> int:
    """Where the next quote of that kind stands, or -1. With more backslashes before it, it is another kind."""
    at = text.find(quote, at)
    while at > 0 and text[at - 1] == "\\":
        at = text.find(quote, at + 1)
    return at


class _Ahead:
    """Where the next command, blank or quote stands. Each answer is kept until the reading has passed it, so a long text
    is not searched again and again. Ask for one thing at growing positions only."""

    def __init__(self, text: str) -> None:
        self.text = text
        self.known: dict[str, int] = {}

    def next(self, what: re.Pattern[str] | str, at: int) -> int:
        """The position of the next match, or of the next quote of that kind; the length of the text when there is none."""
        key = what if isinstance(what, str) else what.pattern
        if self.known.get(key, -1) < at:
            if isinstance(what, str):
                position = _closing(self.text, what, at)
            else:
                found = what.search(self.text, at)
                position = found.start() if found else -1
            self.known[key] = position if position >= 0 else len(self.text)
        return self.known[key]


def _body_end(ahead: _Ahead, stray: re.Match[str]) -> int:
    """For a stray quote inside a spliced body that goes on over a line break: where the word with the closing quote ends.
    0 when there is no such body, or when a command stands before that place. A blank after the stray quote means that this
    one closes the body: the next quote then belongs to something else. (Quotes behind more than 7 backslashes are left out, so only
    a few kinds are ever looked up.)"""
    text, quote, at = ahead.text, stray[0], stray.end()
    if len(quote) > 8 or _SPACE.match(text, at):
        return 0
    close = ahead.next(quote, at)
    if not ahead.next(_LINE_BREAK, at) < close < min(len(text), at + QUOTED_MAX):
        return 0
    rest = _REST.match(text, close + len(quote))
    end = rest.end() if rest else close + len(quote)
    return end if ahead.next(_COMMAND, stray.start()) >= end else 0


def _mask_piped(text: str, *, first_reading: bool) -> str:
    """Hides what echo or printf pipes into a command that reads a password: from the first echo on that line, since a
    password may hold a | or the word echo itself, and an earlier command on that line may hold it too. Each part of the
    text is read a fixed number of times."""
    shown: list[str] = []
    done = read = 0  # shown so far; read so far
    pipes, echoes = (_FIRST_PIPED, _FIRST_ECHO) if first_reading else (_PIPED, _ECHO)
    for pipe in pipes.finditer(text):
        line = text.rfind("\n", read, pipe.start())
        while line > read and text[line - 1] == "\\":  # a line continuation
            line = text.rfind("\n", read, line)
        echo = echoes.search(text, max(line + 1, read), pipe.start())
        read = pipe.end()
        if echo:
            piped = text[echo.end():pipe.start()].rstrip(" \t\r\n\\")
            shown += [text[done:echo.end()], HIDDEN]
            done = echo.end() + len(piped)
    return "".join([*shown, text[done:]])


def _mask_commands(text: str, depth: int = 0, *, first_reading: bool) -> str:
    """Hides passwords after short flags in the commands a text holds. It reads forwards only, so its time grows with
    the length of the text. The first reading stops at the line break in a spliced body and does not look for lists without
    quotes: the second does both, and can step over a password that way."""
    shown: list[str] = []
    done = at = 0  # shown so far; read so far
    ahead = _Ahead(text)
    names = _FIRST_COMMAND if first_reading else _COMMAND
    while command := names.search(text, at):
        at = command.end()
        arguments = _Arguments(first_reading=first_reading)
        arguments.password_at(command[0])
        closed: set[str] = set()  # the kinds of quotes that opened and closed in this command
        spliced = flagged = False  # flagged: a word with a hyphen was read
        resume = 0  # where to go on when the reading stops inside a spliced body
        while True:
            # '{"id":'$ID'}' stops at the quote before }. It cannot end a text around the command, because a quote of that
            # kind was already opened and closed inside it. So go on at the next space, unless a command stands before it.
            stray = _OPENING.match(text, at)
            if stray and (spliced or stray[0] in closed):
                # When the rest of that body runs over a line break, go on after the quote that closes it. But what stands
                # before the line break is read first: the stray quote may be the closing one, with -u right after it.
                end = _body_end(ahead, stray) if not first_reading and stray[0] in closed else 0
                resume = end or resume
                space = ahead.next(_SPACE, at)
                if text[space:space + 1] in (" ", "\t") and ahead.next(names, at) >= space:
                    at, spliced = space, True
                elif end:
                    at, spliced = end, True
                    continue
            item = _ITEM.match(text, at)
            argument = item or _ARGUMENT.match(text, at)
            if not argument:
                if resume <= at:
                    break
                at, spliced, arguments.next = resume, True, None
                continue
            start, at = argument.span("word")
            word, quote = argument["word"], argument["q"] or ""
            if quote and not item:
                closed.add(quote)
            opening = _OPENING.match(word)
            lead = len(opening[0]) if opening else 0
            tail = len(quote) if quote and word.endswith(quote) and len(word) >= lead + len(quote) else 0
            password = arguments.password_at(word[lead:len(word) - tail])
            flagged = flagged or word.startswith("-", lead)
            if password is not None:
                first, last = start + lead + password, at - tail
                inner = _OPENING.match(text, first, last)  # -p"two words": the quotes stay
                first = inner.end() if inner else first
                cut = text.find("\n", first + QUOTED_MAX, last)
                if not first_reading and text.startswith(f"{HIDDEN}\n", first, last):
                    cut = first + len(HIDDEN)  # the first reading stopped here: what follows is not hidden a second time
                if cut >= 0:
                    at = last = cut
                shown += [text[done:first], HIDDEN]
                done = last
            elif quote and (inner := names.search(word)):  # sh -c "mysql ..."
                if not item and _LIST_HEAD.match(word, inner.end()):  # http call ["mysql", "-p..."]: read that list by itself
                    at = start
                    break
                shown += [text[done:start], _mask_commands(word, depth + 1, first_reading=first_reading) if depth < NESTED_MAX else HIDDEN]
                done = at
            elif (not first_reading and not item and not flagged and (inner := names.search(word))
                  and word.startswith(",", inner.end()) and _BRACKET.fullmatch(word, 0, inner.start())):
                # http [curl, -u, ...]: the same without quotes. After a flag it is that command's own: curl -d [docker,linux]
                at = start
                break
    return "".join([*shown, text[done:]])


MEMO_MAX_TEXT = 8192  # a longer text is read afresh each time, so that the memo stays small


def _mask_patterns(text: str) -> str:
    """The pages mask the same texts on every read, so the answer for a short one is kept. It depends on the text and the
    redactor alone: the gateway's key is `_mask`'s business, which asks for it every time."""
    redact = _redactor()
    return (_kept_patterns if len(text) <= MEMO_MAX_TEXT else _read_patterns)(text, redact)


def _read_patterns(text: str, redact: Callable[[str], str]) -> str:
    text = _LONG_RUN.sub(lambda run: run[0][:RUN_MAX], text)
    text = _PRIVATE_KEY.sub(HIDDEN, text)  # first: the other rules would hide its first line only
    # Two readings. The first finds what the Console has hidden since before the second was added; the second finds more, but
    # can step over a password. It only sees what the first leaves, so together they never show more than the first alone.
    # The patterns that go by a name run after each reading: the second may hide the name (password:) and not its value.
    for first_reading in (True, False):
        text = _mask_commands(_mask_piped(text, first_reading=first_reading), first_reading=first_reading)
        for pattern, repl in EXTRA:
            text = pattern.sub(repl, text)
        # the word after -A bearer stays until the second time, which hides it
        text = "".join(map(redact, _BEARER_TYPE.split(text))) if first_reading else redact(text)
    return text


_kept_patterns = lru_cache(maxsize=8192)(_read_patterns)


def own_rules_hide(text: str) -> bool:
    """Whether this module's own rules hide a part of a name, such as a note's path (vault.py): both readings of
    `_mask_patterns` without the shared redactor, which takes the plain space in "Password manager" for a separator. It
    does not look for the gateway's key."""
    came = _LONG_RUN.sub(lambda run: run[0][:RUN_MAX], _clip(text))
    shown = _PRIVATE_KEY.sub(HIDDEN, came)
    for first_reading in (True, False):
        shown = _mask_commands(_mask_piped(shown, first_reading=first_reading), first_reading=first_reading)
        for pattern, repl in EXTRA:
            shown = pattern.sub(repl, shown)
    return shown != came


_PIECES = re.compile(r"\[(?:hidden|redacted)\]|[\s\S]")  # of a masked text: a mark counts as one character


def _mask(text: str) -> str:
    """The text without its secrets and without the gateway's key. The patterns find a password by what stands around it,
    so they must read the key where it stood: at "[redacted]" they can take a list for ended, and miss the password after
    it. So they read the text as it came, and with the key put back, because some pages take it out before they mask. But
    they may hide a part of the key only. So they also read the text with a plain word in the key's place, and what is
    shown is what all these readings show."""
    _redactor()  # first: without it nothing may be shown, whatever the key
    key = _key_to_hide()
    came = _clip(text)
    shown = _mask_patterns(came)
    if not key:
        return shown
    # each word is as long as what it replaces, so that every reading of a long text is cut at the same place
    short, word = (f"x{'0' * (len(replaced) - 2)}x" for replaced in (REDACTED, key))
    plain = _clip(_without_key(text.replace(REDACTED, short), key).replace(REDACTED, word))
    if plain == came:  # no key in it, and no "[redacted]"
        return shown
    shown = _without_key(shown, key)
    if (was := _with_key(came)) != came:
        shown = _in_both(shown, _without_key(_mask_patterns(was), key))
    return _in_both(shown, _without_key(_without_key(_mask_patterns(plain), word), short))


def _with_key(text: str) -> str:
    """The text as it was before a page put "[redacted]" where the gateway's key stood."""
    return text.replace(REDACTED, _key_to_hide() or REDACTED) if REDACTED in text else text


def _in_both(one: str, other: str) -> str:
    """What two maskings of a text both show. Line by line, so that a difference hides nothing on other lines; as a whole
    when only one of them hides a line break."""
    if one.count("\n") != other.count("\n"):
        return _shared(one, other)
    return "\n".join(b if a == b else _shared(a, b) for a, b in zip(one.split("\n"), other.split("\n"), strict=True))


def _shared(one: str, other: str) -> str:
    """The start and the end that both have; all that stands between these is hidden."""
    a, b = _PIECES.findall(one), _PIECES.findall(other)
    start = _alike(a, b)
    end = _alike(a[start:][::-1], b[start:][::-1])
    if start + end == len(b):  # the first one only shows more, and the mark that is there stands for it
        return other
    if start + end == len(a):
        return one
    return "".join([*b[:start], HIDDEN, *b[len(b) - end:]])


def _alike(one: list[str], other: list[str]) -> int:
    """How many pieces are the same from the start on. The two marks are: a pattern may have hidden the key."""
    marks = (HIDDEN, REDACTED)
    return next((at for at, (a, b) in enumerate(zip(one, other)) if a != b and not (a in marks and b in marks)),
                min(len(one), len(other)))


def _names_a_secret(key: str) -> bool:
    """Whether the patterns hide what stands behind this name. The gateway's key in it does not make it such a name."""
    return any(_mask_patterns(_clip(text)) != text for text in {f"{key}=x", _with_key(f"{key}=x")})


def _mask_value(value: Any, depth: int = 0) -> Any:
    """JSON with every string masked, and everything under a name like ``password`` hidden whole. A string that is
    itself JSON is masked as JSON: its quotes are escaped, which would hide a secret from the patterns."""
    if depth > 12:
        return "…"
    if isinstance(value, dict):
        return {_mask(str(k)): HIDDEN if v is not None and _names_a_secret(str(k)) else _mask_value(v, depth + 1) for k, v in value.items()}
    if isinstance(value, list):
        return _mask_list(value, depth)
    if isinstance(value, str):
        inner = _json(value)
        return json.dumps(_mask_value(inner, depth + 1), ensure_ascii=False) if inner is not None else _mask(value)
    return value


def _mask_list(items: list[Any], depth: int) -> list[Any]:
    """A list may be a command's arguments, so the item after a flag like ``--password`` is hidden whole. When that item
    is such a flag itself, the one after it is hidden too. Short flags go by the command's name (`_Arguments`), in both
    readings of `_mask_patterns`, each with the items as they came and with the gateway's key put back: an item is hidden
    from the earliest place any of them gives."""
    shown: list[Any] = []
    hide = False
    readings = [(_Arguments(first_reading=first), see) for first in (True, False) for see in (str, _with_key)]
    for item in items:
        text = _with_key(item) if isinstance(item, str) else ""
        setting = _SETTING_ITEM.fullmatch(text)
        found = [arguments.password_at(see(str(item))) for arguments, see in readings] if isinstance(item, (str, int, float)) else []
        password = min((at for at in found if at is not None), default=None)
        if hide and item is not None:
            shown.append(HIDDEN)
        elif password is not None:
            # a password can start inside the gateway's key (user:password): then no part of the key may be left before it
            key_at = without_gateway_key(str(item)).find(REDACTED)
            shown.append(_mask(str(item)[:password if key_at < 0 else min(password, key_at)]) + HIDDEN)
        elif setting and _names_a_secret(setting[1]):
            shown.append(f"{_mask(setting[1])}={HIDDEN}")
        else:
            shown.append(_mask_value(item, depth + 1))
        hide = bool(_FLAG_ITEM.fullmatch(text)) and _names_a_secret(text)
    return shown


def _json(text: str) -> Any:
    """The object or list a text holds, else None."""
    if not text.lstrip().startswith(("{", "[")):
        return None
    try:
        found = json.loads(text)
    except (ValueError, RecursionError):
        return None
    return found if isinstance(found, (dict, list)) else None


def _shown(text: str) -> str:
    """Masked text, cut to its start and end. Masking comes first: a secret cut in half would no longer match."""
    if len(text) <= TEXT_MAX:
        return text
    head, tail = TEXT_MAX * 2 // 3, TEXT_MAX // 3
    return f"{text[:head]}\n… {len(text) - head - tail} characters left out …\n{text[-tail:]}"


def _input_text(args: Any) -> str | None:
    """A call's arguments as ``name: value`` lines (strings as they are, so a command keeps its line breaks)."""
    if args in (None, "", {}):
        return None
    if isinstance(args, dict):
        return _shown("\n".join(f"{k}: {v if isinstance(v, str) else util.json_dumps(v)}" for k, v in _mask_value(args).items()))
    return _shown(_mask(args) if isinstance(args, str) else json.dumps(_mask_value(args), ensure_ascii=False, indent=2))


def _output_text(output: str | None) -> str | None:
    if output is None or not output.strip():
        return None
    text = readable_result(output)
    data = _json(text)
    return _shown(_mask(text) if data is None else json.dumps(_mask_value(data), ensure_ascii=False, indent=2))


def _label(args: Any) -> str:
    """One line that says what the call was about: its command, path, query, ..., else all its arguments."""
    if isinstance(args, dict):
        key = next((k for k in LABEL_KEYS if isinstance(args.get(k), str) and args[k].strip()), None)
        if key is not None:
            return _one_line(_mask(args[key]), LABEL_MAX)
        return _one_line(util.json_dumps(_mask_value(args)), LABEL_MAX) if args else ""
    return _one_line(_mask(args), LABEL_MAX) if isinstance(args, str) else ""


# --------------------------------------------------------------------------- calls

@dataclass
class _Call:
    id: str
    tool: str
    args: Any
    started_at: float
    ended_at: float | None = None
    failed: bool = False
    output: str | None = None

    def public(self, *, full: bool) -> dict[str, Any]:
        ended = self.ended_at
        shown: dict[str, Any] = {
            "id": self.id, "tool": _mask(self.tool) or "?", "label": _label(self.args),
            "status": "pending" if ended is None else "error" if self.failed else "ok",
            "started_at": self.started_at, "ended_at": ended,
            "duration_s": None if ended is None else round(max(0.0, ended - self.started_at), 3),
        }
        if full:
            shown.update(input=_input_text(self.args), output=_output_text(self.output))
        return shown


class _Transcript:
    """The calls found in one agent's transcript, by id: a repeated call or result counts once."""

    def __init__(self, truncated: bool = False) -> None:
        self.calls: dict[str, _Call] = {}
        self.truncated = truncated
        self.cwd: str | None = None

    def start(self, call_id: Any, tool: Any, args: Any, at: float | None) -> None:
        if isinstance(call_id, str) and call_id and at is not None and call_id not in self.calls:
            self.calls[call_id] = _Call(call_id, str(tool or ""), args, at)

    def end(self, call_id: Any, output: str, failed: bool, at: float | None) -> None:
        call = self.calls.get(call_id) if isinstance(call_id, str) else None
        if call is not None and call.ended_at is None and at is not None:
            call.ended_at, call.output, call.failed = at, output, failed


@dataclass
class _Agent:
    """An agent seen in the last hour; `read` opens its transcript."""

    id: str
    source: str
    agent: str
    session_id: str
    last: float
    read: Callable[[], _Transcript]
    title: str | None = None
    cwd: str | None = None
    parent: str | None = None


def _epoch(value: Any) -> float | None:
    parsed = util.parse_iso(value)
    return parsed.timestamp() if parsed else None


# --------------------------------------------------------------------------- transcript files (Claude Code, Codex)

def _read_end(path: Path) -> tuple[list[bytes], bool]:
    """The whole lines in the last TAIL_BYTES of a regular file (never through a link), and whether more came before."""
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as fh:
        info = os.fstat(fh.fileno())
        if not stat.S_ISREG(info.st_mode):
            raise OSError("not a regular file")
        start = max(0, info.st_size - TAIL_BYTES)
        fh.seek(start)
        lines = fh.read(TAIL_BYTES).split(b"\n")
    return (lines[1:], True) if start else (lines, False)


def _objects(lines: Iterable[bytes], *words: bytes) -> Iterable[dict[str, Any]]:
    """The JSON objects on the lines that hold one of `words`; malformed lines are skipped."""
    for line in lines:
        if not any(word in line for word in words):
            continue
        try:
            found = json.loads(line)
        except (ValueError, RecursionError):
            continue
        if isinstance(found, dict):
            yield found


def _read_claude(path: Path) -> _Transcript:
    lines, truncated = _read_end(path)
    out = _Transcript(truncated)
    for row in _objects(lines, b'"tool_use"', b'"tool_result"'):
        message = row.get("message")
        content = message.get("content") if isinstance(message, dict) else None
        if not isinstance(content, list):
            continue
        if isinstance(row.get("cwd"), str):
            out.cwd = row["cwd"]
        at = _epoch(row.get("timestamp"))
        for block in content:
            kind = block.get("type") if isinstance(block, dict) else None
            if kind == "tool_use":
                out.start(block.get("id"), block.get("name"), block.get("input"), at)
            elif kind == "tool_result":
                out.end(block.get("tool_use_id"), claude_code._block_text(block) or "", block.get("is_error") is True, at)
    return out


_CODEX_EXIT = re.compile(r"^(?:Process exited with code|Exit code:)\s*(-?\d+)", re.MULTILINE)
_CODEX_SCRIPT = re.compile(r"^Script (?:failed|error|terminated)\b")
_CWD = re.compile(rb'"cwd"\s*:\s*("(?:[^"\\]|\\.)*")')


def _codex_failed(text: str) -> bool:
    """Codex reports how a command ended in lines above ``Output:``, or in ``metadata.exit_code``."""
    data = _json(text)
    if isinstance(data, dict):
        meta = data.get("metadata")
        return isinstance(meta, dict) and meta.get("exit_code") not in (None, 0)
    header = text.split("\nOutput:", 1)[0][:1000]
    code = _CODEX_EXIT.search(header)
    return int(code.group(1)) != 0 if code else bool(_CODEX_SCRIPT.match(header))


def _read_codex(path: Path) -> _Transcript:
    lines, truncated = _read_end(path)
    out = _Transcript(truncated)
    for row in _objects(lines, b"tool_call", b"function_call", b'"turn_context"'):
        payload = row.get("payload")
        if not isinstance(payload, dict):
            continue
        kind, at = payload.get("type"), _epoch(row.get("timestamp"))
        if row.get("type") == "turn_context":
            out.cwd = payload["cwd"] if isinstance(payload.get("cwd"), str) else out.cwd
        elif row.get("type") != "response_item":
            continue
        elif kind in ("function_call", "custom_tool_call"):
            raw = payload.get("arguments") if kind == "function_call" else payload.get("input")
            args = _json(raw) if isinstance(raw, str) else raw
            out.start(payload.get("call_id"), payload.get("name"), raw if args is None else args, at)
        elif kind in ("function_call_output", "custom_tool_call_output"):
            text = codex._content_text(payload.get("output"))
            out.end(payload.get("call_id"), text, _codex_failed(text), at)
    if out.cwd is None:
        head = office._read_regular(path, HEAD_BYTES)
        found = _CWD.search(head[0]) if head else None
        out.cwd = json.loads(found.group(1)) if found else None
    return out


def _touched(paths: Iterable[Path], since: float) -> Iterable[tuple[Path, float]]:
    for path in paths:
        try:
            changed = path.stat(follow_symlinks=False).st_mtime
        except OSError:
            continue
        if changed >= since:
            yield path, changed


def _must_list(folder: Path) -> None:
    """Raises unless the folder can be listed: the sources' own listing takes one that cannot for an empty one."""
    try:
        with os.scandir(folder):
            pass
    except FileNotFoundError as exc:
        raise _NotThere(f"{folder} is not there") from exc


def _is_folder(entry: os.DirEntry[str], links: bool) -> bool:
    try:
        return entry.is_dir(follow_symlinks=links)
    except OSError as exc:
        # A link through a plain file, or a link the system will not follow (a loop, or too many links); the reader
        # cannot open it either. Anything else is a target left unread.
        if exc.errno in (errno.ELOOP, errno.ENOTDIR):
            return False
        raise


def _subfolders(folder: str, failed: Counter[str], *, links: bool) -> list[str]:
    """The folders in `folder`. One that cannot be listed is counted in `failed` by why: the sources' own listing skips
    it without a word. `links`: whether that listing follows a link to a folder."""
    try:
        with os.scandir(folder) as entries:
            found = list(entries)
        os.stat(os.path.join(folder, "."))  # without search permission the names are listed, but nothing can be read
        return [entry.path for entry in found if _is_folder(entry, links)]
    except (FileNotFoundError, NotADirectoryError):
        return []
    except OSError as exc:
        if exc.errno != errno.ELOOP:  # `folder` may be such a link itself, as a ``subagents`` can be
            failed[exc.strerror or type(exc).__name__] += 1
        return []


def _unlisted(failed: Counter[str]) -> list[str]:
    """The problems to name for those folders. Without their paths, which would reach the page."""
    return [f"{'a folder' if count == 1 else f'{count} folders'} cannot be listed: {why}" for why, count in failed.items()]


def _claude_agents(sources: Sources, since: float, problems: list[str]) -> list[_Agent]:
    source = sources.claude_code
    _must_list(source.projects_dir)
    failed: Counter[str] = Counter()
    for project in _subfolders(str(source.projects_dir), failed, links=True):
        for session in _subfolders(project, failed, links=True):
            _subfolders(os.path.join(session, "subagents"), failed, links=True)
    problems += _unlisted(failed)
    agents = [_Agent(f"claude_code:{p.stem}", "claude_code", "Claude Code", p.stem, at, lambda p=p: _read_claude(p))
              for p, at in _touched(source._session_files(), since)]
    for path, at in _touched(source.projects_dir.glob("*/*/subagents/*.jsonl"), since):
        session = path.parent.parent.name
        agents.append(_Agent(f"claude_code:{session}/{path.stem}", "claude_code", "Claude Code helper", path.stem, at,
                             lambda p=path: _read_claude(p), parent=f"claude_code:{session}"))
    return agents


def _codex_agents(sources: Sources, since: float, problems: list[str]) -> list[_Agent]:
    source = sources.codex
    _must_list(source.sessions_dir)
    failed: Counter[str] = Counter()
    folders = [str(source.sessions_dir)]
    while folders:
        folders += _subfolders(folders.pop(), failed, links=False)
    problems += _unlisted(failed)
    return [_Agent(f"codex:{codex._id_from_filename(p)}", "codex", "Codex", codex._id_from_filename(p), at, lambda p=p: _read_codex(p))
            for p, at in _touched(source._session_files(), since)]


# --------------------------------------------------------------------------- Hermes

_HERMES_SQL = f"""
    SELECT role, tool_call_id, timestamp,
           CASE WHEN length(tool_calls) <= {HERMES_CALLS_CHARS} THEN tool_calls END AS tool_calls,
           CASE WHEN role != 'tool' THEN NULL WHEN length(content) <= {2 * CLIP} THEN content
                ELSE substr(content, 1, {CLIP}) || char(10) || '…' || char(10) || substr(content, -{CLIP}) END AS content
    FROM messages
    WHERE session_id = ? AND timestamp >= ? AND (role = 'tool' OR (role = 'assistant' AND tool_calls IS NOT NULL))
    ORDER BY timestamp DESC, id DESC LIMIT ?
"""
_EXIT_CODE = re.compile(r'"exit_code"\s*:\s*(-?\d+)')


def _hermes_failed(content: str) -> bool:
    """chat_sessions' rule (an ``error``, or a non-zero ``exit_code``); a cut result is no JSON, so its end is searched."""
    data = _json(content)
    if isinstance(data, dict):
        return data.get("error") not in (None, "", False) or data.get("exit_code") not in (None, 0)
    codes = _EXIT_CODE.findall(content[-400:]) if data is None and content.lstrip().startswith("{") else []
    return bool(codes) and int(codes[-1]) != 0


def _read_hermes(db: Path, session_id: str, since: float) -> _Transcript:
    with closing(HermesSource._connect(db)) as con:
        rows = con.execute(_HERMES_SQL, (session_id, since, HERMES_ROWS)).fetchall()
    out = _Transcript(len(rows) == HERMES_ROWS)
    for row in reversed(rows):
        if row["role"] == "tool":
            content = row["content"] or ""
            out.end(row["tool_call_id"], content, _hermes_failed(content), float(row["timestamp"]))
            continue
        if row["tool_calls"] is None:
            out.truncated = True
            continue
        calls = _json(row["tool_calls"])
        for call in calls if isinstance(calls, list) else []:
            function = call.get("function") if isinstance(call, dict) else None
            if not isinstance(function, dict):
                continue
            raw = function.get("arguments")
            args = _json(raw) if isinstance(raw, str) else raw
            out.start(call.get("id") or call.get("call_id"), function.get("name"), raw if args is None else args, float(row["timestamp"]))
    return out


def _profile_unread(profile: str) -> str:
    """How each problem of one profile starts: a call asked for in another profile is not unknown because of it."""
    return f"the {profile} profile cannot be read: "


def _hermes_agents(sources: Sources, since: float, problems: list[str]) -> list[_Agent]:
    root = sources.hermes.home
    agents: list[_Agent] = []
    found = False
    for home in background_agents.hermes_homes(root):
        db = home / "state.db"
        profile = "default" if home == root else home.name
        try:
            mode = os.stat(db).st_mode  # not is_file(), which can say no for one that may not be looked at
        except FileNotFoundError:
            continue
        except OSError as exc:
            problems.append(_profile_unread(profile) + (exc.strerror or type(exc).__name__))
            continue
        if not stat.S_ISREG(mode):
            problems.append(_profile_unread(profile) + "state.db is not a file")
            continue
        try:
            with closing(HermesSource._connect(db)) as con:
                rows = con.execute(HermesSource._SESSION_SQL, (MAX_LANES + 1,)).fetchall()
        except sqlite3.Error as exc:
            problems.append(_profile_unread(profile) + _sqlite_reason(exc))
            continue
        found = True
        name = CHIEF if profile == office.CHIEF_PROFILE else "Hermes" if profile == "default" else f"Hermes ({profile})"
        for row in rows:
            if row["last_active"] is None or float(row["last_active"]) < since:
                continue
            sid = str(row["id"])
            agents.append(_Agent(f"hermes:{profile}/{sid}", "hermes", f"{name} helper" if row["source"] == "subagent" else name, sid,
                                 float(row["last_active"]), lambda db=db, sid=sid: _read_hermes(db, sid, since),
                                 title=row["title"], cwd=row["cwd"]))
    if not found:
        if problems:
            raise OSError("; ".join(problems))
        raise _NotThere(f"{root / 'state.db'} is not there")
    return agents


# --------------------------------------------------------------------------- the document

def _agents(sources: Sources, since: float) -> tuple[list[_Agent], dict[str, dict[str, Any]], dict[str, list[str]]]:
    """Every agent active since then, newest first; per source whether it was read, and the problems met."""
    problems: dict[str, list[str]] = {"hermes": [], "claude_code": [], "codex": []}
    status: dict[str, dict[str, Any]] = {}
    agents: list[_Agent] = []
    collect: dict[str, Callable[[], list[_Agent]]] = {
        "hermes": lambda: _hermes_agents(sources, since, problems["hermes"]),
        "claude_code": lambda: _claude_agents(sources, since, problems["claude_code"]),
        "codex": lambda: _codex_agents(sources, since, problems["codex"]),
    }
    for name, run in collect.items():
        status[name] = {"source": name, "available": True, "error": None}
        try:
            agents += run()
        except Exception as exc:  # noqa: BLE001 - one broken store must not hide the others
            status[name]["available"] = False
            if isinstance(exc, _NotThere):
                status[name]["unread"] = False
            # an OSError's own text names the path; its strerror does not
            problems[name] = [(exc.strerror if isinstance(exc, OSError) else None) or str(exc) or type(exc).__name__]
    agents.sort(key=lambda a: a.last, reverse=True)
    return agents, status, problems


def _lane(agent: _Agent, transcript: _Transcript, calls: list[_Call], *, full: bool) -> dict[str, Any]:
    cwd = agent.cwd or transcript.cwd
    title = agent.title or (Path(cwd).name if cwd else None)
    return {"id": agent.id, "source": agent.source, "agent": agent.agent, "title": _one_line(_mask(title), LABEL_MAX) if title else None,
            "cwd": _mask(cwd) if cwd else None, "session_id": agent.session_id, "parent": agent.parent, "last_activity_at": agent.last,
            "truncated": transcript.truncated or len(calls) > MAX_CALLS,
            "calls": [c.public(full=full) for c in calls[-MAX_CALLS:]]}


def _in_window(calls: Iterable[_Call], cutoff: float) -> list[_Call]:
    """The calls that overlap the window, oldest first. A call without a result overlaps it while it may still run. One
    from before the window does not once the agent has gone on to later calls: it was abandoned, not left running."""
    calls = sorted(calls, key=lambda c: c.started_at)
    newest = calls[-1].started_at if calls else 0.0
    return [c for c in calls if (c.ended_at >= cutoff if c.ended_at is not None
                                 else c.started_at >= cutoff or newest - c.started_at <= SAME_TURN_S)]


def _in_order(lanes: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """By name, not by activity, so lanes stay put between polls; a helper comes right after its parent."""
    lanes.sort(key=lambda lane: (lane["agent"], lane["title"] or "", lane["id"]))
    known = {lane["id"] for lane in lanes}
    ordered: list[dict[str, Any]] = []
    for lane in lanes:
        if lane["parent"] not in known:
            ordered += [lane, *(child for child in lanes if child["parent"] == lane["id"])]
    return ordered


def _document(now: float, minutes: int, lanes: list[dict[str, Any]], left_out: int, status: dict[str, dict[str, Any]],
              problems: dict[str, list[str]]) -> dict[str, Any]:
    for name, found in problems.items():
        status[name]["error"] = _mask("; ".join(found[:3])) or None
        if status[name]["error"]:  # whatever went wrong left something unread, unless the source is not there
            status[name].setdefault("unread", True)
    return {"generated_at": util.epoch_to_iso(now), "now": now, "minutes": minutes, "lanes": lanes, "lanes_left_out": left_out,
            "sources": list(status.values())}


def build_tool_calls(sources: Sources, minutes: int, now: float) -> dict[str, Any]:
    """Every agent with a call in the last `minutes`, as lanes. Inputs and outputs are left to `find_tool_call`."""
    _redactor()  # first: without it nothing may be shown
    agents, status, problems = _agents(sources, now - MAX_MINUTES * 60)
    cutoff = now - minutes * 60
    lanes = []
    for agent in agents[:MAX_LANES]:
        try:
            transcript = agent.read()
        except (OSError, sqlite3.Error) as exc:
            problems[agent.source].append(f"{agent.session_id} cannot be read: {_why(exc)}")
            continue
        calls = _in_window(transcript.calls.values(), cutoff)
        if calls:
            lanes.append(_lane(agent, transcript, calls, full=False))
    if sources.antigravity.db_path.is_file():
        # never read, by design: named as not shown, but it does not make the other lanes unknown
        status["antigravity"] = {"source": "antigravity", "available": False, "unread": False,
                                 "error": "its tool calls are stored in a form the Console cannot read"}
    return _document(now, minutes, _in_order(lanes), max(0, len(agents) - MAX_LANES), status, problems)


_SOURCE_NAMES = {"hermes": "Hermes", "claude_code": "Claude Code", "codex": "Codex"}


def _unread(source: str, reason: str) -> CallUnread:
    return CallUnread(_mask(f"tool call unknown: {_SOURCE_NAMES[source]} could not be read: {reason}"))


def _why(exc: OSError | sqlite3.Error) -> str:
    # SQLite's own text can quote a message; an OSError without a strerror is _read_end's own sentence
    return _sqlite_reason(exc) if isinstance(exc, sqlite3.Error) else str(exc.strerror or exc)


def find_tool_call(sources: Sources, lane: str, call: str, now: float) -> dict[str, Any] | None:
    """The same document with that one call, its input and its output; None when it is not (or no longer) there, and
    CallUnread when that cannot be told. `lane` is only compared with the agents found, never used as a path."""
    _redactor()
    agents, status, problems = _agents(sources, now - MAX_MINUTES * 60)
    agent = next((a for a in agents if a.id == lane), None)
    if agent is None:
        source, _, rest = lane.partition(":")
        found_problems = problems.get(source, [])
        profile, slash, _ = rest.partition("/")
        if source == "hermes" and slash and status[source]["available"]:  # some profile was read: only the lane's own counts
            found_problems = [p for p in found_problems if p.startswith(_profile_unread(profile))]
        if found_problems and status[source].get("unread", True):
            raise _unread(source, "; ".join(found_problems[:3]))
        return None
    try:
        transcript = agent.read()
    except (OSError, sqlite3.Error) as exc:
        raise _unread(agent.source, _why(exc)) from exc
    found = transcript.calls.get(call)
    return _document(now, MAX_MINUTES, [_lane(agent, transcript, [found], full=True)], 0, status, problems) if found else None
