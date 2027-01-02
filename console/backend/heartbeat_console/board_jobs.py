"""Staff dispatch jobs as read-only cards on GET /api/board, joined when the board is read.

Nothing is written: no kanban card is created for a job, so there is no second copy of the truth and Hermes's
kanban dispatcher cannot start the work twice. Lanes use the kanban payload *before* this join, because they
count dispatch jobs themselves.

Status of a card (the columns of views/BoardView.tsx):

* ``running``  the job is working.
* ``blocked``  its terminal waits on a prompt.
* ``review``   finished and its review is open: waiting for review, accepted by the lead and waiting for the
  final check, sent back for rework, or escalated to the CEO.
* ``done``     its review stage (company.py) is closed, or it is a closed ``ask`` job with no verdict (it needs
  none), or it was sent back and a later ``-fix`` or ``-rework`` round was started. The last two need the whole
  ledger. Also, with the whole ledger read, a ``review`` card whose ``follow_up`` is ``merged``, or ``later_job`` by a
  staff job on the same branch (the next name alone does not move a card); its words say which, and that no final
  verdict is on record. Also, with the whole ledger read, sent-back work whose next round was accepted: the ledger holds
  a closing accept, recorded after the send-back or no more than five seconds before it (the two are often recorded in
  one go, the accept first) and naming this job's branch, of a later job that could write, on that branch and in the
  same repository, by the next name (``-rN`` counts here too: ``x``, then ``x-r2``). Its words say a later round was
  accepted. Closing a build's terminal does not close its review.
* ``triage``   crashed, failed, stopped before it finished, or its state or review cannot be read. Never ``done``.

A card that would be ``triage`` or ``review`` also carries ``follow_up`` when it may no longer wait for anybody (the
Work page counts by it). It is left out while the job waits, and on an escalated one:

* ``closed_reviewed``    closed before it finished, and a verdict closed its review.
* ``later_job``          a later job was launched on the same branch; for sent-back work also a later job that could
  write, in the same repository, whose name is this one's with a higher ``-N`` at its end, or with its first, and that
  started no more than five minutes before the send-back, or after it (the review loop may start the next round just
  before it records the send-back). That goes by the name only, which is a guess: the card stays in ``review`` and
  only the Work page stops counting it.
* ``merged``             a commit it made is on main, or its branch was merged into main after it; for sent-back work,
                         only what reached main after the send-back. It comes before the next name: a name is a guess,
                         a merge is a fact.
* ``closed_unreviewed``  closed with no verdict, and neither of the above. Not done.
* ``unknown``            git, a job's record or the ledger was not read, so none of these can be said; or Herdr was
  not read, so the job's own state is not known (then never ``later_job`` or ``merged``); or the time of the send-back
  cannot be read, so a merge or a later job may be from before it. The card's words say that last one. Also when
  nothing else answers and a job that would be the later one has a start time that cannot be read.

Finished jobs (everything not running, not blocked and with no live terminal) show for ``KEEP_DAYS``; an escalated
job stays until the CEO's verdict. What could not be read is listed in ``errors``, and every ``unknown`` has a note
there naming the source.
"""

from __future__ import annotations

import functools
import json
import logging
import re
import time
from pathlib import Path
from typing import Any, Callable

from . import office, runs, titles, util
from .sources.hermes import log_error, masked
from .titles import shown_title  # office.py and today.py take it from here

logger = logging.getLogger(__name__)

