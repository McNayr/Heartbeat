"""GET /api/vault/*: browse, search and read the Obsidian vault in the Console. The routes in this file are read-only.

The Console's writes to the vault are elsewhere: a task's status (vault_write.py), the answer to a question
(questions.py), the text of a note (vault_note_write.py), and making a new note and undoing that (vault_note_new.py).
All are off by default, and one switch, ``HEARTBEAT_CONSOLE_VAULT_WRITE``, turns on all four together.

Nothing here resolves vault paths or lists secret patterns itself. Both come from the configured Heartbeat
workspace (``HEARTBEAT_WORKSPACE``), loaded from source on first use and again when the file changes:

* ``scripts/vault_brain.py``: the vault's location (``integrations/obsidian/vault_sync.json``), the confined
  path resolver (refuses absolute paths, ``..``, dot-folders, dot-files and symlinks), note listing, search
  and related notes;
* ``scripts/vault_sync.py``: ``HOLD_PATTERNS``, the secret patterns the sync holds back; matches are masked here.

Without either script nothing is served (fail closed). Only ``.md`` files are read.

Search keeps each note's masked text in memory (never on disk) until the note or ``vault_sync.py`` changes. After
``/tree`` answers, one background thread fills that cache; between notes it waits while a live view is worked out
(``warming_waits``), as both mask every note and Python runs only one of them at a time.

The chat gateway's own key needs no pattern: it is masked wherever it stands. While its file is there but cannot be
read, the vault is not served either.

A note whose path looks like a secret, to this mask or to the tool calls' own rules (``tool_calls.own_rules_hide``,
which also read each folder's name and the bare file name by themselves), is left out everywhere. Each answer is kept
in memory until the patterns or the key change. When the Console's masking code cannot be loaded, the vault is not
served.

Passwords. The text after a label is masked to the end of the line when the label (password, passwd, passphrase,
passcode, pwd, contraseña, PIN, PIN code/number; also inside a name such as ``DB_PASSWORD``, but not the word
``NOPASSWD`` of sudoers) stands right before ``:`` or ``=``. Only spaces, quotes, emphasis marks or one ``(…)`` may
come between, so "password manager: …" is prose. The text stays when it is a whole ``[[link]]``, a placeholder such
as "none", only a token that is masked already, or a sentence that starts with a word in ``PROSE_STARTS`` ("ask
Dana") and holds no word with a symbol, with letters and digits mixed, or with four digits in a row. After a PIN
label it also stays when it holds no four digits in a row, because "pin" is a developer word too. Text that stays is
searched for later labels on the same line.

Known misses: a password with no label or no ``:``/``=`` ("the password is …", table cells) or inside that ``(…)``; a
label with more words before the separator ("password for the router: …") or an invisible character there; a value on
a following line (block value, wrapped quote, and a list except in the properties ``/note`` returns); a passphrase of
plain words that starts with a ``PROSE_STARTS`` word; a PIN with fewer digits, with gaps ("48 21") or with letters;
other labels and languages. Also not seen: a secret split across lines. Known over-masking: code such as ``password:
str``; a sentence with a year in it ("password: reset in 2024"); a version or commit with four digits in a row after
``pin:``.
"""

from __future__ import annotations

import errno
import html
import logging
import re
import stat
import sys
import threading
from collections import OrderedDict
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from types import ModuleType
from typing import Any

from fastapi import APIRouter, BackgroundTasks, Query, Request, Response
from fastapi.responses import JSONResponse

from . import tool_calls
from .orchestrator import REDACTED, _without_key

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/vault")

MAX_NOTE_BYTES = 2_000_000
MAX_UNREAD_NAMED = 3  # folders that could not be read, by name; the rest are counted
SCRIPTS = ("vault_brain.py", "vault_sync.py")
# What is answered when something cannot be read. An error's own text can hold a full path, so it goes to the server's
# log only (`Vault.log`)
NOTE_UNREAD = "Unknown: this note, or the folder it is in, could not be read."
VAULT_UNREAD = "The vault could not be read. Details are in the server's log."
VAULT_NOT_FOUND = ("The vault could not be opened: its folder is missing, cannot be read, or is not set in the "
                   "Heartbeat workspace.")
VAULT_NOT_OPENED = "The vault could not be opened. Details are in the server's log."
SEARCH_FAILED = "The search could not be worked out. Details are in the server's log."
# the script finds no index too when its folder is locked, so this does not say that there is none
RELATED_NONE = ("Unknown: no Smart Connections entry for this note could be read. Smart Connections adds a missing one "
                "while Obsidian runs.")
