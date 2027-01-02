"""The Today page's data (GET /api/today): what needs the CEO, who is working, what got done, what's next.

Read-only, and built on the readers the other views use: ``runs.build_runs`` (everything running), ``office`` (staff,
approvals, the company ticker), the dispatch job folders, the ledger, ``approvals.jsonl``, the vault questions
(``scripts/vault_brain.py`` of the Heartbeat workspace), the plan folder, the orchestrator profile's cron store and
``git log`` of the Console and of the workspace.

Every key of the contract is always present. A source that cannot be read leaves its list empty (or its value
null) and is logged; nothing is guessed. ``needs_you`` is never empty for that reason: it is null when any source it
depends on was not read in full, so "nothing needs you" is only said when it was checked; what was found is then in
``needs_you_partial`` and the sources that failed in ``needs_you_unread``. ``working_now`` is likewise null, not empty,
when it was not read in full. Every time is in epoch seconds.

``lists_unread`` names, for ``finished_today``, ``next_up`` and ``ticker``, the sources each was not read from in
full, so an empty or short list is not taken for a complete one.

A source that was never set up on this machine has nothing to check: it is empty, not unread. The rules are
``runs.herdr_never_set_up``, ``runs.hermes_never_set_up``, ``runs.dispatch_never_used``, ``vault_never_set_up`` and
``orchestrator_set_up``. A machine with no company is read as one with nothing in it, unless something shows there
was one (``_Today.company_was_set_up``).
"""

from __future__ import annotations

import errno
import hashlib
import importlib.util
import json
import logging
import os
import re
import stat
import subprocess
import sys
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime
from functools import cached_property
from pathlib import Path
from types import ModuleType
from typing import Any, Callable, TypedDict, TypeVar
from urllib.parse import quote

from . import background_agents, board_jobs, office, runs, tool_calls, util, vault
from .config import Settings
from .sources.hermes import log_error, masked
from .titles import short_title

logger = logging.getLogger(__name__)

PLAN_DIR = Path("plans") / "2027-01-01-heartbeat-next"
TICK_JOB = "master-control-tick"
MASTER_CONTROL = "Master Control"
# the runs sources an approval can come from (needs_you reads no kanban or delegation row)
NEEDS_YOU_RUN_SOURCES = ("dispatch", "company", "chat", "herdr")
# any of these set means somebody set the chat gateway up
ORCHESTRATOR_ENV = ("HEARTBEAT_CONSOLE_BRIDGE", "ORCHESTRATOR_PROFILE", "ORCHESTRATOR_API_URL",
                    "ORCHESTRATOR_API_KEY_FILE")
TEXT_MAX = 200
BRIEF_CAP = 1024 * 1024  # a job's task.md larger than this is not read
FILE_CAP = 1024 * 1024  # nor a plan file or the cron store; of a longer tick log, only this much of its end
TICKER_MAX = 30
GIT_TIMEOUT_S = 2.0
SLOW_BUILD_S = 2.0  # a build of the document slower than this logs where its time went
TICK_LINE_RE = re.compile(r"^-\s+(\d{4}-\d{2}-\d{2} \d{2}:\d{2})\s+(.*\S)")
# what follows "main:", up to the bracket or sentence that ends it: a later sentence may count a branch
MAIN_CHECKS_RE = re.compile(r"\bmain:\s*(.+?)(?=\)|\.\s|\.?$)")
MERGE_BRANCH_RE = re.compile(r"^Merge (?:branch ')?next/([A-Za-z0-9._-]+)")
DIRECTIVE_RE = re.compile(r"^(\d{1,3})\.\s+(.*\S)")
INTO_BRANCH_RE = re.compile(r"^Merge (?:(?:remote-tracking )?branch )?'?(?:origin/)?main'? into ")
FOLLOW_UP_RE = re.compile(r"^(.+)-(?:fix(\d*)|rework)$")
T = TypeVar("T")
# the sources whose failure can drop or misstate a row of each list, by the names lists_unread gives them
LIST_SOURCES = {
    "finished_today": ("dispatch", "runs", "herdr", "ledger", "git log"),
    "next_up": ("dispatch", "runs", "herdr", "ledger", "git log", "workspace git log", "plan folder", "directive",
                "cron store"),
    "ticker": ("office", "dispatch", "ledger", "tick log"),
}


class NeedsYou(TypedDict):
    id: str
    kind: str
    title: str
    why: str | None
    if_nothing: str | None
    # "from" is a Python keyword, so the key is added by _need()


class Working(TypedDict):
    id: str
    who: str
    role: str | None
    what: str
    project: str | None
    state: str
    since: float | None
    open: str | None


class Finished(TypedDict):
    id: str
    who: str | None
    what: str
    verdict: str
    reviewed_by: str | None
    merged: str | None
    open: str | None


class NextUp(TypedDict):
    id: str
    what: str
    owner: str | None
    source: str


class Tick(TypedDict):
    at: float
    text: str
    open: str | None


def log_unread(log: logging.Logger, what: str, exc: BaseException, *, own_message: bool = False) -> None:
    """``log_error``, also without the file names an OSError quotes: a question note's name can look like a secret to
    rules ``log_error`` does not have (the vault's own, or one that reads from the start of a line). The errors lose
    their file names, so call it when nothing else needs them. Used here and by briefing, feed and today_overview."""
    seen: set[int] = set()
    error: BaseException | None = exc
    while error is not None and id(error) not in seen:  # the errors log_error writes
        seen.add(id(error))
        if isinstance(error, OSError) and error.filename is not None:
            del error.filename, error.filename2  # set to None, they would still be written
        error = error.__cause__ or (None if error.__suppress_context__ else error.__context__)
    log_error(log, what, exc, own_message=own_message)


class LastKnown:
    """A slow reading that never holds up a request: the last value, refreshed in a thread once it is `ttl` old.
    The first call waits at most `wait` seconds and then answers None until the reading arrives."""

    def __init__(self, read: Callable[[], Any], ttl: float = 60.0, wait: float = 0.15) -> None:
        self._read, self._ttl, self._wait = read, ttl, wait
        self._lock = threading.Lock()
        self._value: Any = None
        self._stamp: float | None = None
        self._thread: threading.Thread | None = None

    def get(self) -> Any:
        with self._lock:
            stale = self._stamp is None or time.monotonic() - self._stamp >= self._ttl
            if stale and (self._thread is None or not self._thread.is_alive()):
                self._thread = threading.Thread(target=self._refresh, daemon=True)
                self._thread.start()
            thread, first = self._thread, self._stamp is None
        if first and thread is not None:
            thread.join(self._wait)
        return self._value

    def _refresh(self) -> None:
        try:
            value = self._read()
        except Exception as exc:  # noqa: BLE001 - a failed reading is "unknown", never a failed page
            log_unread(logger, "today: a background reading failed", exc)
            value = None
        with self._lock:
            self._value, self._stamp = value, time.monotonic()


def _guard(what: str, fallback: T, collect: Callable[[], T]) -> T:
    """One source's result, or `fallback` when it breaks: one bad file must not blank the page. An unreadable key file of
    the chat gateway is no source's fault, so it is passed on (``build_today``)."""
    try:
        return collect()
    except tool_calls.KeyUnreadable:
        raise
    except Exception as exc:  # noqa: BLE001
        log_unread(logger, f"today: {what} could not be read", exc)
        return fallback


