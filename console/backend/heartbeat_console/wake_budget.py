"""The alert trial (GET /api/wake-budget): which lane each alert that reached the CEO would have had.

A shadow: it reads records and answers. It changes, holds back and sends nothing, and no other code asks it anything.

What reached him, over the last days (whole local days, today included):

* questions: the vault's question notes, by the time they were asked, whatever became of them.
* approvals: prompts of staff jobs that the policy left unanswered (``approvals.jsonl``), prompts he answered himself
  (``approve.py``'s log of answers), and jobs a reviewer escalated to him (the ledger). The same prompt judged again
  counts once until an answer to it succeeded, whoever gave it, or another prompt was judged in its terminal. A prompt
  he answered by typing in its own terminal leaves no record, and nor does a chat prompt that ran out unanswered, or a
  staff prompt that ran out before anybody judged or answered it.
* messages: the staff messages that ``staff_message.route`` sends to the CEO, by today's roster. A job's message and its
  escalated review are one alert. A question note and a message share no key, so one matter in both counts twice.

The lanes: ``now`` has no cap; ``today`` is at most CAP a day, and the rest wait, by deadline, then blocked work, then
age; ``digest`` is once a day; ``silent`` makes no alert. Whatever no rule places is ``now``, and its ``why`` says so.
The plan's two batches a day are not modelled: no times have been set for them.

A source that was not read in full is named in ``unread``, in words for the page. Every text is masked; when that
cannot be done the route answers 503 (app.py). Times are in epoch seconds, days are ``YYYY-MM-DD``.
"""

from __future__ import annotations

import logging
import time
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Callable

from fastapi import APIRouter, Query

from . import approvals, briefing, feed, office, runs, today, today_overview, tool_calls
from .cache import TTLCache
from .config import Settings

logger = logging.getLogger(__name__)

CAP = 3  # the plan's number of decisions a day
DAYS = 7
DAYS_MAX = 30
SKEW_S = 60.0  # a record may be stamped this far ahead of the clock
RETRY_S = 3600.0  # an answer of his this long after one that failed is no retry, but the answer to a new prompt
LANES = ("now", "today", "digest", "silent")
FEED_WORDS = {"roster": "the team list", "reports": "job reports"}  # feed.py's names for its sources

Item = dict[str, Any]
Placed = tuple[str, str]  # (lane, why)


# --------------------------------------------------------------------------- the rules

NO_TIME: Placed = ("now", "Cannot be placed: its record has no usable time.")
PROMPT: Placed = ("now", "An agent is stopped at a prompt, and a prompt can run out before a batch.")
REVIEW: Placed = ("today", "Finished work waits for your verdict.")


def _day(text: str) -> date | None:
    try:
        return date.fromisoformat(text[:10])
    except ValueError:
        return None


def question_lane(priority: str, due: str, asked: date) -> Placed:
    """`due` is the note's own text, "" for none."""
    deadline = _day(due)
    if due and deadline is None:
        return "now", "Cannot be placed: its deadline cannot be read."
    if deadline and deadline <= asked:
        return "now", "It was due the day it was asked, or before."
    if priority in ("normal", "high") or (priority == "low" and deadline):
        return "today", "A question for you, with time to wait for a batch."
    if priority == "low":
        return "digest", "A question marked low priority."
    return "now", "Cannot be placed: its priority is not one we know."


def message_lane(message: dict[str, Any] | None, code: int | None, session: bool) -> Placed:
    """`message` is staff_message.py's, None for a report without a readable one; `code` the job's exit code, if any.
    An ended job without a code never finished, unless it is a `session`: those need not have one."""
    if code is None and not session:
        return "now", "Its job was closed before it finished, whatever the report says."
    if code not in (None, 0):
        return "now", "Its job stopped with an error, whatever the report says."
    if message is None:
        return "now", "Cannot be placed: the report has no readable message."
    if message["kind"] == "blocked":
        return "today", "Work is blocked until you answer."
    if message["kind"] in ("approval", "decision"):
        return "today", "It asks you for a decision."
    if message["status"] == "failed":
        return "now", "Cannot be placed: something failed, and how bad it is was not recorded."
    if message["risk_class"] == "R4" or message["status"] != "done":
        return "digest", "For your information; it asks nothing."
    return "silent", "Routine finished work; it reached you only because no desk below you could take it."