RELATED_UNREAD = "Unknown: the Smart Connections index could not be read."
# bound of the masked text kept for search. Keep it well above the vault's size: every search reads every note
# in the same order, so a smaller bound would drop each note just before it is needed again
CACHE_MAX_BYTES = 256_000_000
# bound of the remembered answers of `Vault.listable`, for the same reason well above the number of files
LISTABLE_MAX = 50_000
LISTABLE_NAME_MAX = 1000  # a longer name is tested each time; no route takes a longer path
# HOLD_PATTERNS only spots a private key's first line, so the whole block is masked here (to the end when cut off)
PRIVATE_KEY_BLOCK = re.compile(
    r"-----BEGIN [A-Z ]*PRIVATE KEY(?: BLOCK)?-----.*?(?:-----END [A-Z ]*PRIVATE KEY(?: BLOCK)?-----|\Z)", re.S
)
KEY_EDGE = re.compile(r"-----(BEGIN|END) [A-Z ]*PRIVATE KEY(?: BLOCK)?-----")

# a password label right before ':' or '=' (see the module docstring); the counts are bounded so that a long run of
# emphasis marks cannot make the match slow. [^\S\n] is any space inside a line, also a non-breaking one
LABELLED = re.compile(
    r"(?P<label>pass(?:word|phrase|code)s?|(?<!(?<![a-z])no)passwds?|pwd|contraseñas?"
    r"|(?<![a-z])(?P<pin>pin)(?:(?:[^\S\n]|[_-])?(?:code|number))?)"
    r"""(?![a-z])\d{0,4}["'`*_~\])]{0,8}(?:[^\S\n]{0,4}\([^()\n]{0,40}\))?(?:[^\S\n]|[*_]){0,20}"""
    r"(?:::|:=|=>|==|=|:)[^\S\n]*(?:(?:\*\*|__|~~)(?=[^\S\n]|$)[^\S\n]*)?(?=\S)",  # the value starts here
    re.I,
)
LABEL_HINTS = ("pass", "pwd", "pin", "contrase")  # cheap test before the pattern above runs
PROSE_STARTS = frozenset("""
a an and ask at be call change check click contact enter find from get go held her his in is it kept lives look
managed my never no not on open our request required reset rotate rotated same saved see sent set shared should
stored the their to type use visit was will with your
""".split())
# the first word of a value that holds more words
FIRST_WORD = re.compile(r"""[\s*_~`"'|]*+([a-z]+),*+(?=\s)[\s*_~`"'|]*+.""", re.I)
WORD = re.compile(r"\S+")
FOUR_DIGITS = re.compile(r"\d{4}")
# quotes, emphasis, brackets and the marks of a sentence: around a word, but no password by themselves
PUNCTUATION = ".,;:!?()[]{}<>*_~`\"'|"
# secrets that are masked already, with only punctuation between them. No "‹" inside one, so that a row of unclosed
# markers is not read again and again
MARKERS = re.compile(r"""‹masked: [^‹›\n]*›(?:[\s.,;:!?()\[\]{}<>*_~`"'|/\\–—-]*‹masked: [^‹›\n]*›)*""")
KEY_MARK = "‹masked: gateway key›"
PLACEHOLDERS = frozenset(("none", "n/a", "tbd", "todo", "unknown", "redacted", "required", "optional", "-", "—"))
# escapes that YAML, JSON, Markdown and HTML turn back into the plain character
ESCAPE = re.compile(r"\\(?:u([0-9a-fA-F]{4})|x([0-9a-fA-F]{2})|U([0-9a-fA-F]{8})|([ntr])|([!-/:-@\[-`{-~]))")
LONG_NUMBER = re.compile(r"&#([0-9]{8,});?")

_modules: dict[Path, tuple[int, ModuleType]] = {}
_modules_lock = threading.Lock()


class Unavailable(Exception):
    """The vault cannot be served; the text says why, without a path, and may be shown."""


def _load(path: Path) -> ModuleType:
    """A workspace script as a module. Compiled here so no ``__pycache__`` is written into the workspace."""
    mtime = path.stat().st_mtime_ns
    with _modules_lock:
        cached = _modules.get(path)
        if cached and cached[0] == mtime:
            return cached[1]
        name = f"heartbeat_vault_{path.stem}_{abs(hash(str(path)))}"
        module = ModuleType(name)
        module.__file__ = str(path)
        sys.modules[name] = module  # dataclasses look their module up while it runs
        exec(compile(path.read_bytes(), str(path), "exec", dont_inherit=True), module.__dict__)  # noqa: S102
        _modules[path] = (mtime, module)
        return module