def _epoch(value: Any) -> float | None:
    return runs._epoch(value)


def _local_time(stamp: str) -> float | None:
    """TICK_LOG's ``YYYY-MM-DD HH:MM`` is the laptop's local time (util.parse_iso would read it as UTC)."""
    try:
        return datetime.strptime(stamp, "%Y-%m-%d %H:%M").timestamp()
    except ValueError:
        return None


def _line(text: str) -> str:
    return util.truncate(" ".join(text.split()), TEXT_MAX) or ""


def _generation(name: str) -> tuple[str, int]:
    """(base job, round) of a job name: ``x`` is round 0, ``x-fix`` and ``x-rework`` 1, ``x-fix2`` 2."""
    match = FOLLOW_UP_RE.match(name)
    return (match[1], int(match[2] or 1)) if match else (name, 0)


def _branches(job: dict[str, Any], prefix: str = "console-") -> set[str]:
    """The next/ branches a job's work can be merged from, in the repo whose worktrees are <prefix><branch>
    (console- for the Console, heartbeat- for the Heartbeat workspace); other repos' jobs never match."""
    tree = Path(str(job.get("cwd") or "")).name
    return {str(job["name"]), tree.removeprefix(prefix)} if tree.startswith(prefix) else set()


def vault_never_set_up(workspace: Path) -> bool:
    """The vault: the workspace folder is there, and it is empty or its vault_sync.json has an empty ``vault`` (as
    shipped). A folder with other things in it but no config is the wrong folder or a damaged one. A config that cannot
    be read, has no ``vault``, or names a folder which is missing, is a set-up vault."""
    if not workspace.is_dir():
        return False
    config = _vault_config(workspace)
    try:
        if runs.absent(config):
            return not any(workspace.iterdir())
        return json.loads(_regular_bytes(config).decode("utf-8")).get("vault") == ""
    except (OSError, ValueError, AttributeError):
        return False


def _vault_config(workspace: Path) -> Path:
    return workspace / "integrations" / "obsidian" / "vault_sync.json"


def _check_vault_config(workspace: Path) -> None:
    """Raise OSError when the vault's config is there and ``_regular_bytes`` refuses it. Ask before the workspace's
    scripts open it: they would wait on a pipe. A missing one is theirs to report."""
    try:
        _regular_bytes(_vault_config(workspace))
    except FileNotFoundError:
        pass


def orchestrator_set_up(hermes_home: Path, gateway: bool | None) -> bool:
    """The chat gateway and the self-check: not set up only when the gateway does not answer, none of
    ORCHESTRATOR_ENV is set and there is no orchestrator profile. A Hermes home that is itself a profile is looked
    up from the root two levels above it."""
    if gateway or any(os.environ.get(key) for key in ORCHESTRATOR_ENV):
        return True
    root = hermes_home.parent.parent if hermes_home.parent.name == "profiles" else hermes_home
    return not runs.absent(root / "profiles" / office.CHIEF_PROFILE)


def _link(path: str, **params: str) -> str:
    query = "&".join(f"{key}={quote(value, safe='/:')}" for key, value in params.items())
    return f"{path}?{query}" if query else path


def hides(name: str) -> bool:
    """Whether a name, such as a job's, looks like it holds a secret: then it goes into no id and no link. Ask about the
    name alone: some rules only match at the start of a text. Of a terminal's <server>/<name>, the name is tested alone
    too. A key file that cannot be read says nothing about a name; without the masking code every name counts."""
    texts = {name, name.rpartition("/")[2]}
    try:
        return any(tool_calls._mask(text) != text for text in texts)
    except tool_calls.KeyUnreadable:
        return any(tool_calls._mask_patterns(text) != text for text in texts)
    except Exception:  # noqa: BLE001 - a name that cannot be checked must not go out
        return True


def shown_key(name: str) -> str:
    """`name`, or a hash of one that `hides`: two names can read the same once masked."""
    return hashlib.sha256(name.encode("utf-8", "surrogatepass")).hexdigest()[:16] if hides(name) else name


def shown_id(item_id: str) -> str:
    """The id ``<kind>:<name>`` with ``shown_key`` of its name."""
    kind, _, name = item_id.partition(":")
    return f"{kind}:{shown_key(name)}"


def _regular_bytes(path: Path, *, tail: bool = False) -> bytes:
    """A regular file of at most FILE_CAP bytes, through a link if there is one, never waiting on a pipe. With `tail`, a
    longer file gives the whole lines of its last FILE_CAP bytes. Raises OSError for anything else (EFBIG: too long)."""
    fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOCTTY)
    try:
        info = os.fstat(fd)
        if stat.S_ISDIR(info.st_mode):
            raise IsADirectoryError(errno.EISDIR, os.strerror(errno.EISDIR), str(path))
        if not stat.S_ISREG(info.st_mode):
            raise OSError(errno.EINVAL, "Not a regular file", str(path))
        with os.fdopen(fd, "rb", closefd=False) as fh:
            if tail and info.st_size > FILE_CAP:
                fh.seek(info.st_size - FILE_CAP - 1)
                fh.readline(FILE_CAP + 1)  # up to the line break that ends what is left out
                return fh.read(FILE_CAP)
            data = fh.read(FILE_CAP + 1)
        if len(data) > FILE_CAP and not tail:
            raise OSError(errno.EFBIG, os.strerror(errno.EFBIG), str(path))
        return data
    finally:
        os.close(fd)


def _decoded(data: bytes) -> str:
    """The text with its line ends as read_text gives them, so that a task file's text is still found in a task.md."""
    return data.decode("utf-8", "replace").replace("\r\n", "\n").replace("\r", "\n")


def _too_long(exc: OSError) -> str:
    return ": it is larger than 1 MiB" if exc.errno == errno.EFBIG else ""


def _source_text(path: Path, *, tail: bool = False) -> str | None:
    """The file's text (`_regular_bytes`), "" when there is no such file, None when it is there and was not read."""
    try:
        return _decoded(_regular_bytes(path, tail=tail))
    except FileNotFoundError:
        return ""
    except OSError as exc:
        log_unread(logger, f"today: {masked(path.name)!r} could not be read{_too_long(exc)}", exc)
        return None


class _QuestionNote:
    """A note as vault_brain.list_questions is given it: read by ``_regular_bytes``. That list leaves out a note it
    cannot read without a word, so `refused` is called for one that is there and was not read."""

    def __init__(self, path: Path, refused: Callable[[], None]) -> None:
        self._path, self._refused = path, refused

    def read_text(self, **_kwargs: Any) -> str:
        try:
            return _decoded(_regular_bytes(self._path))
        except FileNotFoundError:  # deleted since the folder was listed
            raise
        except OSError as exc:
            log_unread(logger, f"today: a question note could not be read{_too_long(exc)}", exc)
            self._refused()
            raise


