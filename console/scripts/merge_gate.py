#!/usr/bin/env python3
"""Merge a reviewed branch into local main, only after its merged result passed the checks (Heartbeat Next Phase 4).

  merge_gate.py <branch> [--dry-run] [--routine] [--json]

--routine, for documents only, is the only way it may be used without a person: see routine_doubts and
docs/MERGE_GATE.md.

It runs only from the main checkout's scripts/, so that main's rules decide and not a branch's, and it prints the
ledger it reads. In order, and any failure stops there with main untouched:
  1. lock: one merge (or worktree sweep) at a time, <main>/.git/merge-gate.lock; a second run is turned away;
  2. the main checkout is on `main`, with no merge in progress and nothing changed or untracked but docs/TODO.md,
     and the repository has no `git replace` ref and no grafts file;
  3. a recorded accept in company.py's ledger of this very commit, from someone other than the builder who has a
     review job of their own for it (see find_review);
  4. the branch is merged (--no-ff) into a temporary detached worktree of main;
  5. there, one after another, in sandbox_checks.py's bwrap with that worktree read-only: backend pytest, frontend
     vitest, tsc -b, vite build (the last two are the frontend build, started from node_modules, never through npm
     run). The build can write only to a folder of its own, and alone gets VITE_THEME_NAMES from main's
     frontend/.env.local; any other VITE_ name there is refused;
  6. main, the branch and the accept are looked at again; then the dist built in the sandbox is kept in
     <main>/.git/merge-gate-dist/<merge commit>, so that nobody has to build again outside it, and main is
     fast-forwarded to the very merge commit that was tested. It is never re-merged, and never pushed. A build
     with no index.html is not merged.

--dry-run does 1 to 5 and stops: main does not move. --json prints one object: ok, exit, reason, error, notice,
merged, dry_run, routine, branch, main, ledger, main_sha, branch_sha, merge_sha, dist, review, notes, checks[].
`notice` is one sentence to pass on to a person: why nothing was merged, or where the kept dist is (null: neither).
`merged` says whether main moved, even when the exit code is not 0.

Exit codes: 0 merged (or, with --dry-run, would merge) · 1 a check failed or the merge conflicts · 4 another merge
is running, or main or the branch moved · 5 refused (dirty main, no accept, unreadable ledger, not run from main's
scripts/, no sandbox, too little free memory) · 64 usage.
HEARTBEAT_CONSOLE_MAIN names the main checkout (default: the main worktree of the repo holding this script).
The ledger and job folders are company.py's ($HEARTBEAT_COMPANY_DIR, $HEARTBEAT_DISPATCH_DIR). Stdlib only.
"""

from __future__ import annotations

import argparse
import contextlib
import fcntl
import importlib.util
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
from pathlib import Path
from types import ModuleType
from typing import Any, Callable, Iterator, TextIO

SCRIPTS = Path(__file__).resolve().parent
MAIN_BRANCH = "main"
MAY_BE_DIRTY = "docs/TODO.md"
LOCK_NAME = "merge-gate.lock"
DIST_STORE = "merge-gate-dist"  # under <main>/.git
NOBODY = ("", "cli", "unknown")  # a verdict that names no person
CEO = "ceo"
STAGES = ("awaiting_lead", "awaiting_avery", "sent_back", "escalated", "closed")  # as company.py names them
NEW_JOB = "the way forward is a new job in this worktree, reviewed as usual"
VERDICT_LINE = re.compile(r"^REVIEW-VERDICT: (accept|rework) (\S+) ([0-9a-f]{40,64})$")
# One assignment in a .env file, in dotenv's pattern. The installed vite reads these files with Node's util.parseEnv,
# not dotenv; only the plain one-line values that vite_settings accepts are meant to read the same in both.
ENV_LINE = re.compile(
    r"""^\s*(?:export\s+)?([\w.-]+)(?:\s*=\s*?|:\s+?)"""
    r"""(\s*'(?:\\'|[^'])*'|\s*"(?:\\"|[^"])*"|\s*`(?:\\`|[^`])*`|[^#\r\n]+)?\s*(?:#.*)?$""",
    re.MULTILINE | re.ASCII)
REMOVE_TIMEOUT = 600  # removing a large folder takes longer than other git calls
VITE_PASSED = ("VITE_THEME_NAMES",)  # the only settings of main's .env.local that the build is given
DEPENDENCY_FILES = ("backend/uv.lock", "backend/pyproject.toml", "frontend/package.json", "frontend/package-lock.json")

EXIT_OK, EXIT_FAILED, EXIT_CONFLICT, EXIT_REFUSED, EXIT_USAGE = 0, 1, 4, 5, 64
REASONS = {EXIT_FAILED: "failed", EXIT_CONFLICT: "conflict", EXIT_REFUSED: "refused", EXIT_USAGE: "usage"}


def _sibling(name: str) -> ModuleType:
    """A script beside this one, as a module: the code that runs is the code that lives with the gate, never
    the branch's."""
    key = f"merge_gate_{name}"
    spec = importlib.util.spec_from_file_location(key, SCRIPTS / f"{name}.py")
    assert spec is not None and spec.loader is not None, name
    module = importlib.util.module_from_spec(spec)
    sys.modules[key] = module  # dataclasses look their module up while it loads
    spec.loader.exec_module(module)
    return module


company = _sibling("company")
sandbox = _sibling("sandbox_checks")


class Stop(Exception):
    """Ends the run with an exit code and a plain message."""

    def __init__(self, code: int, message: str) -> None:
        super().__init__(message)
        self.code, self.message = code, message


def refuse(message: str) -> Stop:
    return Stop(EXIT_REFUSED, message)


# --------------------------------------------------------------------------- git

def git_env() -> dict[str, str]:
    """The operator's environment without anything that would point git at another repository, and with
    `git replace` off: it would show other files under the reviewed commit's id."""
    drop = ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR", "GIT_OBJECT_DIRECTORY", "GIT_NAMESPACE")
    return {**{k: v for k, v in os.environ.items() if k not in drop}, "GIT_NO_REPLACE_OBJECTS": "1"}


