"""What was decided without the CEO (GET /api/decisions): every verdict and decision row of the company's ledger, with
who, why, the job and its report. Read-only, and nothing is guessed: a row that does not name who says so (``who``
null).

A row is listed unless it is a staff change (STAFF_EVENTS), so a kind of event this code does not know yet (requests,
decisions, escalations) shows with whatever it holds. Damaged lines are named by number. Every text is masked as in
GET /api/tool-calls before it is searched or sent, so a search cannot be used to find out what is hidden.

A reason is shown with ``~`` for a home folder. A job report it names by path becomes a link (``why_parts``) where the
report viewer can open it. A search still finds the reason as written, and ``record`` is the row as written.
"""

from __future__ import annotations

import logging
import os
import re
import stat
from functools import lru_cache
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Query
from fastapi.responses import JSONResponse

from . import board_jobs, feed, office, runs, today, tool_calls, util
from .cache import TTLCache
from .config import Settings

logger = logging.getLogger(__name__)

PAGE = 50
PAGE_MAX = 2000
STAFF_EVENTS = ("founded", "reopened", "renamed", "hired", "fired", "paused", "resumed")  # who works here, no decision
VERDICT_LABELS = {"accept": "Accepted", "rework": "Sent back", "override": "Overruled", "escalated": "Escalated to you"}
# company.py's requests: a decision by which way it went, and a move up a level, which is not a review's escalation
DECIDED = {"approve": ("approved", "Approved"), "deny": ("denied", "Denied"), "return": ("returned", "Request sent back")}
MOVED_UP = ("moved_up", "Request moved up")
WHY = ("escalate", "why", "reason", "note")  # the first of these a row holds
EVERYONE, UNRECORDED = "everyone", "unrecorded"
# anybody's home folder, not only this machine's: a ledger may have been written elsewhere
ANY_HOME = r"/(?:home|Users)/[\w-]+(?:\.[\w-]+)*"
ROUND = re.compile(r"(sent back in round \d+): ", re.IGNORECASE)  # how the review loop words its note

Row = dict[str, Any]


@lru_cache(maxsize=20_000)
def _masked_line(text: str, key: str | None) -> str | None:
    """`feed._clean`, kept: names and notes repeat over hundreds of rows. `key` is only there so that a new gateway key
    is not answered from before it."""
    return feed._clean(text)


def _clean(value: object) -> str | None:
    return _masked_line(value, tool_calls._key_to_hide()) if isinstance(value, str) else None


def _without_home(text: str) -> str:
    own = str(Path.home())
    homes = ANY_HOME if own == os.sep else f"{re.escape(own)}|{ANY_HOME}"
    return re.sub(rf"(?<![\w.~-])(?:{homes})(?![\w-])", "~", text)