def _brief_text(path: Path) -> str | None:
    """A job's task.md, as ``_source_text``, but never through a link and never waiting on a pipe: anything there that
    is not a regular file of at most BRIEF_CAP bytes is not read."""
    there = office._is_there(path)  # asked first, so that a file just written is not one
    found = office._read_regular(path, BRIEF_CAP)
    if found is None or len(found[0]) > BRIEF_CAP:
        if found is None and not there:
            return ""
        logger.warning("today: %r of job %r %s", path.name, masked(path.parent.name),
                       "could not be read" if found is None else "is larger than 1 MiB")
        return None
    return _decoded(found[0])


BRIEF_SETTLED_S = 2.0  # a task.md changed more recently than this is read again: its stamp may not move twice
# task.md path -> (what stat said of the file, its text), kept across requests
_briefs: dict[str, tuple[tuple[int, ...], str]] = {}


def _kept_brief(path: Path) -> str | None:
    """``_brief_text``, without reading a file again that stat shows unchanged. Every job's task.md is asked for on
    every build, and a closed job's hardly ever changes. The change time is compared too, so a rewrite that puts the
    old size and modification time back is still seen. Only a text that was read is kept."""
    try:
        info = os.stat(path, follow_symlinks=False)
    except OSError:
        return _brief_text(path)
    if not stat.S_ISREG(info.st_mode):
        return _brief_text(path)
    seen = (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)
    key = str(path)
    kept = _briefs.get(key)
    if kept is not None and kept[0] == seen:
        return kept[1]
    text = _brief_text(path)
    if text is not None and time.time() - info.st_mtime >= BRIEF_SETTLED_S:
        _briefs[key] = (seen, text)
    else:
        _briefs.pop(key, None)
    return text


class _BriefIndex:
    """Which briefs hold a text, as ``text in brief`` says for each, without searching them all: with a thousand tasks
    and as many jobs that took most of a build, and every other page waited for it. A text of three lines or more can
    only be in a brief that has each of its inner lines as a whole line, so the line fewest briefs have picks the few
    that are searched."""

    def __init__(self, briefs: dict[str, str]) -> None:
        self.briefs = briefs
        self.having: dict[str, set[str]] = {}  # line -> the jobs whose brief has it
        for name, brief in briefs.items():
            for line in brief.split("\n"):
                self.having.setdefault(line, set()).add(name)

    def names(self, text: str) -> set[str]:
        inner = text.split("\n")[1:-1]
        some = min((self.having.get(line, set()) for line in inner), key=len) if inner else self.briefs.keys()
        return {name for name in some if text in self.briefs[name]}


def read_tick_job(hermes_home: Path) -> dict[str, Any] | None:
    """The tick's record in the orchestrator profile's cron store: {} when there is no store or no such job, None
    when the store cannot be read (GET /api/office shows that as unknown)."""
    path = hermes_home / "profiles" / office.CHIEF_PROFILE / "cron" / "jobs.json"
    try:
        text = _decoded(_regular_bytes(path))
    except FileNotFoundError:
        return {}
    except OSError as exc:
        log_unread(logger, f"today: the cron store could not be opened{_too_long(exc)}", exc)
        return None
    return _guard("the cron store", None, lambda: next(
        (j for j in json.loads(text)["jobs"] if j.get("name") == TICK_JOB), {}))


def read_merges(repo: Path) -> list[tuple[str, float, str]]:
    """(short hash, time, subject) of the merge commits on main, newest first, without the merges of main into a
    branch; empty when git cannot be asked."""
    return _git_merges(repo) or []


def _git_merges(repo: Path, rev: str = "main") -> list[tuple[str, float, str]] | None:
    """``read_merges``, but None when git cannot be asked; `rev` is main, or the commit main is at."""
    def read() -> list[tuple[str, float, str]]:
        command = ["git", "-C", str(repo), "log", rev, "--merges", "--format=%h%x1f%ct%x1f%s", "--"]
        done = subprocess.run(command, capture_output=True, text=True, timeout=GIT_TIMEOUT_S, check=True,
                              stdin=subprocess.DEVNULL)
        rows = (line.split("\x1f", 2) for line in done.stdout.splitlines())
        return [(r[0], float(r[1]), r[2]) for r in rows if len(r) == 3 and not INTO_BRANCH_RE.match(r[2])]

    return _guard("git log", None, read)


def merged_into_main(job: dict[str, Any], merges: list[tuple[str, float, str]], *, after: float = 0.0,
                     prefix: str = "console-") -> bool:
    """The job's branch was merged into main, and the job had finished by then (and not before `after`)."""
    started, finished = _epoch(job.get("started_at")), _epoch(job.get("finished_at"))
    if started is None or finished is None or not job.get("address"):
        return False
    branches = _branches(job, prefix)
    return any(at >= max(started, finished, after) and (m := MERGE_BRANCH_RE.match(subject)) and m[1] in branches
               for _h, at, subject in merges)