class _MaskedCache:
    """Masked note texts, least recently used dropped first. One entry per file; its stamp says what it was
    masked from, so a changed note or pattern file does not match."""

    def __init__(self) -> None:
        self.entries: OrderedDict[Path, tuple[tuple[Any, ...], str]] = OrderedDict()
        self.size = 0
        self._lock = threading.Lock()

    def get(self, file: Path, stamp: tuple[Any, ...]) -> str | None:
        with self._lock:
            entry = self.entries.get(file)
            if entry is None or entry[0] != stamp:
                return None
            self.entries.move_to_end(file)
            return entry[1]

    def put(self, file: Path, stamp: tuple[Any, ...], text: str) -> None:
        with self._lock:
            old = self.entries.pop(file, None)
            if old:
                self.size -= sys.getsizeof(old[1])
            self.entries[file] = (stamp, text)
            self.size += sys.getsizeof(text)
            while self.size > CACHE_MAX_BYTES:
                self.size -= sys.getsizeof(self.entries.popitem(last=False)[1][1])

    def clear(self) -> None:
        with self._lock:
            self.entries.clear()
            self.size = 0


_cache = _MaskedCache()


class _ListableCache:
    """Whether each name may be listed, least recently used dropped first. The stamp says which patterns and key gave
    the answer, so after a change of either it does not match."""

    def __init__(self) -> None:
        self.entries: OrderedDict[str, tuple[tuple[Any, ...], bool]] = OrderedDict()
        self._lock = threading.Lock()

    def get(self, rel: str, stamp: tuple[Any, ...]) -> bool | None:
        with self._lock:
            entry = self.entries.get(rel)
            if entry is None or entry[0] != stamp:
                return None
            self.entries.move_to_end(rel)
            return entry[1]

    def put(self, rel: str, stamp: tuple[Any, ...], shown: bool) -> None:
        if len(rel) > LISTABLE_NAME_MAX:
            return
        with self._lock:
            self.entries[rel] = (stamp, shown)
            self.entries.move_to_end(rel)
            while len(self.entries) > LISTABLE_MAX:
                self.entries.popitem(last=False)

    def clear(self) -> None:
        with self._lock:
            self.entries.clear()


_listable = _ListableCache()


def _looks_secret(word: str) -> bool:
    """A word that mixes letters with digits, or holds a symbol or four digits in a row: not something prose is made
    of."""
    word = word.strip(PUNCTUATION)
    if word.lower() == "1password":
        return False
    mixed = any(c.isdigit() for c in word) and any(c.isalpha() for c in word)
    return mixed or FOUR_DIGITS.search(word) is not None or any(c in "!@#$%^&*+=" for c in word)


def _shown_value(value: str) -> str | None:
    """What a label's value is replaced with, or None when all of it is plainly not a password, whatever its words
    are."""
    value = " ".join(value.split())  # every kind of space as a plain one
    bare = value.strip("*_~`\"' |")
    # nothing, a YAML block marker, a placeholder, or a link to another note
    if (not bare or re.fullmatch(r"[|>][+-]?\d*", bare) or bare.lower().rstrip(".") in PLACEHOLDERS
            or re.fullmatch(r"\[\[[^\[\]]+\]\]", value)):
        return None
    masked = MARKERS.match(bare)
    if not masked:
        return "‹masked: password›"
    # a token that is masked already stays, and anything but punctuation after it is masked as well
    return f"{masked[0]} ‹masked: password›" if bare[masked.end():].strip(PUNCTUATION + " /\\–—-") else None


def _last_start(matches: Iterable[re.Match[str]]) -> int:
    return max((match.start() for match in matches), default=-1)


def _mask_line(line: str) -> tuple[str, int]:
    """`line` masked from the first value after a label that is not plainly harmless, and how many were masked.

    What the rest of the line holds is worked out once, not once per label, so that a line full of labels costs one
    pass."""
    labels, label = [], LABELLED.search(line)
    while label:
        labels.append(label)
        label = LABELLED.search(line, label.end("label"))  # also inside this label's "(…)"
    last_key = line.rfind(KEY_MARK)  # stands for a secret word: what is hidden around such a word still is
    last_secret = max(last_key, _last_start(word for word in WORD.finditer(line) if _looks_secret(word[0])))
    last_digits = max(last_key, _last_start(FOUR_DIGITS.finditer(line)))
    for label in sorted(labels, key=re.Match.end):
        start = label.end()
        if label["pin"] and last_digits < start:
            continue
        first = FIRST_WORD.match(line, start)
        if first and first[1].lower() in PROSE_STARTS and last_secret < start:
            continue
        shown = _shown_value(line[start:])
        if shown is not None:
            return line[:start] + shown, 1
    return line, 0


def _mask_labelled(text: str) -> tuple[str, int]:
    lowered = text.lower()
    if not any(hint in lowered for hint in LABEL_HINTS):
        return text, 0
    parts: list[str] = []
    done = count = 0
    while label := LABELLED.search(text, done):
        start, end = text.rfind("\n", 0, label.start()) + 1, text.find("\n", label.end())
        end = len(text) if end < 0 else end
        line, masked = _mask_line(text[start:end])
        parts += (text[done:start], line)
        done = end
        count += masked
    return "".join(parts) + text[done:], count


