"""Who handed work to whom (GET /api/handoffs): one chain per piece of work, from the job records, the ledger's
verdicts and the merges on the Console's `main`. Read-only, and nothing is guessed: a link no record holds is a step
with ``missing: true``.

The reading, the wording and the masking are the team feed's (feed.py). A piece of work is every staff job on one
recorded branch of one checkout, or a job alone when no branch was recorded; a job named as a later round of another
(``x-fix2``, today._generation) goes with it. A read-only job (mode ``ask``) builds nothing and is left out: a reviewer
is in the chain through the ledger's verdict.

* directive: when the first job was handed out. A job's record does not say who gave it, so that is always missing.
* built: one step per job. review, sent_back: one per verdict. A job that ended without one has a missing step.
* merged: the merge on main's own line that took in the piece's branch, also inside a batch, or a reviewed commit that
  was not already there when the job started. It is looked for only when a job ran in a worktree of the Console
  (today._branches), or by that commit.
"""

from __future__ import annotations

import logging
import math
import os
import re
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from fastapi import APIRouter
from fastapi.responses import JSONResponse

from . import feed, office, runs, today, today_overview, tool_calls
from .cache import TTLCache
from .config import Settings

logger = logging.getLogger(__name__)

SHOWN = 30  # pieces of work in one answer, newest first
TRUNKS = ("main", "master")  # a branch many pieces of work share says nothing about which one a job belongs to

Step = dict[str, Any]


@dataclass
class _Landing:
    """A merge on main's own line, with what it brought in."""

    at: float
    commit: str
    branches: set[str]  # without their next/
    commits: set[str]


@dataclass
class _Piece:
    names: list[str]  # its jobs, oldest first
    landings: list[_Landing]
    at: float  # its newest record


def _step(kind: str, text: str, *, at: float | None = None, started: float | None = None,
          person: feed.Person | None = None, quote: str | None = None, open: str | None = None,
          details: str | None = None, missing: bool = False) -> Step:
    return {"kind": kind, "text": text, "at": at, "started": started, "person": person, "quote": quote, "open": open,
            "details": details, "missing": missing}


def _landings(repo: Path) -> list[_Landing]:
    """Every merge on main's first-parent line, oldest first."""
    log = today_overview._git(repo, "log", "main", "--topo-order", "--format=%H%x1f%P%x1f%ct%x1f%s")
    commits: dict[str, tuple[list[str], float, str]] = {}
    for row in log.split("\n"):
        if row:
            commit, parents, at, subject = row.split("\x1f", 3)
            commits[commit] = (parents.split(), float(at), subject)
    line: list[str] = []
    here = next(iter(commits), None)  # main's tip comes first
    while here in commits:
        line.append(here)
        here = next(iter(commits[here][0]), None)
    seen = set(line)
    found: list[_Landing] = []
    for commit in reversed(line):
        parents, at, subject = commits[commit]
        if len(parents) < 2:
            continue
        brought: set[str] = set()
        waiting = parents[1:]
        while waiting:
            other = waiting.pop()
            if other in seen or other not in commits:
                continue
            seen.add(other)
            brought.add(other)
            waiting += commits[other][0]
        names: set[str] = set()
        for text in (subject, *(commits[c][2] for c in brought)):
            if prefix := feed.BRANCH_PREFIX_RE.match(text):
                names |= {name.removeprefix("next/") for name in re.findall(feed._BRANCH, prefix[1])}
        found.append(_Landing(at, commit, names, brought))
    return found


