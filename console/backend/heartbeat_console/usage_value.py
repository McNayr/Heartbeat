"""What the tokens bought (GET /api/usage/value): tokens by model and by person, and results per token.

Read-only, from records other views already read: the usage source's token records, the dispatch job folders, the
company's ledger and roster, and the merges on main of the Console's checkout.

* **Whose tokens.** No record names a job's session, but dispatch.py keeps the prompt as sent (``task.md``) and a
  Claude Code or Codex transcript opens with it. A session belongs to the job with that very prompt (spaces aside),
  the latest one started before it. Subagents count for the session that started them. Nothing is guessed: a session
  with no such job stays without a person.
* **Result.** A job whose work was accepted (its review closed, or the CEO's accept) or merged, and never sent back.
  A rework or override verdict, or a later -fix or -rework round, is a send-back. A merge vouches for an edit or
  session job only, and for none when jobs of different names share the folder.
* **Value.** Over the build jobs (``BUILD_MODES``) started in the last ``RESULTS_DAYS`` whose outcome is known (result,
  sent back or failed) and whose tokens are known: all their tokens, divided by their results. A job counts for the
  model that used the most tokens in it. Read-only jobs, reviews among them, are hardly ever sent back, so they count
  in the token totals only.
* **Ranking.** Only rows resting on at least ``MIN_JOBS`` such jobs, and only when there are two of them.

The weeks are the last 7 days up to now and the 7 before, so a part of a day is never compared with a whole one. What
could not be read is named in ``unread`` and its figures are null, never 0; without the merges the figures stay, resting
on the reviews alone. A token store that could not be read in full is named too: the sums of the rest stay, but none is
0 and none is compared with the week before; without all of Claude Code and Codex, the stores that hold jobs' tokens,
nothing is ranked. There is no cost: these are subscriptions.

What is read from the head of a transcript to find its job is kept while the file is unchanged, and across restarts when
the usage source keeps its own parses on disk, in a second file beside that one. Stored per transcript: its full path,
its file signature (times, size, inode), the session id, the start time and SHA-256 digests of its first prompts. No
text of a prompt. A transcript that cannot be opened is unread, whatever is kept.
"""

from __future__ import annotations

import hashlib
import logging
import subprocess
from collections import defaultdict
from itertools import islice
from pathlib import Path
from typing import Any, Iterable, Iterator

from fastapi import APIRouter

from . import board_jobs, office, runs, today, util
from .cache import TTLCache
from .config import Settings
from .filecache import FileParseCache
from .sources.claude_code import message_text
from .sources.codex import _content_text, _id_from_filename
from .sources.usage import TOKEN_STORES, Record, UsageSource, _jsonl

logger = logging.getLogger(__name__)

DAY_S = 86400.0
WEEK_DAYS = 7
RESULTS_DAYS = 28
MIN_JOBS = 10
CACHE_TTL_S = 300.0  # four weeks of transcripts: not worth reading again on every poll
START_SLACK_S = 5.0  # a session may be stamped a little before its job's record
HEAD_LINES = 200  # the prompt is among a transcript's first lines
HEAD_PROMPTS = 5
TASK_CAP = 1024 * 1024
STORE_OF_RUNTIME = {"claude": "claude_code", "codex": "codex"}  # the runtimes whose sessions can be matched to a job
BUILD_MODES = ("edit", "session")  # the jobs that change something; an "ask" job only reads
RESULT, SENT_BACK, FAILED, WAITING = "results", "sent_back", "failed", "waiting"

Session = tuple[str, str]  # (store, session id), as in the usage records

CANNOT_TELL = (
    "How hard or how good the work was. An easy job and a hard one count the same, so fewer tokens per result can "
    "simply mean easier work.",
    "Who was at fault for a send-back. A job followed by a fix round counts as sent back, even if its review said accept.",
    "Later rounds not named -fix or -rework. A job such as design-2 may be a new round or new work, so unless a review "
    "sent the first one back, it does not count as sent back.",
    "Who did most of the work in a fix round. When one model's work is sent back and another makes the small fix, the "
    "second gets a cheap result.",
    "How new the text was. Text read again from the cache counts the same as new text.",
    "Which model did the work in a mixed job. The whole job counts for the model that used the most tokens in it.",
    "The exact week of a long Codex or Hermes session. All of its tokens land on the day it was last used.",
    "What Antigravity jobs and Hermes worker jobs used. Their tokens cannot be matched to a job, so they are left out.",
    "Merges outside the Console's own repository. Work there counts once its review is closed.",
)