def _unescape(line: str) -> str:
    def char(match: re.Match[str]) -> str:
        code = match[1] or match[2] or match[3]
        if code:
            number = int(code, 16)
            return chr(number) if number <= sys.maxunicode else match[0]
        return " " if match[4] else match[5]

    def number(match: re.Match[str]) -> str:
        # html.unescape reads the digits with int(), which refuses more than 4,300 of them. It turns zero and any
        # number past the last character into U+FFFD
        digits = match[1].lstrip("0")
        return f"&#{digits};" if 0 < len(digits) < 8 else "\ufffd"

    return html.unescape(LONG_NUMBER.sub(number, ESCAPE.sub(char, line)))


def _blank_escaped_keys(text: str) -> str:
    """`text` without the lines that follow a private key header which only shows once decoded: through the key's END
    line, or to the end when it has none. The header's own line stays, for ``mask_escaped`` to mask and count."""
    if ("\\" not in text and "&" not in text) or not KEY_EDGE.search(_unescape(text)):
        return text
    lines, inside = text.split("\n"), False
    for i, line in enumerate(lines):
        edges = KEY_EDGE.findall(_unescape(line))
        if inside:
            lines[i] = ""
        if edges:
            inside = edges[-1] == "BEGIN"
    return "\n".join(lines)


@dataclass(frozen=True)
class _MaskedWith:
    """What the texts are masked with: the pattern file and the chat gateway's key. Part of the stamp that masked texts
    are kept by, here and in vault_views.py (which asks the file's time), so that a replaced key masks them again."""

    sync: Path
    key: str | None = field(repr=False)

    def stat(self) -> Any:
        return self.sync.stat()