class _Chains(feed._Feed):
    """The feed's reading of the roster, the jobs and the ledger, put together by piece of work."""

    def __init__(self, settings: Settings, repo: Path) -> None:
        super().__init__(settings, repo)
        self.ended: dict[str, feed._Event] = {}  # job name -> the feed's event of its report
        self.verdicts: dict[str, list[tuple[feed._Event, dict[str, Any]]]] = {}  # job name -> in the ledger's order
        self.landings: list[_Landing] = []
        self.reverted: list[str] = []

    def pieces(self) -> list[_Piece]:
        for source, read in (("roster", self._roster), ("reports", self._read_jobs), ("reviews", self._read_verdicts),
                             ("merges", self._read_merges)):
            try:
                read()
            except Exception as exc:  # noqa: BLE001 - one bad source must not blank the page
                today.log_unread(logger, f"handoffs: {source} could not be read", exc)
                self._missed(source)
        # as in the feed: a job without an address never started. A read-only job, such as a review in the builder's
        # worktree, built nothing. A verdict can outlive its job's folder
        mine = {n for n, job in self.jobs.items() if job.get("employee") and job.get("address") and job.get("mode") != "ask"}
        mine |= {n for n in self.verdicts if n not in self.jobs}
        groups: dict[tuple[str, ...], list[str]] = {}
        for name in mine:
            groups.setdefault(self._home(name, mine), []).append(name)
        found = [self._piece(sorted(names, key=lambda n: (self._began(n), n))) for names in groups.values()]
        return sorted(found, key=lambda piece: (piece.at, piece.names[0]), reverse=True)

    def _read_jobs(self) -> None:
        self.ended = {event.id.partition(":")[2]: event for event in self._reports()}

    def _read_verdicts(self) -> None:
        co = office.company()
        events = self._reviews()
        if co.missing_ledger(self.settings.company_dir, list(self.jobs.values())):
            self._missed("reviews")
        rows = co.read_ledger(self.settings.company_dir)  # only ever added to, so an event's number still fits
        for event in events:
            row = rows[int(event.id.partition(":")[2])]
            self.verdicts.setdefault(str(row["job"]), []).append((event, row))

    def _read_merges(self) -> None:
        self.landings = _landings(self.repo)
        self.reverted = feed._reverted(self.repo)

    # ------------------------------------------------------------------ which jobs are one piece of work

    def _home(self, name: str, mine: set[str]) -> tuple[str, ...]:
        base = today._generation(name)[0]
        if base != name and base in mine:
            return self._home(base, mine)
        job = self.jobs.get(name, {})
        branch, checkout = job.get("branch"), job.get("checkout")
        if isinstance(branch, str) and isinstance(checkout, str) and branch not in ("", *TRUNKS):
            return ("branch", checkout, branch)
        return ("job", name)

    def _began(self, name: str) -> float:
        dates = [runs._epoch(self.jobs.get(name, {}).get("started_at")), *(e.at for e, _row in self.verdicts.get(name, []))]
        return next((at for at in dates if at is not None), 0.0)

    def _piece(self, names: list[str]) -> _Piece:
        branches: set[str] = set()
        reviewed: list[tuple[str, float]] = []  # commits that hold this work, and when they were reviewed
        done: list[float] = []
        for name in names:
            job = self.jobs.get(name, {})
            if job and (own := today._branches(job)):
                branches |= own | {str(job.get("branch") or "").removeprefix("next/")} - {"", *TRUNKS}
            if name in self.ended and self.ended[name].at is not None:
                done.append(self.ended[name].at)
            for event, row in self.verdicts.get(name, []):
                if event.at is None:
                    continue
                done.append(event.at)
                # work still uncommitted is reviewed at the commit the job began from, which is others' work
                if isinstance(row.get("commit"), str) and job.get("commit") and row["commit"] != job["commit"]:
                    reviewed.append((row["commit"], event.at))
        landings = [m for m in self.landings
                    if (branches & m.branches and done and m.at >= min(done))
                    or any(commit in m.commits and m.at >= at for commit, at in reviewed)]
        newest = max([*(self._began(name) for name in names), *done, *(m.at for m in landings)])
        return _Piece(names, landings, newest)

    # ------------------------------------------------------------------ one chain

    def chain(self, piece: _Piece, unread: list[str]) -> dict[str, Any]:
        """Its texts are read here, so only for a piece that is shown. A report that could not be read is added to
        `unread`, which is the request's own list: this object is shared."""
        steps: list[tuple[float, int, Step]] = []

        def add(when: float, step: Step) -> None:
            steps.append((when, len(steps), step))  # two of one time stay in the order they were added

        first = self.jobs.get(piece.names[0])
        add(-math.inf, _step("directive", "Who gave it is not recorded", missing=True,
                             at=runs._epoch(first.get("started_at")) if first else None))
        for name in piece.names:
            built, over = self._built(name, unread)
            when = next((t for t in (built["at"], built["started"]) if t is not None), self._began(name))
            add(when, built)
            verdicts = self.verdicts.get(name, [])
            for event, _row in verdicts:
                post = event.build()
                add(when if event.at is None else event.at,
                    _step(post["type"], post["text"], at=event.at, person=event.person, quote=post["quote"],
                          open=post["record"]["open"], details=post["record"]["details"]))
            if over and not verdicts:
                add(when, _step("review", "Reviewed or not: the ledger could not be read in full" if "reviews" in self.unread
                                else "No review is recorded", missing=True))
        for landing in piece.landings:
            back = ", later taken back" if feed._same_commit(landing.commit, self.reverted) else ""
            add(landing.at, _step("merged", f"Merged into main{back}; who merged it is not recorded", at=landing.at,
                                  details=f"commit {landing.commit[:7]}"))
        ended = self.ended.get(piece.names[-1])
        since = ended.at if ended and ended.at is not None else 0.0  # a merge of an earlier round did not take in this one
        if self._accepted(piece) and not any(landing.at >= since for landing in piece.landings):
            add(math.inf, _step("merged", self._no_merge(piece), missing=True))
        steps.sort(key=lambda row: row[:2])
        return {"id": piece.names[0], "title": self._title(first) if first else None,
                "project": feed._clean(first.get("project")) if first else None, "at": piece.at or None,
                "steps": [step for _when, _nr, step in steps]}

    def _built(self, name: str, unread: list[str]) -> tuple[Step, bool]:
        """A job's own step, and whether the job is over."""
        job = self.jobs.get(name)
        if job is None:
            _event, row = self.verdicts[name][0]
            text = "could not be read" if "reports" in self.unread else "is gone"
            return _step("built", f"The job's record {text}", person=self.person(row.get("slug")), details=feed._clean(name),
                         missing=True), True
        known = {"started": runs._epoch(job.get("started_at")), "person": self.person(job["employee"]),
                 "open": self._job_link(name)}
        event = self.ended.get(name)
        over = job.get("exit") is not None or bool(job.get("closed_at"))
        if event is None:
            if over or os.path.lexists(Path(job["dir"]) / "exit"):
                return _step("built", "How this job ended could not be read", missing=True, **known), True
            # at work, or dead with its terminal: the record is the same for both
            return _step("built", "No end is recorded", **known), False
        try:
            post = event.build()
        except tool_calls.RedactionUnavailable:
            raise
        except Exception as exc:  # noqa: BLE001 - the other links are still known
            today.log_unread(logger, f"handoffs: the report of {name} could not be read", exc)
            unread.append("reports")
            return _step("built", "This job's report could not be read", at=event.at, missing=True, **known), over
        if post.get("unread"):  # a known failure, shown without the words of its report
            unread.append(post["unread"])
        return _step("built", post["text"], at=event.at, quote=post["quote"], **known), over

    def _accepted(self, piece: _Piece) -> bool:
        """The standing verdict on its last job is an accept, so a merge is the next link."""
        co = office.company()
        rows = [row for _event, row in self.verdicts.get(piece.names[-1], []) if co.places_job(row)]
        return bool(rows) and rows[-1]["verdict"] == "accept" \
            and co.review_stage(rows[-1]) in (co.AWAITING_AVERY, co.CLOSED)

    def _no_merge(self, piece: _Piece) -> str:
        if "merges" in self.unread:
            return "Merged or not: the merges could not be read"
        if piece.names[-1] not in self.jobs:
            return "Merged or not: without the job's record this is not known"
        if not any(name in self.jobs and today._branches(self.jobs[name]) for name in piece.names):
            return "Merged or not: only the Console's own merges are read"
        return "No later merge into main is found" if piece.landings else "No merge into main is found"


