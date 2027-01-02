"""The team feed (GET /api/feed): what the staff said and did, from real records only.

A post is a quote or a plain statement of an event, and points at its record. Nothing is written by a model.

* reports: a finished staff job, quoting its ``heartbeat-message`` block (read by ``scripts/staff_message.py``). A
  block that asks for somebody (blocked, approval, decision) makes the post a question. A block that is JSON but
  breaks a rule is quoted by its headline or want, said to be incomplete, and is never a question.
* reviews and work sent back: the ``reviewed`` rows of the company's ledger.
* merges: the merge commits on ``main`` of the Console's checkout, and no other repository.
* questions: the vault notes under ``Hermes/Questions``, which are Master Control's.

Read-only. Every text goes through the masking of GET /api/tool-calls (``tool_calls._mask``), vault texts through the
vault's as well; when that code cannot be loaded nothing is served. A source that was not read in full is named in
``unread``. The list of events is cached briefly and shared by every page and filter. A session's report is read
when the list is made, a one-shot job's when its post is first shown; its message is kept until the job's folder changes.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import logging
import math
import os
import re
import time
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType
from typing import Any, Callable

from fastapi import APIRouter, Query
from fastapi.responses import JSONResponse

from . import board_jobs, office, runs, titles, today, today_overview, tool_calls, vault
from .cache import TTLCache
from .config import REPO_ROOT, Settings

logger = logging.getLogger(__name__)

PAGE = 20
PAGE_MAX = 100
QUOTE_MAX = 300  # of an incomplete message: no rule has held its length
ASKING = {"blocked": "Reported being blocked", "approval": "Asked for approval", "decision": "Asked for a decision"}
PARENTHESES_RE = re.compile(r"\(([^()]+)\)")
NAMES_RE = re.compile(r",|\band\b")  # between the people in one pair of parentheses
_BRANCH = r"next/[A-Za-z0-9._/-]+"
BRANCH_PREFIX_RE = re.compile(rf"^Merge (?:branch ')?({_BRANCH}(?:(?:, and |, | and ){_BRANCH})*)'?:?\s*")

REVERT_OF_RE = re.compile(r"^Revert the merge of [^(]*\(([0-9a-f]{7,40})\)")  # this repo's wording
REVERTS_RE = re.compile(r"This reverts commit ([0-9a-f]{7,40})")  # git's own

_reader: ModuleType | None = None
# job folder -> (its files' stamp, (when the report was written, its message))
_messages: dict[str, tuple[tuple[Any, ...], tuple[float | None, dict[str, Any] | None]]] = {}

Person = dict[str, Any]
Post = dict[str, Any]


def _staff_message() -> ModuleType:
    """scripts/staff_message.py, the one reader of heartbeat-message blocks."""
    global _reader
    if _reader is None:
        spec = importlib.util.spec_from_file_location("heartbeat_staff_message", REPO_ROOT / "scripts" / "staff_message.py")
        assert spec is not None and spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        _reader = module
    return _reader


def _clean(text: object) -> str | None:
    """Masked, then on one line of printable characters: masking first, because its rules go by lines.

    Invisible format characters go: some turn the direction of the text, so that a headline reads as another one. What
    they split is masked again once it is whole."""
    if not isinstance(text, str) or not text.strip():
        return None
    masked = tool_calls._mask(text)
    shown = "".join(ch for ch in masked if unicodedata.category(ch) != "Cf")
    if shown != masked:
        shown = tool_calls._mask(shown)
    return " ".join("".join(ch if ch.isprintable() else " " for ch in shown).split()) or None


@dataclass
class _Event:
    """A post before its texts are read: enough to sort, filter and page."""

    id: str
    at: float | None
    person: Person | None
    build: Callable[[], dict[str, Any]]

    @property
    def key(self) -> tuple[float, str]:
        return (self.at or 0.0, self.id)  # an undated post sorts last


def _same_commit(commit: str, named: list[str]) -> bool:
    return any(commit.startswith(other) or other.startswith(commit) for other in named)


def _reverted(repo: Path) -> list[str]:
    """The hashes that reverts on main name. A revert that was itself reverted names nothing. The rule is that of
    the morning report's briefing.py."""
    out = today_overview._git(repo, "log", "main", "--grep=^Revert", "--grep=^Reapply", "--format=%h%x1f%s%x1f%b%x1e")
    named: list[str] = []
    for row in out.split("\x1e"):  # newest first
        fields = row.strip("\n").split("\x1f")
        if len(fields) != 3 or not fields[1].startswith(("Revert ", "Reapply ")) or _same_commit(fields[0], named):
            continue
        ours = REVERT_OF_RE.match(fields[1])
        named += [*([ours[1]] if ours else []), *REVERTS_RE.findall(fields[2])]
    return named