def _digest(text: str) -> str:
    return hashlib.sha256(" ".join(text.split()).encode("utf-8", "replace")).hexdigest()


# --------------------------------------------------------------------------- sessions and their jobs

def _claude_head(path: Path) -> dict[str, Any]:
    """A Claude Code transcript's session id, start and first prompts (as digests)."""
    session, started, prompts = path.stem, None, []
    for line in islice(_jsonl(path), HEAD_LINES):
        if isinstance(line.get("sessionId"), str):
            session = line["sessionId"]
        started = started if started is not None else runs._epoch(line.get("timestamp"))
        if line.get("type") == "user" and not line.get("isMeta"):
            text, is_tool = message_text(line.get("message"))
            if text.strip() and not is_tool:
                prompts.append(_digest(text))
        if len(prompts) >= HEAD_PROMPTS:
            break
    return {"session": session, "started": started, "prompts": prompts}


def _codex_head(path: Path) -> dict[str, Any]:
    """As `_claude_head`, for a Codex rollout."""
    session, started, prompts = _id_from_filename(path), None, []
    for line in islice(_jsonl(path), HEAD_LINES):
        payload = line.get("payload")
        if not isinstance(payload, dict):
            continue
        started = started if started is not None else runs._epoch(line.get("timestamp"))
        text = ""
        if line.get("type") == "session_meta" and isinstance(payload.get("id"), str):
            session = payload["id"]
        elif line.get("type") == "event_msg" and payload.get("type") == "user_message":
            text = payload.get("message")
        elif line.get("type") == "response_item" and payload.get("type") == "message" and payload.get("role") == "user":
            text = _content_text(payload.get("content"))
        if isinstance(text, str) and text.strip():
            prompts.append(_digest(text))
        if len(prompts) >= HEAD_PROMPTS:
            break
    return {"session": session, "started": started, "prompts": prompts}


def _head_version() -> str | None:
    """As `usage._parser_version`, for the code that reads a transcript's head."""
    package = Path(__file__).resolve().parent
    digest = hashlib.sha256()
    try:
        for part in ("usage_value.py", "sources/claude_code.py", "sources/codex.py", "sources/usage.py", "runs.py", "util.py"):
            digest.update((package / part).read_bytes())
    except OSError:
        return None
    return digest.hexdigest()


# Taken as the code loads: a merge before the first request would stamp what this code read with the next code's version.
HEAD_VERSION = _head_version()


def _head_cache(usage: UsageSource) -> FileParseCache:
    """Keeps the transcripts' heads: on disk beside the usage source's parses, if it keeps those there. A file of its
    own, because one cache holds one result per path."""
    beside = usage._parse_cache.store
    return FileParseCache(
        store=None if beside is None else beside.with_name(f"{beside.stem}-heads{beside.suffix}"),
        version=None if beside is None else HEAD_VERSION,
        max_age_s=(RESULTS_DAYS + 3) * DAY_S,  # the window, its day of slack and some to spare
    )


def _heads(usage: UsageSource, since: float, failed: set[str], cache: FileParseCache) -> Iterator[tuple[str, dict[str, Any]]]:
    # a subagent's usage carries the parent's session id, so only the parent's transcript is read
    claude = [path for path in usage._claude_files(since, failed) if path.parent.name != "subagents"]
    codex = usage._codex_files(since, failed)
    cache.load()
    cache.reserve([*claude, *codex])
    for store, paths, read in (("claude_code", claude, _claude_head), ("codex", codex, _codex_head)):
        for path in paths:
            try:
                with open(path, "rb"):  # a kept head must not stand in for a file that can no longer be read
                    pass
                head = cache.get(path, read, copied=False)  # only read here
            except FileNotFoundError:
                continue  # deleted since it was listed
            except OSError:
                failed.add(store)
                continue
            if head is not None:  # None: deleted since it was opened
                yield store, head
    cache.save()