BOARD_SLUG = "dispatch"  # not a project slug; the Map and Projects counts leave staff jobs out by ``source``
BOARD_NAME = "Staff jobs"
KEEP_DAYS = 7
MAIN_BRANCHES = frozenset({"main", "master"})  # shared by unrelated jobs: no job's own branch
TITLE_MAX = 80
NUMBERED = re.compile(r"(.+?)-([0-9]+)")  # a job name and the number at its end
ROUNDED = re.compile(r"(.+?)-r?([0-9]+)")  # the same, with a round written -rN; only beside an accept
LATE = "9999-01-01T00:00:00+00:00"  # stands in for a start time that cannot be read, to ask whether it would matter
NEXT_NAME_EARLY = 300  # seconds: the review loop may start the next round just before it records the send-back
ACCEPT_EARLY = 5  # seconds: the accept of the next round may be recorded just before that send-back
PRIORITY = 2  # a job has no priority; 0 and 1 are drawn as urgent
OVER = {"merged": "Merged; no final verdict on record",  # follow_up -> the words of a card that left Review
        "later_job": "Carried on by a later job; no final verdict on record"}
ROUND_ACCEPTED = "Sent back for rework; a later round was accepted"  # such a card is done too
HERDR_UNREAD = "State unknown: Herdr could not be read"
SEND_BACK_UNDATED = "; the time of the send-back cannot be read"  # added to the words of such a card
HERDR_NOTE = "herdr: Herdr could not be read, so it is not known whether an open job still runs"


@office.read_once
def join_board(payload: dict[str, Any], company_dir: Path, dispatch_dir: Path, *,
               agents: Callable[[], dict[str, Any]], now: float | None = None,
               repos: dict[str, Path] | None = None) -> dict[str, Any]:
    """The board payload with every staff job added. `payload` (the kanban board) is not changed.

    Args:
        payload: the kanban part of GET /api/board.
        company_dir: the roster and the ledger with the verdicts.
        dispatch_dir: the dispatch job folders.
        agents: the GET /api/agents snapshot (its ``herdr`` block), asked for only when there are staff jobs.
        now: the clock, for tests.
        repos: worktree folder prefix (``console-``, ``heartbeat-``) -> the checkout whose main its jobs merge into.

    Returns:
        The payload, each task carrying ``source`` and ``plain_title`` (titles.py: a name or None), its titles and a
        kanban card's summary without their secrets, plus ``errors``: a note for each thing that could not be read.
    """
    tasks = [{**task, "source": "kanban", "title": masked(task.get("title")),
              **({"summary": masked(task["summary"])} if "summary" in task else {}),  # a card without one gets none
              "plain_title": office._shown(titles.plain_title(task.get("title"), ids=(str(task.get("id") or ""),)))}
             for task in payload.get("tasks") or []]
    errors: list[str] = []
    joined = {**payload, "tasks": tasks, "errors": errors}
    try:
        cards = _cards(Path(company_dir), Path(dispatch_dir), agents, time.time() if now is None else now, errors,
                       _Main(repos or {}, errors))
    except Exception as exc:  # noqa: BLE001 - the staff jobs never cost the kanban board
        log_error(logger, "board: the staff jobs could not be read", exc)
        errors.append(f"dispatch: the staff jobs could not be read: {util.safe_reason(exc)}")
        return joined
    if not cards:
        return joined
    tasks += cards
    tasks.sort(key=lambda t: t.get("updated_at") or "", reverse=True)
    joined["available"] = True
    joined["boards"] = [*(payload.get("boards") or []), {"slug": BOARD_SLUG, "name": BOARD_NAME}]
    return joined