def _post(kind: str, text: str, *, quote: object = None, want: object = None, title: str | None = None,
          project: object = None, open: str | None = None, details: str | None = None) -> dict[str, Any]:
    return {"type": kind, "text": _clean(text), "quote": _clean(quote), "want": _clean(want), "title": title,
            "project": _clean(project), "record": {"open": open, "details": _clean(details)}}


class _Feed:
    def __init__(self, settings: Settings, repo: Path) -> None:
        self.settings = settings
        self.repo = repo
        self.unread: list[str] = []
        self.staff: dict[str, Person] = {}
        self.names: list[tuple[str, Person]] = []  # what a merge may call somebody
        self.chief: str | None = None
        self.jobs: dict[str, dict[str, Any]] = {}

    def events(self) -> list[_Event]:
        found: list[_Event] = []
        for source, read in (("roster", self._roster), ("reports", self._reports), ("reviews", self._reviews),
                             ("merges", self._merges), ("questions", self._questions)):
            try:
                found += read()
            except Exception as exc:  # noqa: BLE001 - one bad source must not blank the feed
                today.log_unread(logger, f"feed: {source} could not be read", exc)
                self._missed(source)
        return sorted(found, key=lambda event: event.key, reverse=True)

    def _missed(self, source: str) -> None:
        if source not in self.unread:
            self.unread.append(source)

    # ------------------------------------------------------------------ people

    def _roster(self) -> list[_Event]:
        co = office.company()
        org = co.load_org(self.settings.company_dir)
        if org is None:  # beside a ledger, the roster is gone: a company that does not exist yet has neither
            if not runs.absent(self.settings.company_dir / "ledger.jsonl"):
                self._missed("roster")
            return []
        self.chief = co.chief_slug(org)
        for row in [*org["alumni"], *co.roster(org)["staff"]]:
            if isinstance(row, dict) and row.get("slug"):
                slug = str(row["slug"])
                name = today.MASTER_CONTROL if slug == self.chief else _clean(row.get("name")) or slug
                self.staff[slug] = {"slug": slug, "name": name, "title": _clean(row.get("title")), "room": row.get("room")}
                # Master Control's own name too: merges are signed with it
                self.names += [(str(n), self.staff[slug]) for n in (name, _clean(row.get("name"))) if n]
        return []

    def person(self, slug: object) -> Person | None:
        if not isinstance(slug, str) or slug in ("", "cli", "unknown"):
            return None
        if slug == office.CEO:
            return {"slug": slug, "name": "CEO", "title": None, "room": None}
        return self.staff.get(slug) or {"slug": slug, "name": _clean(slug), "title": None, "room": None}

    def _named(self, text: str) -> Person | None:
        """The first staff member a merge names at the start of a pair of parentheses, by full name or by a first name
        only one of them has. Later names are not looked at: "(reviewed by A and B)" names no author."""
        full = {name.casefold(): p for name, p in self.names}
        first: dict[str, dict[str, Person]] = {}
        for name, p in self.names:
            first.setdefault(name.split()[0].casefold(), {})[p["slug"]] = p
        for group in PARENTHESES_RE.findall(text):
            word = NAMES_RE.split(group)[0].strip().casefold()
            found = full.get(word)
            if found is None and len(first.get(word, {})) == 1:
                [found] = first[word].values()
            if found:
                return found
        return None

    def _title(self, job: dict[str, Any]) -> str | None:
        task = job.get("task")
        if not (isinstance(task, str) and task.strip()):
            task = office._first_line(Path(job["dir"]) / "task.md", titles.SOURCE_MAX)
        # masked before it is cut to a title, so that no secret is cut in half and missed
        shown = _clean(task)
        if shown is None:  # job_title would read task.md again, unmasked
            return None
        # empty when the roster was not read; "Master Control" is the Console's label, not a person's name
        people = [name for name, _person in self.names if name != today.MASTER_CONTROL]
        return _clean(titles.job_title(Path(job["dir"]), {**job, "task": shown}, people=people))

    def _job_link(self, name: str) -> str | None:
        """The link to a job's report; none when the job is gone, or when its name looks like a secret."""
        return today._link("/office", job=name, report="1") if name in self.jobs and not today.hides(name) else None

    # ------------------------------------------------------------------ reports

    def _reports(self) -> list[_Event]:
        root = self.settings.dispatch_dir
        if runs.dispatch_never_used(root, self.settings.company_dir):
            return []
        if not root.is_dir() or board_jobs._unreadable_jobs(root):
            self._missed("reports")  # the jobs that can be read are still shown
        lost: list[Path] = []  # job folders, or the jobs folder, that were not read in full
        self.jobs = {str(j["name"]): j for j in office.company().list_jobs(root, unread=lost) if board_jobs._is_job(j)}
        if lost:
            self._missed("reports")
        found: list[_Event] = []
        for name, job in self.jobs.items():
            if not (job.get("employee") and job.get("address")):  # no address: it never started
                continue
            session = job.get("mode") == "session"
            ended = job.get("exit") is not None or bool(job.get("closed_at"))
            at = runs._epoch(job.get("finished_at"))
            folder = Path(job["dir"])
            # a one-shot job's exit file that is there and was not read: how, or whether, it ended is not known
            if not session and job.get("exit") is None and (folder in lost or (folder / "exit").is_symlink()):
                self._missed("reports")
                continue
            try:  # one job's files going away must not hide the others
                if session:
                    try:
                        written, message = self._message(job)
                    except OSError as exc:
                        if job.get("exit") in (None, 0):
                            raise
                        today.log_unread(logger, f"feed: the report of {name} could not be read", exc)
                        self._missed("reports")  # a known failure is still posted
                        written = message = None
                    if not ended and message is None:  # still at work: nothing it wrote is its last word
                        continue
                    at = written if message is not None and written is not None else at  # else: when it closed
                elif not ended:
                    continue
            except Exception as exc:  # noqa: BLE001
                today.log_unread(logger, f"feed: the report of {name} could not be read", exc)
                self._missed("reports")
                continue
            found.append(_Event(today.shown_id(f"report:{name}"), at, self.person(job["employee"]),
                                lambda job=job: self._report_post(job)))
        return found

    def _message(self, job: dict[str, Any]) -> tuple[float | None, dict[str, Any] | None]:
        """(when the report was written, the message in it). A cut report is not quoted: what was cut off may say
        otherwise. OSError, and nothing kept, when the exit or a report file is there and was not read."""
        folder = Path(job["dir"])
        with os.scandir(folder) as entries:  # stamped before reading: a change in between is read next time
            stamp = tuple(sorted((e.name, st.st_mtime_ns, st.st_ctime_ns, st.st_size)
                                 for e in entries for st in (e.stat(follow_symlinks=False),)))
        hit = _messages.get(str(folder))
        if hit and hit[0] == stamp:
            return hit[1]
        report = office.read_job_report(self.settings.dispatch_dir, str(job["name"]))
        if report and (lost := [name for name in ("exit", "report") if name in report["unread"]]):
            raise OSError(f"{folder.name}: not read: {', '.join(lost)}")
        written = message = None
        if report and report["report_file"]:
            written = (folder / report["report_file"]).stat().st_mtime
            if not report["truncated"]:
                reader = _staff_message()
                message = reader.parse(report["report"])["message"]
                if message is None and (shown := reader.incomplete(report["report"])):
                    message = {"incomplete": shown}
        _messages[str(folder)] = (stamp, (written, message))
        return written, message

    def _report_post(self, job: dict[str, Any]) -> dict[str, Any]:
        session = job.get("mode") == "session"
        code = job.get("exit")
        killed = code is None and not session  # a one-shot job closed without an exit code never finished
        lost = False
        try:
            message = (None if killed else self._message(job)[1]) or {}
        except OSError as exc:
            if code in (None, 0):
                raise  # no post: what it says is not known
            today.log_unread(logger, f"feed: the report of {job['name']} could not be read", exc)
            message, lost = {}, True  # the failure is known without it
        if "incomplete" in message:
            return self._incomplete_post(job, message["incomplete"])
        status, asking = message.get("status"), ASKING.get(str(message.get("kind")))
        if killed and job.get("error"):  # dispatch.py records one when a launch goes wrong
            text = "A job was stopped at launch with an error"
        elif killed:
            text = "A job was closed before it finished"
        elif code not in (None, 0):
            text, asking = "A job stopped with an error", None
        elif asking:
            text = asking
        elif status == "failed":
            text = "Reported that a job failed"
        elif status == "partial":
            text = "Finished part of a job"
        elif code is None and not job.get("closed_at"):
            text = "Reported on a job"  # the session is still open
        elif status == "done":
            text = "Finished a job"
        elif session:
            text = "A session was closed"
        else:
            text = "A job ended; its report has no readable message"
        post = _post("question" if asking else "report", text, quote=message.get("headline"),
                     want=message.get("want") if asking else None, title=self._title(job), project=job.get("project"),
                     open=self._job_link(str(job["name"])))
        return {**post, "unread": "reports"} if lost else post

    def _incomplete_post(self, job: dict[str, Any], shown: dict[str, Any]) -> dict[str, Any]:
        """A report, never a question or "finished": the block broke a rule, so only its own words are shown."""
        code = job.get("exit")
        if code not in (None, 0):
            text = "A job stopped with an error"
        elif shown["status"] == "failed":
            text = "Reported that a job failed"
        elif shown["status"] == "partial":
            text = "Reported part of a job"
        elif job.get("mode") != "session":
            text = "A job ended"
        else:
            text = "A session was closed" if code is not None or job.get("closed_at") else "Reported on a job"
        # masked first, as everywhere, and cut after it, so that no secret is cut in half and missed
        quote = _clean(re.sub(_staff_message().HEADLINE_BAD, " ", tool_calls._mask(shown["text"])))
        if quote and len(quote) > QUOTE_MAX:
            quote = f"{quote[:QUOTE_MAX]}…"
        return _post("report", f"{text}; its message is incomplete", quote=quote, title=self._title(job),
                     project=job.get("project"), open=self._job_link(str(job["name"])))

    # ------------------------------------------------------------------ reviews

    def _reviews(self) -> list[_Event]:
        path = self.settings.company_dir / "ledger.jsonl"
        if not runs.absent(path):
            # company.read_ledger reads an unreadable ledger as an empty one, and skips a broken line without a word
            # split as company.read_ledger does: str.splitlines also splits at a U+2028, which a note may hold
            for line in path.read_text(encoding="utf-8").split("\n"):
                try:
                    if line.strip() and not isinstance(json.loads(line), dict):
                        self._missed("reviews")
                except ValueError:
                    self._missed("reviews")
        co = office.company()
        found: list[_Event] = []
        for index, row in enumerate(co.read_ledger(self.settings.company_dir)):
            if row.get("event") != "reviewed" or not row.get("job") or row.get("verdict") not in co.VERDICTS:
                continue
            found.append(_Event(f"review:{index}", runs._epoch(row.get("at")), self.person(co.review_author(row)),
                                lambda row=row: self._review_post(row)))
        return found

    def _review_post(self, row: dict[str, Any]) -> dict[str, Any]:
        name, verdict = str(row["job"]), row["verdict"]
        slug = str(row.get("slug") or "")
        owner = self.staff[slug]["name"] if slug in self.staff else row.get("name") or slug or "somebody"
        escalate = row.get("escalate")
        sent_back = verdict == "rework"
        if escalate:
            text = f"Escalated {owner}'s job to the CEO"
        else:
            text = {"accept": "Accepted {}'s job", "rework": "Sent {}'s job back for rework",
                    "override": "Overruled {} on a job"}[verdict].format(owner)
            if verdict == "override" and office.company().review_stage(row) == "sent_back":  # a lead's override
                sent_back, text = True, f"{text} and sent it back"
        job = self.jobs.get(name)
        return _post("sent_back" if sent_back else "review", text, quote=escalate or row.get("note"),
                     title=self._title(job) if job else None, project=job.get("project") if job else None,
                     open=self._job_link(name), details=None if job else name)

    # ------------------------------------------------------------------ merges

    def _merges(self) -> list[_Event]:
        # not today.read_merges: it reads a git that failed as a main without merges
        # first parent: a merge made on a side branch did not merge anything into main
        log = today_overview._git(self.repo, "log", "main", "--merges", "--first-parent", "--format=%h%x1f%ct%x1f%s")
        reverted = _reverted(self.repo)
        found: list[_Event] = []
        for line in log.splitlines():
            commit, at, subject = line.split("\x1f", 2)
            if today.INTO_BRANCH_RE.match(subject):
                continue
            back = _same_commit(commit, reverted)
            found.append(_Event(f"merge:{commit}", float(at), self._named(subject),
                                lambda c=commit, a=float(at), s=subject, b=back: self._merge_post(c, a, s, b)))
        return found

    def _merge_post(self, commit: str, at: float, subject: str, taken_back: bool) -> dict[str, Any]:
        prefix = BRANCH_PREFIX_RE.match(subject)
        merged = today.MERGE_BRANCH_RE.match(subject)
        jobs = [(finished, name) for name, job in self.jobs.items()
                if merged and merged[1] in today._branches(job)
                and (finished := runs._epoch(job.get("finished_at"))) is not None and finished <= at]
        text = "Work merged into main, later taken back" if taken_back else "Work merged into main"
        return _post("merge", text, quote=subject[prefix.end():] if prefix else subject,
                     open=self._job_link(max(jobs)[1]) if jobs else None,
                     details=f"{prefix[1]}, commit {commit}" if prefix else f"commit {commit}")

    # ------------------------------------------------------------------ questions

    def _questions(self) -> list[_Event]:
        workspace = self.settings.heartbeat_workspace
        if today.vault_never_set_up(workspace):
            return []
        view = vault.Vault(workspace)  # raises when the scripts or the secret patterns cannot be loaded
        today_overview._check_question_notes(view.brain.path(view.vb.QUESTIONS))
        asker = self.person(self.chief) or {"slug": "master-control", "name": today.MASTER_CONTROL, "title": None,
                                            "room": None}
        found: list[_Event] = []
        for q in view.vb.list_questions(view.brain, status="all"):
            rel = str(q["rel"])
            # a name that looks like a secret to the vault or to the tool calls' rules goes into no id and no link. The
            # bare name is tested as well: some rules only match at the start or the end of a text
            hidden = any(not view.listable(text) or tool_calls._mask(text) != text for text in (rel, vault._name(rel)))
            key = hashlib.sha256(rel.encode("utf-8", "replace")).hexdigest()[:16] if hidden else rel
            text = view.brain.path(rel).read_text(encoding="utf-8", errors="replace")
            at = runs._epoch(view.vb.parse_frontmatter(text).get("asked"))
            found.append(_Event(f"question:{key}", at, asker,
                                lambda q=q, view=view, hidden=hidden: self._question_post(q, view, hidden)))
        return found

    def _question_post(self, q: dict[str, Any], view: vault.Vault, hidden: bool) -> dict[str, Any]:
        state = {"answered": " (answered)", "closed": " (closed)"}.get(str(q.get("state")), "")
        return _post("question", f"Asked a question{state}", quote=view.mask(str(q["title"]))[0],
                     open=None if hidden else today._link("/vault", note=str(q["rel"])))