def git_run(cwd: Path, *args: str, timeout: float = 120) -> subprocess.CompletedProcess[str]:
    """git with hooks and the fsmonitor hook off. showUntrackedFiles is set, so that no local setting makes
    `worktree remove` take a folder with untracked files in it."""
    return subprocess.run(["git", "-c", "core.hooksPath=/dev/null", "-c", "core.fsmonitor=false",
                           "-c", "status.showUntrackedFiles=normal", *args], cwd=cwd,
                          env=git_env(), stdin=subprocess.DEVNULL, capture_output=True, text=True,
                          errors="surrogateescape", timeout=timeout)


def git(cwd: Path, *args: str) -> str:
    done = git_run(cwd, *args)
    if done.returncode != 0:
        said = company.trust.hidden_said((done.stderr or done.stdout).strip())  # an address can hold a password
        raise Stop(EXIT_FAILED, f"git {args[0]} failed in {cwd}: {said[-400:]}")
    return done.stdout


def main_checkout() -> Path:
    named = os.environ.get("HEARTBEAT_CONSOLE_MAIN")
    if named:
        main = Path(named).resolve()
    else:  # the first entry of `git worktree list` is the main worktree, from whichever worktree this runs
        listed = git_run(SCRIPTS, "worktree", "list", "--porcelain")
        first = listed.stdout.split("\n", 1)[0]
        if listed.returncode != 0 or not first.startswith("worktree "):
            raise refuse(f"{SCRIPTS} is not in a git repository; name the main checkout in HEARTBEAT_CONSOLE_MAIN")
        main = Path(first.removeprefix("worktree ")).resolve()
    if not (main / ".git").is_dir():
        raise refuse(f"{main} is not a main checkout (no .git folder)")
    return main


def worktrees(main: Path) -> list[dict[str, str]]:
    """`git worktree list --porcelain -z`, one dict per worktree, the main one first."""
    entries: list[dict[str, str]] = [{}]
    for field in git(main, "worktree", "list", "--porcelain", "-z").split("\0"):
        if field:
            key, _, value = field.partition(" ")
            entries[-1][key] = value
        elif entries[-1]:
            entries.append({})
    return [e for e in entries if e]


def changed_paths(repo: Path) -> list[str]:
    """Every staged, changed or untracked path (both names of a rename)."""
    fields = iter(git(repo, "status", "--porcelain", "-z", "--untracked-files=all").split("\0"))
    paths: list[str] = []
    for field in fields:
        if not field:
            continue
        paths.append(field[3:])
        if field[0] in "RC" or field[1] in "RC":
            paths.append(next(fields, ""))
    return paths


@contextlib.contextmanager
def merge_lock(main: Path) -> Iterator[None]:
    """One at a time. The kernel drops the lock with the process, so a crashed run leaves nothing to clear."""
    with open(main / ".git" / LOCK_NAME, "a", encoding="utf-8") as fh:
        try:
            fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise Stop(EXIT_CONFLICT, "another merge or sweep is running; try again when it is done") from None
        try:
            yield
        finally:
            fcntl.flock(fh, fcntl.LOCK_UN)


# --------------------------------------------------------------------------- the recorded accept

def inside(path: Any, folder: Path) -> bool:
    if not isinstance(path, str) or not path:
        return False
    return Path(path).resolve().is_relative_to(folder)


def _places_job(event: dict[str, Any]) -> bool:
    """company.places_job, for a company.py from before it: a CEO accept without a stage is only recorded."""
    return not (event.get("by") == CEO and event.get("verdict") == "accept" and event.get("stage") not in STAGES)


def _review_stage(event: dict[str, Any]) -> str:
    """company.review_stage, likewise: a row without a stage closed its job."""
    stage = event.get("stage")
    return stage if stage in STAGES else "closed"


def ledger_path() -> Path:
    return company.company_dir() / "ledger.jsonl"


def read_ledger() -> list[dict[str, Any]]:
    """Every row of the ledger, or Stop. company.read_ledger skips a line it cannot read, which could be the
    rework that cancels an accept; the gate refuses instead."""
    path = ledger_path()
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return []
    except (OSError, UnicodeDecodeError) as exc:
        raise refuse(f"cannot read the ledger {path}: {exc}") from None
    rows = []
    for number, line in enumerate(text.split("\n"), 1):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except (ValueError, RecursionError):  # RecursionError: nested too deep
            row = None
        if not isinstance(row, dict):
            raise refuse(f"cannot read line {number} of the ledger {path}")
        rows.append(row)
    return rows


def _by(event: dict[str, Any]) -> str:
    return event["by"] if isinstance(event.get("by"), str) else ""


def _may_review(by: str, reviewers: set[str | None] | None) -> bool:
    """A named person, not the CEO; where there is a review chain, one of the job's reviewers."""
    return by not in (*NOBODY, CEO) and (reviewers is None or by in reviewers)


def check_job_records() -> None:
    """company.list_jobs skips a job it cannot read, a linked folder and one whose meta.json names another, any of which
    could be the newest one on the branch; the gate refuses."""
    root = company.dispatch_dir()
    try:
        folders = sorted(p for p in root.iterdir() if p.is_dir())
    except FileNotFoundError:
        return
    except OSError as exc:
        raise refuse(f"cannot read the job records in {root}: {exc}") from None
    for folder in folders:
        try:
            meta = json.loads(company.read_text(folder / "meta.json"))
        except FileNotFoundError:
            if not (folder / "exit").exists() and not (folder / "report.md").exists():
                continue  # a job that is only being set up
            meta = None
        except (OSError, ValueError):
            meta = None
        if not isinstance(meta, dict) or not meta.get("name"):
            raise refuse(f"job {folder.name} has a missing or damaged meta.json ({folder}): it cannot be judged")
        if folder.is_symlink() or meta["name"] != folder.name:
            raise refuse(f"job {folder.name} is a link, or its meta.json names another job ({folder}): it cannot be judged")