class Vault:
    """One request's view of the vault: the workspace's resolver plus masking."""

    def __init__(self, workspace: Path) -> None:
        self.key: str | None = None  # this and the patterns: what `log` masks with until they are read
        self.patterns: list[tuple[str, re.Pattern[str]]] = []
        # "from None" below: who logs an Unavailable with its traceback must not log the first error's text, unmasked
        try:
            self.vb = _load(workspace / "scripts" / SCRIPTS[0])
            sync = workspace / "scripts" / SCRIPTS[1]
            self.key = tool_calls._key_to_hide()  # raises when it cannot be read: then any note may hold it
            tool_calls._redactor()  # raises without the Console's masking code: then no name is listed
            # read before loading: a change in between then only costs one more masking
            self.pattern_stamp = (_MaskedWith(sync, self.key), sync.stat().st_mtime_ns)
            self.patterns = list(_load(sync).HOLD_PATTERNS)
            if not self.patterns:
                raise Unavailable("vault_sync.py lists no secret patterns, so notes cannot be masked")
            from . import today  # not at the top: today.py imports this module

            today._check_vault_config(workspace)  # raises for a pipe, which the script would wait on
            try:
                self.brain = self.vb.Brain.from_config(today._vault_config(workspace))
            except self.vb.BrainError as exc:
                self.log("vault unavailable", exc)
                raise Unavailable(VAULT_NOT_FOUND) from None
        except Unavailable:
            raise
        except tool_calls.RedactionUnavailable as exc:  # its text is a fixed sentence with the error's kind
            logger.warning("vault unavailable: %s", exc)
            raise Unavailable(str(exc).replace("tool calls are", "the vault is", 1)) from None
        except Exception as exc:  # noqa: BLE001 - a broken script or config is a reason to show, not a 500
            self.log("vault unavailable", exc)
            name = Path(str(exc.filename)).name if isinstance(exc, FileNotFoundError) else None
            raise Unavailable(f"The vault cannot be shown: {name} is missing from the Heartbeat workspace."
                              if name in SCRIPTS else VAULT_NOT_OPENED) from None

    def log(self, what: str, exc: Exception) -> None:
        """Writes an error's own text to the server's log; only its kind when the text may hold a secret, or when that
        cannot be told."""
        kind, said = type(exc).__name__, " ".join(str(exc).split())
        try:
            # each name in a path by itself as well, as in `listable`: some rules only match at the start or the end
            hide = (self.mask(said)[1] > 0 or tool_calls._mask(said) != said
                    or any(map(tool_calls.own_rules_hide, re.split(r"[/'\"]", said))))
        except Exception:  # noqa: BLE001 - whatever is wrong with the masking, unmasked text must not go out
            hide = True
        logger.warning("%s: %s", what, f"{kind} (text withheld: it may hold a secret)" if hide else f"{kind}: {said}")

    def mask(self, text: str) -> tuple[str, int]:
        """`text` with secrets replaced, and how many; the number of lines stays the same."""
        text, total = self.mask_as_written(text)
        text, escaped = self.mask_escaped(text)
        return text, total + escaped

    def mask_as_written(self, text: str) -> tuple[str, int]:
        """What shows as a secret without decoding anything, and the lines of a private key whose header does not.

        The gateway's key is looked for in the text as it came, as a pattern could hide a part of it only. But the
        patterns read that text too: without the key in it, they could miss what stands beside it."""
        shown, total = self._mask_patterns(text)
        keyless = _without_key(text, self.key)
        if keyless == text:
            return shown, total
        lines, raw = shown.split("\n"), text.split("\n")
        if len(lines) != len(raw):  # a pattern reached over a line break, so the lines cannot be compared
            return KEY_MARK, total + 1
        for i, (line, without) in enumerate(zip(raw, keyless.split("\n"), strict=True)):
            if line == without:
                continue
            before = line[:without.find(REDACTED)]
            total += lines[i] == line  # else it is counted already
            if "\\" in line or "&" in line:  # decoded, it may show more than the patterns saw
                lines[i] = KEY_MARK
            elif lines[i] == line:
                lines[i] = without.replace(REDACTED, KEY_MARK)
            else:  # the patterns hid something here as well: the rest of the line goes, or all of it
                lines[i] = before + KEY_MARK if lines[i].startswith(before) else KEY_MARK
        return "\n".join(lines), total

    def _mask_patterns(self, text: str) -> tuple[str, int]:
        text, total = PRIVATE_KEY_BLOCK.subn(lambda m: "‹masked: private key›" + "\n" * m[0].count("\n"), text)
        # before the labels, as one on the header's line would hide the header, and before properties are parsed,
        # which can split a key into several values
        text = _blank_escaped_keys(text)
        for label, pattern in self.patterns:
            text, count = pattern.subn(f"‹masked: {label}›", text)
            total += count
        text, count = _mask_labelled(text)
        return text, total + count

    def mask_escaped(self, text: str) -> tuple[str, int]:
        """A line whose decoded copy holds a secret is masked whole: its escapes cannot be mapped back safely."""
        lines, total = text.split("\n"), 0
        for i, line in enumerate(lines):
            if "\\" not in line and "&" not in line:
                continue
            decoded = _unescape(line)
            if decoded == line:
                continue
            label = self._secret_in(decoded)
            if label:
                lines[i] = f"‹masked: {label}›"
                total += 1
        return "\n".join(lines), total

    def _secret_in(self, line: str) -> str | None:
        if PRIVATE_KEY_BLOCK.search(line):
            return "private key"
        for label, pattern in self.patterns:
            if pattern.search(line):
                return label
        if _without_key(line, self.key) != line:
            return "gateway key"
        return "password" if _mask_labelled(line)[1] else None

    def listable(self, rel: str) -> bool:
        """A note whose path looks like a secret is left out: to the vault's mask, or to the tool calls' own rules.
        Those read each folder's name and the bare file name as well, as some of them only match at the start or the
        end of a text."""
        shown = _listable.get(rel, self.pattern_stamp)
        if shown is None:
            names = (rel, *rel.split("/")[:-1], _name(rel))
            shown = self.mask(rel)[1] == 0 and not any(map(tool_calls.own_rules_hide, names))
            _listable.put(rel, self.pattern_stamp, shown)
        return shown

    def notes(self) -> list[str]:
        return [rel for rel, _ in self.brain.iter_notes() if self.listable(rel)]


class _MaskedNote:
    def __init__(self, vault: Vault, file: Path) -> None:
        self.vault, self.file = vault, file

    def read_text(self, **kwargs: Any) -> str:
        stat = self.file.stat()  # before reading, for the same reason as the pattern file's
        stamp = (stat.st_mtime_ns, stat.st_size, *self.vault.pattern_stamp)
        text = _cache.get(self.file, stamp)
        if text is None:
            text = self.vault.mask(self.file.read_text(**kwargs))[0]
            _cache.put(self.file, stamp, text)
        return text


class _MaskedBrain:
    """What ``vb.search`` is given: listed notes only, masked before it reads them. Matching, ranking and line
    choice therefore never depend on a secret, so search cannot confirm a guess. Dropping hits afterwards would
    not do: a missing hit confirms it too."""

    def __init__(self, vault: Vault) -> None:
        self.vault = vault

    def iter_notes(self, prefix: str = ""):
        for rel, file in self.vault.brain.iter_notes(prefix):
            if self.vault.listable(rel):
                yield rel, _MaskedNote(self.vault, file)

    def show(self, rel: str) -> str:
        return self.vault.brain.show(rel)