def _cards(company_dir: Path, dispatch_dir: Path, agents: Callable[[], dict[str, Any]], now: float,
           errors: list[str], main: _Main) -> list[dict[str, Any]]:
    """The staff jobs' cards; notes on what could not be read are appended to `errors`."""
    co = office.company()
    errors += _unreadable_jobs(dispatch_dir)
    lost: list[Path] = []
    everything = [job for job in co.list_jobs(dispatch_dir, unread=lost) if _is_job(job)]
    jobs = [job for job in everything if job.get("employee")]
    if not jobs:
        return []
    ctx = runs._Context(now)
    try:
        snapshot = agents()
    except Exception as exc:  # noqa: BLE001 - without Herdr, open jobs read as unknown
        log_error(logger, "board: the agents snapshot failed", exc)
        snapshot = {}
    runs._read_herdr(ctx, snapshot)
    names = _names(co, company_dir, errors)
    chief = _chief(co, company_dir)
    noted = len(errors)
    reviews = _reviews(co, company_dir, errors)
    whole = len(errors) == noted  # _reviews notes whatever it did not read
    if whole and (gone := co.missing_ledger(company_dir, jobs)):
        errors.append(f"ledger: {gone}")
        whole = False
    recorded = not co.nothing_recorded(company_dir / "ledger.jsonl")
    whole = whole and recorded
    # a record left out may be anybody's later job; a link is no job, and an unread exit file is its own job's only
    listed = {Path(job["dir"]) for job in everything}
    left_out = any(path not in listed and not path.is_symlink() for path in lost)
    cards = []
    for job in jobs:
        try:
            card = _card(ctx, co, job, jobs, reviews, whole, names, chief)
            if card is not None and card["status"] in ("triage", "review"):
                last = (reviews or {}).get(str(job["name"]))
                all_records = not left_out and Path(job["dir"]) not in lost
                state_read = not card["summary"].endswith(HERDR_UNREAD)
                sent_back = _sent_back_at(co, last)
                if sent_back is None:
                    card["summary"] += SEND_BACK_UNDATED
                accepted = whole and _round_accepted(co, job, last, everything, reviews or {}, main.repos)
                if found := _follow_up(co, main, job, last, everything, whole, all_records, state_read, accepted):
                    card["follow_up"] = found
                    # an unread line may be an escalation; a later job without a card would leave the Board with nothing
                    if whole and card["status"] == "review" and found in OVER and (
                            found == "merged" or accepted or _carried_on(co, job, jobs, sent_back or 0.0)):
                        card["status"] = "done"
                        project = card["project_slug"]
                        words = ROUND_ACCEPTED if accepted and found == "later_job" else OVER[found]
                        card["summary"] = f"{project} · {words}" if project else words
                    if found == "unknown":
                        unstarted = _undated(co, job, last, everything, main.repos)
                        why = _why_unsure(job, state_read, sent_back is None, recorded, lost, listed, errors, unstarted)
                        errors += [note for note in why if note not in errors]
        except Exception as exc:  # noqa: BLE001 - one odd job costs its own card only
            log_error(logger, f"board: job {masked(str(job['name']))} could not be read", exc)
            errors.append(f"dispatch: skipped {job['name']}: {util.safe_reason(exc)}")
            continue
        if card is not None:
            cards.append(card)
    return cards


def _why_unsure(job: dict[str, Any], state_read: bool, undated: bool, recorded: bool, lost: list[Path],
                listed: set[Path], errors: list[str], unstarted: list[str]) -> list[str]:
    """The notes an ``unknown`` card still needs: what was not read and is not yet named in `errors` (git and a
    damaged ledger are noted where they are read). `undated`: it was sent back at a time that cannot be read.
    `unstarted`: the jobs that may be the later one, whose start time cannot be read."""
    if not state_read:
        return [HERDR_NOTE]
    if undated:
        return [f"ledger: the time {job['name']} was sent back cannot be read"]
    notes = [f"dispatch: {name}: its start time cannot be read" for name in unstarted]
    if not recorded and not any(note.startswith("ledger: ") for note in errors):
        notes.append("ledger: ledger.jsonl is missing or empty")
    for path in lost:
        if path in listed:  # a listed job is in `lost` for its exit file, which is its own card's only
            if path == Path(job["dir"]):
                notes.append(f"dispatch: {path.name}: its exit file cannot be read")
        elif not path.is_symlink() and not any(note.startswith(f"dispatch: skipped {path.name}:") for note in errors):
            notes.append(f"dispatch: skipped {path.name}: it has no meta.json")
    return notes