def report_says(text: str, branch: str, commit: str) -> str | None:
    """What one report says about this commit: "accept", "rework", or None when it does not speak of it.

    An accept counts only when the report's first line starts with MERGE and does not say AFTER FIX, and the
    report holds exactly one REVIEW-VERDICT, at the start of a line outside any code block. Any other report that
    holds the keyword and this commit id, in full or its first 7 characters or more, is a no, however it is written
    (bold, backticks, quoted), so that a badly formed refusal never leaves an older accept standing."""
    if "REVIEW-VERDICT" not in text.upper() or not re.search(f"(?<![0-9a-f]){commit[:7]}", text.lower()):
        return None
    lines = text.splitlines()
    plain, fence = [], ""  # the lines outside fenced code blocks
    for line in lines:
        mark = re.match(r"\s*(`{3,}|~{3,})", line)
        if fence:
            if mark and mark[1].startswith(fence) and not line.strip().strip(fence[0]):
                fence = ""
        elif mark:
            fence = mark[1]
        else:
            plain.append(line)
    said = [m for m in (VERDICT_LINE.match(line.rstrip()) for line in plain) if m]
    first = next((line for line in lines if line.strip()), "").strip().lstrip("#*_ ")
    merge = re.match(r"MERGE\b", first) is not None and "AFTER FIX" not in first.upper()
    if (merge and text.count("REVIEW-VERDICT") == 1 and len(said) == 1
            and said[0].groups() == ("accept", branch, commit)):
        return "accept"
    return "rework"


def job_report(job: dict[str, Any], errors: str = "strict") -> str | None:
    """The report of a job (codex: its last message, as dispatch.py reads it), or None when it wrote none. Raises
    OSError or UnicodeDecodeError when there is one that cannot be read."""
    folder = Path(str(job.get("dir")))
    last = folder / "last.md"
    if job.get("runtime") == "codex" and last.is_file():
        text = last.read_text(encoding="utf-8", errors=errors)
        if text.strip():
            return text
    try:
        return (folder / "report.md").read_text(encoding="utf-8", errors=errors)
    except FileNotFoundError:
        return None


def _undated(job: dict[str, Any]) -> bool:
    return company.parse_iso(job.get("started_at")) is None


def _no_place(job: dict[str, Any], commit: str) -> Stop:
    return refuse(f"review job {job.get('name')} speaks of commit {commit[:9]} and has no readable start time: its place "
                  "among the reviews cannot be told")


def check_review_times(branch: str, commit: str, jobs: list[dict[str, Any]]) -> None:
    """Refuses when a read-only staff job that speaks of this commit, whoever ran it and however it ended, has no
    readable start time: an accept could hide a later no, or a no an accept, and no sort order can tell."""
    for job in jobs:
        if not job.get("employee") or job.get("mode") != "ask" or not _undated(job):
            continue
        try:
            text = job_report(job, errors="replace")  # a stray byte must not hide what it says
        except OSError as exc:
            raise refuse(f"review job {job.get('name')} has no readable start time, and its report cannot be read "
                         f"({type(exc).__name__}): it may speak of this commit") from None
        if report_says(text or "", branch, commit):
            raise _no_place(job, commit)


def newest_word(reviewer: str, branch: str, commit: str, jobs: list[dict[str, Any]]) -> tuple[str, str] | None:
    """(what, job name) of the reviewer's newest read-only (`ask`) job that exited 0 and speaks of this commit. One
    with no readable start time refuses: it is not known to be older or newer than the others."""
    found: tuple[str, str] | None = None
    for job in jobs:  # oldest first
        if job.get("employee") != reviewer or job.get("mode") != "ask" or job.get("exit") != 0:
            continue
        try:
            text = job_report(job)
        except (OSError, UnicodeDecodeError):
            continue
        said = report_says(text or "", branch, commit)
        if said:
            if _undated(job):
                raise _no_place(job, commit)
            found = (said, str(job.get("name")))
    return found


def review_job(reviewer: str, branch: str, commit: str, jobs: list[dict[str, Any]]) -> str | None:
    """The reviewer's own job that accepted this commit of this branch, or None.

    A read-only (`ask`) staff job of theirs that exited 0, whose report accepts it (`report_says`: MERGE first,
    and one line `REVIEW-VERDICT: accept <branch> <full commit id>`). Their newest report on the commit counts."""
    found = newest_word(reviewer, branch, commit, jobs)
    return found[1] if found and found[0] == "accept" else None


def standing_noes(branch: str, commit: str, jobs: list[dict[str, Any]]) -> list[tuple[str, str]]:
    """(reviewer, job name) for everyone whose newest report on this commit is a no, whether or not the ledger has
    it. Every read-only staff job counts, whoever ran it. A job that did not exit 0 can say no but cannot take one
    back. A report that is there but cannot be opened refuses."""
    newest: dict[str, tuple[str, str]] = {}
    for job in jobs:  # oldest first
        who = job.get("employee")
        if not who or job.get("mode") != "ask":
            continue
        try:
            text = job_report(job, errors="replace")  # a stray byte must not hide a no
        except OSError as exc:
            raise refuse(f"--routine: cannot read the report of job {job.get('name')}: {type(exc).__name__}") from None
        said = report_says(text or "", branch, commit)
        if said == "rework" or (said and job.get("exit") == 0):
            newest[str(who)] = (said, str(job.get("name")))
    return sorted((who, name) for who, (said, name) in newest.items() if said == "rework")


def running_reviews(commit: str) -> list[tuple[str, str]]:
    """(reviewer, job name) of every unfinished read-only staff job whose task.md names this commit, in full or its
    first 7 characters or more: its no may still be coming. A task.md that cannot be read refuses. A folder with no
    job record yet (dispatch.py writes task.md first) is refused when its task names the commit."""
    root = company.dispatch_dir()
    try:
        folders = sorted(p for p in root.iterdir() if p.is_dir())
    except FileNotFoundError:
        return []
    except OSError as exc:
        raise refuse(f"--routine: cannot read the job records in {root}: {exc}") from None
    # listed after the folders, so that a record written in between still finds its folder here, with or without it
    records = {str(job["dir"]): job for job in company.list_jobs()}
    found = []
    for folder in folders:
        job = records.get(str(folder))
        if job is not None and not (job.get("employee") and job.get("mode") == "ask" and company.running(job)):
            continue
        try:
            task = (folder / "task.md").read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            if job is None and isinstance(exc, FileNotFoundError):
                continue  # no record and no task: nothing here names a commit
            raise refuse(f"--routine: cannot read the task of job {folder.name} ({type(exc).__name__}), which may be "
                         "a review of this commit that is still running") from None
        if not re.search(f"(?<![0-9a-f]){commit[:7]}", task.lower()):
            continue
        if job is None:
            raise refuse(f"--routine: the task of job {folder.name} names this commit and the job has no record yet; "
                         "a person decides")
        found.append((str(job["employee"]), str(job["name"])))
    return found