_warm_lock = threading.Lock()
_warm_thread: threading.Thread | None = None
_views = threading.Condition()
_views_running = 0


@contextmanager
def warming_waits() -> Iterator[None]:
    """While inside, the warming thread starts no further note."""
    global _views_running
    with _views:
        _views_running += 1
    try:
        yield
    finally:
        with _views:
            _views_running -= 1
            _views.notify_all()


def _warm(vault: Vault) -> None:
    """Mask every listed note into the cache, as a search would."""
    try:
        for _, note in _MaskedBrain(vault).iter_notes():
            with _views:
                _views.wait_for(lambda: not _views_running)
            try:
                note.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
    except Exception as exc:  # noqa: BLE001 - only a head start; search reports its own errors
        vault.log("vault cache warming stopped", exc)


def _start_warming(vault: Vault) -> None:
    """Its own thread, so no request waits for it; a run already going is enough."""
    global _warm_thread
    with _warm_lock:
        if _warm_thread and _warm_thread.is_alive():
            return
        _warm_thread = threading.Thread(target=_warm, args=(vault,), name="vault-warm", daemon=True)
        _warm_thread.start()


# stands for the colon of a "‹masked: …›" marker while properties are parsed, so the marker cannot be read as the end
# of a property name (a private use character: no note text needs it)
_MARKER_COLON = "\ue000"


def _shield_markers(text: str) -> str:
    return text.replace("‹masked:", "‹masked" + _MARKER_COLON)


def _restore_markers(text: str) -> str:
    return text.replace("‹masked" + _MARKER_COLON, "‹masked:")


# a quoted value that ends on its own line, with nothing after the closing quote
_QUOTED = re.compile(r""""(?:[^"\\]|\\.)*"|'(?:[^']|'')*'""")
# for searching inside a value: a quote that is never closed is taken to the end in one match (and kept), so that it is
# not read again from every later quote mark
_QUOTED_PART = re.compile(r""""(?:[^"\\]|\\.)*+(?P<double>")?|'(?:[^']|'')*+(?P<single>')?""")
# a longer property name is not read again for every list item; see _name_read_with_value
MAX_LABEL_NAME = 200


def _one_line_scalar(value: str) -> bool:
    if value.startswith(("|", ">")):  # a block value
        return False
    return not value.startswith(('"', "'")) or _QUOTED.fullmatch(value) is not None


def _parsed_in_full(value: str, rest: list[str]) -> bool:
    """Whether ``parse_frontmatter`` keeps all of a key's text: `value` follows the colon, `rest` are the lines
    up to the next key."""
    rest = [line.strip() for line in rest if line.strip() and not line.lstrip().startswith("#")]
    if not value:  # a list of one-line items, or nothing
        return all((line == "-" or line.startswith("- ")) and _one_line_scalar(line[1:].strip()) for line in rest)
    if rest or not _one_line_scalar(value):
        return False
    if value.startswith("{"):
        return value.endswith("}")
    if value.startswith("["):  # a flow list, without lists or maps inside
        outside = _QUOTED_PART.sub(lambda m: "" if m["double"] or m["single"] else m[0], value[1:-1])
        return value.endswith("]") and not set("[]{}") & set(outside)
    return True


def _unparsed(lines: list[str], key_line: re.Pattern[str]) -> tuple[dict[str, str], dict[str, str]]:
    """What the parser would lose: the lines before the first key, as a property of their own, and the raw text of
    each key whose value it would cut or drop."""
    blocks: list[tuple[re.Match[str], list[str]]] = []
    loose: list[str] = []
    for line in lines:
        match = key_line.match(line)
        if match:
            blocks.append((match, [line]))
        elif blocks:
            if not line.startswith("#"):
                blocks[-1][1].append(line)
        elif line.strip() and not line.lstrip().startswith("#"):
            loose.append(line.rstrip())
    cut = {}
    for match, block in blocks:
        value = (match[2] or "").strip()
        if not _parsed_in_full(value, block[1:]):
            raw = "\n".join(block).rstrip()
            # one line: the key is already the property's name
            cut[match[1].strip()] = raw if "\n" in raw else value
    return ({"(unreadable line)": "\n".join(loose)} if loose else {}), cut


def _name_read_with_value(name: str) -> str:
    """What stands for a property's name when the name and a value are read together. A very long name is replaced, once,
    by "password" when it could hold a label (which may mask more than needed), and by nothing when it cannot."""
    if len(name) <= MAX_LABEL_NAME:
        return name
    decoded = _unescape(_restore_markers(name)).lower()
    return "password" if any(hint in decoded for hint in LABEL_HINTS) else ""


def _open(request: Request) -> Vault:
    return Vault(request.app.state.settings.heartbeat_workspace)