# What git says about a commit does not change while the commit stays, so it is asked once and kept, across requests.
# Only `rev-parse main` runs for every board. A failed read raises, and lru_cache keeps nothing then.

History = tuple[frozenset[str], list[tuple[str, float, str]]]  # every commit of main, its merges


@functools.lru_cache(maxsize=16)
def _commits_at(repo: Path, commit: str) -> frozenset[str]:
    from . import today_overview  # imports this module

    return frozenset(today_overview._git(repo, "rev-list", commit).split())


@functools.lru_cache(maxsize=4)
def _history_at(repo: Path, tip: str) -> History:
    from . import today  # imports this module

    merges = today._git_merges(repo, tip)
    if merges is None:
        raise OSError("git log failed")
    return _commits_at(repo, tip), merges


@functools.lru_cache(maxsize=4)
def _first_parents_at(repo: Path, tip: str) -> tuple[tuple[str, float], ...]:
    """(commit, commit time) along main's first-parent line, newest first."""
    from . import today_overview  # imports this module

    log = today_overview._git(repo, "log", tip, "--first-parent", "--format=%H %ct")
    return tuple((commit, float(at)) for commit, at in (row.split() for row in log.splitlines()))


class _Main:
    """What reached main, read from git only when a card asks, and once per board."""

    def __init__(self, repos: dict[str, Path], errors: list[str]) -> None:
        self.repos = repos
        self.errors = errors
        self._read: dict[str, History | None] = {}

    def _history(self, prefix: str) -> History | None:
        """(every commit of main, its merges) of one repo; None when git cannot say. A folder without git has none."""
        if prefix not in self._read:
            from . import today_overview  # imports this module

            repo = Path(self.repos[prefix])
            found: History | None = (frozenset(), [])
            if not runs.absent(repo / ".git"):
                try:
                    tip = today_overview._git(repo, "rev-parse", "--verify", "main^{commit}").strip()
                    found = _history_at(repo, tip)
                except Exception as exc:  # noqa: BLE001 - without git nothing reads as merged, or as not merged
                    log_error(logger, "board: main could not be read", exc)
                    found = None
                if found is None:
                    self._note_unread()
            self._read[prefix] = found
        return self._read[prefix]

    def _note_unread(self) -> None:
        note = "git: main could not be read, so it is not known what was merged"
        if note not in self.errors:
            self.errors.append(note)

    def _held(self, prefix: str, moment: float) -> frozenset[str] | None:
        """Every commit main already held at `moment`, judged by its first-parent line; None when git cannot say."""
        from . import today_overview  # imports this module

        repo = Path(self.repos[prefix])
        try:
            main = today_overview._git(repo, "rev-parse", "--verify", "main^{commit}").strip()
            tip = next((commit for commit, at in _first_parents_at(repo, main) if at < moment), None)
            return _commits_at(repo, tip) if tip else frozenset()
        except Exception as exc:  # noqa: BLE001 - without git it is not known when the work reached main
            log_error(logger, "board: main could not be read", exc)
            self._note_unread()
            return None

    def holds(self, job: dict[str, Any], after: float) -> bool | None:
        """Whether the job's work is on main; None when what would say so was not read. `after` is a send-back's time:
        only work that reached main since then counts."""
        from . import today  # imports this module

        # a commit the job itself made: one that left its work uncommitted ends on the commit it started from
        end = job.get("end_commit")
        own = end if end != job.get("commit") and job.get("end_branch") not in MAIN_BRANCHES else None
        unread = False
        for prefix in self.repos:
            in_worktree = Path(str(job.get("cwd") or "")).parent.name == ".worktrees"
            by_branch = bool(today._branches(job, prefix)) and (prefix == "console-" or in_worktree)
            if not own and not by_branch:
                continue
            history = self._history(prefix)
            if history is None:
                unread = True
                continue
            if own in history[0]:
                held = self._held(prefix, after) if after else set()
                if held is None:
                    unread = True
                elif own not in held:
                    return True
            if by_branch and today.merged_into_main(job, history[1], after=after, prefix=prefix):
                return True
        return None if unread else False