def find_review(branch: str, worktree: Path | None, committed_at: int, tip: str | None = None,
                routine: bool = False, ahead: frozenset[str] = frozenset()) -> dict[str, Any]:
    """The accept that covers this branch, or Stop (refused).

    With `tip` (the gate; the sweep passes none) the accept must record this branch and that commit, and be backed
    by the reviewer's own job (`review_job`). `routine` asks for such a job behind every job on the branch, takes
    no one's word without one, and refuses anything that was ever escalated, any commit that a review still running
    names (`running_reviews`), and any commit on which someone's newest report is a no (`standing_noes`).

    The branch's jobs are the staff jobs that could write (mode not `ask`) and ran in the worktree that has the
    branch checked out; with no worktree there are none, and a job's name ties it to nothing. Jobs that a verdict
    or the job record ties to the branch by name are read too, wherever they ran, as are jobs whose recorded commit
    is in `ahead` (the branch's commits not in main), so a new branch name keeps the history. A job tied by its
    start `commit` alone counts only if `committed_at` is not before its start: a job stacked on the branch's tip is
    not this branch's until the branch moves. The latest must be
    accepted: the last verdict that set its stage (company.places_job: a CEO accept without a stage sets
    none) is an accept by a named person who is not its builder, not sent back or escalated, and recorded no
    earlier than the branch's newest commit. Where company.py has the review chain (`reviewer_for`), only the
    job's reviewer, the Chief of Staff or the CEO counts. A CEO accept counts only when it closed an escalated
    job and the row just before it is a reviewer's accept that escalated it, no earlier than the newest commit.

    Every other job on the branch is read too: none may still be escalated, whoever accepted may have built none
    of them, and each one that was sent back (rework or override) or has no verdict needs a later accept from
    someone who may review it. A send-back by the CEO or the Chief of Staff needs the Chief of Staff's accept, or
    that of a later job with the branch moved on. An accept answers for a job other than its own only if it records
    this branch or a commit in `ahead`: a fix accepted on a stacked branch is not on this one. With `routine` no accept counts as senior, so it takes the later
    job and the new commit; and a send-back that records no commit is refused. A job with no readable start time is
    refused, as it cannot be put in order; with `tip`, so is a review job that speaks of this commit
    (`check_review_times`). `--by` is recorded as given: this is a record, not a login.
    """
    if worktree is None:
        raise refuse(f"no recorded accept: {branch} is not checked out in a worktree, so no job can be tied to it")
    check_job_records()
    every_job = company.list_jobs()
    staff = [j for j in every_job if j.get("employee") and j.get("mode") != "ask"]
    if not any(inside(j.get("cwd"), worktree) for j in staff):
        raise refuse(f"no recorded accept: no staff job built {branch} (no job ran in its worktree)")
    ledger = read_ledger()
    named = {str(e.get("job")) for e in ledger if e.get("event") == "reviewed" and e.get("branch") == branch}
    named |= {str(e.get("job")) for e in ledger if e.get("event") == "reviewed" and str(e.get("commit")) in ahead}

    def started_on_it(j: dict[str, Any]) -> bool:
        """Tied by the start commit. A start time that cannot be read stays in, and is refused below."""
        started = company.parse_iso(j.get("started_at"))
        return str(j.get("commit")) in ahead and (started is None or committed_at >= started)

    jobs = [j for j in staff
            if inside(j.get("cwd"), worktree) or str(j.get("name")) in named or j.get("branch") == branch
            or str(j.get("end_commit")) in ahead or started_on_it(j)]
    for j in jobs:
        if company.parse_iso(j.get("started_at")) is None:
            raise refuse(f"job {j.get('name')} has no readable start time: its place among the jobs cannot be told")
    names = [str(j.get("name")) for j in jobs]
    slugs = [str(j["employee"]) for j in jobs]
    name, builder = names[-1], slugs[-1]
    try:
        org = company.load_org()
    except company.Problem as exc:
        raise refuse(f"cannot read the company's records: {exc.message}") from None
    places = getattr(company, "places_job", _places_job)
    stage_of = getattr(company, "review_stage", _review_stage)
    reviewer_for = getattr(company, "reviewer_for", None)

    def reviewers_of(slug: str) -> set[str | None] | None:
        if reviewer_for is None:  # no review chain: any named person but a builder
            return None
        if org is None:
            raise refuse("no org.json: cannot tell who may review")
        return {company.chief_slug(org), reviewer_for(org, slug)}

    rows_of = {n: [e for e in ledger if e.get("event") == "reviewed" and e.get("job") == n
                   and e.get("verdict") in company.VERDICTS] for n in names}
    for n, rows in rows_of.items():
        for e in rows:
            if e["verdict"] == "accept" and "stage" in e and e["stage"] not in getattr(company, "STAGES", STAGES):
                raise refuse(f"an accept on {n} has an unknown stage ({e['stage']!r}): it cannot be trusted")
    placed_of = {n: [e for e in rows if places(e)] for n, rows in rows_of.items()}

    # the latest job
    placed = placed_of[name]
    if not placed:
        only_ceo = "; the CEO's accept alone is not a review" if rows_of[name] else ""
        raise refuse(f"no recorded accept: {builder}'s job {name} has no verdict{only_ceo}")
    last = placed[-1]
    by = _by(last)
    if last["verdict"] != "accept":
        raise refuse(f"no recorded accept: the last verdict on {name} is {last['verdict']}; {NEW_JOB}")
    if by in NOBODY:
        raise refuse(f"the accept on {name} names no reviewer (by {by or 'nobody'}); review it again with --by")
    if by == builder:
        raise refuse(f"nobody accepts their own work: {name} was built and accepted by {builder}")
    if stage_of(last) in ("escalated", "sent_back"):
        raise refuse(f"{name} is {stage_of(last).replace('_', ' ')}: it cannot be merged")
    reviewers = reviewers_of(builder)
    if reviewers is not None and by not in {CEO, *reviewers}:
        allowed = ", ".join(sorted(a for a in {CEO, *reviewers} if a))
        raise refuse(f"{by} may not accept {name}: only {allowed}")
    review = last  # the row that says a reviewer accepted the work
    if by == CEO:  # his click is not review: it only closes what a reviewer accepted and escalated
        before = placed[-2] if len(placed) > 1 else None
        if before is None or _by(before) == builder or not _may_review(_by(before), reviewers):
            raise refuse(f"the CEO's accept does not clear {name}: no reviewer other than {builder} had looked at it")
        if stage_of(before) != "escalated" or stage_of(last) != "closed":
            raise refuse(f"the CEO's accept does not clear {name}: it was not escalated")
        if before["verdict"] != "accept":
            raise refuse(f"the CEO's accept does not clear {name}: {_by(before)} did not accept it (the verdict was "
                         f"{before['verdict']}); {NEW_JOB}")
        looked_at = company.parse_iso(before.get("at"))
        if looked_at is None or committed_at > looked_at:
            raise refuse(f"{branch} has commits newer than the review of {name}: review it again")
        review = before
    accepted_at = company.parse_iso(last.get("at"))
    if accepted_at is None or committed_at > accepted_at:
        raise refuse(f"{branch} has commits newer than the accept of {name}: review it again")

    # the accept is of this commit, and its reviewer has the job to show for it
    chief = company.chief_slug(org) if org is not None else None
    reviewed_in: str | None = None
    if tip is not None:
        if not review.get("commit"):
            raise refuse(f"the accept of {name} records no commit: record it again with company.py review")
        if review.get("branch") != branch or review["commit"] != tip:
            raise refuse(f"{branch} is at {tip}, but the reviewed commit of {name} is {review['commit']} on "
                         f"{review.get('branch')}: review it again")
        check_review_times(branch, tip, every_job)
        cancelled = ""  # names the job that took an accept back
        for row in reversed(placed[:placed.index(review) + 1]):  # the run of accepts that ends in this one
            if row["verdict"] != "accept" or stage_of(row) == "sent_back":
                break
            if _may_review(_by(row), reviewers):
                reviewed_in = review_job(_by(row), branch, tip, every_job)
                if reviewed_in:
                    break
                word = newest_word(_by(row), branch, tip, every_job)
                if word and not cancelled:
                    cancelled = (f"; job {word[1]} is {_by(row)}'s newest report on this commit and counts as a no, "
                                 "which cancels any earlier accept")
        if not reviewed_in:
            raise refuse(f"no review job backs the accept of {name} by {_by(review)}: the reviewer's own read-only "
                         f"job must end in `REVIEW-VERDICT: accept {branch} {tip}`{cancelled}")
        # before the reports are read: a job that finishes in between then has its whole report read below
        unfinished = running_reviews(tip) if routine else []
        if unfinished:
            listed = ", ".join(f"{who} (job {job})" for who, job in unfinished)
            raise refuse(f"--routine: a review of this commit is still running: {listed}; run the gate again when it "
                         "is done")
        noes = standing_noes(branch, tip, every_job) if routine else []
        if noes:
            listed = ", ".join(f"{who} (job {job})" for who, job in noes)
            raise refuse(f"--routine: the newest report on this commit is a no from {listed}; a person decides")

    # every job on the branch
    accepter = _by(review)
    for n, slug in zip(names, slugs):
        if slug == accepter:
            raise refuse(f"nobody accepts their own work: {accepter} accepted {name} and built {n} on {branch}")
        if placed_of[n] and stage_of(placed_of[n][-1]) == "escalated":
            raise refuse(f"{n} on {branch} is still escalated: only the CEO's verdict closes it")

    def standing_accept(n: str, slug: str) -> dict[str, Any] | None:
        """The reviewer's accept that holds for a job as it stands now."""
        own = placed_of[n]
        if not own or own[-1]["verdict"] != "accept" or stage_of(own[-1]) in ("escalated", "sent_back"):
            return None
        row = own[-1]
        if _by(row) == CEO:
            if len(own) < 2 or stage_of(row) != "closed" or stage_of(own[-2]) != "escalated":
                return None
            row = own[-2]
        if row["verdict"] != "accept" or _by(row) in slugs or not _may_review(_by(row), reviewers_of(slug)):
            return None
        return row

    if routine and any(e.get("escalate") or stage_of(e) == "escalated" for n in names for e in rows_of[n]):
        raise refuse(f"--routine: work on {branch} was escalated to the CEO; a person merges it")

    position = {id(e): i for i, e in enumerate(ledger)}  # the ledger's order, not its clock
    # (ledger position, job order, reviewer, is senior, is of this branch) of every accept that holds and counts
    answers = []
    for order, (n, slug) in enumerate(zip(names, slugs)):
        row = standing_accept(n, slug)
        if row is None:
            continue
        who = _by(row)
        closed_by_ceo = _by(placed_of[n][-1]) == CEO
        shown = tip is None or (n == name and reviewed_in) or (
            row.get("commit") and review_job(who, str(row.get("branch")), row["commit"], every_job))
        # the Chief of Staff cannot have a staff job (dispatch.py refuses), so her word counts without one
        if shown or (who == chief and not routine):
            senior = not routine and (closed_by_ceo or who == chief)
            here = row.get("branch") == branch or str(row.get("commit")) in ahead
            answers.append((position[id(row)], order, who, senior, here))

    for order, (n, slug) in enumerate(zip(names, slugs)):
        theirs = reviewers_of(slug)
        usable = [a for a in answers if _may_review(a[2], theirs) and (a[1] == order or a[4])]
        if routine and not any(later >= order for _, later, _, _, _ in usable):
            raise refuse(f"--routine: no review job backs an accept of {n} on {branch} by someone who may review it")
        if not placed_of[n] and not any(later > order for _, later, _, _, _ in usable):
            raise refuse(f"{n} on {branch} has no verdict, and no later accept by someone who may review it covers "
                         f"it; review it")
        for rejected in placed_of[n]:
            if rejected["verdict"] == "accept" and stage_of(rejected) != "sent_back":
                continue
            senior_no = _by(rejected) in (CEO, chief)
            if routine and not rejected.get("commit"):
                raise refuse(f"--routine: the send-back of {n} records no commit, so new work cannot be told")
            moved = tip is None or not rejected.get("commit") or rejected["commit"] != tip
            if not any(at > position[id(rejected)] and later >= order
                       and (not senior_no or senior or (later > order and moved))
                       for at, later, _, senior, _ in usable):
                raise refuse(f"{n} on {branch} was sent back by {_by(rejected) or 'nobody'}, and no later accept by "
                             f"someone who may clear that answers it; {NEW_JOB}")
    return {"job": name, "builder": builder, "by": by, "at": last["at"], "accepted_at": accepted_at,
            "commit": review.get("commit"), "review_job": reviewed_in}