def _error(status: int, message: str) -> JSONResponse:
    return JSONResponse({"error": message}, status_code=status)


def _name(rel: str) -> str:
    return rel.rsplit("/", 1)[-1].removesuffix(".md")


def _private(response: Response) -> None:
    response.headers["Cache-Control"] = "no-store"


def _unread_text(vault: Vault, folders: list[str]) -> str | None:
    """Which folders could not be read, None when there are none. A name that may not be listed is not said."""
    found = list(dict.fromkeys(folders))
    if not found:
        return None
    names = [f"the folder {rel}/" if vault.listable(rel) else "a folder whose name is hidden"
             for rel in found[:MAX_UNREAD_NAMED]]
    more = f" and {len(found) - MAX_UNREAD_NAMED} more" if len(found) > MAX_UNREAD_NAMED else ""
    return f"Part of the vault could not be read: {', '.join(names)}{more}."


def _partial(vault: Vault) -> str | None:
    """Which folders the note listing could not read, None when it read all. Ask it once the walk is done.

    A folder whose name looks like a secret does not count: its notes are left out anyway, and "part could not be read"
    would tell that it exists. An older ``vault_brain.py`` does not note such folders, so then this is None."""
    return _unread_text(vault, sorted(rel for rel in getattr(vault.brain, "unread", ()) if vault.listable(rel)))


@router.get("/tree")
def tree(request: Request, response: Response, background: BackgroundTasks) -> dict[str, Any]:
    _private(response)
    try:
        vault = _open(request)
    except Unavailable as exc:
        return {"available": False, "reason": str(exc), "notes": [], "home": None}
    try:
        notes = vault.notes()
        vault.brain.vault.stat()  # raises when the vault went away during the walk, which then only gives a short list
    except (OSError, vault.vb.BrainError) as exc:  # BrainError: it went away between opening it and the walk
        vault.log("vault notes not listed", exc)
        return {"available": False, "reason": VAULT_UNREAD, "notes": [], "home": None}
    background.add_task(_start_warming, vault)  # runs once the answer is sent
    return {"available": True, "reason": None, "partial": _partial(vault),
            "notes": [{"path": rel, "name": _name(rel)} for rel in notes],
            "home": "Home.md" if "Home.md" in notes else None}


@router.get("/note")
def note(request: Request, response: Response, path: str = Query(..., min_length=1, max_length=1000)):
    _private(response)
    try:
        vault = _open(request)
    except Unavailable as exc:
        return _error(503, str(exc))
    return read_one_note(vault, path)


def log_kind(what: str, exc: Exception) -> None:
    """One line for a single note or image that could not be read: the error's kind only, as its text names the file."""
    logger.warning("%s: %s", what, type(exc).__name__)


def is_there(file: Path) -> bool:
    """Whether `file` is a file. Unlike ``is_file()``, which also says no when the folder cannot be opened, this raises
    OSError when it cannot be known. Ask it only for a name that may be listed."""
    try:
        return stat.S_ISREG(file.stat().st_mode)
    except (FileNotFoundError, NotADirectoryError, ValueError):
        return False
    except OSError as exc:
        if exc.errno == errno.ENAMETOOLONG:  # no file can have this name
            return False
        raise


def read_note(vault: Vault, path: str) -> dict[str, Any] | JSONResponse:
    """What ``/note`` answers for `path`, from a vault that is open already: a walk over every note sets it up once.

    Nothing is logged, as a walk could add a line per note each time; a view says itself what it could not read."""
    return _read(vault, path, log=False)


def read_one_note(vault: Vault, path: str) -> dict[str, Any] | JSONResponse:
    """``read_note`` for a note that was asked for by itself: when it cannot be read, the log gets a line."""
    return _read(vault, path, log=True)