def _sent_back_at(co: Any, last: dict[str, Any] | None) -> float | None:
    """When the job was sent back, by the verdict that set its stage; 0.0 when it was not, None when that time cannot
    be read."""
    return co.parse_iso(last.get("at")) if last and co.review_stage(last) == co.SENT_BACK else 0.0


def _carried_on(co: Any, job: dict[str, Any], jobs: list[dict[str, Any]], sent_back: float) -> bool:
    """A later job was launched on the job's branch; for sent-back work, since the send-back (0.0: at any time). A
    read-only (`ask`) job does not carry a build on."""
    branch, started = job.get("branch"), co.parse_iso(job.get("started_at"))
    if not branch or branch in MAIN_BRANCHES or started is None:
        return False
    return any(other.get("branch") == branch and other.get("checkout") == job.get("checkout")
               and bool(other.get("address")) and not other.get("error")
               and (job.get("mode") == "ask" or other.get("mode") != "ask")
               and (co.parse_iso(other.get("started_at")) or 0.0) > started
               and (co.parse_iso(other.get("started_at")) or 0.0) >= sent_back
               for other in jobs)


def _repository(job: dict[str, Any], repos: dict[str, Path]) -> str | None:
    """Which repository the job's checkout belongs to: a configured one, by its own folder or its worktrees' prefix,
    else the checkout itself; None without a checkout. No git: a merged job's worktree may be gone."""
    checkout = job.get("checkout")
    if not isinstance(checkout, str) or not checkout:
        return None
    tree = Path(checkout)
    for prefix, repo in repos.items():
        if tree == Path(repo) or (tree.parent.name == ".worktrees" and tree.name.startswith(prefix)):
            return prefix
    return checkout


def _next_name(job: dict[str, Any], other: dict[str, Any], pattern: re.Pattern[str]) -> bool:
    """`other` has this job's name with a higher number at its end, or with its first, as `pattern` reads numbers."""
    name = str(job["name"])
    numbered = pattern.fullmatch(name)
    base, number = (numbered[1], int(numbered[2])) if numbered else (name, None)
    later = pattern.fullmatch(str(other.get("name")))
    return bool(later) and later[1] == base and (number is None or int(later[2]) > number)


def _round_accepted(co: Any, job: dict[str, Any], last: dict[str, Any] | None, jobs: list[dict[str, Any]],
                    reviews: dict[str, dict[str, Any]], repos: dict[str, Path]) -> bool:
    """Sent-back work whose next round was accepted: a fact from the ledger, not a guess from the name (module
    docstring). An unreadable time on either row, or no branch, is no such fact."""
    if not last or co.review_stage(last) != co.SENT_BACK:
        return False
    sent_back, started = _sent_back_at(co, last), co.parse_iso(job.get("started_at"))
    branch, repository = job.get("branch"), _repository(job, repos)
    if sent_back is None or started is None or not branch or branch in MAIN_BRANCHES or repository is None:
        return False
    for other in jobs:
        row = reviews.get(str(other.get("name")))
        if (row and row.get("verdict") == "accept" and co.review_stage(row) == co.CLOSED
                and row.get("branch") == branch and other.get("branch") == branch
                and (co.parse_iso(row.get("at")) or 0.0) >= sent_back - ACCEPT_EARLY
                and _next_name(job, other, ROUNDED)
                and other.get("mode") != "ask" and bool(other.get("address")) and not other.get("error")
                and (co.parse_iso(other.get("started_at")) or 0.0) > started
                and _repository(other, repos) == repository):
            return True
    return False