def newest_commit(repo: Path, *revisions: str) -> int:
    return max((int(t) for t in git(repo, "log", "--format=%ct", *revisions, "--").split()), default=0)


# --------------------------------------------------------------------------- --routine: what may go without a person
#
# The one place that says it, and what it cannot read it refuses. A change is routine only if:
#   - every path it adds, changes or removes is under ROUTINE_ROOTS, ends in one of ROUTINE_SUFFIXES and matches
#     none of ROUTINE_PROTECTED;
#   - each is a plain file, added, changed or removed (no link, submodule or executable).
# Code is never routine: text alone cannot show that a change to it is safe.

ROUTINE_ROOTS = ("docs/",)
ROUTINE_SUFFIXES = (".md", ".png")  # text and pictures; anything else under docs/ could be run


def _patterns(*found: str) -> tuple[re.Pattern[str], ...]:
    return tuple(re.compile(p, re.IGNORECASE) for p in found)


ROUTINE_PROTECTED = _patterns(  # never changed without a person
    r"approv|permission|autonomy|sandbox|auth|credential|secret|token",  # approvals and permissions
    r"feedback",
    r"chronology|resume",  # the project's history, and where work is picked up
    r"vault|mask|redact|toolcalls|callinspector",  # vault and tool-call masking
    r"chat|voice|ramble|needsyou",  # chat sending
    r"\.css$",
    r"(^|/)(package(-lock)?\.json|pnpm-lock\.yaml|pyproject\.toml|requirements[^/]*\.txt|[^/]*\.lock)$",  # dependencies
    r"^docs/(reference|skills|plans|specs)/|merge_gate|routing|orchestrator|herdr|api_contract",  # others act on these
    r"^docs/(CURRENT_STATE|SESSION_SAVE|TODO|DECISIONS|BACKEND|FRONTEND|MODELS_AND_CATALOG|SANDBOX_CHECKS)\.md$",
    r"^docs/TRUST_GUARD\.md$",
    r"(^|/)(CLAUDE|AGENTS|SKILL)\.md$|(^|/)\.|soul",
)
ROUTINE_PATH = re.compile(r"^[A-Za-z0-9._@/-]+$")
PLAIN_FILE = "100644"