def build_handoffs(settings: Settings, cache: TTLCache, repo: Path) -> dict[str, Any]:
    """The newest pieces of work. `repo` is the Console's git checkout. Raises tool_calls.RedactionUnavailable."""
    # first, as in feed.build_feed: without them nothing may be shown
    tool_calls._redactor()
    tool_calls.without_gateway_key("")

    def scan() -> tuple[_Chains, list[_Piece]]:
        chains = _Chains(settings, repo)
        return chains, chains.pieces()

    chains, pieces = cache.get_or_compute("handoffs", scan)
    unread = list(chains.unread)  # this request's own: the cached scan is shared
    shown: list[dict[str, Any]] = []
    for piece in pieces[:SHOWN]:
        try:
            shown.append(chains.chain(piece, unread))
        except tool_calls.RedactionUnavailable:
            raise
        except Exception as exc:  # noqa: BLE001 - one piece must not hide the others
            today.log_unread(logger, f"handoffs: the work of {piece.names[0]} could not be put together", exc)
            unread.append("reports")
    return {"generated_at": time.time(), "pieces": shown, "older": max(0, len(pieces) - SHOWN),
            "unread": list(dict.fromkeys(unread))}


def router(settings: Settings, cache: TTLCache, repo: Path) -> APIRouter:
    """GET /api/handoffs."""
    api = APIRouter()

    @api.get("/api/handoffs")
    def handoffs_view() -> JSONResponse:
        try:
            return JSONResponse(build_handoffs(settings, cache, repo), headers={"Cache-Control": "no-store"})
        except tool_calls.RedactionUnavailable as exc:
            # its text is "<what> not shown: <why>"
            return JSONResponse({"error": f"the handoffs are not shown: {str(exc).partition(': ')[2]}"}, status_code=503)

    return api