def _undated(co: Any, job: dict[str, Any], last: dict[str, Any] | None, jobs: list[dict[str, Any]],
             repos: dict[str, Path]) -> list[str]:
    """The names of the other jobs that would carry this one on, had they started late enough, and whose start time
    cannot be read: they are not known to be older."""
    sent = bool(last) and co.review_stage(last) == co.SENT_BACK
    found = []
    for other in jobs:
        if co.parse_iso(other.get("started_at")) is None:
            probe = [{**other, "started_at": LATE}]
            if _carried_on(co, job, probe, 0.0) or (sent and _renumbered(co, job, probe, repos, 0.0)):
                found.append(str(other["name"]))
    return found


def _renumbered(co: Any, job: dict[str, Any], jobs: list[dict[str, Any]], repos: dict[str, Path],
                sent_back: float) -> bool:
    """A later job that could write has this one's name with a higher number, or its first, and did not start more than
    NEXT_NAME_EARLY before the send-back. By the name only."""
    repository, started = _repository(job, repos), co.parse_iso(job.get("started_at"))
    if repository is None or started is None:
        return False
    for other in jobs:
        if (_next_name(job, other, NUMBERED)
                and other.get("mode") != "ask" and bool(other.get("address")) and not other.get("error")
                and (co.parse_iso(other.get("started_at")) or 0.0) > started
                and (co.parse_iso(other.get("started_at")) or 0.0) >= sent_back - NEXT_NAME_EARLY
                and _repository(other, repos) == repository):
            return True
    return False


def _follow_up(co: Any, main: _Main, job: dict[str, Any], last: dict[str, Any] | None,
               jobs: list[dict[str, Any]], whole: bool, all_records: bool, state_read: bool,
               accepted: bool) -> str | None:
    """A finished or failed card's ``follow_up`` (module docstring); None while it still waits for somebody."""
    stage = co.review_stage(last) if last else None
    if stage == co.ESCALATED:
        return None  # the CEO's verdict is still wanted, whatever happened since
    if not state_read:
        return "unknown"  # it may be running or on a prompt: a later job or a merge does not end that
    stopped_early = job.get("mode") in ("ask", "edit") and job.get("exit") is None and job.get("closed_at")
    if stage == co.CLOSED and stopped_early:
        return "closed_reviewed"  # the card stays triage (a failure is never done), but the verdict ended the wait
    sent_back = _sent_back_at(co, last)
    if sent_back is None:  # what went on may be from before the send-back, and then does not answer it
        went_on = (_carried_on(co, job, jobs, 0.0) or main.holds(job, 0.0) is not False
                   or _renumbered(co, job, jobs, main.repos, 0.0) or bool(_undated(co, job, last, jobs, main.repos)))
        return "unknown" if went_on else None
    if _carried_on(co, job, jobs, sent_back):
        return "later_job"
    merged = main.holds(job, sent_back)
    if merged:
        return "merged"
    if accepted:  # the ledger says so, whatever git could read
        return "later_job"
    # after merged: a name is a guess, a merge is a fact. It still answers when git could not say.
    if stage == co.SENT_BACK and _renumbered(co, job, jobs, main.repos, sent_back):
        return "later_job"
    if merged is None or _undated(co, job, last, jobs, main.repos):
        return "unknown"
    if last is None and job.get("closed_at"):
        return "closed_unreviewed" if whole and all_records else "unknown"
    return None


def _is_job(job: dict[str, Any]) -> bool:
    """A real folder that its meta.json names (dispatch.py's rule)."""
    folder = Path(job["dir"])
    name = job.get("name")
    return name == folder.name and bool(office.JOB_RE.match(folder.name)) and not folder.is_symlink()