def routine_doubts(repo: Path, base: str, head: str) -> list[str]:
    """Why the change from `base` to `head` may not go without a person (empty: it may). Renames are read as a
    removal and an addition, so both names are judged."""
    fields = git(repo, "diff", "--raw", "-z", "--no-renames", "--no-abbrev", "--ignore-submodules=none",
                 base, head, "--").split("\0")
    changes = [(meta.lstrip(":").split(), path) for meta, path in zip(fields[::2], fields[1::2])]
    if not changes:
        return ["it changes no file"]
    doubts = []
    for meta, path in changes:
        old_mode, new_mode, _, _, status = meta
        if not ROUTINE_PATH.match(path) or not path.startswith(ROUTINE_ROOTS):
            doubts.append(f"{path!r} is not under {' or '.join(ROUTINE_ROOTS)}")
        elif any(p.search(path) for p in ROUTINE_PROTECTED):
            doubts.append(f"{path} is protected")
        elif not path.endswith(ROUTINE_SUFFIXES):
            doubts.append(f"{path} is not a {' or '.join(ROUTINE_SUFFIXES)} file")
        elif status not in ("A", "M", "D") or {old_mode, new_mode} - {PLAIN_FILE, "000000"}:
            doubts.append(f"{path} is not a plain file (mode {old_mode} to {new_mode})")
    return doubts


# --------------------------------------------------------------------------- the checks

CHECKS = (  # (name, sandbox_checks kind, frontend)
    ("backend pytest", "pytest", False),
    ("frontend vitest", "vitest", True),
    ("frontend build: tsc -b", "tsc", True),
    ("frontend build: vite build", "vite", True),
)


def vite_settings(main: Path) -> dict[str, str]:
    """The VITE_PASSED assignments of main's untracked frontend/.env.local, which the live build reads and the fresh
    worktree lacks. Any other VITE_ name is refused: it would change what the published pages do. Nothing else of
    that file is kept. A value that vite could read differently is refused."""
    path = main / "frontend" / ".env.local"
    try:
        text = path.read_text(encoding="utf-8-sig")
    except FileNotFoundError:
        return {}
    except (OSError, UnicodeDecodeError) as exc:
        raise refuse(f"cannot read {path} ({type(exc).__name__})") from None
    found = {}
    for name, value in ENV_LINE.findall(text):
        if not name.startswith("VITE_"):
            continue
        if name not in VITE_PASSED:
            raise refuse(f"{name} in {path}: the build is given only {', '.join(VITE_PASSED)}, so remove that line or "
                         "merge by hand")
        value = value.strip()
        quote = value[:1] if value[:1] in ("'", '"', "`") else ""
        closed = not quote or (len(value) > 1 and value.endswith(quote))
        value = value[1:-1] if quote and closed else value
        # expansion, escapes and values over several lines are left to a person rather than guessed at
        if not closed or "$" in value or "\n" in value or (quote == '"' and "\\" in value):
            raise refuse(f"{name} in {path} is not a plain one-line value (no $, no escapes, quotes closed)")
        found[name] = value
    return found


def shown_tail(output: str) -> str:
    """The end of a failed check's output, with what looks like a secret hidden in all of it before it is cut. Output
    that cannot be hidden within the limit (trust.py's within_limit) is not shown; the check has failed all the same."""
    return sandbox.tail(sandbox.hidden_twice(output, company.trust.shown_check_output))