@dataclass
class _Today:
    """One request's inputs, each read at most once."""

    settings: Settings
    herdr: dict[str, Any]
    chat_runs: list[dict[str, Any]] | None
    repo: Path
    now: float
    pid_of: Callable[[str], int | None]
    tty_of: Callable[[int], str | None]
    failed: set[str] = field(default_factory=set)  # the sources a reading below could not read
    report_unread: bool = False  # an idle session's report is there and was not read
    brief_unread: bool = False  # a job's task.md is there and was not read

    # ---------------------------------------------------------------- shared readings

    @cached_property
    def jobs(self) -> dict[str, dict[str, Any]]:
        return _guard("the dispatch jobs", {}, lambda: {
            str(j["name"]): j for j in office.company().list_jobs(self.settings.dispatch_dir)})

    @cached_property
    def ledger(self) -> list[dict[str, Any]]:
        events, problem = _guard("the ledger", ([], "not read"),
                                 lambda: office.company().scan_ledger(self.settings.company_dir))
        problem = problem or _guard("the ledger", "not read", lambda: office.company().missing_ledger(
            self.settings.company_dir, list(self.jobs.values())))
        if problem:
            logger.warning("today: the ledger: %s", problem)
            self.failed.add("ledger")
        return events

    @cached_property
    def people(self) -> dict[str, dict[str, Any]]:
        """slug -> {name, title} of the staff and the former staff."""
        def read() -> dict[str, dict[str, Any]]:
            co = office.company()
            org = co.load_org(self.settings.company_dir)
            if org is None:
                return {}
            rows = [*org["alumni"], *co.roster(org)["staff"]]
            return {str(p["slug"]): p for p in rows if isinstance(p, dict) and p.get("slug")}

        return _guard("the roster", {}, read)

    @cached_property
    def office_read(self) -> dict[str, Any] | None:
        """The Office document, None when it could not be built."""
        return _guard("the office", None, lambda: office.build_office(
            self.settings.company_dir, self.settings.dispatch_dir, {"herdr": self.herdr},
            chat_runs=self.chat_runs, now=self.now))

    @property
    def office_doc(self) -> dict[str, Any]:
        return self.office_read or {}

    @cached_property
    def runs_read(self) -> runs.RunsDocument | None:
        """The runs document with its ``sources`` flags, None when it could not be built."""
        return _guard("the runs list", None, lambda: runs.build_runs(
            self.settings.company_dir, self.settings.dispatch_dir, self.settings.hermes_home, {"herdr": self.herdr},
            self.chat_runs, now=self.now, pid_of=self.pid_of, tty_of=self.tty_of, at_work_only=True))

    @property
    def rows(self) -> list[runs.Run]:
        return self.runs_read["runs"] if self.runs_read else []

    @cached_property
    def reviews(self) -> dict[str, dict[str, Any]]:
        """Each job's last verdict that set its stage: a CEO accept that is only recorded hides no send-back."""
        return office.company().latest_reviews(self.ledger)

    @cached_property
    def tick_lines(self) -> list[tuple[float | None, str]]:
        """(time, text) of each entry of TICK_LOG.md, in file order."""
        text = _source_text(self.settings.heartbeat_workspace / PLAN_DIR / "TICK_LOG.md", tail=True)
        if text is None:
            self.failed.add("tick log")
            text = ""
        found: list[tuple[float | None, str]] = []
        for raw in text.splitlines():
            match = TICK_LINE_RE.match(raw)
            if match:
                found.append((_local_time(match[1]), match[2]))
        return found

    @cached_property
    def tick_job(self) -> dict[str, Any]:
        """The tick's record in the orchestrator profile's cron store ({} when there is none)."""
        record = read_tick_job(self.settings.hermes_home)
        if record is None:
            self.failed.add("cron store")
        return record or {}

    @cached_property
    def names(self) -> QuestionNames:
        return QuestionNames(self.settings.heartbeat_workspace)

    @cached_property
    def _mask_text(self) -> Callable[[str], str]:
        """Both maskings of a question's texts. Without the vault's patterns (no vault, or they cannot be used) the tool
        calls' rules alone, as for the same texts in progress.py and briefing.py."""
        if vault_never_set_up(self.settings.heartbeat_workspace) or self.names.unusable:
            return masked
        return self.names.shown

    def masked_whole(self, text: str) -> str:
        """A text of the plan folder or of git with its secrets masked. Cut it afterwards, never before: the start of a
        secret alone would no longer look like one. Raises tool_calls.KeyUnreadable."""
        tool_calls._key_to_hide()
        return self._mask_text(text)

    def shown_line(self, text: str) -> str:
        """``masked_whole`` as one line, then cut. A text that was too long as written ends in "…" also when its mask
        made it short enough (as progress.py's _text)."""
        shown = self.masked_whole(text)
        return _line(f"{shown}…" if len(" ".join(text.split())) > TEXT_MAX else shown)

    def signed(self, slug: object, name: str) -> str:
        """MASTER_CONTROL for the Chief of Staff's own work, as the team feed signs it; else `name`."""
        return MASTER_CONTROL if slug and slug == self.office_doc.get("chief_of_staff") else name

    def job_who(self, job: dict[str, Any]) -> str:
        slug = job.get("employee")
        if slug:
            return str(self.people.get(str(slug), {}).get("name") or slug)
        return str(job.get("runtime") or "agent")

    def job_what(self, job: dict[str, Any], title: str) -> str:
        """`title` of `job`, or what stands in for it when it is a person's name (board_jobs.shown_title)."""
        names = {slug: person.get("name") for slug, person in self.people.items()}
        return board_jobs.shown_title(Path(str(job.get("dir", ""))), job, title, names)

    def run_open(self, row: runs.Run) -> str | None:
        """The Console view where this run can be looked at and acted on. No link holds a job's name that ``hides``."""
        kind, target, terminal = row["drilldown"]["kind"], row["drilldown"]["target"], row["terminal"]
        if row["source"] == "dispatch":
            name = row["id"].removeprefix("dispatch:")
            slug = self.jobs.get(name, {}).get("employee")
            if slug:
                return _link("/office", staff=str(slug))
            if not terminal:
                return None if hides(name) else _link("/office", job=name)
        if kind == "chat":
            return _link("/activity", session=target, run=row["id"].removeprefix("chat:"))
        if terminal:
            # a job's terminal has the job's name: then the page opens without that terminal picked
            return "/agents" if hides(terminal) else _link("/agents", agent=f"herdr:{terminal}")
        if row["source"] == "kanban":
            return "/board"
        if kind == "activity" and target.startswith("console-"):
            return _link("/activity", session=target)
        return _link("/agents", tab="hermes")

    # ---------------------------------------------------------------- needs_you

    def company_was_set_up(self) -> bool:
        """Something shows there is a company, so a missing roster means it moved: its folder was named by hand, its
        ledger is there (or cannot be ruled out), or a job belongs to an employee."""
        return (bool(os.environ.get("HEARTBEAT_CONSOLE_COMPANY_DIR"))
                or not runs.absent(self.settings.company_dir / "ledger.jsonl")
                or any(job.get("employee") for job in self.jobs.values()))

    def office_unread(self) -> bool:
        """No roster at all (can_start) and no trace of one is a company that does not exist yet; any other "not
        configured" is a failure."""
        doc = self.office_read
        return doc is None or (not doc.get("configured") and (not doc.get("can_start") or self.company_was_set_up()))

    def unread(self) -> list[str]:
        """The sources needs_you depends on that were not read in full."""
        found: list[str] = []
        if self.office_unread():
            found.append("office")
        self.ledger  # noqa: B018 - reading it records a failure
        if "ledger" in self.failed:
            found.append("ledger")
        if self.runs_read is None:
            found.append("runs")
        else:
            found += [s["source"] for s in self.runs_read["sources"]
                      if s["source"] in NEEDS_YOU_RUN_SOURCES and not s["available"]]
        if office.approvals_log_unread(self.settings.company_dir):
            found.append("approvals log")
        return found

    def needs_you(self) -> tuple[list[dict[str, Any]] | None, list[dict[str, Any]], list[str]]:
        """(everything waiting on the CEO, what was found, the sources that failed). The first is None when a source
        failed, and only then are the other two filled."""
        unread = self.unread()
        found: list[dict[str, Any]] = []
        for source, collect in (("approvals", self.approvals), ("escalations", self.escalated_reviews),
                                ("questions", self.questions)):
            items = _guard(source, None, collect)
            found += items or []
            if items is None or source in self.failed:  # failed: read in part, so what was found is kept
                unread.append(source)
        if unread:
            logger.warning("today: needs_you is unknown, not read: %s", ", ".join(unread))
            return None, found, unread
        return found, [], []

    def escalated_reviews(self) -> list[dict[str, Any]]:
        """The Office's ``needs_you``: jobs a reviewer escalated to him (absent until the review chain is merged)."""
        return [_need(f"review:{shown_key(item['job'])}", "escalation",
                      f"{self.signed(item.get('slug'), str(item['name']))}'s job was escalated to you",
                      _line(item["reason"]) if item.get("reason") else None,
                      "It stays unreviewed until you give a verdict.",
                      self.signed(item.get("by"), str(item["by_name"])),
                      _link("/office", job=item["job"], report="1") if masked(item["job"]) == item["job"] else None)
                for item in self.office_doc.get("needs_you") or []]

    def approvals(self) -> list[dict[str, Any]]:
        """Everything stopped on a prompt right now. A job Avery escalated says why; one whose terminal cannot be
        checked stays listed when her last decision was to escalate it."""
        staff = {p["job"]["name"]: p for p in self.office_doc.get("staff") or [] if p.get("job") and p.get("approval")}
        decisions = office._escalations(self.settings.company_dir)
        panes = {str(p.get("id")): p for p in self.herdr.get("agents") or [] if isinstance(p, dict)}
        found: list[dict[str, Any]] = []
        for row in self.rows:
            if row["source"] not in ("dispatch", "herdr", "chat"):
                continue
            name = row["id"].removeprefix("dispatch:") if row["source"] == "dispatch" else None
            last = decisions.get(name) if name else None
            escalated = last is not None and last.get("verdict") == "escalate"
            unseen = row["state"] == "unknown" and escalated and not self.jobs.get(name or "", {}).get("closed_at")
            if row["state"] != "blocked" and not unseen:
                continue
            person = staff.get(name) if name else None
            pane = panes.get(row["terminal"] or "", {})
            opens = self.run_open(row)
            if person:
                approval = person["approval"]
                reason, detail = approval.get("escalation"), approval.get("description")
                opens = _link("/office", approval=person["slug"])
            else:
                reason = (str(last.get("reason") or "") or None) if unseen and last else \
                    office._escalation(last, pane.get("activity"))
                # the Office has masked its own; a permission prompt too, since it is answered on the page `opens` names
                reason, detail = office._shown(reason), office._shown(pane.get("activity"))
            # the Chief's own rows say MASTER_CONTROL, by the rule working_now uses: the job's employee, or the Chief's
            # name on a row without a job
            chief = self.people.get(str(self.office_doc.get("chief_of_staff")), {})
            job = self.jobs.get(name, {}) if name else {}
            owner = self.people.get(str(job.get("employee")), {})
            if not owner and chief and row["who"] == chief.get("name"):
                owner = chief
            who = MASTER_CONTROL if chief and owner is chief else row["who"]
            if unseen:
                title, if_nothing = f"{who}'s job was escalated to you (its terminal cannot be checked)", None
            else:
                title = "Your own session is waiting for your OK" if who == "You" else f"{who} is waiting for your OK"
                if_nothing = "It stays stopped at this prompt."
            why = reason or detail
            found.append(_need(f"approval:{shown_id(row['id'])}", "escalation" if reason else "approval", title,
                               _line(why) if why else None, if_nothing, who, opens))
        return found

    def questions(self) -> list[dict[str, Any]]:
        """The vault questions still waiting for his answer. Each opens Today's question panel (questions.py)."""
        if vault_never_set_up(self.settings.heartbeat_workspace):
            return []
        vault = _vault_brain(self.settings.heartbeat_workspace)
        if vault is None:
            raise FileNotFoundError("scripts/vault_brain.py is not in the Heartbeat workspace")
        _check_vault_config(self.settings.heartbeat_workspace)
        brain = vault.Brain.from_config(_vault_config(self.settings.heartbeat_workspace))
        names = self.names
        found: list[dict[str, Any]] = []
        walk = getattr(brain, "iter_notes", None)
        if walk is not None:  # the list opens every note itself, and would wait on a pipe among them
            brain.iter_notes = lambda *args, **kwargs: (
                (rel, _QuestionNote(path, lambda: self.failed.add("questions"))) for rel, path in walk(*args, **kwargs))
        waiting = vault.list_questions(brain, status="waiting")
        # the folders the list had to leave out (an older script does not note them). One with a hidden name counts too:
        # its questions are listed here, masked. Which folder it is, is not said
        if getattr(brain, "unread", None):
            self.failed.add("questions")
        for q in waiting:
            text = _guard("a question note", None, lambda q=q: self._note_text(brain.path(q["rel"])))
            if text is None:  # still listed, by its title
                self.failed.add("questions")
                text = ""
            until = re.search(r"^\*\*Until you answer:\*\*\s*(.+)$", text, re.MULTILINE)
            body = text.split("\n---\n", 1)[1] if text.startswith("---\n") and "\n---\n" in text else text
            first = next((ln for ln in body.splitlines() if ln.strip() and not ln.startswith(("#", "*", ">"))), None)
            # masked before the cut: the start of a secret alone would no longer look like one
            item_id = names.item_id(q)  # holds no secret: a name that looks like one is hashed
            found.append(_need(item_id, "question", names.title(q),
                               _line(names.shown(first)) if first else None,
                               _line(names.shown(until[1])) if until else None,
                               MASTER_CONTROL, _link("/", question=item_id)))
        return found

    @staticmethod
    def _note_text(path: Path) -> str:
        """A listed question note's text, "" when it is gone since. Raises OSError when it is there and not read."""
        try:
            return _decoded(_regular_bytes(path))
        except FileNotFoundError as exc:
            log_unread(logger, "today: a question note could not be read", exc)
            return ""

    # ---------------------------------------------------------------- working_now

    def working_now(self) -> list[Working] | None:
        """Who is at work, [] for nobody, with Master Control while her tick runs. None when the runs, or one of
        their sources other than company (which only costs names and verdicts), were not read."""
        if self.runs_read is None:
            return None
        unread = [s["source"] for s in self.runs_read["sources"] if s["source"] != "company" and not s["available"]]
        if unread:
            logger.warning("today: working_now is unknown, not read: %s", ", ".join(unread))
            return None
        chief = self.people.get(str(self.office_doc.get("chief_of_staff")), {})
        found: list[Working] = []
        for row in self.rows:
            state = row["state"]
            if state not in ("working", "blocked"):  # finished, lost, or an idle pane: not at work
                continue
            job = self.jobs.get(row["id"].removeprefix("dispatch:"), {}) if row["source"] == "dispatch" else {}
            person = self.people.get(str(job.get("employee")), {})
            if not person and chief and row["who"] == chief.get("name"):
                person = chief
            what = self.job_what(job, short_title(row["what"], str(job["name"]))) if job else row["what"]
            who = MASTER_CONTROL if chief and person is chief else row["who"]
            found.append({"id": row["id"], "who": who, "role": person.get("title"), "what": what,
                          "project": job.get("project") or None, "state": state, "since": _epoch(row["since"]),
                          "open": self.run_open(row)})
        # her tick is a cron run, not a session in the runs list
        if (chief and chief.get("status") != "paused" and office._tick_state(self.tick_job, self.now) == "working"
                and not any(w["who"] == MASTER_CONTROL for w in found)):
            found.append({"id": f"tick:{self.tick_job.get('id') or TICK_JOB}", "who": MASTER_CONTROL,
                          "role": chief.get("title"), "what": office.TICK_WORKING, "project": None, "state": "working",
                          "since": None,  # the claim's time is refreshed every minute: it is not when the run began
                          "open": _link("/office", staff=str(self.office_doc.get("chief_of_staff")))})
        return [{**row, "id": shown_id(row["id"])} for row in found]

    # ---------------------------------------------------------------- finished_today

    @property
    def midnight(self) -> float:
        return datetime.fromtimestamp(self.now).replace(hour=0, minute=0, second=0, microsecond=0).timestamp()

    @cached_property
    def merges(self) -> list[tuple[str, float, str]]:
        """``read_merges`` of the Console's checkout."""
        found = _git_merges(self.repo)
        if found is None and not runs.absent(self.repo / ".git"):  # not a checkout: there is no history to read
            self.failed.add("git log")
        return found or []

    @cached_property
    def workspace_merges(self) -> list[tuple[str, float, str]]:
        """``read_merges`` of the Heartbeat workspace, which has jobs of its own; [] when it is not a checkout."""
        workspace = self.settings.heartbeat_workspace
        if runs.absent(workspace / ".git"):
            return []
        found = _git_merges(workspace)
        if found is None:
            self.failed.add("workspace git log")
        return found or []

    def running(self, name: str) -> bool:
        return any(r["id"] == f"dispatch:{name}" and r["state"] in ("working", "blocked") for r in self.rows)

    def idle_report_at(self, job: dict[str, Any]) -> float | None:
        """When an open session job that has gone idle last wrote its report; None for any other job, or no report
        that could be read. A report that is there and was not read sets `report_unread`.
        A session has no exit code, so this is how its work shows as finished before the job is closed."""
        if job.get("mode") != "session" or job.get("exit") is not None or job.get("closed_at"):
            return None
        if not any(r["id"] == f"dispatch:{job['name']}" and r["state"] == "done" for r in self.rows):
            return None
        for filename in office._report_names(job):
            path = Path(job["dir"]) / filename
            there = office._is_there(path)  # asked first, so that a file just written is not one
            found = office._read_regular(path, office.REPORT_CAP)
            if found is None and there:
                logger.warning("today: %s of job %s could not be read", filename, job["name"])
                self.report_unread = True
            if found is not None and found[0].strip():
                return found[1].st_mtime
        return None

    def finished_today(self) -> list[Finished]:
        """Jobs that finished today (closed or not) with their last verdict, and today's merges on main that none of
        them explains."""
        merges = [m for m in self.merges if m[1] >= self.midnight]
        claimed: set[str] = set()
        found: list[tuple[float, Finished]] = []
        for name, job in self.jobs.items():
            finished = _epoch(job.get("finished_at"))  # the exit's time, else the closing's
            if finished is None:
                finished = self.idle_report_at(job)
            if finished is None or finished < self.midnight or not job.get("address"):  # no address: it never started
                continue
            branches = _branches(job)
            hits = [h for h, _at, subject in merges if (m := MERGE_BRANCH_RE.match(subject)) and m[1] in branches]
            claimed.update(hits)  # one row for the job, however often its branch was merged today
            merged = hits[0] if hits else None
            review = self.reviews.get(name)
            by = office.company().review_author(review) if review else None
            what = office._shown(self.job_what(job, short_title(office._task_title(job), name))) or ""
            if job.get("exit") not in (None, 0) or job.get("error"):
                # first: a key that was cut short is only known where the text ends
                what = f"{tool_calls.without_gateway_key(what)} (stopped with an error)"
            found.append((finished, {
                "id": f"job:{name}", "who": self.signed(job.get("employee"), self.job_who(job)), "what": _line(what),
                "verdict": str(review["verdict"]) if review else "none",
                "reviewed_by": None if by in (None, "unknown") else self.signed(by, str(self.people.get(by, {}).get("name") or by)),
                "merged": merged, "open": _link("/office", job=name, report="1") if masked(name) == name else None}))
        for commit, at, subject in merges:
            if commit not in claimed:
                found.append((at, {"id": f"merge:{commit}", "who": None, "what": self.shown_line(subject), "verdict": "none",
                                   "reviewed_by": None, "merged": commit, "open": None}))
        found.sort(key=lambda pair: pair[0], reverse=True)
        return [{**item, "id": shown_id(item["id"])} for _at, item in found]

    # ---------------------------------------------------------------- next_up

    def _sent_back(self, name: str) -> bool:
        last = self.reviews.get(name)
        if last is None:
            return False
        co = office.company()
        return last["verdict"] == "rework" or co.review_stage(last) == co.SENT_BACK

    def _merged(self, job: dict[str, Any], after: float = 0.0) -> bool:
        """Its branch was merged into its repo's main, and the job had finished by then. A send-back is `_done`'s to
        judge, by giving its time as `after`."""
        if merged_into_main(job, self.merges, after=after):
            return True
        in_worktrees = Path(str(job.get("cwd") or "")).parent.name == ".worktrees"
        return in_worktrees and merged_into_main(job, self.workspace_merges, after=after, prefix="heartbeat-")

    def _done(self, names: set[str]) -> bool:
        """The work known by these job names is not next. Names of one base job are judged together, from the earliest
        round named; any one base being done is enough."""
        earliest: dict[str, str] = {}
        for name in sorted(names, key=lambda n: _generation(n)[1]):
            earliest.setdefault(_generation(name)[0], name)
        return any(self._newest_round_done(name) for name in earliest.values())

    @cached_property
    def rounds_of(self) -> dict[str, list[tuple[str, int]]]:
        """base job -> (job name, round) of every job of it. One pass: asked for every plan task."""
        found: dict[str, list[tuple[str, int]]] = {}
        for name in self.jobs:
            base, round_ = _generation(name)
            found.setdefault(base, []).append((name, round_))
        return found

    def _newest_round_done(self, name: str) -> bool:
        """Of job `name` and its later -fix and -rework rounds, the one started last is settled or merged. When a round
        was sent back after that one started, only a merge made since the send-back counts."""
        base, round_ = _generation(name)
        rounds = [(_epoch(self.jobs[other].get("started_at")) or 0.0, other_round, other)  # (started, round, job name)
                  for other, other_round in self.rounds_of.get(base, []) if other == name or other_round > round_]
        if not rounds:
            return False
        started, _round, newest = max(rounds)
        sent_back = [at for _started, _n, other in rounds if self._sent_back(other)
                     and (at := _epoch(self.reviews[other].get("at")) or 0.0) > started]
        job = self.jobs[newest]
        if sent_back:
            return self._merged(job, after=max(sent_back))
        return self._settled(job) or self._merged(job)

    def _settled(self, job: dict[str, Any]) -> bool:
        """Done successfully, or still running (then it shows under working_now): not something that is next.
        Successful is exit 0 (for a session, which has none: closed without an error, or idle with a report) and no
        send-back. Failed and sent-back work stays next."""
        if job.get("exit") is None and self.running(job["name"]):
            return True
        if self._sent_back(job["name"]):
            return False
        if job.get("exit") is not None:
            return job["exit"] == 0
        if job.get("mode") != "session":
            return False
        if job.get("closed_at"):
            return bool(job.get("address")) and not job.get("error")
        return self.idle_report_at(job) is not None

    def plan_tasks(self) -> list[NextUp]:
        """The plan folder's task files whose work is not done (`_done`). A file's jobs are matched by name (also
        without a leading staff first name), or by the file's text being in the job's task.md. ``*-common.md`` are
        preambles, not tasks."""
        folder = self.settings.heartbeat_workspace / PLAN_DIR
        briefs: dict[str, str] = {}
        for name, job in self.jobs.items():
            brief = _kept_brief(Path(job.get("dir", "")) / "task.md")
            if brief is None:  # the text may be all that links this job to a task
                self.brief_unread = True
            briefs[name] = brief or ""
        held_in = _BriefIndex(briefs)
        first_names = {slug.split("-", 1)[0] for slug in self.people}
        found: list[NextUp] = []
        try:  # not glob: it says nothing about a folder it cannot list
            paths = sorted(p for p in folder.iterdir() if p.name.startswith("task-") and p.name.endswith(".md"))
        except FileNotFoundError:
            paths = []
        except OSError as exc:
            log_unread(logger, "today: the plan folder could not be read", exc)
            self.failed.add("plan folder")
            paths = []
        for path in paths:
            raw = _source_text(path)
            if raw is None:
                self.failed.add("plan folder")
            text = (raw or "").strip()
            stem = path.stem.removeprefix("task-")
            if not text or stem.endswith("-common"):
                continue
            first, _, rest = stem.partition("-")
            names = {stem, rest} if rest and first in first_names else {stem}
            holding = held_in.names(text)
            mine = [job for name, job in self.jobs.items() if name in names or name in holding]
            if self._done(names | {str(job["name"]) for job in mine}):
                continue
            shown = self.masked_whole(text)  # the title and the owner are cut out of it
            owner = self.signed(mine[-1]["employee"], self.job_who(mine[-1])) if mine and mine[-1].get("employee") else None
            if owner is None:
                you = re.search(r"\bYou:\s*([^,.\n]+)", shown)
                slug = you[1].strip() if you else ""
                owner = self.signed(slug, str(self.people.get(slug, {}).get("name") or slug)) if you else None
            # the file's name stands in for a title, and in the id
            found.append({"id": shown_id(f"plan:{path.stem}"), "what": short_title(shown, self.masked_whole(stem)),
                          "owner": owner, "source": "plan"})
        return found

    def directives(self) -> list[NextUp]:
        """DIRECTIVE.md's numbered items that name a job whose work is not done, by number. Items that name no job are
        shown by the Progress section, not here."""
        text = _source_text(self.settings.heartbeat_workspace / PLAN_DIR / "DIRECTIVE.md")
        if text is None:
            self.failed.add("directive")
            text = ""
        items: dict[int, str] = {}
        for raw in text.splitlines():
            match = DIRECTIVE_RE.match(raw)
            if match:
                items[int(match[1])] = match[2]
        found: list[NextUp] = []
        for number, item in sorted(items.items()):
            named = re.search(r"\bjob ([a-z0-9][a-z0-9_-]*[a-z0-9])", item)
            if not named or self._done({named[1]}):
                continue
            owner = re.search(r"\(([A-ZÀ-Þ][\wÀ-ÿ]+)(?:,| builds)", self.masked_whole(item))
            found.append({"id": f"directive:{number}", "what": self.shown_line(item), "owner": owner[1] if owner else None,
                          "source": "directive"})
        return found

    def next_tick(self) -> list[NextUp]:
        when = self.tick()["next_run"]
        if when is None:
            return []
        return [{"id": f"tick:{self.tick_job.get('id') or TICK_JOB}", "what": "Master Control's next self-wake tick",
                 "owner": MASTER_CONTROL, "source": "tick"}]

    # ---------------------------------------------------------------- unread lists

    def lists_unread(self, broken: dict[str, list[str]]) -> dict[str, list[str]]:
        """For each list, the sources it was not read from in full. Call it after the lists are built; `broken` holds
        the parts of a list that failed whole."""
        # read what a list may not have needed to ask for, so that a failure is still recorded
        self.ledger, self.tick_job, self.tick_lines, self.merges, self.workspace_merges  # noqa: B018
        failed = set(self.failed)
        if _guard("the job folders", ["not read"], lambda: board_jobs._unreadable_jobs(self.settings.dispatch_dir)):
            failed.add("dispatch")
        if self.runs_read is None:
            failed.add("runs")
        else:
            failed |= {s["source"] for s in self.runs_read["sources"] if not s["available"]}
        if _guard("the office", True, self.office_unread):
            failed.add("office")
        # a report or task.md is part of its job's records; the ticker reads neither here
        records = {"finished_today", "next_up"} if self.report_unread else set()
        if self.brief_unread:
            records.add("next_up")
        return {name: list(dict.fromkeys(
                    [*(s for s in sources if s in failed or (s == "dispatch" and name in records)), *broken[name]]))
                for name, sources in LIST_SOURCES.items()}

    # ---------------------------------------------------------------- health and ticker

    def tick(self) -> dict[str, Any]:
        job = self.tick_job
        live = job.get("enabled", True) and not job.get("paused_at")
        return {"last_run": _epoch(job.get("last_run_at")),
                "next_run": _epoch(job.get("next_run_at")) if live else None,
                "last_summary": self.shown_line(self.tick_lines[-1][1]) if self.tick_lines else None}

    def checks(self) -> dict[str, str | None]:
        """main's last recorded check results: the newest TICK_LOG entry saying ``main: backend …, vitest …``."""
        found: dict[str, str | None] = {"backend": None, "frontend": None}
        for at, text in sorted(self.tick_lines, key=lambda line: line[0] or 0.0, reverse=True):
            if None not in found.values():
                break
            # masked before the counts are cut out of it, and only an entry that has some: masking a long log is slow
            match = MAIN_CHECKS_RE.search(text) and MAIN_CHECKS_RE.search(self.masked_whole(text))
            if not match:
                continue
            stamp = f" ({datetime.fromtimestamp(at):%Y-%m-%d %H:%M})" if at else ""
            for part in (p.strip() for p in re.split(r"[,;]", match[1])):
                key = "backend" if part.startswith("backend ") else "frontend" if part.startswith("vitest ") else None
                if key and found[key] is None:
                    found[key] = part + stamp
        return found

    def ticker(self) -> list[Tick]:
        found: list[tuple[Tick, bool]] = []  # with whether it is a line of the log
        for event in self.office_doc.get("events") or []:
            at = _epoch(event.get("at"))
            if at is not None:
                slug = event.get("slug")
                found.append(({"at": at, "text": event["text"],
                               "open": _link("/office", staff=slug) if slug else "/office"}, False))
        found += [({"at": at, "text": text, "open": None}, True) for at, text in self.tick_lines if at is not None]
        found.sort(key=lambda pair: pair[0]["at"], reverse=True)
        # only the lines that are shown are masked: masking a long log is slow
        return [{**tick, "text": self.shown_line(tick["text"])} if logged else tick for tick, logged in found[:TICKER_MAX]]