def _unreadable_jobs(root: Path) -> list[str]:
    """A note for each job folder whose meta.json cannot be used: company.list_jobs skips those without a word."""
    try:
        folders = sorted(root.iterdir())
    except FileNotFoundError:
        return []  # no job has been dispatched yet
    except OSError as exc:
        log_error(logger, f"board: the job folders in {masked(str(root))} cannot be read", exc)
        return [f"dispatch: the job folders cannot be read: {util.safe_reason(exc)}"]
    notes = []
    for folder in folders:
        try:
            if folder.is_symlink() or not folder.is_dir():
                continue
            meta = json.loads(office.company().read_text(folder / "meta.json"))
        except FileNotFoundError:
            continue  # not a job, or one that is still being written
        except (OSError, ValueError, RecursionError):  # RecursionError: nested too deep
            meta = None
        if not isinstance(meta, dict) or meta.get("name") != folder.name:
            notes.append(f"dispatch: skipped {folder.name}: its meta.json cannot be read")
    return notes


def _reviews(co: Any, company_dir: Path, errors: list[str]) -> dict[str, dict[str, Any]] | None:
    """job -> the verdict row that set its stage; None when the ledger cannot be read, so no stage is known.

    It reads the ledger as `company.py review` does (scan_ledger), so what that calls damaged never closes a card.
    """
    try:
        events, problem = co.scan_ledger(company_dir)
        if problem:  # company.py's words: the file, and why or how many lines; never a line's content
            logger.warning("board: ledger: %s", masked(problem))
            ledger = Path(company_dir) / "ledger.jsonl"  # company.py names it by its full path
            errors.append(f"ledger: {problem.replace(str(ledger), ledger.name)}")
            if not any(event.get("event") == "reviewed" for event in events):  # the unread line may be the verdict
                return None
        return co.latest_reviews(events)
    except Exception as exc:  # noqa: BLE001 - without the ledger nothing reads as accepted
        log_error(logger, "board: the ledger could not be read", exc)
        errors.append(f"ledger: cannot be read: {util.safe_reason(exc)}")
        return None


def _names(co: Any, company_dir: Path, errors: list[str] | None = None) -> dict[str, str]:
    """slug -> name of everyone on staff or formerly; empty when the roster cannot be read, with a note in `errors`."""
    try:
        org = co.load_org(company_dir)
        if org is None:  # beside a ledger, the roster is gone: a company that does not exist yet has neither
            if errors is not None and not runs.absent(Path(company_dir) / "ledger.jsonl"):
                errors.append("roster: cannot be read: org.json is not there")
            return {}
        people = [*org["alumni"], *(s.get("holder") for s in org["seats"] if isinstance(s, dict))]
        return {str(p["slug"]): str(p.get("name") or p["slug"]) for p in people if isinstance(p, dict) and p.get("slug")}
    except Exception as exc:  # noqa: BLE001 - a broken roster costs the names, not the cards
        log_error(logger, "board: the roster could not be read", exc)
        if errors is not None:
            errors.append(f"roster: cannot be read: {util.safe_reason(exc)}")
        return {}


def _chief(co: Any, company_dir: Path) -> str | None:
    """The Chief of Staff's slug; None when nobody holds the seat or the roster cannot be read (_names notes that)."""
    try:
        org = co.load_org(company_dir)
        return None if org is None else co.chief_slug(org)
    except Exception as exc:  # noqa: BLE001 - a broken roster costs the name, not the cards
        log_error(logger, "board: the roster could not be read", exc)
        return None


