"""Readable names for jobs and runs.

``plain_title`` is the ``plain_title`` field of GET /api/runs and GET /api/board: a name the CEO can read, or None.
Ids, paths, prompts and commands are filtered out, best effort: these are patterns and word lists, not a guarantee.
It errs towards None, because the page then says "Job for <person>". ``short_title`` is GET /api/today's older rule,
which falls back to the job's name.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Mapping
from pathlib import Path
from typing import Any

from . import office, tool_calls, util

TITLE_MAX = 80
SHORT_TITLE_MAX = 200
SOURCE_MAX = 200  # how much of task.md's first line is read (dispatch.py cuts meta.json's `task` there too)
CHECK_MAX = 1000  # how much of a line plain_title checks: some patterns take quadratic time on a long run

# a task brief that opens by addressing its reader: "You: <name>, <role>. <first sentence>"
ADDRESSEE_RE = re.compile(r"^You:\s*[^,.]+(?:,[^.]*)?\.\s*")
SENTENCE_RE = re.compile(r".*?[.!?][\"')]*(?=\s|$)")
WORKTREE_PATH_RE = re.compile(r"\bWorktree:|\.worktrees\b|(?<![\w/])(?:~|/home|/Users)/")

# plain_title's sentence: as SENTENCE_RE, but "e.g.", "i.e." and "vs." do not end one
PLAIN_SENTENCE_RE = re.compile(r".*?[.!?][\"')]*(?<!e\.g\.)(?<!i\.e\.)(?<!vs\.)(?=\s|$)")
SENTENCE_END_RE = re.compile(r"[.!?][\"')]*(?=\s|$)")  # where a name that has more text after it can end
# list, quote, heading and bold marks before a "You"
MARKS_RE = re.compile(r"^(?:\s|#|>\s*|[-*+]\s|\d+[.)]\s|\*\*|__(?=you))+", re.IGNORECASE)
# a dotted title or an initial in an addressee, which ADDRESSEE_RE would cut in the middle of
HONORIFIC_RE = re.compile(r"\b(?:Dr|Mr|Mrs|Ms|Mx|Prof|Sr|Jr|Snr|Jnr|St|Eng|Mgr|Asst|Assoc|Ph|[A-Z])\.")

PROMPT_RE = re.compile(r"^(?:(?:you|your|please)\b|(?:act as|as an?|hi|hello)(?![\w-]))", re.IGNORECASE)
PROGRAMS = (
    "sudo|git|gh|npm|npx|pnpm|yarn|node|deno|bun|python3?|pytest|pip|pipx|uv|poetry|ruff|mypy|black|bandit|tox"
    "|uvicorn|gunicorn|flask|cargo|rustc|go|java|mvn|gradle|dotnet|ruby|bundle|php|composer|tsc|vite|vitest|jest"
    "|eslint|prettier|cmake|make|bash|sh|cd|ls|cat|rm|cp|mv|mkdir|chmod|chown|find|echo|kill|pkill|tar|unzip|rsync|scp"
    "|curl|wget|docker|podman|kubectl|helm|terraform|ansible|apt|apt-get|brew|pacman|yay|hc|herdr|systemctl"
    "|journalctl|ssh|grep|rg|sed|awk|sqlite3|psql|mysql"
)
COMMAND_RE = re.compile(
    rf"^(?:[$>]\s|\./|(?:(?:[Rr]un|export)\s+)?(?:{PROGRAMS})(?:\s|$))"
    r"|(?<!\w)[A-Za-z_]\w*=(?=\S)"  # NAME=value, anywhere
    r"|&&|\|\||\s\|\s|\$[({A-Z_]|`|(?<!\S)--?[A-Za-z]"
)
ID_RE = re.compile(
    r"(?<![0-9A-Za-z])(?:"
    r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}"  # a UUID
    r"|(?=[a-f]*\d)(?=\d*[a-f])[0-9a-f]{7,40}"  # a commit or session hash
    r"|(?:t|run|deleg|sess|session|console|msg|call)_[0-9A-Za-z]+"  # a database id
    r"|[A-Za-z]\w*(?:-\w+)*-(?=[a-f]*\d)[0-9a-f]{4}"  # dispatch.py's default job name
    r")(?![0-9A-Za-z])"
)
# the only words written with a slash that are not taken for a path
SLASH_WORDS = frozenset({"/", "a/b", "and/or", "i/o", "input/output", "on/off", "read/write", "ui/ux", "yes/no"})


def short_title(text: str, fallback: str) -> str:
    """A task's short title from its title or brief: the first line, or for a brief that opens "You: ..." the first
    sentence after the name and role. `fallback` (the job's name) when that says nothing or holds a worktree path."""
    first = next((ln.strip().lstrip("# ") for ln in text.splitlines() if ln.strip()), "")
    if first.startswith("You:"):
        addressee = ADDRESSEE_RE.match(first)
        rest = first[addressee.end():] if addressee else ""
        sentence = SENTENCE_RE.match(rest)
        first = sentence[0] if sentence else rest
    elif first.startswith("You are "):
        first = ""
    if not first or WORKTREE_PATH_RE.search(first):
        return fallback
    return util.truncate(" ".join(first.split()), SHORT_TITLE_MAX) or ""


def _is_path(text: str) -> bool:
    if WORKTREE_PATH_RE.search(text):
        return True
    for token in text.split():
        word = token.strip(".,;:!?()[]\"'")
        if "\\" in word or ("/" in word and word.lower() not in SLASH_WORDS and not re.fullmatch(r"\d+/\d+", word)):
            return True
    return False


def _is_id(title: str, ids: Iterable[str]) -> bool:
    """`title` is, or quotes, one of this record's own `ids` or something shaped like an id."""
    if ID_RE.search(title):
        return True
    folded = title.casefold()
    for own in (i.casefold() for i in ids if i):
        if folded == own or (re.search(r"[-_]", own) and re.search(rf"(?<![\w-]){re.escape(own)}(?![\w-])", folded)):
            return True
    # a lone word with digits or joiners is a slug or a key, not a name
    return " " not in title and re.search(r"[\d_.:-]", title) is not None


DEFAULT_SUFFIX_RE = re.compile(r"-(?=[a-f]*\d)[0-9a-f]{4}$")  # the end of dispatch.py's default job name
NUMBER_SUFFIX_RE = re.compile(r"[-_ ]\d{1,3}$")  # a second job of the same name, as in "parker-reed-2"

JWT_START_RE = re.compile(r"(?<![A-Za-z0-9])eyJ[\w-]{10,}")


def _holds_secret(text: str) -> bool:
    """`text` holds the start of a JWT, or one of tool_calls' extra secret patterns would hide part of it. Not its whole
    masking: the shared rule there also takes a plain space for a separator, which would rule out "Fix the token
    refresh"."""
    # the shared JWT pattern needs all three parts, and a cut line may have lost the signature
    if JWT_START_RE.search(text):
        return True
    # sub, not search: some patterns also match harmless text and put it back
    return any(pattern.sub(repl, text) != text for pattern, repl in tool_calls.EXTRA)


def _title_line(text: object) -> str:
    """The line a title is read from: the first non-blank one, without its marks and, for a brief that opens
    "You: <name>, <role>.", without those."""
    if not isinstance(text, str):
        return ""
    line = next((ln for ln in text.splitlines() if ln.strip()), "")
    line = MARKS_RE.sub("", " ".join(line.split())).replace("**", "")[:CHECK_MAX]
    if line.startswith("You:"):
        addressee = ADDRESSEE_RE.match(line)
        # only the addressee: an initial later in the brief cuts nothing
        line = line[addressee.end():] if addressee and not HONORIFIC_RE.search(addressee[0]) else ""
    return line


def plain_title(text: object, *, ids: Iterable[str] = (), whole: bool = False) -> str | None:
    """The readable name in `text`, or None when there is no usable one.

    Args:
        text: a title or a brief. Only its first non-blank line counts, and of that the first sentence (for a brief
            that opens "You: <name>, <role>.", the first sentence after them).
        ids: the record's own ids and job name, which are never a title.
        whole: `text` is an instruction to an agent, so it is a title only when all of it is one short sentence.

    Returns:
        At most TITLE_MAX characters, or None for an empty text, an id, a path, a prompt, a command or a secret.
    """
    if not isinstance(text, str):
        return None
    line = _title_line(text)
    sentence = PLAIN_SENTENCE_RE.match(line)
    title = sentence[0] if sentence else line
    if whole and (title != line or len(line) > TITLE_MAX or len(text.strip().splitlines()) > 1):
        return None
    title = title.strip().rstrip(".").rstrip()
    if not re.search(r"[^\W\d_]", title) or title.endswith(":"):
        return None
    if PROMPT_RE.search(title) or COMMAND_RE.search(title) or _is_path(title) or _is_id(title, ids) or _holds_secret(title):
        return None
    return util.truncate(title, TITLE_MAX)


def _readable_name(name: str, is_person: Callable[[str], bool]) -> str | None:
    """A job's name as words ("permission-check-4" gives "Permission check 4"), or None when it says nothing, is an id
    or a secret, or is a person's name."""
    kept = DEFAULT_SUFFIX_RE.sub("", name)
    words = " ".join(kept.replace("_", " ").replace("-", " ").split())
    if not words or ID_RE.search(kept) or _holds_secret(name) or _is_numbered_person(words, is_person):
        return None
    return util.truncate(words[0].upper() + words[1:], TITLE_MAX)


def _person_test(job: Mapping[str, Any], people: Iterable[str]) -> Callable[[str], bool]:
    """Whether a text is the name, however it is written, of `job`'s employee or one of `people`."""
    slugify = office.company().slugify
    known = {slugify(who) for who in (str(job.get("employee") or ""), *people)} - {""}
    return lambda text: slugify(text) in known


def _is_numbered_person(name: str, is_person: Callable[[str], bool]) -> bool:
    """A job's `name` is a person's, with or without a short number after it."""
    return is_person(name) or is_person(NUMBER_SUFFIX_RE.sub("", name))


def _after_names(line: str, is_person: Callable[[str], bool]) -> str:
    """`line` without the names it opens with, each ending at . ! ? or at the line's end. The longer text is compared
    too, so an initial ("Robin J. Vale") does not split a name."""
    while line:
        for end in (*(found.end() for found in SENTENCE_END_RE.finditer(line)), len(line)):
            if is_person(line[:end]):
                line = line[end:].lstrip()
                break
        else:
            break
    return line


def job_title(folder: Path, meta: dict[str, Any], *, people: Iterable[str] = ()) -> str | None:
    """A dispatch job's plain title, from its recorded task line, else the first line of its task.md. A person's name
    is no title (the job's employee, or one of `people`): what follows it on that line is judged instead, and when that
    is no title either, the job's name, as words, stands in."""
    task = meta.get("task")
    if not (isinstance(task, str) and task.strip()):
        task = office._first_line(folder / "task.md", SOURCE_MAX)
    name = str(meta.get("name") or "")
    is_person = _person_test(meta, people)
    line = _title_line(task)
    rest = _after_names(line, is_person)
    if rest == line:  # it opens with no name
        return plain_title(task, ids=(name,))
    return plain_title(rest, ids=(name,)) or _readable_name(name, is_person)


def shown_title(folder: Path, job: Mapping[str, Any], title: str, names: Mapping[str, Any]) -> str:
    """`title`, which a page is about to show for `job`, unless all of it is people's names (or the job's own name, and
    that is a person's): then the job's name as words, else "Job for <person>". A title that goes on after a name stays
    whole. `names` is slug -> name from the roster; when it is empty only the job's own employee is known, and every
    other title stays."""
    if len(title.strip().splitlines()) > 1:  # more than a name
        return title
    name = str(job.get("name") or "")
    is_person = _person_test(job, [who for who in names.values() if isinstance(who, str)])
    line = _title_line(DEFAULT_SUFFIX_RE.sub("", title) if title == name else title)
    numbered = title == name and _is_numbered_person(line, is_person)
    if not line or (_after_names(line, is_person) and not numbered):
        return title
    slug = str(job.get("employee") or "")
    return _readable_name(name, is_person) or f"Job for {names.get(slug) or slug or job.get('runtime') or 'agent'}"