def _sessions_of_jobs(jobs: list[dict[str, Any]], usage: UsageSource, since: float, failed: set[str],
                      no_prompt: list[str], heads: FileParseCache) -> dict[Session, str]:
    """Session -> the name of the job it ran. `failed` collects the stores with a transcript that could not be read,
    `no_prompt` the jobs whose saved prompt could not be read."""
    asked: dict[tuple[str, str], list[tuple[float, str]]] = defaultdict(list)
    for job in jobs:
        store = STORE_OF_RUNTIME.get(str(job.get("runtime")))
        if not store:
            continue
        task = office._read_regular(Path(job["dir"]) / "task.md", TASK_CAP)
        if task is None or len(task[0]) > TASK_CAP:
            no_prompt.append(str(job["name"]))
            continue
        asked[(store, _digest(task[0].decode("utf-8", "replace")))].append((job["_started"], str(job["name"])))
    found: dict[Session, str] = {}
    for store, head in _heads(usage, since, failed, heads) if asked else ():
        if head["started"] is None:
            continue
        mine = [entry for prompt in head["prompts"] for entry in asked.get((store, prompt), ())
                if entry[0] <= head["started"] + START_SLACK_S]
        if mine:
            found[(store, head["session"])] = max(mine)[1]
    return found


# --------------------------------------------------------------------------- what became of a job

def _no_merges(repo: Path) -> bool:
    """Whether main really has no merge to show. `today.read_merges` gives an empty list for that and for a failed
    reading alike, so an empty one is checked here."""
    try:
        done = subprocess.run(["git", "-C", str(repo), "log", "main", "--merges", "--format=%s", "--"], capture_output=True,
                              text=True, timeout=today.GIT_TIMEOUT_S, check=True, stdin=subprocess.DEVNULL)
    except (OSError, ValueError, subprocess.SubprocessError):
        logger.warning("usage value: the merges cannot be read", exc_info=True)
        return False
    return all(today.INTO_BRANCH_RE.match(subject) for subject in done.stdout.splitlines())


def _outcomes(jobs: list[dict[str, Any]], ledger: list[dict[str, Any]], reviews: dict[str, dict[str, Any]],
              merges: list[tuple[str, float, str]]) -> dict[str, str]:
    """Job name -> RESULT, SENT_BACK, FAILED or WAITING (nobody has said yet)."""
    co = office.company()
    verdicts = co.reviews_by_job(ledger)
    ceo_accepts = {str(e.get("job")) for e in ledger
                   if e.get("event") == "reviewed" and e.get("verdict") == "accept" and e.get("by") == co.CEO}
    newest: dict[str, int] = {}
    builders: dict[str, set[str]] = defaultdict(set)  # folder -> the base names of the jobs that changed it
    for job in jobs:
        base, round_ = today._generation(str(job["name"]))
        if not job.get("error"):  # a round that failed to launch sent nothing back (office._restarted's rule)
            newest[base] = max(round_, newest.get(base, 0))
        if job.get("mode") != "ask":
            builders[str(job.get("cwd"))].add(base)

    def judge(job: dict[str, Any]) -> str:
        name = str(job["name"])
        base, round_ = today._generation(name)
        said, last = verdicts.get(name, []), reviews.get(name)
        if any(word != "accept" for word in said) or newest.get(base, 0) > round_:
            return SENT_BACK
        if name in ceo_accepts or (said and last is not None and co.review_stage(last) == co.CLOSED):
            return RESULT
        if job.get("mode") != "ask" and len(builders[str(job.get("cwd"))]) == 1 and today.merged_into_main(job, merges):
            return RESULT
        return FAILED if job.get("exit") not in (None, 0) else WAITING

    return {str(job["name"]): judge(job) for job in jobs}


# --------------------------------------------------------------------------- the figures

def _change(tokens: int, before: int) -> float | None:
    """Percent against the week before; None when that week had none."""
    return round(100.0 * (tokens - before) / before, 1) if before else None


class _Weeks:
    """Tokens, and the distinct sessions or jobs behind them, this week and the week before."""

    def __init__(self) -> None:
        self.tokens = [0, 0]
        self.behind: tuple[set[Any], set[Any]] = (set(), set())

    def add(self, week: int, tokens: int, what: Any) -> None:
        self.tokens[week] += tokens
        self.behind[week].add(what)

    def row(self, what: str) -> dict[str, Any]:
        now, before = self.tokens
        return {"tokens": now, "tokens_before": before, "change_pct": _change(now, before),
                what: len(self.behind[0]), f"{what}_before": len(self.behind[1])}


def _incomplete(row: dict[str, Any]) -> dict[str, Any]:
    """A `_Weeks.row` summed without a store: a 0 is not known to be one, and the weeks cannot be compared."""
    return {key: None if key == "change_pct" or figure == 0 else figure for key, figure in row.items()}