class _Ledger(feed._Feed):
    """The feed's reading of the roster and the jobs, over the ledger's rows with their line numbers."""

    def __init__(self, settings: Settings) -> None:
        super().__init__(settings, Path())
        self.damaged: list[int] = []
        self.titles: dict[str, str | None] = {}

    def rows(self) -> list[Row]:
        for source, read in (("the team list", self._roster), ("job records", self._read_jobs)):
            try:
                read()
            except Exception as exc:  # noqa: BLE001 - the decisions are listed without it
                today.log_unread(logger, f"decisions: {source} could not be read", exc)
                self._missed(source)
        try:
            found = self._read_rows()
        except tool_calls.RedactionUnavailable:
            raise
        except Exception as exc:  # noqa: BLE001 - said as unread, never as "nothing was decided"
            today.log_unread(logger, "decisions: the ledger could not be read", exc)
            self._missed("the ledger")
            return []
        # newest first; a row without a time goes last, and of two at one time the later line is the newer
        return sorted(found, key=lambda r: (r["at"] is not None, r["at"] or 0.0, r["line"]), reverse=True)

    def _roster(self) -> list[Any]:
        super()._roster()
        if "roster" in self.unread:  # the feed's word for it
            self.unread[self.unread.index("roster")] = "the team list"
        return []

    def _read_jobs(self) -> None:
        root = self.settings.dispatch_dir
        if runs.dispatch_never_used(root, self.settings.company_dir):
            return
        if not root.is_dir() or board_jobs._unreadable_jobs(root):
            self._missed("job records")
        lost: list[Path] = []
        self.jobs = {str(j["name"]): j for j in office.company().list_jobs(root, unread=lost) if board_jobs._is_job(j)}
        if lost:
            self._missed("job records")

    def _read_rows(self) -> list[Row]:
        co = office.company()
        try:
            data = co.ledger_bytes(self.settings.company_dir / "ledger.jsonl")
        except FileNotFoundError:
            data = b""
            # lost, not "never written": a link that leads nowhere, or a staff job closed (with or without org.json)
            if not runs.absent(self.settings.company_dir / "ledger.jsonl") or any(
                    job.get("employee") and job.get("closed_at") for job in self.jobs.values()):
                self._missed("the ledger")
        if co.missing_ledger(self.settings.company_dir, list(self.jobs.values())):
            self._missed("the ledger")
        found: list[Row] = []
        for number, line in enumerate(data.splitlines(), 1):
            events, damaged = co._parse_ledger(line)  # company.py's rule for what a damaged line is
            if damaged:
                self.damaged.append(number)
            for event in events:
                if str(event.get("event")) not in STAFF_EVENTS:
                    found.append(self._row(number, event))
        return found

    def _opens(self, job: str, filename: str) -> bool:
        """Whether the report viewer can show this file: a listed job, its name no secret, the file there."""
        if job not in self.jobs or not office.JOB_RE.match(job) or _clean(job) != job:
            return False
        try:
            return stat.S_ISREG(os.lstat(self.settings.dispatch_dir / job / filename).st_mode)
        except OSError:
            return False

    def _reason(self, why: str | None) -> tuple[str | None, list[Row] | None]:
        """(the reason as shown, its pieces when one of them opens a report)."""
        if why is None:
            return None, None
        root = str(self.settings.dispatch_dir)
        roots = "|".join(re.escape(form) for form in {root, _without_home(root)})
        path = rf"(?<![\w.~/-])(?:{roots})/([a-z0-9_-]+)/(report\.md|last\.md)(?![\w/-]|\.\w)"
        parts: list[Row] = []
        done = 0
        for found in re.finditer(path, why):
            job, filename = found.groups()
            if not self._opens(job, filename):
                continue
            before, label = why[done:found.start()], job
            opening = ROUND.fullmatch(why[:found.start()])
            if opening and not why[found.end():].strip(" ."):
                before, label = f"{opening[1]} · ", "report"
            parts += [{"text": _without_home(before), "job": None}, {"text": label, "job": job}]
            done = found.end()
        if not parts:
            return _without_home(why), None
        rest = why[done:]
        if not (parts[-1]["text"] == "report" and not rest.strip(" .")):  # the round's note ends at its link
            parts.append({"text": _without_home(rest), "job": None})
        parts = [part for part in parts if part["text"]]
        return "".join(part["text"] for part in parts), parts

    def _row(self, number: int, event: dict[str, Any]) -> Row:
        co = office.company()
        name = event.get("event")
        verdict = event.get("verdict")
        if name == "reviewed" and event.get("escalate"):
            kind, label = "escalated", VERDICT_LABELS["escalated"]
        elif name == "reviewed" and verdict in co.VERDICTS:
            kind, label = str(verdict), VERDICT_LABELS[str(verdict)]
        elif name == "decided" and isinstance(decision := event.get("decision"), str) and decision in DECIDED:
            kind, label = DECIDED[decision]
        elif name == "escalated":
            kind, label = MOVED_UP
        else:
            kind = (_clean(name) if isinstance(name, str) else None) or "record"
            label = kind[:1].upper() + kind[1:].replace("_", " ").replace("-", " ")
        by = co.review_author(event)
        who = None
        if by != co.UNKNOWN_BY and (person := self.person(by) if by != "cli" else None):
            who = {"slug": _clean(person["slug"]) or "", "name": person["name"]}
        elif by == "cli":  # company.py's word for a verdict typed at a terminal
            who = {"slug": "cli", "name": "Command line"}
        links = event.get("links")  # where a request's row names its job
        named = (event.get("job"), links.get("job") if isinstance(links, dict) else None)
        job = next((text for text in named if isinstance(text, str)), None)
        up = self.person(event.get("to")) if name == "escalated" else None
        record = self.jobs.get(job) if job else None
        shown_job = _clean(job)
        slug = event.get("slug") if isinstance(event.get("slug"), str) else None
        about = self.staff[slug]["name"] if slug in self.staff else _clean(event.get("name") or slug)
        if job and record and job not in self.titles:
            self.titles[job] = self._title(record)
        written = next((text for field in WHY if (text := _clean(event.get(field)))), None)
        why, why_parts = self._reason(written)
        return {
            "line": number, "at": runs._epoch(event.get("at")), "kind": kind, "label": label, "who": who,
            "about": about, "want": _clean(event.get("want")), "class": _clean(event.get("class")),
            "to": up["name"] if up else None,
            "why": why, "why_parts": why_parts,
            "undo": _clean(event.get("undo")), "job": shown_job, "title": self.titles.get(job) if job else None,
            "project": _clean(record.get("project") if record else event.get("project")),
            # a name that looks like a secret goes into no link
            "report": bool(record) and shown_job == job,
            "_event": event, "_why": written,
        }