def _read(vault: Vault, path: str, log: bool) -> dict[str, Any] | JSONResponse:
    try:
        file = vault.brain.path(path)  # the confined resolver: everything below reads only what it returns
        rel = file.relative_to(vault.brain.vault).as_posix()
        if not rel.endswith(".md"):
            return _error(400, "only Markdown notes can be read")
        if not vault.listable(rel):  # before the file is touched, so that a hidden note never answers "unread"
            return _error(404, "no such note")
    except vault.vb.BrainError as exc:
        return _error(400, str(exc))
    except (OSError, ValueError):
        return _error(404, "no such note")
    try:
        found = file.stat()  # not is_file(), which also says no when the folder cannot be opened
        if not stat.S_ISREG(found.st_mode):
            return _error(404, "no such note")
        if found.st_size > MAX_NOTE_BYTES:
            return _error(413, "this note is too large to show in the Console")
        raw = file.read_text(encoding="utf-8", errors="replace").removeprefix("\ufeff")
    except (FileNotFoundError, NotADirectoryError, ValueError):
        return _error(404, "no such note")
    except OSError as exc:
        if exc.errno == errno.ENAMETOOLONG:  # no file can have this name
            return _error(404, "no such note")
        if log:
            log_kind("vault note not read", exc)
        return _error(503, NOTE_UNREAD)  # without the error's own text, which holds the full path
    # properties are parsed before whole lines are masked for escapes, which would remove their keys; every key
    # and value then goes through the full mask below
    text, masked = vault.mask_as_written(raw)
    shielded = _shield_markers(text)  # what the property parsers read
    lines, start = vault.vb.frontmatter_span(shielded)
    body, escaped = vault.mask_escaped("\n".join(text.split("\n")[start:]))
    masked += escaped

    def clean(value: Any, name: str = "") -> Any:
        # parsing decodes escapes, which can spell out a secret that the text did not show
        nonlocal masked
        if isinstance(value, list):
            return [clean(item, name) for item in value]
        if not isinstance(value, str):
            return value
        value, count = vault.mask(_restore_markers(value))
        # a label and its password can show only once the name and the value are decoded and read together. Raw lines
        # hold the name themselves, and the mask has read those line by line
        if name and "\n" not in value and _mask_labelled(_unescape(f"{_restore_markers(name)}: {value}"))[1]:
            value, count = "‹masked: password›", count + 1
        masked += count
        return value

    # where the parser would lose text, the key's raw lines (cut from the masked text) are shown instead
    loose, cut = _unparsed(lines, vault.vb.FM_KEY)
    values = {**loose, **vault.vb.parse_frontmatter(shielded), **cut}
    frontmatter = {clean(name): clean(value, _name_read_with_value(name)) for name, value in values.items()}
    return {"path": rel, "name": _name(rel), "frontmatter": frontmatter,
            "body": body.lstrip("\n"), "masked": masked}


@router.get("/search")
def search(
    request: Request, response: Response,
    q: str = Query(..., min_length=1, max_length=200), limit: int = Query(20, ge=1, le=50),
):
    _private(response)
    try:
        vault = _open(request)
    except Unavailable as exc:
        return {"available": False, "reason": str(exc), "hits": []}
    try:
        found = vault.vb.search(_MaskedBrain(vault), q, limit)
    except OSError as exc:
        vault.log("vault search failed", exc)
        return {"available": False, "reason": VAULT_UNREAD, "hits": []}
    except Exception as exc:  # noqa: BLE001 - BrainError is the loaded script's own class
        if isinstance(exc, vault.vb.BrainError) and not vault.vb.tokens(q):
            return _error(400, "empty query")
        vault.log("vault search failed", exc)
        return _error(400, SEARCH_FAILED)
    # headings and snippets come from the masked text, so they were cut after masking
    return {"available": True, "reason": None, "partial": _partial(vault),
            "hits": [{"path": h["rel"], "heading": h["heading"], "line": h["line"], "snippet": h["snippet"]}
                     for h in found]}


@router.get("/related")
def related(
    request: Request, response: Response,
    path: str = Query(..., min_length=1, max_length=1000), limit: int = Query(8, ge=1, le=30),
):
    _private(response)
    try:
        vault = _open(request)
    except Unavailable as exc:
        return {"available": False, "reason": str(exc), "hits": []}
    try:
        file = vault.brain.path(path)
        rel = file.relative_to(vault.brain.vault).as_posix()
        # as /note answers: a hidden note and a missing one must look the same
        if not rel.endswith(".md"):
            return _error(400, "only Markdown notes can be read")
        if not vault.listable(rel):  # before the file is touched, as in read_note
            return _error(404, "no such note")
    except vault.vb.BrainError as exc:
        return _error(400, str(exc))
    except (OSError, ValueError):
        return _error(404, "no such note")
    try:
        if not is_there(file):
            return _error(404, "no such note")
    except OSError as exc:
        log_kind("vault note not looked up", exc)
        return _error(503, NOTE_UNREAD)
    try:
        found = vault.vb.related(vault.brain, f"vault:{rel}", limit)
    except Exception as exc:  # noqa: BLE001 - BrainError: no index yet or no embedding; else a damaged index file
        vault.log("related notes not found", exc)
        reason = RELATED_NONE if isinstance(exc, vault.vb.BrainError) else RELATED_UNREAD
        return {"available": False, "reason": reason, "hits": []}
    try:
        notes = set(vault.notes())
    except Exception as exc:  # noqa: BLE001 - the vault went away since it was opened
        vault.log("vault notes not listed", exc)
        return {"available": False, "reason": VAULT_UNREAD, "hits": []}
    return {"available": True, "reason": None, "partial": _partial(vault),
            "hits": [{"path": h["rel"], "score": h["score"]} for h in found if h["rel"] in notes]}