def run_checks(wt: Path, main: Path, built: Path, run: Any, say: Callable[[str], None],
               rows: list[dict[str, Any]]) -> None:
    """The checks in order; the first failure raises and the rest are not run. So does the first check that the
    sandbox does not start (no memory in time, say), as a refusal: it was not judged. No check can write to the
    worktree, so none can change what a later one reads; the vite build writes to `built`, mounted at frontend/dist,
    and alone gets `vite_settings`."""
    settings = vite_settings(main)
    try:
        sandbox.check_prerequisites(wt, main, ("backend", "frontend"))
        vite = main / "frontend" / "node_modules" / ".bin" / "vite"
        if not vite.exists():
            raise refuse(f"node_modules in the main checkout is not ready (npm ci): missing {vite}")
        for folder in (wt / sandbox.MOUNT_POINT, wt / "frontend" / "dist"):  # mount points, made while we can
            if folder.is_symlink() or (folder.exists() and not folder.is_dir()):
                raise refuse(f"{folder.relative_to(wt)} in the branch is not a folder: remove it")
            folder.mkdir(exist_ok=True)
        built.mkdir()
        sandbox.name_in_line(str(wt))
        sandbox.prove(wt, main, True, run, read_only=True)
    except sandbox.Refused as exc:
        raise refuse(str(exc)) from None
    for name, kind, frontend in CHECKS:
        if kind == "vite":
            chdir = wt / "frontend"
            command = [sandbox.NODE, str(chdir / "node_modules" / ".bin" / "vite"), "build"]
        else:
            chdir, command = sandbox.check_command(sandbox.Check(name, "", kind), wt, main)
        argv = sandbox.sandbox_argv(wt, main, chdir, frontend=frontend, read_only=True,
                                    dist=built if kind == "vite" else None)
        if kind == "vite":  # after --clearenv, before the command
            at = argv.index("--chdir")
            argv[at:at] = [word for key, value in settings.items() for word in ("--setenv", key, value)]
        try:
            ran = run(argv + command, sandbox.CHECK_TIMEOUT)
        except sandbox.ShortOfMemory as exc:  # it did not start, so it has no row: neither passed nor failed
            raise refuse(f"{name} did not start for lack of memory, so nothing was merged: {exc}") from None
        except sandbox.Refused as exc:  # likewise: memory or limits that cannot be read or set
            raise refuse(f"{name} did not start, so nothing was merged: {exc}") from None
        counts, summary = sandbox.PARSERS[kind](ran.output) if kind != "vite" else ({}, "")
        ok, why = sandbox.judge(kind, ran, counts)
        counts, summary = sandbox.shown_counts(counts, summary)
        rows.append({"name": name, "ok": ok, "exit": ran.code, "seconds": round(ran.seconds, 1), "summary": summary,
                     "counts": counts, "why": why, "tail": "" if ok else shown_tail(ran.output)})
        say(f"{'PASS' if ok else 'FAIL'}  {name:<28} {summary:<36} {ran.seconds:6.1f} s" + ("" if ok else f"  ({why})"))
        if not ok:
            say(f"--- {name}: last {sandbox.TAIL_LINES} lines ---\n{rows[-1]['tail']}\n---")
            raise Stop(EXIT_FAILED, f"{name} failed ({why}): not merged")


def keep_dist(main: Path, built: Path, merge_sha: str) -> Path:
    """Copy the build out of the throwaway folder, for whoever publishes it. Code under test wrote it, so anything
    but plain files and folders is refused (a link could name a private file), and so is a build with no
    index.html."""
    for found in built.rglob("*"):
        mode = found.lstat().st_mode
        if not (stat.S_ISREG(mode) or stat.S_ISDIR(mode)):
            raise refuse(f"the build left something that is not a plain file: {found.relative_to(built)}")
    if not (built / "index.html").is_file():
        raise refuse("the build left no index.html, so there would be nothing to publish: not merged")
    kept = main / ".git" / DIST_STORE / merge_sha
    shutil.rmtree(kept, ignore_errors=True)  # only this gate writes there
    shutil.copytree(built, kept, symlinks=True)
    return kept


# --------------------------------------------------------------------------- the merge

def check_main(main: Path) -> str:
    """The main checkout's HEAD, or Stop when it may not be merged into."""
    head = git_run(main, "symbolic-ref", "--quiet", "HEAD").stdout.strip()
    if head != f"refs/heads/{MAIN_BRANCH}":
        raise refuse(f"{main} is not on {MAIN_BRANCH} (HEAD is {head or 'detached'})")
    if (main / ".git" / "MERGE_HEAD").exists():
        raise refuse(f"a merge is already in progress in {main}")
    # either one shows a reviewer's git other files or history under the ids that are merged here
    swaps = git(main, "for-each-ref", "--format=%(refname)", "refs/replace/").split()
    if os.path.lexists(main / ".git" / "info" / "grafts"):
        swaps.append(".git/info/grafts")
    if swaps:
        raise refuse("git replace or grafts can show a reviewer other files than the ones merged, so remove them and "
                     f"review again: {', '.join(swaps[:5])}")
    dirty = [p for p in changed_paths(main) if p != MAY_BE_DIRTY]
    if dirty:
        raise refuse(f"main is dirty (only {MAY_BE_DIRTY} may be): {', '.join(dirty[:10])}")
    return git(main, "rev-parse", "HEAD").strip()


def branch_head(main: Path, branch: str) -> str:
    done = git_run(main, "rev-parse", "--verify", "--quiet", f"refs/heads/{branch}^{{commit}}")
    if done.returncode != 0:
        raise Stop(EXIT_USAGE, f"there is no local branch {branch}")
    return done.stdout.strip()