def _value(names: Iterable[str], outcomes: dict[str, str], spent: dict[str, int]) -> dict[str, Any]:
    """The value figure of some judged jobs. `_rank` fills in `rank`."""
    names = list(names)
    results = sum(outcomes[name] == RESULT for name in names)
    return {"jobs": len(names), "results": results,
            "tokens_per_result": round(sum(spent[name] for name in names) / results) if results else None, "rank": None}


def _rank(rows: list[dict[str, Any]]) -> None:
    """Fewest tokens per result first, no result last; equal rows share a rank."""
    ranked = [row["value"] for row in rows if row["value"] and row["value"]["jobs"] >= MIN_JOBS]
    if len(ranked) < 2:
        return
    cost = [v["tokens_per_result"] if v["tokens_per_result"] is not None else float("inf") for v in ranked]
    for value, own in zip(ranked, cost):
        value["rank"] = 1 + sum(other < own for other in cost)


def _read_jobs(settings: Settings, since: float, now: float) -> tuple[list[dict[str, Any]] | None, int]:
    """(the launched jobs started in the window, each with its start in `_started`; how many folders were unreadable).
    The jobs are None when the job folder itself cannot be read."""
    root = settings.dispatch_dir
    if runs.dispatch_never_used(root, settings.company_dir):
        return [], 0
    try:
        next(root.iterdir(), None)
    except OSError:
        logger.warning("usage value: the job folder cannot be read", exc_info=True)
        return None, 0
    jobs = []
    for job in office.company().list_jobs(root):
        started = runs._epoch(job.get("started_at"))
        # no address: the job never started
        if board_jobs._is_job(job) and job.get("address") and started is not None and since <= started <= now:
            jobs.append({**job, "_started": started})
    return jobs, len(board_jobs._unreadable_jobs(root))


def _count(number: int, one: str, many: str) -> str:
    return f"1 {one}" if number == 1 else f"{number} {many}"