def _cursor(before: str) -> tuple[float, str] | None:
    at, found, post_id = before.partition("~")
    try:
        value = float(at)
    except ValueError:
        return None
    return (value, post_id) if found and math.isfinite(value) else None


def build_feed(settings: Settings, cache: TTLCache, repo: Path, *, person: str | None = None, before: tuple[float, str] | None = None,
               limit: int = PAGE) -> dict[str, Any]:
    """One page of the feed, newest first. `repo` is the Console's git checkout; `before` the last post of the page
    before. Raises tool_calls.RedactionUnavailable."""
    # first: without them nothing may be shown, and a scan that could not mask would be kept as sources not read
    tool_calls._redactor()
    tool_calls.without_gateway_key("")

    def scan() -> tuple[_Feed, list[_Event]]:
        feed = _Feed(settings, repo)
        return feed, feed.events()

    feed, events = cache.get_or_compute("feed", scan)
    unread = list(feed.unread)  # this request's own: the cached scan is shared
    people = {e.person["slug"]: e.person for e in events if e.person}
    wanted = [e for e in events if (not person or (e.person and e.person["slug"] == person))
              and (before is None or e.key < before)]
    posts: list[Post] = []
    for event in wanted[:limit]:
        try:
            built = event.build()
            source = built.pop("unread", None)  # a post that is shown without something it could not read
            if source and source not in unread:
                unread.append(source)
            posts.append({"id": event.id, "at": event.at, "person": event.person, **built})
        except tool_calls.RedactionUnavailable:
            raise
        except Exception as exc:  # noqa: BLE001
            today.log_unread(logger, f"feed: post {event.id} could not be built", exc)
            source = event.id.partition(":")[0] + "s"
            if source not in unread:
                unread.append(source)
    last = wanted[limit - 1] if len(wanted) > limit else None
    return {"generated_at": time.time(), "posts": posts,
            "next_before": f"{last.key[0]!r}~{last.id}" if last else None,
            "people": sorted(people.values(), key=lambda p: str(p["name"]).casefold()), "unread": unread}


def router(settings: Settings, cache: TTLCache, repo: Path) -> APIRouter:
    """GET /api/feed."""
    api = APIRouter()

    @api.get("/api/feed")
    def feed_view(person: str | None = Query(None, max_length=64), before: str | None = Query(None, max_length=600),
                  limit: int = Query(PAGE, ge=1, le=PAGE_MAX)):
        cursor = _cursor(before) if before else None
        if before and cursor is None:
            return JSONResponse({"error": "before is not a next_before of this feed"}, status_code=400)
        try:
            return JSONResponse(build_feed(settings, cache, repo, person=person, before=cursor, limit=limit),
                                headers={"Cache-Control": "no-store"})
        except tool_calls.RedactionUnavailable as exc:
            # its text is "<what> not shown: <why>"
            return JSONResponse({"error": f"the feed is not shown: {str(exc).partition(': ')[2]}"}, status_code=503)

    return api