def gate(branch: str, dry_run: bool, routine: bool, run: Any, say: Callable[[str], None],
         result: dict[str, Any]) -> None:
    main = main_checkout()
    result["main"] = str(main)
    home = main / "scripts"
    if SCRIPTS != home.resolve():
        raise refuse(f"this merge_gate.py is in {SCRIPTS}: run it from {home}, so that main's own rules decide")
    result["ledger"] = str(ledger_path())
    say(f"merge_gate: ledger {result['ledger']}")
    if branch == MAIN_BRANCH or branch.startswith("-"):
        raise Stop(EXIT_USAGE, f"{branch} is not a branch to merge")
    with merge_lock(main):
        main_sha = check_main(main)
        sha = branch_head(main, branch)
        result.update(main_sha=main_sha, branch_sha=sha)
        if git_run(main, "merge-base", "--is-ancestor", sha, main_sha).returncode == 0:
            raise refuse(f"{branch} has nothing to merge: {MAIN_BRANCH} already holds it")
        holder = next((e for e in worktrees(main)[1:] if e.get("branch") == f"refs/heads/{branch}"), None)
        wt_of_branch = Path(holder["worktree"]).resolve() if holder else None
        committed = newest_commit(main, sha, f"^{main_sha}")
        ahead = frozenset(git(main, "rev-list", sha, f"^{main_sha}", "--").split())
        if routine and getattr(company, "reviewer_for", None) is None:
            raise refuse("--routine needs the review chain (company.py reviewer_for)")
        review = find_review(branch, wt_of_branch, committed, sha, routine, ahead)
        result["review"] = review
        say(f"merge_gate: {branch} ({sha[:9]}) into {MAIN_BRANCH} ({main_sha[:9]}); job {review['job']} "
            f"accepted by {review['by']}")

        touched = git(main, "diff", "--name-only", "-z", f"{main_sha}...{sha}").split("\0")
        if MAY_BE_DIRTY in touched and MAY_BE_DIRTY in changed_paths(main):
            raise refuse(f"{branch} changes {MAY_BE_DIRTY}, which has uncommitted edits in main: commit them first")
        stale = sorted(set(touched) & set(DEPENDENCY_FILES))
        if stale:
            result["notes"].append("the checks used the main checkout's installed dependencies; this branch changes "
                                   + ", ".join(stale))
            say(f"note: {result['notes'][-1]}")

        with tempfile.TemporaryDirectory(prefix="merge-gate-") as tmp:
            wt = Path(tmp).resolve() / "merged"
            git(main, "worktree", "add", "--quiet", "--detach", str(wt), main_sha)
            try:
                done = git_run(wt, "merge", "--no-ff", "--no-edit", "-m", f"Merge {branch} (accepted by {review['by']})",
                               sha)
                if done.returncode != 0:
                    said = company.trust.hidden_said(done.stdout.strip())[-400:]
                    raise Stop(EXIT_FAILED, f"{branch} does not merge cleanly: {said}")
                merge_sha = git(wt, "rev-parse", "HEAD").strip()
                result["merge_sha"] = merge_sha
                if routine:  # the real difference the merge would make to main
                    doubts = routine_doubts(wt, main_sha, merge_sha)
                    if doubts:
                        raise refuse("--routine: not a routine change: " + "; ".join(doubts[:10]))
                built = wt.parent / "dist"
                run_checks(wt, main, built, run, say, result["checks"])
            finally:  # our own throwaway checkout: --force because the checks leave build output in it
                try:
                    git_run(main, "worktree", "remove", "--force", str(wt), timeout=REMOVE_TIMEOUT)
                except subprocess.TimeoutExpired:  # it says nothing about the checks
                    result["notes"].append(f"could not remove the temporary worktree {wt} in time; delete it and run "
                                           "git worktree prune")
                    say(f"note: {result['notes'][-1]}")

            # the last look, while the build is still there to keep
            if check_main(main) != main_sha:
                raise Stop(EXIT_CONFLICT, f"{MAIN_BRANCH} moved while the checks ran: run the gate again")
            if branch_head(main, branch) != sha:
                raise Stop(EXIT_CONFLICT, f"{branch} moved while the checks ran: run the gate again")
            find_review(branch, wt_of_branch, committed, sha, routine, ahead)  # a rework or escalation may have come in
            if dry_run:
                say(f"merge_gate: all checks passed; dry run, {MAIN_BRANCH} not moved")
                return
            kept = keep_dist(main, built, merge_sha)
            # an ignored file of main (.env.local) must not be overwritten by one the branch tracks
            done = git_run(main, "merge", "--ff-only", "--no-overwrite-ignore", "--quiet", merge_sha)
            if done.returncode != 0:
                shutil.rmtree(kept, ignore_errors=True)
                said = company.trust.hidden_said(done.stderr.strip())[-400:]
                raise Stop(EXIT_CONFLICT, f"{MAIN_BRANCH} could not take the tested commit: {said}")
            # said at once: main has moved, whatever fails from here on
            result.update(merged=True, dist=str(kept),
                          notice=f"{branch} is merged into {MAIN_BRANCH}, but the live app changes only when someone "
                                 f"publishes the build in {kept}, which is allowed only while frontend/ has not "
                                 f"changed since its commit (`git diff --quiet {merge_sha} HEAD -- frontend` in "
                                 f"{main} succeeds).")
        say(f"merge_gate: {result['notice']}")
        say(f"merge_gate: merged {branch} into local {MAIN_BRANCH} at {merge_sha[:9]} (not pushed)")


class _Parser(argparse.ArgumentParser):
    def error(self, message: str):  # type: ignore[override]
        raise Stop(EXIT_USAGE, message)


def main(argv: list[str] | None = None, run: Any = None, out: TextIO | None = None,
         err: TextIO | None = None) -> int:
    raw = list(sys.argv[1:] if argv is None else argv)
    out, err = out or sys.stdout, err or sys.stderr
    as_json = "--json" in raw
    result: dict[str, Any] = {"merged": False, "dry_run": "--dry-run" in raw, "routine": "--routine" in raw,
                              "branch": None, "main": None,
                              "ledger": None, "main_sha": None, "branch_sha": None, "merge_sha": None, "dist": None,
                              "review": None, "notice": None, "notes": [], "checks": []}

    def say(line: str) -> None:
        if not as_json:
            print(line, file=out, flush=True)

    code, error = EXIT_OK, None
    try:
        parser = _Parser(prog="merge_gate.py", allow_abbrev=False,
                         description="Merge a reviewed, checked branch into local main.")
        parser.add_argument("branch")
        parser.add_argument("--dry-run", action="store_true")
        parser.add_argument("--routine", action="store_true",
                            help="for use without a person: only routine changes to documents")
        parser.add_argument("--json", action="store_true")
        args = parser.parse_args(raw)
        result["branch"] = args.branch
        gate(args.branch, args.dry_run, args.routine, run or sandbox.run_sandboxed, say, result)
    except Stop as exc:
        code, error = exc.code, exc.message
    except Exception as exc:  # noqa: BLE001 - an answer, never a traceback, for whoever parses --json
        code, error = EXIT_FAILED, f"unexpected {type(exc).__name__}: {exc}"
    result.update(ok=code == EXIT_OK, exit=code, reason=REASONS.get(code), error=error)
    if error and not result["merged"]:
        sentence = " ".join(f"The merge gate did not merge {result['branch'] or 'anything'}: {error}".split())
        result["notice"] = sentence.rstrip(" .:") + "."
    if as_json:
        print(json.dumps(result), file=out)
    elif error:
        print(f"merge_gate: {error}", file=err)
    return code


if __name__ == "__main__":
    raise SystemExit(main())