def build_value(settings: Settings, usage: UsageSource, repo: Path, heads: FileParseCache | None = None) -> dict[str, Any]:
    """The value document. `usage` gives the token records and the clock, `repo` is the Console's git checkout, and
    `heads` keeps the transcripts' heads from one call to the next."""
    now = usage._now()
    since = now - RESULTS_DAYS * DAY_S
    co = office.company()
    unread: list[str] = []
    notes: list[str] = []

    stores = {name: found for name, found in usage.stores().items() if name != "antigravity"}  # it records no tokens
    failed: set[str] = set()
    records: list[Record] | None = [r for r in usage._records(since, failed) if since <= r.ts <= now]
    no_stores = not any(stores.values())
    if no_stores or (failed and not records):
        records = None  # nothing was read, which is not the same as nothing used

    jobs, damaged = _read_jobs(settings, since, now)
    # before `failed` is looked at again: matching reads the transcripts too, and can add a store to it
    no_prompt: list[str] = []
    owner: dict[Session, str] = {}
    if jobs and records:
        owner = _sessions_of_jobs(jobs, usage, since, failed, no_prompt, _head_cache(usage) if heads is None else heads)
    if no_stores:
        unread.append("tokens")
    unread.extend(name for name in TOKEN_STORES if name in failed)
    jobs_incomplete = bool(failed & set(STORE_OF_RUNTIME.values()))
    if jobs is None:
        unread.append("jobs")
    if damaged:
        notes.append(f"{_count(damaged, 'job record', 'job records')} could not be read and {'is' if damaged == 1 else 'are'} left out.")
    if no_prompt:
        lost = _count(len(no_prompt), "job's saved prompt", "jobs' saved prompts")
        notes.append(f"{lost} could not be read, so {'its' if len(no_prompt) == 1 else 'their'} tokens are not matched.")
    problems: list[str] = []
    reviews = board_jobs._reviews(co, settings.company_dir, problems)
    if reviews is None:
        unread.append("reviews")
    elif problems:
        notes.append("Some reviews could not be read, so a send-back may be missing.")

    employee = {str(job["name"]): str(job["employee"]) for job in jobs or [] if job.get("employee")}
    total = _Weeks()
    models: dict[str, _Weeks] = defaultdict(_Weeks)
    people: dict[str, _Weeks] = defaultdict(_Weeks)
    spent: dict[str, int] = defaultdict(int)
    by_job_model: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    for record in records or []:
        tokens, session = record.tokens_total, (record.store, record.session)
        name = owner.get(session)
        if name is not None:
            spent[name] += tokens
            by_job_model[name][record.model] += tokens
        week = int((now - record.ts) // (WEEK_DAYS * DAY_S))
        if week > 1:
            continue
        total.add(week, tokens, session)
        models[record.model].add(week, tokens, session)
        if name in employee:
            people[employee[name]].add(week, tokens, name)

    outcomes: dict[str, str] | None = None
    judged: list[str] = []
    if jobs is not None and reviews is not None:
        merges = today.read_merges(repo) if jobs else []
        if jobs and not merges and not _no_merges(repo):
            unread.append("merges")
        outcomes = _outcomes(jobs, co.read_ledger(settings.company_dir), reviews, merges)
        builds = [str(job["name"]) for job in jobs if job.get("mode") in BUILD_MODES]
        known = [name for name in builds if outcomes[name] != WAITING]
        judged = [name for name in known if spent.get(name)]
    main_model = {name: max(used, key=lambda m: (used[m], m)) for name, used in by_job_model.items()}

    def value_of(key: str, of: dict[str, str]) -> dict[str, Any] | None:
        return None if outcomes is None else _value((n for n in judged if of.get(n) == key), outcomes, spent)

    def table(rows: dict[str, _Weeks], of: dict[str, str], what: str, label: str, partial: bool) -> list[dict[str, Any]]:
        keys = set(rows) | {of[name] for name in judged if name in of}
        sums = {key: (rows.get(key) or _Weeks()).row(what) for key in keys}
        found = [{label: key, **(_incomplete(sums[key]) if partial else sums[key]), "value": value_of(key, of)} for key in keys]
        if not jobs_incomplete:
            _rank(found)
        return sorted(found, key=lambda row: (-(row["tokens"] or 0), -(row["tokens_before"] or 0), row[label]))

    by_model = by_person = None
    counts: dict[str, Any] | None = None
    if records is not None:
        by_model = table(models, main_model, "sessions", "model", bool(failed))
        if jobs is not None:
            names = board_jobs._names(co, settings.company_dir)
            by_person = [{**row, "name": names.get(row["slug"], row["slug"])} for row in table(people, employee, "jobs", "slug", jobs_incomplete)]
    if outcomes is not None:
        words = list(outcomes.values())
        counts = {word: words.count(word) for word in (RESULT, SENT_BACK, FAILED, WAITING)}
        counts["without_tokens"] = len(known) - len(judged)
        # the jobs the value figures rest on
        counts["counted"] = None if records is None or jobs_incomplete else {
            word: sum(outcomes[name] == word for name in judged) for word in (RESULT, SENT_BACK, FAILED)}
        waiting = len(builds) - len(known)
        if waiting:
            notes.append(f"{_count(waiting, 'build job has', 'build jobs have')} no outcome yet, so no value figure includes "
                         f"{'it' if waiting == 1 else 'them'}.")
        if records is not None and counts["without_tokens"] and not jobs_incomplete:  # else the unread store may be why
            notes.append(f"{_count(counts['without_tokens'], 'finished build job has', 'finished build jobs have')} no token record that could be "
                         f"matched, so no value figure includes {'it' if counts['without_tokens'] == 1 else 'them'}.")

    tokens, before = total.tokens
    with_person = sum(weeks.tokens[0] for weeks in people.values())
    without_person = None if records is None or jobs is None else tokens - with_person
    return {
        "generated_at": util.epoch_to_iso(now),
        "week_days": WEEK_DAYS,
        "results_days": RESULTS_DAYS,
        "min_jobs": MIN_JOBS,
        "stores": stores,
        "unread": unread,
        "tokens": None if records is None or (failed and not tokens) else tokens,
        "tokens_before": None if records is None or (failed and not before) else before,
        "change_pct": None if failed else _change(tokens, before),
        "tokens_without_person": None if failed and not without_person else without_person,
        "by_model": by_model,
        "by_person": by_person,
        "outcomes": counts,
        "cannot_tell": [*notes, *CANNOT_TELL],
    }


def router(settings: Settings, usage: UsageSource, repo: Path) -> APIRouter:
    """GET /api/usage/value, read at most once every CACHE_TTL_S."""
    api = APIRouter()
    cache = TTLCache(ttl=CACHE_TTL_S)
    kept: list[FileParseCache] = []  # one for the service's life, made by the first request: making the app reads no source

    def build() -> dict[str, Any]:
        if not kept:
            kept.append(_head_cache(usage))
        return build_value(settings, usage, repo, kept[0])

    @api.get("/api/usage/value")
    def usage_value_view() -> dict[str, Any]:
        return cache.get_or_compute("value", build)

    return api