def spend_cap(items: list[Item], days: list[date], cap: int = CAP) -> dict[date, int]:
    """Gives each dated item of the today lane its `shown_on` day, or None when it still waits after the last of `days`,
    and `late` when its deadline passed first. Returns how many were waiting at the end of each day."""
    arriving: dict[date, list[Item]] = {}
    for item in items:
        if item["lane"] == "today":
            arriving.setdefault(date.fromtimestamp(item["at"]), []).append(item)
    queue: list[Item] = []
    left: dict[date, int] = {}
    for day in days:
        queue += arriving.get(day, [])
        queue.sort(key=lambda item: (item["due"] or "9999", not item["blocked"], item["at"]))
        for item in queue[:cap]:
            item["shown_on"] = day.isoformat()
            item["late"] = bool(item["due"]) and item["due"] < item["shown_on"]
        queue = queue[cap:]
        left[day] = len(queue)
    for item in queue:
        item["late"] = bool(item["due"]) and item["due"] < days[-1].isoformat()
    return left


# --------------------------------------------------------------------------- what reached him

class _Reached:
    """The records of one request, from `since` to `now`."""

    def __init__(self, settings: Settings, repo: Path, since: float, now: float) -> None:
        self.settings, self.since, self.now = settings, since, now
        self.team = feed._Feed(settings, repo)  # the roster, the jobs and their messages, as the team feed reads them
        self.unread: list[str] = []
        self.items: list[Item] = []

    def read(self) -> list[Item]:
        sources: tuple[tuple[str, Callable[[], object]], ...] = (
            ("the team list", self.team._roster), ("job reports", self._messages), ("questions", self._questions),
            ("command approvals", self._prompts), ("the ledger", self._reviews))
        for name, read in sources:
            try:
                read()
            except tool_calls.RedactionUnavailable:
                raise
            except Exception as exc:  # noqa: BLE001 - one bad source must not hide the others
                today.log_unread(logger, f"wake budget: {name} could not be read", exc)
                self.unread.append(name)
        self.unread += [FEED_WORDS.get(name, name) for name in self.team.unread]
        self.unread = list(dict.fromkeys(self.unread))
        return sorted(self.items, key=lambda item: (item["at"] is None, item["at"] or 0.0), reverse=True)

    def _time(self, at: float | None) -> float | None:
        """A time well ahead of the clock is as good as none; one within the slack is now, so it is never tomorrow's."""
        return None if at is None or at > self.now + SKEW_S else min(at, self.now)

    def _add(self, item_id: str, source: str, title: str | None, at: float | None, placed: Placed, *,
             who: str | None = None, detail: str | None = None, opens: str | None = None, due: str = "",
             blocked: bool = False) -> Item | None:
        """`title`, `who` and `detail` are masked already. An item from before the window is left out (None)."""
        if at is not None and at < self.since:
            return None
        lane, why = placed if at is not None else NO_TIME
        deadline = _day(due)
        item: Item = {"id": item_id, "source": source, "title": title or "n/a", "detail": detail, "from": who,
                      "at": at, "open": opens, "lane": lane, "why": why, "due": deadline.isoformat() if deadline else None,
                      "blocked": blocked, "shown_on": None, "late": False}
        self.items.append(item)
        return item

    # ------------------------------------------------------------------ questions

    def _questions(self) -> None:
        workspace = self.settings.heartbeat_workspace
        if today.vault_never_set_up(workspace):
            return
        vault = today._vault_brain(workspace)
        if vault is None:
            raise FileNotFoundError("scripts/vault_brain.py is not in the Heartbeat workspace")
        brain = today_overview._open_brain(vault, workspace)
        today_overview._check_question_notes(brain.path(vault.QUESTIONS))  # list_questions skips what it cannot open
        names = today.QuestionNames(workspace)
        questions, refused = today_overview._list_questions(vault, brain, "all")
        if refused:
            self.unread.append("questions")
        settled = 0
        for q in questions:
            rel = str(q["rel"])
            front = vault.parse_frontmatter(today_overview._note_text(brain.path(rel)))
            at = self._time(runs._epoch(front.get("asked")))
            if at is None and q.get("state") != "waiting":
                settled += 1  # it may be years old: neither counted nor passed over in silence
                continue
            due = str(front.get("due") or "").strip()
            priority = str(front.get("priority") or "normal").strip().lower()
            self._add(names.item_id(q), "question", today._line(names.title(q)), at,
                      NO_TIME if at is None else question_lane(priority, due, date.fromtimestamp(at)),
                      who=today.MASTER_CONTROL, due=due,
                      opens=None if names.hidden(rel) else today._link("/vault", note=rel))
        if settled:
            self.unread.append(f"when {settled} settled question{' was' if settled == 1 else 's were'} asked")

    # ------------------------------------------------------------------ approvals

    def _log(self, path: Path, name: str) -> list[tuple[float, dict[str, Any]]]:
        """(time, row) of a log of JSON lines; no log yet is an empty one."""
        try:
            rows, bad, _cut = briefing._json_lines(path, self.since)
        except FileNotFoundError:
            return []
        except OSError as exc:
            today.log_unread(logger, f"wake budget: {name} could not be read", exc)
            self.unread.append(name)
            return []
        dated = [(at, row) for row in rows if (at := self._time(runs._epoch(row.get("at")))) is not None]
        if bad or len(dated) < len(rows):
            self.unread.append(f"part of {name}")
        return dated

    def _prompts(self) -> None:
        """Both logs in one line of time, so that an answer to a prompt that was left for him is not a second alert."""
        judged = self._log(self.settings.company_dir / "approvals.jsonl", "the approvals log")
        answers = self._log(approvals._script().answers_log(self.settings.company_dir), "the log of answers")
        rows = [(at, 0, row) for at, row in judged if row.get("verdict") in ("escalate", "allow", "deny")]
        rows += [(at, 1, row) for at, row in answers
                 if row.get("outcome") == "answered" or (row.get("by") == office.CEO and row.get("outcome") != "refused")]
        # terminal -> the prompt that waits there, and its item while that says "is waiting"
        waiting: dict[str, tuple[tuple[str, str], Item | None]] = {}
        failed: dict[str, float] = {}  # terminal -> when his last answer failed there, to a prompt nobody judged
        chats: set[tuple[str, str]] = set()

        def gone(terminal: str) -> None:
            """The prompt of this terminal is over: answered, or another one took its place."""
            failed.pop(terminal, None)
            _key, item = waiting.pop(terminal, (None, None))
            if item:
                item["title"] = f"{item['from']} was waiting for your OK"

        for index, (at, is_answer, row) in enumerate(sorted(rows, key=lambda entry: entry[:2])):
            terminal = str(row.get("terminal") or "").rpartition("/")[2]  # "local/t1f" in one log, "t1f" in the other
            his = row.get("by") == office.CEO
            if not is_answer:
                name, prompt = str(row.get("job") or ""), row.get("prompt_sha256")
                key = (name, str(prompt or index))  # without a fingerprint nothing says that two are the same
                if terminal in waiting and waiting[terminal][0] == key:
                    continue
                gone(terminal)  # a terminal shows one prompt at a time
                if row["verdict"] != "escalate":
                    continue
                person = self.team.person(row.get("employee"))
                who = person["name"] if person else "An agent"
                waiting[terminal] = (key, self._add(
                    f"prompt:{index}", "approval", f"{who} is waiting for your OK", at, PROMPT, who=who,
                    detail=feed._clean(row.get("reason")), opens=self.team._job_link(name)))
            elif row.get("run_id"):
                chat = (str(row["run_id"]), str(row.get("request_id") or index))
                if his and chat not in chats:
                    chats.add(chat)
                    self._add(f"prompt:{index}", "approval", f"{today.MASTER_CONTROL} was waiting for your OK", at, PROMPT,
                              who=today.MASTER_CONTROL, opens="/chat")
            else:
                if his and terminal not in waiting:
                    if terminal not in failed or at - failed[terminal] > RETRY_S:
                        self._add(f"prompt:{index}", "approval", "An agent was waiting for your OK", at, PROMPT)
                    failed[terminal] = at  # until an answer succeeds, his next one is a retry, for RETRY_S
                if row.get("outcome") == "answered":
                    gone(terminal)

    def _reviews(self) -> None:
        co = office.company()
        events, problem = co.scan_ledger(self.settings.company_dir)
        if problem or co.missing_ledger(self.settings.company_dir, list(self.team.jobs.values())):
            self.unread.append("the ledger")
        messages = {item["id"]: item for item in self.items if item["source"] == "message" and item["at"] is not None}
        for index, row in enumerate(events):
            if row.get("event") != "reviewed" or not row.get("job") or co.review_stage(row) != co.ESCALATED:
                continue
            owner = self.team.person(row.get("slug"))
            by = self.team.person(co.review_author(row))
            item = self._add(
                f"review:{index}", "approval", f"{owner['name'] if owner else 'Somebody'}'s job was escalated to you",
                self._time(runs._epoch(row.get("at"))), REVIEW, who=by["name"] if by else None,
                detail=feed._clean(row.get("escalate")), opens=self.team._job_link(str(row["job"])))
            # the job's message is the same alert: the more urgent of the two stays, the message when they are equal
            if item and item["at"] is not None and (told := messages.pop(f"message:{row['job']}", None)):
                self.items.remove(max(item, told, key=lambda one: LANES.index(one["lane"])))

    # ------------------------------------------------------------------ messages

    def _messages(self) -> None:
        reports = self.team._reports()  # fills team.jobs too, which the links need
        org = office.company().load_org(self.settings.company_dir)
        if org is None:  # without the desks, route() would send him everybody's reports
            if reports:
                self.unread.append("the team list")
            return
        for event in reports:
            at = self._time(event.at)
            if at is not None and at < self.since:
                continue
            name = event.id.removeprefix("report:")
            job = self.team.jobs[name]
            try:
                message = self.team._message(job)[1]
            except OSError as exc:
                today.log_unread(logger, f"wake budget: the report of {name} could not be read", exc)
                self.unread.append("job reports")
                continue
            if message is not None and "incomplete" in message:  # it broke a rule: route() takes it as unsorted
                message = None
            parsed = {"state": "sorted", "message": message} if message else {"state": "unsorted", "message": None}
            if feed._staff_message().route(org, str(job["employee"]), parsed)["to"] != office.CEO:
                continue
            title = feed._clean(message["headline"]) if message else "A report without a readable message"
            self._add(f"message:{name}", "message", title, at,
                      message_lane(message, job.get("exit"), job.get("mode") == "session"),
                      who=event.person["name"] if event.person else None, opens=self.team._job_link(name),
                      detail=feed._clean(message["want"]) if message else None,
                      blocked=bool(message) and message["kind"] == "blocked")