def _need(item_id: str, kind: str, title: str, why: str | None, if_nothing: str | None, who: str,
          opens: str | None) -> dict[str, Any]:
    return {"id": item_id, "kind": kind, "title": title, "why": why, "if_nothing": if_nothing, "from": who,
            "open": opens}


class QuestionNames:
    """What may be shown of the vault questions' file names, ids and texts, here and in briefing.py. A name that looks
    like a secret to the tool calls' rules or to the vault's (feed.py's test) goes into no id and no link. A workspace
    without a vault_sync.py has no vault rules; with one that cannot be used, any text may be a secret."""

    def __init__(self, workspace: Path) -> None:
        self._view: vault.Vault | None = None
        self._unread = False
        if not runs.absent(workspace / "scripts" / "vault_sync.py"):
            try:
                _check_vault_config(workspace)
                self._view = vault.Vault(workspace)
            except (OSError, vault.Unavailable) as exc:  # the text of an Unavailable is the app's own
                log_unread(logger, "today: the vault's secret patterns could not be read", exc,
                           own_message=isinstance(exc, vault.Unavailable))
                self._unread = True

    @property
    def unusable(self) -> bool:
        """The vault's patterns are there and cannot be used."""
        return self._unread

    def hidden(self, key: str) -> bool:
        """Whether a note's path, or the id written in it, looks like a secret. The bare file name is tested as well:
        some rules only match at the start or the end of a text."""
        return self._unread or any(
            masked(text) != text or (self._view is not None and not self._view.listable(text))
            for text in (key, vault._name(key)))

    def item_id(self, q: dict[str, Any]) -> str:
        """The note's own id, else its path, or a hash of the one that is hidden."""
        key = str(q["id"] or q["rel"])
        if self.hidden(key):
            key = hashlib.sha256(key.encode("utf-8", "replace")).hexdigest()[:16]
        return f"question:{key}"

    def title(self, q: dict[str, Any]) -> str:
        """The title is the file name without its ending."""
        return self.shown(str(q["title"]))

    def shown(self, text: str) -> str:
        """A question's text through both maskings. Cut it afterwards, never before."""
        if self._unread:
            return "(withheld: it cannot be masked)"
        text = masked(text)
        return self._view.mask(text)[0] if self._view else text


