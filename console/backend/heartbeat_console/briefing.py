"""The morning report (GET /api/briefing?since=<epoch seconds>): what happened while the CEO was away.

Read-only and built from records, with no model call: the ``LIVE:`` lines of each plan folder's TICK_LOG.md, the merges
on main of the Console's checkout, the company ledger, Master Control's answers in ``approvals.jsonl``, and for what
needs him now the Today document (today.py).

Five sections, each ``{items, unread}``. Empty ``items`` with empty ``unread`` means nothing happened; a name in
``unread`` means that source was not read in full, and ``items`` then holds only what was found. A source that was never
set up is empty, not unread. An item opens its record: ``open`` is a Console address, or null when the Console has no
page for it and ``record`` holds the record's own lines. Every time is in epoch seconds. Text taken from a record is
masked (tool_calls._mask). When the chat gateway's key file cannot be read, each such text says so instead, and the rest
stays. When the masking code cannot be loaded, the route answers 503 with the reason (app.py).
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import subprocess
import time
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, TypedDict

from fastapi import APIRouter, Query

from . import office, progress, runs, today, today_overview, tool_calls
from .config import Settings
from .sources.hermes import masked
from .titles import job_title

logger = logging.getLogger(__name__)

FIRST_VISIT_S = 24 * 3600  # how far back a browser with no recorded visit looks
OLDEST_S = 14 * 24 * 3600  # never further back than this
TICK_SLACK_S = 60  # a tick line's stamp is cut to the minute
MERGE_RE = re.compile(r"^Merge [^:]+: (.+)$")
AUTHOR_RE = re.compile(r"^(.*?)\s*\(([^()]+)\)(?:;.*)?$")
REVERT_OF_RE = re.compile(r"^Revert the merge of [^(]*\(([0-9a-f]{7,40})\)")  # this repo's wording
REVERTS_RE = re.compile(r"This reverts commit ([0-9a-f]{7,40})")  # git's own
CONSOLE_PLAN = today.PLAN_DIR.name  # the tick log whose LIVE lines speak for this checkout's merges
MASTER_CONTROL = today.MASTER_CONTROL
# Today's source names that mean nothing on screen
SOURCE_WORDS = {"office": "the Office", "runs": "the runs list", "dispatch": "the dispatch jobs",
                "company": "the company jobs", "chat": "the chats", "herdr": "the agent terminals",
                "needs_you": "what needs you"}


class Item(TypedDict):
    id: str
    text: str
    detail: str | None
    at: float | None
    open: str | None
    record: list[str]


class Section(TypedDict):
    items: list[Item]
    unread: list[str]


def _item(item_id: str, text: str, *, detail: str | None = None, at: float | None = None, opens: str | None = None,
          record: list[str] | None = None) -> Item:
    return {"id": item_id, "text": text, "detail": detail, "at": at, "open": opens, "record": record or []}


def _section(items: list[Item], unread: list[str]) -> Section:
    items.sort(key=lambda item: item["at"] or 0.0, reverse=True)
    return {"items": items, "unread": list(dict.fromkeys(unread))}


def _when(at: float) -> str:
    return f"{datetime.fromtimestamp(at):%Y-%m-%d %H:%M}"


# --------------------------------------------------------------------------- what went live

def _live_lines(settings: Settings, since: float) -> tuple[list[tuple[float, str, str]], list[str]]:
    """((time, text, plan folder) of every LIVE line of every plan's tick log, what was not read)."""
    found: list[tuple[float, str, str]] = []
    unread: list[str] = []
    workspace = settings.heartbeat_workspace
    plans = workspace / progress.PLANS_DIR
    if not workspace.is_dir():
        return found, ["the Heartbeat workspace"]
    try:
        with os.scandir(plans) as entries:
            folders = sorted(e.name for e in entries if e.is_dir(follow_symlinks=False))
    except OSError:
        return found, [] if runs.absent(plans) else ["the tick logs"]
    for name in folders:
        try:
            folder = os.open(plans / name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
            try:
                text = progress._tail(folder, progress.TICK_LOG)
                cut = os.stat(progress.TICK_LOG, dir_fd=folder).st_size > progress.TICK_LOG_CAP
            finally:
                os.close(folder)
        except FileNotFoundError:
            continue
        except OSError as exc:
            today.log_unread(logger, f"briefing: the tick log of {masked(name)!r} could not be read", exc)
            unread.append(f"the tick log of {masked(progress._clean(name))}")
            continue
        first: float | None = None  # the oldest stamp that was read
        for raw in text.splitlines():
            match = today.TICK_LINE_RE.match(raw)
            if not match:
                continue
            at = today._local_time(match[1])
            first = at if first is None else first
            if not match[2].startswith(progress.LIVE_MARK):
                continue
            said = masked(match[2].removeprefix(progress.LIVE_MARK).strip())
            if at is not None and said:
                found.append((at, said, name))
        if cut and (first is None or first > since - TICK_SLACK_S):
            unread.append(f"older lines of the tick log of {masked(progress._clean(name))}")
    return found, unread


def _git_log(repo: Path, since: float, *args: str) -> str:
    command = ["git", "-C", str(repo), "log", "main", f"--since=@{int(since)}", *args, "--"]
    return subprocess.run(command, capture_output=True, text=True, errors="replace", timeout=today.GIT_TIMEOUT_S,
                          check=True, stdin=subprocess.DEVNULL).stdout


def _same_commit(commit: str, named: list[str]) -> bool:
    return any(commit.startswith(other) or other.startswith(commit) for other in named)


def _reverted(repo: Path, since: float) -> list[str]:
    """The hashes that reverts on main since `since` name. A revert that was itself reverted names nothing."""
    out = _git_log(repo, since, "--grep=^Revert", "--grep=^Reapply", "--format=%h%x1f%s%x1f%b%x1e")
    named: list[str] = []
    for row in out.split("\x1e"):  # newest first
        fields = row.strip("\n").split("\x1f")
        if len(fields) != 3 or not fields[1].startswith(("Revert ", "Reapply ")) or _same_commit(fields[0], named):
            continue
        ours = REVERT_OF_RE.match(fields[1])
        named += [*([ours[1]] if ours else []), *REVERTS_RE.findall(fields[2])]
    return named


def _merges(repo: Path, since: float) -> list[tuple[str, float, str]]:
    """(short hash, time, subject) of the merges on main since `since`, without merges of main into a branch and without
    reverted ones. Raises when git cannot say; a folder that is no checkout has none."""
    if runs.absent(repo / ".git"):
        return []
    # --first-parent: a merge of one branch into another is not news. _reverted still reads every commit.
    out = _git_log(repo, since, "--first-parent", "--merges", "--format=%h%x1f%ct%x1f%s")
    reverted = _reverted(repo, since)
    rows = (line.split("\x1f", 2) for line in out.splitlines())
    return [(r[0], float(r[1]), masked(r[2])) for r in rows
            if len(r) == 3 and float(r[1]) > since and not today.INTO_BRANCH_RE.match(r[2])
            and not _same_commit(r[0], reverted)]


def _merge_words(subject: str) -> str:
    """A merge subject as a sentence: "Merge next/x: <what> (<who>); reviewed by ..." gives <what>."""
    match = MERGE_RE.match(subject)
    if not match:
        return subject
    author = AUTHOR_RE.match(match[1])
    return author[1] if author and author[1] else match[1]


def _live(settings: Settings, repo: Path, since: float, now: float) -> Section:
    lines, unread = _live_lines(settings, since)
    try:
        merges = _merges(repo, since)
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        today.log_unread(logger, "briefing: git log failed", exc)
        merges = []
        unread.append("the git history")
    ours = sorted(at for at, _said, folder in lines if folder == CONSOLE_PLAN)
    shown: list[Item] = []
    behind: dict[float, Item] = {}  # a console LIVE line's time -> its item, which takes the merges before it
    seen: Counter[tuple[str, float]] = Counter()  # the lines so far of one folder and minute
    for at, said, folder in lines:
        nth = seen[folder, at]
        seen[folder, at] += 1
        # the slack is on both edges: a repeated line is better than a lost one
        if not since - TICK_SLACK_S < at <= now + TICK_SLACK_S:
            continue
        # a hash: the folder's name may hold a secret, and two names can read the same once masked
        item = _item(f"live:{hashlib.sha256(os.fsencode(folder)).hexdigest()[:16]}:{int(at)}:{nth}", today._line(said),
                     detail="Live", at=at, record=[f"Tick log of {masked(progress._clean(folder))}, {_when(at)}", said])
        shown.append(item)
        if folder == CONSOLE_PLAN:
            behind[at] = item
    for commit, at, subject in sorted(merges, key=lambda merge: merge[1]):
        line = next((stamp for stamp in ours if stamp + TICK_SLACK_S >= at), None)
        record = f"Commit {commit}, {_when(at)}: {subject}"
        if line in behind:
            behind[line]["record"].append(record)
            continue
        # Briefing.tsx looks for "not yet reported live" before its headline says "not yet live"
        detail = "Merged into main, not yet reported live" if ours else "Merged into main"
        shown.append(_item(f"merge:{commit}", today._line(_merge_words(subject)), detail=detail, at=at,
                           record=[record]))
    return _section(shown, unread)


# --------------------------------------------------------------------------- the ledger and the approvals log

def _json_lines(path: Path, since: float, tail: int | None = None) -> tuple[list[dict[str, Any]], int, bool]:
    """(the objects in `path`, how many lines were not readable, whether only the end was read). A bad line before a row
    from `since` or earlier is older than what is asked about and is not counted. Raises OSError."""
    with open(path, "rb") as fh:
        size = fh.seek(0, os.SEEK_END)
        cut = tail is not None and size > tail
        fh.seek(size - tail if cut else 0)
        lines = fh.read().decode("utf-8", "replace").splitlines()
    found: list[dict[str, Any]] = []
    bad = 0
    for line in lines[1 if cut else 0:]:
        if not line.strip():
            continue
        try:
            value = json.loads(line)
        except ValueError:
            bad += 1
            continue
        if isinstance(value, dict):
            found.append(value)
            at = office.company().parse_iso(value.get("at"))
            if at is not None and at <= since:
                bad = 0
        else:
            bad += 1
    return found, bad, cut


class _Company:
    """The names and job folders the ledger's rows are read with."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        co = office.company()
        self.jobs: dict[str, dict[str, Any]] = {}
        self.names: dict[str, str] = {}
        self.chief: str | None = None
        # a name or a title that cannot be read costs the words only, never the line
        try:
            self.jobs = {str(j["name"]): j for j in co.list_jobs(settings.dispatch_dir)}
        except Exception as exc:  # noqa: BLE001
            today.log_unread(logger, "briefing: the dispatch jobs could not be read", exc)
        try:
            org = co.load_org(settings.company_dir)
            if org is not None:
                self.chief = co.chief_slug(org)
                people = [*org["alumni"], *co.roster(org)["staff"]]
                self.names = {str(p["slug"]): str(p["name"]) for p in people if p.get("slug") and p.get("name")}
        except Exception as exc:  # noqa: BLE001
            today.log_unread(logger, "briefing: the roster could not be read", exc)

    def who(self, slug: str) -> str:
        if slug == office.company().CEO:
            return "You"
        # "avery": how an old verdict is signed
        return MASTER_CONTROL if slug in (self.chief, "avery") else self.names.get(slug, slug)

    def work(self, name: str, slug: str) -> str:
        """"<person>'s job: <plain title>", or "Job for <person>" when no title is usable."""
        person = self.names.get(slug, slug)
        job = self.jobs.get(name)
        title = job_title(Path(str(job.get("dir", ""))), job, people=self.names.values()) if job else None
        return f"{person}'s job: {masked(title)}" if title else f"Job for {person}"


Decision = tuple[str, int, Item]  # (job, rank: 0 an overrule or denial, 1 a verdict, 2 an allowed command; its line)


def _per_job(rows: list[Decision]) -> list[Item]:
    """One line per job, overrules and denied commands first, then newest first. The job's other decisions go into that
    line's record, and its detail says how many there are: a line with a link never shows its record."""
    lines: dict[str, Item] = {}
    more: dict[str, int] = {}
    for job, _rank, item in sorted(rows, key=lambda row: (row[1], -(row[2]["at"] or 0.0))):
        key = job or item["id"]
        if key in lines:
            lines[key]["record"] += item["record"][1:]  # the first row is "Job: <name>"
            more[key] = more.get(key, 0) + 1
        else:
            lines[key] = item
    for key, count in more.items():
        # ahead of the reason: the panel cuts a long line off at its end
        lines[key]["detail"] = " · ".join(filter(None, [f"and {count} more on this job", lines[key]["detail"]]))
    return list(lines.values())


def _job_link(settings: Settings, name: str) -> str | None:
    """The link to a job's report, none when the job's name looks like a secret: the link would hold it. A key file that
    cannot be read says nothing about the name, so it drops no link by itself."""
    try:
        shown = tool_calls._mask(name)
    except tool_calls.KeyUnreadable:
        shown = tool_calls._mask_patterns(name)
    return progress._job_link(settings.dispatch_dir, name) if shown == name else None


def _verdicts(firm: _Company, since: float) -> tuple[list[Item], list[Decision], list[str], list[dict[str, Any]]]:
    """(sent back, accepted or overruled below the CEO, what was not read, the ledger's rows), from the ledger."""
    co = office.company()
    sent_back: list[Item] = []
    decided: list[Decision] = []
    path = firm.settings.company_dir / "ledger.jsonl"
    try:
        events, bad, _cut = _json_lines(path, since)
    except FileNotFoundError:
        # no ledger is a company with no history, unless Today's rule says there is a company: then the ledger moved
        gone = (bool(os.environ.get("HEARTBEAT_CONSOLE_COMPANY_DIR"))
                or any(job.get("employee") for job in firm.jobs.values()))
        return sent_back, decided, ["the ledger"] if gone else [], []
    except OSError as exc:
        today.log_unread(logger, "briefing: the ledger could not be read", exc)
        return sent_back, decided, ["the ledger"], []
    undated = 0  # verdicts that cannot be placed in time
    for index, event in enumerate(events):
        at = co.parse_iso(event.get("at"))
        if at is not None and at <= since:
            undated = 0  # the ledger is appended to: those before this row are older too
        # cleaned here, not where it is shown: a link cannot carry a broken character either
        name, verdict = progress._clean(str(event.get("job") or "")), event.get("verdict")
        if event.get("event") != "reviewed" or verdict not in co.VERDICTS or not name:
            continue
        if at is None:
            undated += 1
            continue
        if at <= since:
            continue
        slug, by = str(event.get("slug") or ""), co.review_author(event)
        note = masked(str(event.get("note") or "").strip())
        opens = _job_link(firm.settings, name)
        record = [f"Job: {masked(name)}", f"{verdict} by {firm.who(by)}, {_when(at)}", *([note] if note else [])]
        if verdict == "rework":
            if event.get("stage") == co.ESCALATED:  # not sent back: it waits for him, under needs_you
                continue
            sent_back.append(_item(f"ledger:{index}", firm.work(name, slug), at=at, opens=opens, record=record,
                                   detail=f"{firm.who(by)}: {today._line(note) or 'no reason recorded'}"))
        elif by not in (co.CEO, "cli", co.UNKNOWN_BY) and event.get("stage") != co.ESCALATED:
            did = "accepted" if verdict == "accept" else "overruled"
            decided.append((name, 1 if verdict == "accept" else 0, _item(
                f"ledger:{index}", f"{firm.who(by)} {did} {firm.work(name, slug)}", at=at, opens=opens, record=record,
                detail=today._line(note) or None)))
    return sent_back, decided, ["part of the ledger"] if bad or undated else [], events


def _made_it(firm: _Company, repo: Path, since: float,
             events: list[dict[str, Any]]) -> tuple[list[Item], set[str], list[str]]:
    """Work that was sent back, then accepted as a new commit, and reached main since `since`: (its lines, the ids in
    `sent_back` that those lines replace, what was not read besides the ledger). Git is asked only when the ledger has a
    candidate; when it cannot answer, there are no lines and `sent_back` keeps everything."""
    co = office.company()
    groups: dict[tuple[str, str], list[tuple[int, dict[str, Any]]]] = {}  # (person, branch), in file order
    for index, event in enumerate(events):
        slug, branch = str(event.get("slug") or ""), event.get("branch")
        if (event.get("event") != "reviewed" or event.get("verdict") not in co.VERDICTS or not event.get("job")
                or not slug or not isinstance(branch, str) or branch in ("", "main")):
            continue
        groups.setdefault((slug, branch), []).append((index, event))
    candidates = []
    for (slug, _branch), rows in groups.items():
        last_index, last = rows[-1]
        commit = last.get("commit")
        back = [(i, e) for i, e in rows if e["verdict"] == "rework" and e.get("stage") != co.ESCALATED]
        stopped = [e["commit"] for _i, e in back if e.get("stage") == co.SENT_BACK and e.get("commit")]
        # the same commit accepted after all was not reworked
        if last["verdict"] == "accept" and isinstance(commit, str) and commit and stopped and commit not in stopped:
            candidates.append((slug, commit, back, last_index, last))
    items: list[Item] = []
    replaced: set[str] = set()
    if not candidates or runs.absent(repo / ".git"):
        return items, replaced, []
    try:
        # by hash, never by time: several merges can share a second
        landed = today_overview._landed_today(repo, int(since))
        reverted = _reverted(repo, since)
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        today.log_unread(logger, "briefing: git log failed for the sent-back work", exc)
        return items, replaced, ["the git history"]

    def said(event: dict[str, Any]) -> list[str]:
        at = co.parse_iso(event.get("at"))
        note = masked(str(event.get("note") or "").strip())
        line = f"{event['verdict']} by {firm.who(co.review_author(event))}, {'n/a' if at is None else _when(at)}"
        return [line, *([note] if note else [])]

    for slug, commit, back, last_index, last in candidates:
        if commit not in landed:
            continue
        at, merge = landed[commit]
        if at <= since or _same_commit(commit, reverted) or _same_commit(merge, reverted):
            continue
        name = str(last["job"])
        record = [f"Job: {masked(name)}", *(row for _i, event in back for row in said(event)), *said(last),
                  f"Commit {merge[:7]} on main, {_when(at)}"]
        items.append(_item(f"made:{last_index}", firm.work(name, slug), detail="accepted and merged", at=at,
                           record=record))
        replaced.update(f"ledger:{index}" for index, _event in back)
    return items, replaced, []


def _command_answers(firm: _Company, since: float) -> tuple[list[Decision], list[str]]:
    """The commands Master Control allowed or denied for staff. The command itself is not repeated here."""
    co = office.company()
    found: list[Decision] = []
    try:
        events, bad, cut = _json_lines(firm.settings.company_dir / "approvals.jsonl", since, office.APPROVALS_TAIL)
    except FileNotFoundError:
        return found, []
    except OSError as exc:
        today.log_unread(logger, "briefing: the approvals log could not be read", exc)
        return found, ["the approvals log"]
    # Briefing.tsx saves the visit despite a name starting "part of " or "older ": reword both ends together
    unread = ["part of the approvals log"] if bad else []
    first = co.parse_iso(events[0].get("at")) if events else None
    if cut and (first is None or first > since):
        unread.append("older command approvals")
    for index, event in enumerate(events):
        at, verdict = co.parse_iso(event.get("at")), event.get("verdict")
        if verdict not in ("allow", "deny") or not event.get("sent") or at is None or at <= since:
            continue
        slug, name = str(event.get("employee") or ""), progress._clean(str(event.get("job") or ""))
        reason = masked(str(event.get("reason") or "").strip())
        did = "allowed" if verdict == "allow" else "denied"
        found.append((name, 0 if verdict == "deny" else 2, _item(
            f"approval:{index}", f"{MASTER_CONTROL} {did} a command for {firm.names.get(slug, slug)}", at=at,
            detail=today._line(reason) or None, opens=_job_link(firm.settings, name),
            record=[f"Job: {masked(name)}", f"{verdict}, {_when(at)}", *([reason] if reason else [])])))
    return found, unread


# --------------------------------------------------------------------------- what needs him

def _question_notes(settings: Settings, unread: list[str] | None = None) -> dict[str, str]:
    """Today's question id -> the note's path in the vault, without the notes whose name may not be shown: the link
    would hold it, and the Vault page does not serve them. When the notes were not all read, `unread` gets "questions",
    the name Today uses."""
    unread = [] if unread is None else unread
    try:
        vault = today._vault_brain(settings.heartbeat_workspace)
        if vault is None:
            return {}
        brain = today_overview._open_brain(vault, settings.heartbeat_workspace)
        names = today.QuestionNames(settings.heartbeat_workspace)
        waiting, refused = today_overview._list_questions(vault, brain, "waiting")
        if refused:
            unread.append("questions")
        return {names.item_id(q): str(q["rel"]) for q in waiting if not names.hidden(str(q["rel"]))}
    except Exception as exc:  # noqa: BLE001 - the link then stays Today's own
        today.log_unread(logger, "briefing: the question notes could not be listed", exc)
        unread.append("questions")
        return {}


def _needs_you(settings: Settings, today_doc: Callable[[], dict[str, Any]]) -> Section:
    try:
        doc = today_doc()
        found = doc["needs_you"] if doc["needs_you"] is not None else doc["needs_you_partial"]
        unread = list(dict.fromkeys(SOURCE_WORDS.get(str(s), str(s)) for s in doc["needs_you_unread"]))
        if doc["needs_you"] is None and not unread:
            unread = ["what needs you"]
    except tool_calls.KeyUnreadable:
        return {"items": [], "unread": [f"what needs you: {tool_calls.KEY_UNREADABLE}"]}
    except tool_calls.RedactionUnavailable:  # not one source: nothing may be shown, and app.py says why
        raise
    except Exception as exc:  # noqa: BLE001
        today.log_unread(logger, "briefing: what needs you could not be read", exc)
        return {"items": [], "unread": ["what needs you"]}
    notes = _question_notes(settings, unread) if any(i["id"].startswith("question:") for i in found) else {}
    items: list[Item] = []
    for i in found:
        title, why = masked(i["title"]), masked(i.get("why") or "")
        opens = today._link("/vault", note=notes[i["id"]]) if i["id"] in notes else i.get("open") or None
        items.append(_item(i["id"], title, detail=why or None, opens=opens, record=[title, *([why] if why else [])]))
    return {"items": items, "unread": list(dict.fromkeys(unread))}


# --------------------------------------------------------------------------- the document

def build_briefing(settings: Settings, repo: Path, since: float | None, today_doc: Callable[[], dict[str, Any]], *,
                   now: float | None = None) -> dict[str, Any]:
    """The briefing since `since` (none: FIRST_VISIT_S ago). `repo` is the Console's git checkout, `today_doc` gives
    the GET /api/today document. Raises tool_calls.RedactionUnavailable when the masking code cannot be loaded."""
    tool_calls._redactor()  # first: `masked` would only withhold each text
    now = time.time() if now is None else now
    since = now - FIRST_VISIT_S if since is None else min(max(since, now - OLDEST_S), now)
    firm = _Company(settings)
    sent_back, decided, ledger_unread, events = _verdicts(firm, since)
    made_it, replaced, git_unread = _made_it(firm, repo, since, events)
    sent_back = [item for item in sent_back if item["id"] not in replaced]
    answers, approvals_unread = _command_answers(firm, since)
    return {
        "generated_at": now,
        "since": since,
        "live": _live(settings, repo, since, now),
        "sent_back": _section(sent_back, ledger_unread),
        "made_it": _section(made_it, ledger_unread + git_unread),
        "decided": {"items": _per_job(decided + answers),
                    "unread": list(dict.fromkeys(ledger_unread + approvals_unread))},
        "needs_you": _needs_you(settings, today_doc),
    }


def router(settings: Settings, repo: Path, today_doc: Callable[[], dict[str, Any]]) -> APIRouter:
    """GET /api/briefing. Not cached: every visit asks about its own stretch of time."""
    api = APIRouter()

    @api.get("/api/briefing")
    def briefing_view(since: float | None = Query(None, ge=0, allow_inf_nan=False)) -> dict[str, Any]:
        return build_briefing(settings, repo, since, today_doc)

    return api