# --------------------------------------------------------------------------- the document

def build_wake_budget(settings: Settings, repo: Path, *, days: int = DAYS, now: float | None = None) -> dict[str, Any]:
    """The trial's document for the last `days` days. Raises tool_calls.RedactionUnavailable."""
    tool_calls._redactor()  # first: without them nothing may be shown, and a source would pass for unreadable
    tool_calls.without_gateway_key("")
    now = time.time() if now is None else now
    last = date.fromtimestamp(now)
    span = [last - timedelta(days=back) for back in reversed(range(days))]
    reached = _Reached(settings, repo, datetime.combine(span[0], datetime.min.time()).timestamp(), now)
    items = reached.read()
    dated = [item for item in items if item["at"] is not None]
    left = spend_cap(dated, span)
    rows: list[dict[str, Any]] = []
    for day in span:
        arrived = [item for item in dated if date.fromtimestamp(item["at"]) == day]
        rows.append({
            "day": day.isoformat(), "arrived": len(arrived),
            **{lane: sum(item["lane"] == lane for item in arrived) for lane in ("now", "digest", "silent")},
            "today": sum(item["shown_on"] == day.isoformat() for item in items), "waiting": left[day]})
    capped = [item for item in items if item["lane"] == "today"]
    return {
        "generated_at": now,
        "shadow": True,
        "cap": CAP,
        "days": rows,
        "counts": {lane: sum(item["lane"] == lane for item in items) for lane in LANES},
        # of the today lane: shown on a later day than they came, not shown yet, and past their deadline
        "held": sum(item["shown_on"] is not None and item["shown_on"] > date.fromtimestamp(item["at"]).isoformat()
                    for item in capped),
        "waiting": sum(item["shown_on"] is None for item in capped),
        "late": sum(item["late"] for item in capped),
        "undated": len(items) - len(dated),  # in `counts`, and on none of the days
        "items": items,
        "unread": reached.unread,
    }


def router(settings: Settings, cache: TTLCache, repo: Path) -> APIRouter:
    """GET /api/wake-budget."""
    api = APIRouter()

    @api.get("/api/wake-budget")
    def wake_budget_view(days: int = Query(DAYS, ge=1, le=DAYS_MAX)) -> dict[str, Any]:
        return tool_calls.without_gateway_key(
            cache.get_or_compute(f"wake-budget:{days}", lambda: build_wake_budget(settings, repo, days=days)))

    return api