_vault_modules: dict[Path, ModuleType] = {}


def _vault_brain(workspace: Path) -> ModuleType | None:
    """The workspace's scripts/vault_brain.py as a module (the one reader of question notes), else None."""
    script = workspace / "scripts" / "vault_brain.py"
    if script not in _vault_modules:
        if not script.is_file():
            return None
        name = f"heartbeat_vault_brain_{len(_vault_modules)}"
        spec = importlib.util.spec_from_file_location(name, script)
        assert spec is not None and spec.loader is not None, script
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module  # its dataclasses look their module up while it loads
        spec.loader.exec_module(module)
        _vault_modules[script] = module
    return _vault_modules[script]


class StageTimes:
    """Where the time of one build went, from the moment this is made. Stages that wait side by side overlap, so
    they may add up to more than the total."""

    def __init__(self) -> None:
        self.began = time.perf_counter()
        self.spent: dict[str, float] = {}  # stage -> seconds

    def timed(self, stage: str, collect: Callable[[], T]) -> T:
        start = time.perf_counter()
        try:
            return collect()
        finally:
            self.spent[stage] = self.spent.get(stage, 0.0) + time.perf_counter() - start

    def log_if_slow(self) -> None:
        total = time.perf_counter() - self.began
        if total >= SLOW_BUILD_S:  # stage names and seconds only, nothing that was read
            logger.warning("today: built in %.1f s: %s", total, ", ".join(
                f"{stage} {seconds:.2f}"
                for stage, seconds in sorted(self.spent.items(), key=lambda s: s[1], reverse=True)))