def _status(ctx: runs._Context, co: Any, job: dict[str, Any], pane: dict[str, Any] | None,
            last: dict[str, Any] | None, jobs: list[dict[str, Any]], ledger_read: bool,
            whole: bool, chief: str | None) -> tuple[str, str]:
    """(column, what to say about it). `last` is the verdict row that set the job's review stage."""
    stage = co.review_stage(last) if last else None
    escalated = ", escalated to the CEO" if stage == co.ESCALATED else ""  # a failure must not hide it
    first = job.get("first_message")
    if job.get("mode") == "session" and isinstance(first, dict) and first.get("sent") is False:
        return "triage", "Failed: the task was not delivered" + escalated
    state = runs._job_state(ctx, job, job.get("exit"), pane)
    if state == "working":
        return "running", "Working"
    if state == "blocked":
        return "blocked", "Waiting for an answer to a prompt"
    if state == "unknown":
        return "triage", HERDR_UNREAD
    if state == "error":
        code = job.get("exit")
        return "triage", (f"Stopped with exit code {code}" if code else "Failed: it ended without finishing") + escalated
    if job.get("mode") in ("ask", "edit") and job.get("exit") is None and job.get("closed_at"):
        # a one-shot run writes its exit code when it finishes
        return "triage", "Stopped before it finished" + escalated
    if not ledger_read:
        return "triage", "Review state unknown: the ledger could not be read"
    if stage == co.CLOSED:
        return "done", "Accepted" if last["verdict"] == "accept" else "Closed after review"
    rounds = jobs if job.get("mode") == "ask" else [j for j in jobs if j.get("mode") != "ask"]
    if stage == co.SENT_BACK and whole and office._restarted(job, last, rounds):
        return "done", "Sent back for rework; replaced by a later round"
    if last is None and job.get("mode") == "ask" and job.get("closed_at"):  # it finished: failures returned above
        if not whole:
            return "triage", "Review state unknown: the ledger was not read in full"
        return "done", "Closed; read-only, no review verdict needed"
    # the final check is the Chief of Staff's, shown as Master Control; nobody checks their own job
    final = "Master Control's" if chief and chief != job.get("employee") else "the"
    phrases = {co.AWAITING_AVERY: f"Accepted by the lead, waiting for {final} final check",
               co.SENT_BACK: "Sent back for rework",
               co.ESCALATED: "Escalated to the CEO"}
    return "review", phrases.get(stage, "Finished, waiting for review")


def _card(ctx: runs._Context, co: Any, job: dict[str, Any], jobs: list[dict[str, Any]],
          reviews: dict[str, dict[str, Any]] | None, whole: bool, names: dict[str, str],
          chief: str | None) -> dict[str, Any] | None:
    """One job's card, or None when it finished more than KEEP_DAYS ago and is not escalated."""
    name, slug = str(job["name"]), str(job["employee"])
    folder = Path(job["dir"])
    pane = runs._job_pane(ctx, job, job.get("exit") is not None)
    last = (reviews or {}).get(name)
    status, phrase = _status(ctx, co, job, pane, last, jobs, reviews is not None, whole, chief)
    escalated = last is not None and co.review_stage(last) == co.ESCALATED
    live = pane is not None and pane.get("lifecycle") != "finished"
    written = (runs._stat_mtime(folder / "report.md"), runs._stat_mtime(folder / "stderr.log"))
    ended = runs._epoch(job.get("finished_at"))
    if ended is None:
        ended = runs._epoch(runs._latest(*written, job.get("started_at")))
    old = ended is not None and ctx.now - ended > KEEP_DAYS * 86400
    if old and not escalated and not live and status not in ("running", "blocked"):
        return None
    title = job.get("task")
    title = " ".join(shown_title(folder, job, title, names).split()) if isinstance(title, str) else ""
    title = masked(title)  # before the cut: the start of a secret alone would no longer look like one
    project = job.get("project")
    project = project if isinstance(project, str) and project else None
    return {
        "id": f"dispatch:{name}",
        "board": BOARD_SLUG,
        "title": util.truncate(title, TITLE_MAX) or f"Job {name}",
        "plain_title": office._shown(titles.job_title(folder, job, people=names.values())),
        "status": status,
        "assignee": names.get(slug, slug),
        "priority": PRIORITY,
        "parents": [],
        "children": [],
        "updated_at": runs._latest(job.get("finished_at"), job.get("started_at"), *written,
                                   pane.get("last_active_at") if pane else None),
        "summary": f"{project} · {phrase}" if project else phrase,
        "project_slug": project,
        "source": "dispatch",
        "open": f"/office?staff={slug}" if office.SLUG_RE.match(slug) else "/office",
    }