def _words(row: Row) -> str:
    parts = (row["label"], row["who"] and row["who"]["name"], row["about"], row["why"], row["_why"], row["undo"], row["job"],
             row["title"], row["project"], row["want"], row["class"], row["to"],
             "reviewer not recorded" if row["who"] is None else None)
    return " ".join(part for part in parts if part).casefold()


def _by(row: Row, who: str) -> bool:
    slug = row["who"]["slug"] if row["who"] else None
    if who == EVERYONE:
        return True
    if who == UNRECORDED:
        return slug is None
    return slug == who if who else slug != office.CEO


def build_decisions(settings: Settings, cache: TTLCache, *, who: str = "", kind: str = "", project: str = "",
                    q: str = "", limit: int = PAGE) -> dict[str, Any]:
    """The rows that match, newest first. Without `who`, everybody's but the CEO's. Raises
    tool_calls.RedactionUnavailable."""
    # first, as in feed.build_feed: without them nothing may be shown
    tool_calls._redactor()
    tool_calls.without_gateway_key("")

    def scan() -> tuple[list[Row], list[str], list[int]]:
        ledger = _Ledger(settings)
        rows = ledger.rows()
        return rows, list(ledger.unread), ledger.damaged

    rows, unread, damaged = cache.get_or_compute("decisions", scan)
    words = q.casefold().split()
    matched = [r for r in rows if _by(r, who) and (not kind or r["kind"] == kind) and (not project or r["project"] == project)
               and all(word in _words(r) for word in words)]
    shown = [{**{k: v for k, v in r.items() if not k.startswith("_")},"record": tool_calls._mask_value(r["_event"])}
             for r in matched[:limit]]
    people = {r["who"]["slug"]: r["who"] for r in rows if r["who"]}
    kinds = {r["kind"]: r["label"] for r in rows}
    return tool_calls.without_gateway_key({
        "generated_at": util.now_iso(), "rows": shown, "total": len(matched), "of": len(rows),
        "own_left_out": 0 if who else sum(1 for r in rows if not _by(r, "")),
        "people": sorted(people.values(), key=lambda p: str(p["name"]).casefold()),
        "kinds": [{"kind": k, "label": kinds[k]} for k in sorted(kinds)],
        "projects": sorted({r["project"] for r in rows if r["project"]}),
        "unread": unread, "damaged": damaged,
    })


def router(settings: Settings, cache: TTLCache) -> APIRouter:
    """GET /api/decisions."""
    api = APIRouter()

    @api.get("/api/decisions")
    def decisions_view(who: str = Query("", max_length=64), kind: str = Query("", max_length=64),
                       project: str = Query("", max_length=200), q: str = Query("", max_length=200),
                       limit: int = Query(PAGE, ge=1, le=PAGE_MAX)) -> JSONResponse:
        try:
            body = build_decisions(settings, cache, who=who, kind=kind, project=project, q=q, limit=limit)
        except tool_calls.RedactionUnavailable as exc:
            # its text is "<what> not shown: <why>"
            return JSONResponse({"error": f"the decisions are not shown: {str(exc).partition(': ')[2]}"}, status_code=503)
        return JSONResponse(body, headers={"Cache-Control": "no-store"})

    return api