@office.read_once
def build_today(settings: Settings, herdr: dict[str, Any], *, chat_runs: list[dict[str, Any]] | None,
                rate_limits: dict[str, Any] | None, gateway: bool | None, repo: Path, now: float | None = None,
                pid_of: Callable[[str], int | None] = background_agents.hc_pid,
                tty_of: Callable[[int], str | None] = background_agents.tty_of_pid,
                times: StageTimes | None = None) -> dict[str, Any]:
    """The Today document. `herdr` is the Herdr source's agents block, `chat_runs` the run hub's runs, `rate_limits`
    the usage source's (None while unread), `gateway` whether the chat bridge answers, `repo` the Console's git
    checkout. Raises tool_calls.KeyUnreadable while the chat gateway's key file cannot be read: the route keeps the
    document for a few seconds, and what was withheld in it would still be missing once the file is back. A caller
    that gives `times` has work of its own to count and logs it; else a slow build is logged here."""
    tool_calls._key_to_hide()
    today = _Today(settings, herdr, chat_runs, repo, time.time() if now is None else now, pid_of, tty_of)
    own_times = times is None
    times = times or StageTimes()
    timed = times.timed

    # the shared readings first, so that each one's time is its own and not that of the section which asks first
    timed("job folders", lambda: today.jobs)
    timed("ledger", lambda: today.ledger)
    timed("roster", lambda: today.people)
    timed("office", lambda: today.office_read)
    timed("runs", lambda: today.runs_read)
    timed("git", lambda: (today.merges, today.workspace_merges))
    weekly = (rate_limits or {}).get("anthropic") or {}
    chief = timed("orchestrator", lambda: _guard(
        "the orchestrator profile", True, lambda: orchestrator_set_up(settings.hermes_home, gateway)))
    tick = timed("tick", lambda: _guard(
        "the tick", {"last_run": None, "next_run": None, "last_summary": None}, today.tick))
    needs_you, partial, unread = timed("needs you", lambda: _guard(
        "what needs you", (None, [], ["needs_you"]), today.needs_you))
    broken: dict[str, list[str]] = {name: [] for name in LIST_SOURCES}

    def listed(name: str, source: str, what: str, collect: Callable[[], list[T]]) -> list[T]:
        found = timed(what, lambda: _guard(what, None, collect))
        if found is None:
            broken[name].append(source)
        return found or []

    finished = listed("finished_today", "finished today", "finished today", today.finished_today)
    next_up = [*listed("next_up", "cron store", "the next tick", today.next_tick),
               *listed("next_up", "plan folder", "the plan's tasks", today.plan_tasks),
               *listed("next_up", "directive", "the directive", today.directives)]
    ticker = listed("ticker", "ticker", "the ticker", today.ticker)
    working = timed("working now", lambda: _guard("working now", None, today.working_now))
    checks = timed("checks", lambda: _guard("the checks", {"backend": None, "frontend": None}, today.checks))
    lists_unread = timed("unread lists", lambda: _guard(
        "the unread lists", {name: ["not checked"] for name in LIST_SOURCES}, lambda: today.lists_unread(broken)))
    document = {
        "generated_at": today.now,
        "needs_you": needs_you,
        "needs_you_partial": partial,
        "needs_you_unread": unread,
        "working_now": working,
        "finished_today": finished,
        "next_up": next_up,
        "health": {
            "usage": {"weekly_pct": weekly.get("weekly_pct_used"), "resets_at": _epoch(weekly.get("resets_at")),
                      "read_at": None if weekly.get("weekly_pct_used") is None else _epoch(weekly.get("observed_at"))},
            "tick": tick,
            "checks": checks,
            "services": {"console": True, "gateway": gateway if chief else None},
            "orchestrator_set_up": chief,
        },
        "ticker": ticker,
        "lists_unread": lists_unread,
    }
    tool_calls._key_to_hide()  # again: the file may have become unreadable on the way
    if own_times:
        times.log_if_slow()
    return document
