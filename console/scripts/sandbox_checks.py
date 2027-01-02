#!/usr/bin/env python3
"""Run the Heartbeat Console's checks inside our bwrap sandbox, against one linked worktree.

  sandbox_checks.py run <worktree> [--only backend|frontend|all] [--serial] [--record FOLDER] [--json]
  sandbox_checks.py ready <worktree> [--record FOLDER] [--json]
                                   what `run` would refuse before it starts anything (exit 0: nothing)
  sandbox_checks.py show <record folder> [--json]
                                   the last recorded run, and whether it counts for its worktree as it is now

The checks: backend pytest, frontend vitest, tsc -b and oxlint (--only backend: pytest; --only frontend: the
other three; default all). Each runs in a fresh bubblewrap sandbox of the shape Taylor Nash's spike proved
(Heartbeat plans/2027-01-01-heartbeat-next/research/spike-sandbox-taylor-nash.md, section 1):

  - nothing on the disk can be written: the system, the worktree, its .git pointer file, and the backend venv and
    frontend/node_modules of the main checkout are read-only binds; the main repo's .git is not mounted at all;
  - /tmp, the home folder (nothing of the operator's is visible) and node_modules/.vite-temp, .vite and .tmp (where
    vite, vitest and tsc -b write their caches) are empty in-memory folders, each with a size limit;
  - so are the worktree's own venv and node_modules, which the checks do not use, and every __pycache__, whose
    bytecode Python would run in place of the source beside it;
  - no network: a new network namespace holding only lo (--unshare-all, plus --unshare-net said explicitly);
  - a cleared environment: PATH=/usr/bin, HOME, TMPDIR=/tmp, PYTHONPATH=<worktree>/backend, no bytecode;
  - a systemd scope with limits: the check's own memory limit (MEMORY_LIMITS: 4 GiB for vitest, 3 GiB for pytest,
    1.5 GiB for the others), never over 35% of this machine's memory, no swap, and 2048 tasks.

The frontend tools start from the read-only node_modules (vitest --run, tsc -b, oxlint: package.json's
test:run, typecheck and lint), never through npm run, so an edited package.json cannot redefine a check. vitest runs
VITEST_WORKERS test files at a time by default; the worktree's config can still raise that, and the sandbox's memory
and task limits are the real bound.

The backend tests run in parallel, by the main checkout's scripts/parallel_tests.py (never the worktree's), which is
bound read-only into the sandbox: one scope and pytest's one memory limit for all its processes. --serial runs plain
pytest in its place, and so does a main checkout without that file. The run says which, and the pytest row has
parallel. A run counts (script.main_copy) only when the runner it used is as committed, like this script: before the
checks, and again after pytest.

Before the checks, a run that starts none of the worktree's code (python -I -S) proves the setup: the network
interfaces (only lo), and the worktree and its .git pointer (not writable). A failed proof runs no check. For the
backend a second run imports heartbeat_console, which must come from <worktree>/backend; the code under test gives
that answer itself, so the result names it untrusted. When it answers that the import raised, the refused run says so
in import_failed, and in import_missing names the module that was not found, if that was the error. When the proof
passes, import_missing names the first module that a failed check's output says was not found, if there is one.

The worktree must be a linked worktree of the main checkout, as `git worktree list` run in the main checkout
says, and its .git must be a plain pointer file with one name, naming that worktree's own folder under
<main>/.git/worktrees/ (whose gitdir file names it back). Anything else is refused before a sandbox starts: a plain
folder, the main checkout itself, another repo's worktree, a copied, rewritten or hard-linked pointer, a link in
place of backend, frontend or frontend/node_modules. git never runs inside the worktree: its pointer, and any config
it names, may have been written by an agent.

A PASS means: the checks ran clean on this exact tree. It is no proof against a hostile author, whose code runs in the
process that reports the result: read it beside a reviewed diff. The result says what to read beside it:

  commit, tree        the worktree's commit, and a hash of every file in it, those git ignores included
  uncommitted         what is not as in that commit, so the commit's diff does not show it
  changed_config      check-config files that are not as in the main checkout's commit (main_commit)
  needs_review        true when either list has an entry; neither fails the run
  changed_during_run  what changed in the worktree, which is compared after the proof and after every check. No check
                      can write there, so something outside the sandbox did; it fails the run, and no later check starts
  script              path and sha256 of this script; main_copy is true only for the main checkout's committed copy,
                      with the parallel runner, if the run used it, as committed too

--record keeps the result, as --json prints it, in <folder>/<n>.json, and the whole output of a failing check beside it
in <n>-<check>.txt. The folder must be outside the worktree, so that a builder who can only write there cannot change
what it says: dispatch.py gives an edit job this command and nothing else to run. The record exists from the start and
says "unfinished" until the run ends. `show` applies the rule in docs/SANDBOX_CHECKS.md as far as a program can: passed,
all four checks, main's copy of this script, no list cut short, and the worktree still is the tree that was tested.

One process at a time has sandboxes going on a machine; the others wait in line, first come first served, and say so on
stderr, with the process id, the start time and the worktree of the run that holds the line. A run is refused once the
first run in line has been the same for 30 minutes; the holder is never stopped. merge_gate.py's runs count too, and
name the gate's temporary worktree (merge-gate-<random>/merged), and routine_check.py's its own (routine-check-...).
HEARTBEAT_SANDBOX_LINE names another folder for the line (the tests').

Each sandbox starts only when /proc/meminfo says that its own limit and 1 GiB more are available. A run waits up to 10
minutes for that in all, its sandboxes together; the wait in line is not counted. A check that does not get it is
"not run" (NOT RUN, not_run), and the checks after it still get their try; without it for the proof, the whole run is
refused. A check killed at its limit is marked LIMIT, not FAIL, and has no counts.

The peak memory of each check's sandbox is in its row (peak_memory_mib), and every sandbox but the proof says its own on
stderr. It is read from the scope while the sandbox runs, so it is a lower bound; null where it was not seen.

Output: one line per check (PASS, FAIL, LIMIT or NOT RUN, counts, seconds) and the last 40 lines of any failing check.
What looks like a secret in a failing check's output is hidden, on the screen, in --json and in the record's files
(trust.py; output that cannot be hidden within its limit is not shown, and says "output unknown"). --json
prints one object instead: the fields above and ok, exit, reason, error, import_failed, import_missing, worktree, main,
branch, started_at, finished_at, record, proof, checks [{name, group, ok, exit, seconds, summary, counts, why, tail,
output, memory_limit, not_run, peak_memory_mib; the pytest row also parallel}]. A check passes only on exit 0 with no failure or error counted, a test check only with at least one passing test, and oxlint
only with its count. A check is stopped, and fails, after 15 minutes or 64 MiB of output. The node_modules mount point,
when the worktree lacks one, is made before the checks and removed again.

Exit codes: 0 every check passed (show: the run counts) · 1 a check failed or was not run, the worktree changed during
the run, or the result could not be recorded (show: it does not count) · 5 refused (nothing was checked: not a linked worktree of the
Console, one too big to read, a missing venv or node_modules, no way to set the limits, a failed sandbox proof, no place
for the record, no turn in line in time, too little free memory; show: no record) · 64 usage.
The main checkout's own copy of this script always checks against its own checkout. Any other copy must be told which
one that is, with HEARTBEAT_CONSOLE_MAIN, and is no evidence: an agent can edit its worktree's copy.
Stdlib only. Needs bubblewrap and systemd 254 or newer.
"""

from __future__ import annotations

import argparse
import contextlib
import fcntl
import fnmatch
import hashlib
import importlib.util
import json
import os
import pwd
import re
import stat
import subprocess
import sys
import threading
import time
from dataclasses import dataclass, replace
from datetime import datetime
from itertools import islice
from pathlib import Path
from typing import Any, Callable, Iterator, Sequence, TextIO

SCRIPT = Path(__file__).resolve()
OWN_PLACE = "scripts/sandbox_checks.py"  # where a checkout of the Console keeps this script
RUNNER = "scripts/parallel_tests.py"  # and the runner of the backend tests
KEEP_FAILED = "tmp_path_retention_policy=failed"  # /tmp is held in memory: a passing test's folder goes when it ends
BWRAP = "/usr/bin/bwrap"
SYSTEMD_RUN = "/usr/bin/systemd-run"
GIT = "/usr/bin/git"
SYSTEM_PATH = "/usr/bin:/bin"
CHECK_TIMEOUT = 900.0  # seconds; a check still running then is stopped and fails
PROOF_TIMEOUT = 60.0
TAIL_LINES = 40
OUTPUT_KEPT = 1 << 20  # bytes of a check's output held in memory (the end, where every tool prints its counts)
OUTPUT_LIMIT = 64 << 20  # bytes of output after which a check is stopped and fails (the real ones print under 20 KB)
LISTED = 100  # paths named in any one list of the result; a longer one is cut and says so
NOT_LISTED = "not listed"  # the change that the line for the rest of a cut list gives
TREE_BYTES = 2 << 30  # what a worktree may hold, git-ignored files included: all of it is hashed, six times a run
TREE_PATHS = 200_000  # and how many files and folders: some 150 MB of memory a reading, and two are compared
TREE_SECONDS = 60.0  # and how long one reading of it may take
MAX_RUNS = 1  # processes with sandboxes going on this machine: two could both claim the same free memory
TURN_POLL = 1.0  # seconds between two looks at the line, or at the free memory
LINE_WAIT = 1800.0  # seconds a run waits behind one first run in line before it is refused; that one is never stopped
PEAK_POLL = 0.1  # seconds between two looks at a running sandbox's peak memory
PROC, CGROUPS = "/proc", "/sys/fs/cgroup"
MEMINFO = "/proc/meminfo"
MEMORY_RESERVE = 1 << 30  # bytes that must be free beside a sandbox's limit before it starts
MEMORY_WAIT = 600.0  # seconds a run waits for that much, all its sandboxes together
# Each sandbox's limits. Measured on a laptop with 16 threads, at the peak: vitest 153 tasks, the other checks under 60
# tasks; pytest left 84 MB in /tmp. vitest's tasks are from before VITEST_WORKERS, with 15 workers. The peaks of
# vitest (4 workers), tsc and oxlint are of next/batch21 (27a0319) on 2027-01-02, and are lower bounds.
MEMORY_LIMITS: dict[str, tuple[int, int | None]] = {  # kind: (limit, measured peak), in MiB; no swap
    "pytest": (3072, 1496),  # next/batch65, 9462 tests; batch62, 9289, peaked at 1291: it grows with the tests
    "vitest": (4096, 1640),
    "tsc": (1536, 455),
    "oxlint": (1536, 113),
    "vite": (1536, None),  # merge_gate.py's build: not measured
    "other": (1536, None),  # the proof, and any other command: not measured
}
MEMORY_MAX = "35%"  # no limit above this share of the machine's memory: a run leaves room for everything else
TASKS_MAX = 2048  # processes and threads
TMP_SIZE, HOME_SIZE, CACHE_SIZE = 1 << 30, 256 << 20, 64 << 20  # bytes, for each in-memory folder
CONTROLLERS = "/sys/fs/cgroup/user.slice/user-{0}.slice/user@{0}.service/cgroup.controllers".format(os.getuid())
# Files that can change what a check does: by name anywhere in the worktree, and the test setup folder by path. Each
# name was planted and seen to change a run of the installed tools (docs/SANDBOX_CHECKS.md).
CONFIG_NAMES = (
    "pytest.toml", ".pytest.toml", "pytest.ini", ".pytest.ini", "pyproject.toml", "tox.ini", "setup.cfg",  # pytest's
    "conftest.py", "entry_points.txt", "sitecustomize.py",  # code that pytest and Python load unasked
    "vite.config.*", "vitest.config.*", "postcss.config.*", ".postcssrc*", ".env*", "package.json",  # vitest's
    "tsconfig*.json", ".oxlintrc*", "oxlint.config.*", ".eslintignore", ".gitignore",  # tsc's and oxlint's
    "uv.lock", "package-lock.json",  # the branch wants other versions than main's installed ones, which the checks use
)
CONFIG_PATHS = ("frontend/src/test/*",)  # vite.config.ts's setupFiles
FRONTEND_CACHES = (".vite-temp", ".vite", ".tmp")  # vite's bundled config, vitest's cache, tsc -b's tsbuildinfo
MOUNT_POINT = "frontend/node_modules"
NOT_USED = ("backend/.venv", MOUNT_POINT)  # a worktree's own: the checks use the main checkout's

EXIT_OK = 0
EXIT_FAILED = 1
EXIT_REFUSED = 5
EXIT_USAGE = 64
REASONS = {EXIT_FAILED: "failed", EXIT_REFUSED: "refused", EXIT_USAGE: "usage"}


class Usage(Exception):
    """Bad command line (exit 64)."""


class Refused(Exception):
    """Nothing was checked: not a worktree of the Console, a missing prerequisite, a failed proof (exit 5)."""


class ImportFailed(Refused):
    """The import proof's run itself said that importing heartbeat_console raised."""

    def __init__(self, message: str, missing: str | None) -> None:
        super().__init__(message)
        self.missing = missing  # the module it could not find, when that was the error


class ShortOfMemory(Refused):
    """A sandbox did not get its memory in time. Before the first check that refuses the run; later, that check."""


@dataclass(frozen=True)
class Check:
    name: str
    group: str  # backend | frontend (what --only selects)
    kind: str  # pytest | vitest | tsc | oxlint (how it runs and how its output is read)


CHECKS = (
    Check("backend pytest", "backend", "pytest"),
    Check("frontend vitest", "frontend", "vitest"),
    Check("frontend tsc -b", "frontend", "tsc"),
    Check("frontend oxlint", "frontend", "oxlint"),
)
# package.json's test:run, typecheck and lint, started from the read-only node_modules (never through npm run,
# so an edited package.json cannot redefine a check)
# vitest's own number is one fewer than the machine's threads, and each worker is a process with its own jsdom: on 16
# threads the suite outgrew its 4 GiB (next/batch21, 27a0319).
VITEST_WORKERS = 4
FRONTEND_TOOLS = {"vitest": ("vitest", "--run", f"--maxWorkers={VITEST_WORKERS}"), "tsc": ("tsc", "-b"),
                  "oxlint": ("oxlint",)}
NODE = "/usr/bin/node"


@dataclass(frozen=True)
class Ran:
    code: int | None  # None: stopped, at the timeout unless `stopped` says otherwise
    output: str
    seconds: float
    stopped: str = ""
    peak: int | None = None  # bytes: the most its scope was seen to hold; None: not seen


Runner = Callable[[list[str], float], Ran]


def real_home() -> Path:
    """The account's home from the password database (HOME may be a test's), masked by an empty tmpfs."""
    return Path(pwd.getpwuid(os.getuid()).pw_dir)


def parallel_runner(main: Path) -> Path | None:
    """The main checkout's parallel runner, if it has one. Never the worktree's: a branch could edit that to pass."""
    runner = main / RUNNER
    return runner if runner.is_file() else None


def sandbox_argv(wt: Path, main: Path, chdir: Path, *, frontend: bool = False, home: Path | None = None,
                 hidden: Sequence[str] = (), read_only: bool = False, dist: Path | None = None) -> list[str]:
    """bwrap's argv up to and including "--": the spike's section 1 command, plus an explicit --unshare-net and
    PYTHONDONTWRITEBYTECODE; node_modules and its in-memory cache folders only for the frontend checks. An empty
    in-memory folder covers each worktree folder named in `hidden`. The checks here and merge_gate.py's run with the
    worktree read_only. `dist`, a folder outside it, is bound writable at frontend/dist (which must exist): the one
    place merge_gate.py's vite build writes, and what the gate keeps."""
    home_s = str(home or real_home())
    venv = str(main / "backend" / ".venv")
    argv = [
        BWRAP, "--unshare-all", "--unshare-net", "--unshare-user", "--disable-userns", "--die-with-parent",
        "--new-session",
        "--ro-bind", "/usr", "/usr", "--symlink", "usr/bin", "/bin", "--symlink", "usr/bin", "/sbin",
        "--symlink", "usr/lib", "/lib", "--symlink", "usr/lib", "/lib64", "--ro-bind", "/etc", "/etc",
        "--proc", "/proc", "--dev", "/dev", *_tmpfs("/tmp", TMP_SIZE), *_tmpfs(home_s, HOME_SIZE),
        "--ro-bind", venv, venv,
        "--ro-bind" if read_only else "--bind", str(wt), str(wt),
        "--ro-bind", str(wt / ".git"), str(wt / ".git"),
    ]
    if dist is not None:
        argv += ["--bind", str(dist), str(wt / "frontend" / "dist")]
    for folder in hidden:
        argv += _tmpfs(str(wt / folder), CACHE_SIZE)
    if frontend:
        node_modules = wt / MOUNT_POINT
        argv += ["--ro-bind", str(main / "frontend" / "node_modules"), str(node_modules)]
        for cache in FRONTEND_CACHES:
            argv += _tmpfs(str(node_modules / cache), CACHE_SIZE)
    runner = parallel_runner(main)
    if runner is not None:  # main's scripts/ is under the masked home folder: this one file of it is shown
        argv += ["--ro-bind", str(runner), str(runner)]
    return argv + [
        "--clearenv", "--setenv", "PATH", "/usr/bin", "--setenv", "HOME", home_s, "--setenv", "TMPDIR", "/tmp",
        "--setenv", "LANG", "C.UTF-8", "--setenv", "PYTHONPATH", str(wt / "backend"),
        "--setenv", "PYTHONDONTWRITEBYTECODE", "1",  # no __pycache__ left in a worktree we only check
        "--setenv", "GIT_CONFIG_NOSYSTEM", "1", "--setenv", "GIT_CONFIG_GLOBAL", "/dev/null",
        "--chdir", str(chdir), "--remount-ro", "/", "--",
    ]


def _tmpfs(path: str, size: int) -> list[str]:
    return ["--size", str(size), "--tmpfs", path]


def check_command(check: Check, wt: Path, main: Path, serial: bool = False) -> tuple[Path, list[str]]:
    """(folder the check runs in, its argv inside the sandbox). pytest runs through parallel_runner(main) unless
    `serial`: -I keeps the worktree's files out of the process that judges (its pytest processes still get PYTHONPATH),
    and --memory-gb sizes the number of processes to pytest's limit."""
    if check.kind == "pytest":
        python = str(main / "backend" / ".venv" / "bin" / "python")
        runner = None if serial else parallel_runner(main)
        if runner is not None:
            return wt / "backend", [python, "-I", str(runner), "--backend", str(wt / "backend"),
                                    "--memory-gb", f"{MEMORY_LIMITS['pytest'][0] / 1024:g}", "-o", KEEP_FAILED]
        return wt / "backend", [python, "-m", "pytest", "-q", "-rs", "-p", "no:cacheprovider", "-o", KEEP_FAILED]
    tool, *args = FRONTEND_TOOLS[check.kind]
    return wt / "frontend", [NODE, str(wt / "frontend" / "node_modules" / ".bin" / tool), *args]


def scope_argv(limit: int) -> list[str]:
    """systemd-run's argv up to and including "--": a scope of its own for each sandbox. At the memory limit the
    kernel kills everything in it. Bytes written to an in-memory folder count as memory, /dev and /dev/shm included,
    which bwrap cannot give a --size. Without --expand-environment=no, ${...} in the arguments would be expanded."""
    limits = (f"MemoryMax={_size(limit)}", "MemorySwapMax=0", f"TasksMax={TASKS_MAX}", "OOMPolicy=kill")
    return [SYSTEMD_RUN, "--user", "--scope", "--quiet", "--collect", "--expand-environment=no",
            *(arg for limit in limits for arg in ("-p", limit)), "--"]


def check_limits() -> None:
    """Refused where this machine cannot limit a sandbox (systemd would take a MemoryMax= it cannot apply and say
    nothing)."""
    if not Path(SYSTEMD_RUN).is_file():
        raise Refused(f"no {SYSTEMD_RUN}: the checks would run without memory and task limits")
    try:
        given = Path(CONTROLLERS).read_text(encoding="ascii").split()
    except OSError:
        given = []
    missing = [name for name in ("memory", "pids") if name not in given]
    if missing:
        raise Refused(f"no {' or '.join(missing)} limit can be set here (see {CONTROLLERS}), so a runaway check could"
                      f" starve this machine")


def run_sandboxed(argv: list[str], timeout: float) -> Ran:
    """Run bwrap's argv inside its limits, once it is this process's turn and there is memory for it."""
    check_limits()
    take_turn(_named)
    kind = sandbox_kind(argv)
    limit = wait_for_memory(kind)
    # systemd-run replaces itself with bwrap, so stopping the process we started stops bwrap
    env = {"PATH": SYSTEM_PATH, "XDG_RUNTIME_DIR": f"/run/user/{os.getuid()}"}  # where the user's systemd listens
    ran = run_capped([*scope_argv(limit), *argv], timeout, env)
    if ran.peak is not None and kind != "other":
        print(f"sandbox_checks: {kind} sandbox: peak memory at least {ran.peak >> 20} MiB (limit {_size(limit)})",
              file=sys.stderr, flush=True)
    return ran


def peak_file(pid: int) -> Path | None:
    """The memory.peak of the scope that the process is in, once that is a scope other than our own: until systemd-run
    has moved into its new one, the number would be the caller's."""
    try:
        own, theirs = (Path(PROC, str(who), "cgroup").read_text(encoding="ascii").strip().removeprefix("0::")
                       for who in ("self", pid))
    except (OSError, UnicodeDecodeError):
        return None
    if theirs == own or not theirs.endswith(".scope"):
        return None
    return Path(CGROUPS + theirs, "memory.peak")


def _read_peak(pid: int) -> int:
    """The peak in bytes, or 0 where there is none to read."""
    path = peak_file(pid)
    try:
        return int(path.read_text(encoding="ascii")) if path is not None else 0
    except (OSError, ValueError):
        return 0


def run_capped(argv: list[str], timeout: float, env: dict[str, str]) -> Ran:
    """Run a command, reading its output as it comes: only the end is kept, and too much of it, like too much time,
    stops the command. Killing bwrap takes the whole sandbox down (--die-with-parent)."""
    start = time.monotonic()
    proc = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=env)
    kept, stopped = bytearray(), ""

    def read() -> None:
        nonlocal stopped
        assert proc.stdout is not None
        total = 0
        while piece := proc.stdout.read1(65536):
            total += len(piece)
            if total > OUTPUT_LIMIT and not stopped:
                stopped = f"stopped: more than {OUTPUT_LIMIT >> 20} MiB of output"
                proc.kill()
            kept.extend(piece)
            del kept[:-OUTPUT_KEPT]

    reader = threading.Thread(target=read, daemon=True)
    reader.start()
    peak, until = 0, start + timeout
    while True:
        peak = max(peak, _read_peak(proc.pid))  # the scope goes with its last process: look while it is there
        try:
            code = proc.wait(max(0.0, min(PEAK_POLL, until - time.monotonic())))
            break
        except subprocess.TimeoutExpired:
            if time.monotonic() >= until:
                proc.kill()
                proc.wait()
                code = None
                break
    reader.join(10)  # the pipe closes once everything in the sandbox is gone
    if proc.stdout is not None and not reader.is_alive():
        proc.stdout.close()
    return Ran(None if stopped else code, bytes(kept).decode("utf-8", "replace"), time.monotonic() - start, stopped,
               peak or None)


# --------------------------------------------------------------------------- taking turns


_ticket: tuple[Path, int] | None = None  # this process's place in the line, and the open file that holds it
_sleep = time.sleep
_waited = 0.0  # seconds this run has waited for memory, of MEMORY_WAIT
_named = ""  # the worktree that a turn taken by run_sandboxed() names


def line_folder() -> Path:
    return Path(os.environ.get("HEARTBEAT_SANDBOX_LINE") or f"/run/user/{os.getuid()}/heartbeat-sandbox-line")


@dataclass(frozen=True)
class Place:
    """What a place in the line says about the run that holds it."""

    worktree: str  # empty: none named
    pid: int | None = None  # None: an older copy of this script took it, and wrote the worktree only
    since: str = ""  # when it joined the line
    number: int = 0  # the place's own, set by _ahead(): it tells two places that say the same apart


def _read_place(content: bytes) -> Place:
    try:
        found = json.loads(content)
        return Place(str(found["worktree"]), int(found["pid"]), str(found["since"]))
    except (ValueError, KeyError, TypeError, OverflowError, RecursionError):
        return Place(os.fsdecode(content))


def _holder(place: Place) -> str:
    who = "a process that did not say which it is," if place.pid is None else f"process {place.pid}"
    where = f"on {_plain(place.worktree)}" if place.worktree else "(no worktree named)"
    return f"{who} {where}" if place.pid is None else f"{who} {where}, in line since {_plain(place.since)}"


def name_in_line(worktree: str) -> None:
    """For a caller that takes its turn with its first sandbox (merge_gate.py): the worktree that its place in the
    line names, so that those who wait can tell which run holds them up. It takes no turn itself."""
    global _named
    _named = worktree


def take_turn(worktree: str = "") -> None:
    """Wait until fewer than MAX_RUNS runs are ahead in this machine's line, then until there is memory for the first
    sandbox (the proof), and say so on stderr, naming the run that holds the line. Refused, and out of the line again,
    once the first run in line has been the same for LINE_WAIT, or if there is no memory in time. A line that moves is
    waited for however long it is: nobody joins ahead, so the wait still ends. A process takes one turn and keeps it for
    every sandbox it starts, until leave_line() or its end.

    A place in the line is a numbered file that its process keeps locked, holding its process id, when it joined and its
    worktree. The kernel drops the lock when the process ends, however it ends, so a killed run holds nobody up. One
    that is only stuck or suspended keeps it: nothing here stops another process. Two runs on one worktree never go
    together: the first makes and removes frontend/node_modules there, which the second would take for a change."""
    global _ticket
    if _ticket is not None:
        return
    folder, told, started = line_folder(), "", time.monotonic()
    try:
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        with _line_locked(folder):
            number = max(_places(folder), default=0) + 1
            place = folder / str(number)
            held = os.open(place, os.O_RDWR | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
            fcntl.flock(held, fcntl.LOCK_EX)
            os.write(held, json.dumps({"pid": os.getpid(), "since": _now(), "worktree": worktree}).encode("ascii"))
    except OSError as exc:
        raise Refused(f"cannot wait for a turn in {folder}: {exc}") from None
    _ticket = place, held
    first, moved = 0, started  # the first run in line, and since when it has been that one (numbers start at 1)
    while True:
        ahead = _ahead(folder, number)
        if worktree and any(place.worktree == worktree for place in ahead):
            why = f"another run on {_plain(worktree)} goes first"
        elif len(ahead) >= MAX_RUNS:
            why = f"{len(ahead)} ahead, and at most {MAX_RUNS} run at a time on this machine"
        else:
            break
        why += f"; the line is held by {_holder(ahead[0])}"
        now = time.monotonic()
        if ahead[0].number != first:
            first, moved = ahead[0].number, now
        if now - moved >= LINE_WAIT:
            leave_line()
            raise Refused(f"no turn after waiting {now - started:.0f} s in line: the first in line has not changed for"
                          f" {now - moved:.0f} s, and a run waits {LINE_WAIT:g} s for that at most: {why}."
                          f" Nothing was stopped. If that process is stuck or suspended, someone has to end it; if not,"
                          f" run this again later")
        if why != told:
            print(f"sandbox_checks: waiting for a turn: {why}", file=sys.stderr, flush=True)
            told = why
        _sleep(TURN_POLL)
    if told:
        print(f"sandbox_checks: waited {time.monotonic() - started:.0f} s for a turn", file=sys.stderr, flush=True)
    try:
        wait_for_memory()
    except BaseException:
        leave_line()
        raise


def memory() -> tuple[int, int]:
    """(this machine's memory, what of it is available now) in bytes, as the kernel says; else Refused."""
    try:
        text = Path(MEMINFO).read_text(encoding="ascii")
    except (OSError, UnicodeDecodeError):
        text = ""
    found = dict(re.findall(r"^(MemTotal|MemAvailable):\s+(\d+) kB$", text, re.MULTILINE))
    if len(found) != 2:
        raise Refused(f"{MEMINFO} does not say how much memory is free, so a run could starve this machine")
    return int(found["MemTotal"]) * 1024, int(found["MemAvailable"]) * 1024


def sandbox_kind(argv: list[str]) -> str:
    """Which row of MEMORY_LIMITS a bwrap argv gets, read from the command after its "--"."""
    command = argv[argv.index("--") + 1:] if "--" in argv else []
    if "-c" in command:  # the proof
        return "other"
    if command[1:3] == ["-m", "pytest"] or [Path(word).name for word in command[1:3]] == ["-I", Path(RUNNER).name]:
        return "pytest"
    tool = Path(command[1]).name if command[:1] == [NODE] and len(command) > 1 else ""
    return tool if tool in MEMORY_LIMITS else "other"


def memory_limit(kind: str, total: int) -> int:
    """A sandbox's limit in bytes on a machine with `total` bytes: its row of MEMORY_LIMITS, and never more than
    MEMORY_MAX (a share of the memory, or so many K, M or G), in whole MiB."""
    number, unit = int(MEMORY_MAX[:-1]), MEMORY_MAX[-1]
    ceiling = total * number // 100 if unit == "%" else number << {"K": 10, "M": 20, "G": 30}[unit]
    return min(MEMORY_LIMITS.get(kind, MEMORY_LIMITS["other"])[0] << 20, ceiling >> 20 << 20)


def _size(limit: int) -> str:
    """Whole MiB as systemd writes them: 4G, 1536M."""
    return f"{limit >> 30}G" if limit % (1 << 30) == 0 else f"{limit >> 20}M"


def wait_for_memory(kind: str = "other") -> int:
    """The sandbox's limit, once that and MEMORY_RESERVE are available; ShortOfMemory once the run has waited
    MEMORY_WAIT in all. A limit says nothing about how much memory is free."""
    global _waited
    started, told, before = time.monotonic(), False, _waited
    while True:
        total, available = memory()
        limit = memory_limit(kind, total)
        need = limit + MEMORY_RESERVE
        if available >= need:
            break
        short = (f"{available / (1 << 30):.1f} GiB available, a run needs {need / (1 << 30):.1f} GiB (a limit of"
                 f" {_size(limit)} and {MEMORY_RESERVE / (1 << 30):g} GiB to spare)")
        waited = time.monotonic() - started
        _waited = before + waited
        if _waited >= MEMORY_WAIT:
            raise ShortOfMemory(f"not enough free memory after waiting {waited:.0f} s, {_waited:.0f} of the run's"
                                f" {MEMORY_WAIT:g} s: {short}. Run it again when less is running")
        if not told:
            print(f"sandbox_checks: waiting for memory: {short}", file=sys.stderr, flush=True)
            told = True
        _sleep(TURN_POLL)
    if told:
        _waited = before + (time.monotonic() - started)
        print(f"sandbox_checks: waited {time.monotonic() - started:.0f} s for memory", file=sys.stderr, flush=True)
    return limit


def leave_line() -> None:
    """Give this process's turn back, if it has one. The run is over: the next one has its own waiting budget."""
    global _ticket, _waited, _named
    _waited, _named = 0.0, ""
    if _ticket is not None:
        (place, held), _ticket = _ticket, None
        with contextlib.suppress(OSError), _line_locked(place.parent):
            place.unlink()
        os.close(held)


@contextlib.contextmanager
def _line_locked(folder: Path) -> Iterator[None]:
    """One process at a time reads or changes the line: a place is never seen before it is locked."""
    with open(folder / "lock", "ab") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def _places(folder: Path) -> list[int]:
    return sorted(int(path.name) for path in folder.iterdir() if path.name.isdecimal())


def _ahead(folder: Path, number: int) -> list[Place]:
    """Every living run before this one, first in line first. The places of dead ones are cleared away."""
    living = []
    with _line_locked(folder):
        for place in (folder / str(n) for n in _places(folder) if n < number):
            with open(place, "rb") as other:
                try:
                    fcntl.flock(other, fcntl.LOCK_SH | fcntl.LOCK_NB)
                except BlockingIOError:
                    living.append(replace(_read_place(other.read()), number=int(place.name)))
                else:
                    place.unlink()
    return living


# --------------------------------------------------------------------------- the proof


PROOF = r"""
import json, os, socket, sys
worktree, pointer = ("writable" if os.access(path, os.W_OK) else "read-only" for path in sys.argv[1:])
print(json.dumps({"interfaces": sorted(name for _, name in socket.if_nameindex()),
                  "worktree": worktree, "git_pointer": pointer}))
"""
IMPORT = r"""
import json
try:
    import heartbeat_console
    print(json.dumps({"heartbeat_console": heartbeat_console.__file__}))
except Exception as exc:
    print(json.dumps({"error": f"{type(exc).__name__}: {exc}"}))
"""


def prove(wt: Path, main: Path, backend: bool, run: Runner, hidden: Sequence[str] = (),
          read_only: bool = False) -> dict[str, Any]:
    """Which interfaces exist and what is writable, asked in a run that starts none of the worktree's code: python -I
    ignores PYTHONPATH and the current folder, -S every .pth file and sitecustomize.

    For the backend checks a second run imports heartbeat_console as they will. The code under test runs there and
    can say anything, so its answer catches a wrong setup and proves nothing: the result names it untrusted."""
    argv = [*sandbox_argv(wt, main, wt, hidden=hidden, read_only=read_only),
            str(main / "backend" / ".venv" / "bin" / "python")]
    ran = run([*argv, "-I", "-S", "-c", PROOF, str(wt), str(wt / ".git")], PROOF_TIMEOUT)
    facts = _last_object(ran.output)
    if ran.code != 0 or facts is None:
        raise Refused(f"the sandbox did not start (exit {ran.code}): {_quoted_end(ran.output)}")
    if facts.get("interfaces") != ["lo"]:
        raise Refused(f"sandbox proof failed: network interfaces {facts.get('interfaces')}, want only lo")
    if read_only and facts.get("worktree") != "read-only":
        raise Refused("sandbox proof failed: the worktree is writable inside the sandbox")
    if facts.get("git_pointer") != "read-only":
        raise Refused("sandbox proof failed: the worktree's .git pointer is writable inside the sandbox")
    proof: dict[str, Any] = {"interfaces": ["lo"], "worktree": facts.get("worktree"), "git_pointer": "read-only"}
    if backend:
        ran = run([*argv, "-c", IMPORT], PROOF_TIMEOUT)
        want = str(wt / "backend" / "heartbeat_console" / "__init__.py")
        found = _last_object(ran.output) or {}
        if found.get("heartbeat_console") != want:
            raise _import_failure(found, f"heartbeat_console does not come from {want}: the sandbox is set up wrong, or"
                                         f" the package cannot be imported (exit {ran.code}): {_quoted_end(ran.output)}")
        proof.update(heartbeat_console=want, untrusted=["heartbeat_console"])
    return proof


def _quoted_end(output: str) -> str:
    """The last 400 characters of a proof run's output, fit for a terminal. What looks like a secret is hidden before
    the cut, by the rules of trust.py beside this script and within its limit; without them nothing of the output is
    quoted. Terminal codes are removed as hidden_twice does."""
    try:
        trust = _trust()
        shown = hidden_twice(output, lambda text: trust.within_limit(lambda: trust.shown_output(text.strip())))
    except Exception as exc:  # noqa: BLE001 - the refusal itself must still be said
        return f"(output not shown: scripts/trust.py could not be read, {type(exc).__name__})"
    return _plain(shown[-400:])


def _trust() -> Any:
    """trust.py beside this script, as a module."""
    spec = importlib.util.spec_from_file_location("sandbox_checks_trust", SCRIPT.with_name("trust.py"))
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


MISSING_MODULE = re.compile(r"ModuleNotFoundError: No module named '([\w.]{1,100})'")


def _import_failure(found: dict[str, Any], message: str) -> Refused:
    """The refusal of an import proof whose last line gave ``found``: ImportFailed when that says the import raised. The
    quoted output may have lost that line, so the result says it in fields of their own (handoff.py reads them). A
    missing module is named only when it is a module's name of at most 100 characters and nothing in it looks like a
    secret. Without trust.py neither is said: nothing of the output is quoted then."""
    if "error" not in found:
        return Refused(message)
    try:
        named = MISSING_MODULE.match(str(found["error"]))
        trust = _trust()
    except Exception:  # noqa: BLE001 - the refusal itself must still be said
        return Refused(message)
    missing = named[1] if named and trust.shown_output(named[1]) == named[1] else None
    return ImportFailed(message, missing)


def _check_missing(output: str) -> str | None:
    """The first module that a failed check's output says was not found, read from all of it, before anything is hidden
    or cut (handoff.py reads the field). The tested code chose it, so it is named only as _import_failure's is. The
    Console's own package and Python's are passed over: no install brings those. Without trust.py none is named."""
    try:
        trust = _trust()
        for name in islice(dict.fromkeys(MISSING_MODULE.findall(ANSI.sub("", output))), LISTED):
            top = name.split(".")[0]
            if top and top != "heartbeat_console" and top not in sys.stdlib_module_names \
                    and trust.shown_output(name) == name:
                return name
    except Exception:  # noqa: BLE001 - the check's result must still be said, and its tail says what failed
        return None
    return None


def _last_object(output: str) -> dict[str, Any] | None:
    """The JSON object on the last line of a proof run's output."""
    try:
        found = json.loads((output.strip().splitlines() or [""])[-1])
    except ValueError:
        return None
    return found if isinstance(found, dict) else None


def _plain(text: str) -> str:
    """Text the code under test may have chosen, fit for a terminal: control characters and line ends spelled out."""
    return "".join(ch if ch.isprintable() else ascii(ch)[1:-1] for ch in text)


# --------------------------------------------------------------------------- reading the output

# The terminal codes that are removed, so that none parts a secret's name from its value: ESC [ ones (with colons too),
# strings (ESC ] and ESC P, X, ^, _, ended on their own line) and the short ones. It takes only known forms: whatever
# follows a stray ESC could be the start of a secret's name, and removing that would show the secret. For the same
# reason a string stays when it ends where a value could follow or names a private key. So does ESC ] 52, which writes
# the clipboard: it is shown spelled out. A string can still hold a label, and any code can keep two words apart, so
# output is never hidden with these removed at once: see hidden_twice. ESC [hidden] is no code: it is a bare ESC before
# the mark that took a value's place.
CSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")  # the plain ESC [ codes, colours among them
ANSI = re.compile(
    r"\x1b(?:"
    r"\[(?!hidden\])(?:[<=>](?=\d))?[0-9;?]*(?:(?<=\d):[0-9;:]*)?(?:[A-Za-z@~]|(?<=\d) q|!p)"
    r"|\](?!52;)(?![^\x07\x1b\n]*PRIVATE KEY)[^\x07\x1b\n]*(?<![=:\s])(?:\x07|\x1b\\)"
    r"|[PX^_](?![^\x07\x1b\n]*PRIVATE KEY)[^\x07\x1b\n]*(?<![=:\s])\x1b\\"
    r"|[()*+][AB012]|#[3-8]|%[G@]|[78=>]|[DEHMc](?![A-Za-z]))")
# Removing a code can leave another one, made of what stood around it. hidden_twice follows that this many deep, and
# shows nothing of an output that goes deeper: the code under test writes it, and each layer is a pass over all of it.
CODE_LAYERS = 8
PYTEST_FINAL = re.compile(r"(?P<counts>\d+ \w+(?:, \d+ \w+)*) in [\d.]+s(?: \([\d:]+\))?")
PYTEST_WORDS = {"error": "errors", "warning": "warnings"}


def parse_pytest(output: str) -> tuple[dict[str, int], str]:
    """pytest's final line, e.g. "1 failed, 950 passed, 3 skipped in 29.55s" -> counts and "1 failed, ..."."""
    for line in reversed(ANSI.sub("", output).splitlines()):
        m = PYTEST_FINAL.fullmatch(line.strip().strip("=").strip())
        if m:
            counts = {}
            for part in m["counts"].split(", "):
                n, word = part.split(" ", 1)
                counts[PYTEST_WORDS.get(word, word)] = int(n)
            return counts, m["counts"]
    return {}, ""


VITEST_TESTS = re.compile(r"\s*Tests\s+(?P<parts>.+?)\s+\((?P<total>\d+)\)\s*")
VITEST_FILES = re.compile(r"\s*Test Files\s+.+?\s+\((?P<total>\d+)\)\s*")
VITEST_LINE_LIMIT = 500  # characters; the two patterns above take time that grows with the cube of a line's length
# ...and that is slow even under the limit for runs of spaces, over many lines. A run over three is cut to three, which
# both patterns read as they read the longer one: three is the least that `\s+.+?\s+` can be made of.
VITEST_SPACES = re.compile(r"\s{4,}")
TSC_ERROR = re.compile(r"\berror TS\d+:")
OXLINT_FOUND = re.compile(r"Found (?P<warnings>\d+) warnings? and (?P<errors>\d+) errors?")


def _n(count: int, word: str) -> str:
    return f"{count} {word}{'' if count == 1 else 's'}"


def parse_vitest(output: str) -> tuple[dict[str, int], str]:
    """vitest's "Tests  1 failed | 342 passed (343)" and "Test Files ... (27)" lines. A count line over
    VITEST_LINE_LIMIT is not read and leaves its count unknown, so that an earlier line does not stand in for it."""
    counts: dict[str, int] = {}
    files = None
    for line in ANSI.sub("", output).splitlines():
        if len(line) > VITEST_LINE_LIMIT:
            start = line.lstrip()
            if start.startswith("Tests"):
                counts = {}
            elif start.startswith("Test Files"):
                files = None
        elif m := VITEST_FILES.fullmatch(short := VITEST_SPACES.sub("   ", line)):
            files = int(m["total"])
        elif m := VITEST_TESTS.fullmatch(short):
            counts = {word: int(n) for n, word in re.findall(r"(\d+) (\w+)", m["parts"])}
    if not counts:
        return {}, ""
    summary = ", ".join(f"{n} {word}" for word, n in counts.items())
    return counts, summary + (f" ({_n(files, 'file')})" if files is not None else "")


def parse_tsc(output: str) -> tuple[dict[str, int], str]:
    """tsc -b prints nothing when clean, one "file(line,col): error TSnnnn: ..." line per error otherwise."""
    errors = len(TSC_ERROR.findall(ANSI.sub("", output)))
    return {"errors": errors}, _n(errors, "error")


def parse_oxlint(output: str) -> tuple[dict[str, int], str]:
    """oxlint's "Found 7 warnings and 0 errors." line."""
    m = OXLINT_FOUND.search(ANSI.sub("", output))
    if not m:
        return {}, ""
    errors, warnings = int(m["errors"]), int(m["warnings"])
    return {"errors": errors, "warnings": warnings}, f"{_n(errors, 'error')}, {_n(warnings, 'warning')}"


PARSERS = {"pytest": parse_pytest, "vitest": parse_vitest, "tsc": parse_tsc, "oxlint": parse_oxlint}

# The words a count may be shown with. The code under test writes the lines the counts are read from, so any other word
# could be anything, a secret too. "expected" is vitest's "expected fail".
COUNT_WORDS = frozenset({"passed", "failed", "skipped", "deselected", "xfailed", "xpassed", "error", "errors",
                         "warning", "warnings", "rerun", "todo", "expected"})


def shown_counts(counts: dict[str, int], summary: str) -> tuple[dict[str, int], str]:
    """A parser's counts and summary without any word that is not in COUNT_WORDS. Only what is shown or recorded:
    `judge` is given what the parser read."""
    body, paren, files = summary.partition(" (")
    body = ", ".join(part for part in body.split(", ") if part.partition(" ")[2] in COUNT_WORDS)
    return {word: n for word, n in counts.items() if word in COUNT_WORDS}, body + paren + files if body else ""


KILLED = (-9, 137)  # bwrap killed with the rest; only the program inside it


def judge(kind: str, ran: Ran, counts: dict[str, int]) -> tuple[bool, str]:
    """(passed, why not): exit 0 and no failure or error counted; a test check also needs one passing test, and
    oxlint its count."""
    if ran.code is None:
        return False, ran.stopped or f"stopped after {CHECK_TIMEOUT:g} s"
    if ran.code in KILLED:
        limit = _size(memory_limit(kind, memory()[0]))
        return False, f"exit {ran.code}: killed, as at the memory limit (MemoryMax={limit})"
    if ran.code != 0:
        return False, f"exit {ran.code}"
    if counts.get("failed") or counts.get("errors"):
        return False, "failures reported with exit 0"
    if kind in ("pytest", "vitest") and not counts.get("passed"):
        return False, "no passing test in the output"
    if kind == "oxlint" and "errors" not in counts:
        return False, "no count in the output"
    return True, ""


def tail(output: str, lines: int = TAIL_LINES) -> str:
    return "\n".join(_plain(line.expandtabs()) for line in ANSI.sub("", output).rstrip().splitlines()[-lines:])


def hidden_twice(output: str, hide: Callable[[str], str]) -> str:
    """``output`` as ``hide`` shows it, read so that a code ANSI knows does not part a secret's name from its value
    (merge_gate.py uses it too). It is hidden with only the CSI codes removed. Then the other codes are removed one layer
    at a time until none is left, and it is hidden again after each layer: what a rule finds while a code is there is
    gone before that code is. Codes nested more than CODE_LAYERS deep leave nothing to show."""
    shown = hide(CSI.sub("", output))
    for layer in range(CODE_LAYERS + 1):  # the last pass only finds that nothing is left
        bare, removed = ANSI.subn("", shown)
        if not removed:
            return shown
        if layer < CODE_LAYERS:
            # a line that was cut is still long, so another reading can cut inside its mark and leave a piece of it
            shown = re.sub(r"(?: \[rest(?: not)?)+(?= \[rest not read\])", "", hide(bare))
    return "(output unknown, not shown: its terminal codes are nested too deep)"


def _hidden_check_output(output: str) -> str:
    """All of a check's output with what looks like a secret hidden, to be cut by `tail` and never before. By the rules
    of trust.py beside this script, within its limit; without them none of the output is shown."""
    try:
        return hidden_twice(output, _trust().shown_check_output)
    except Exception as exc:  # noqa: BLE001 - never the output; the check's result must still be said
        return f"(output unknown, not shown: scripts/trust.py failed, {type(exc).__name__})"


# --------------------------------------------------------------------------- the command


def main_checkout() -> Path:
    """The main checkout's own copy of this script checks against the checkout it is in, and nothing in the
    environment can change that. Any other copy (a worktree's, which its agent can edit) has to be told, with
    HEARTBEAT_CONSOLE_MAIN, and its result says that it is not the main checkout's."""
    own, named = SCRIPT.parents[1], os.environ.get("HEARTBEAT_CONSOLE_MAIN")
    if (own / ".git").is_dir():
        if named and Path(named).resolve() != own:
            raise Refused(f"HEARTBEAT_CONSOLE_MAIN names {named}, but this is the own copy of the main checkout {own}"
                          f" and checks only against that one")
        return own
    if not named:
        raise Refused(f"{SCRIPT} is not the main checkout's own copy, and a worktree's can be edited by its agent: run"
                      f" {OWN_PLACE} in the main checkout (or name that checkout in HEARTBEAT_CONSOLE_MAIN; the result"
                      f" is then no evidence)")
    return Path(named).resolve()


def resolve_worktree(arg: str, main: Path) -> tuple[Path, str]:
    """(the worktree's real path, its branch) when arg is a linked worktree of main; else Refused.

    git runs only in the main checkout, whose config the operator owns. A worktree's .git pointer and anything
    it names could have been written by an agent, so they are read as text and checked against main's own
    bookkeeping, never handed to git.
    """
    wt = Path(arg).resolve()
    if not wt.is_dir():
        raise Refused(f"{arg} is not a folder")
    if not (main / ".git").is_dir():
        raise Refused(f"the main checkout {main} has no .git folder (HEARTBEAT_CONSOLE_MAIN names it)")
    if wt == main:
        raise Refused(f"{wt} is the main checkout, not a job worktree: run the checks in a linked worktree")
    listed = [e for e in _git_worktrees(main)[1:]  # [0] is the main worktree
              if e.get("worktree") and Path(e["worktree"]).resolve() == wt]
    if not listed:
        raise Refused(f"{wt} is not a linked worktree of {main} (git worktree list)")
    pointer = wt / ".git"
    try:
        info = os.lstat(pointer)
        plain, names = stat.S_ISREG(info.st_mode), info.st_nlink
        text = pointer.read_text(encoding="utf-8") if plain else ""
    except (OSError, UnicodeDecodeError):
        plain, names, text = False, 0, ""
    if not plain:
        raise Refused(f"{pointer} is not a plain .git pointer file")
    if names != 1:  # the sandbox binds only this name read-only
        raise Refused(f"{pointer} has {names} names (hard links): a check could rewrite it through another one")
    admin = _named_path(wt, text.removeprefix("gitdir:").strip()) if text.startswith("gitdir:") else None
    if admin is None or admin.parent != (main / ".git" / "worktrees").resolve() or not _points_back(admin, pointer):
        raise Refused(f"{pointer} does not point at this worktree's own folder under {main / '.git' / 'worktrees'}"
                      f" (a rewritten pointer?): {text.strip()[:200]!r}")
    branch = listed[0].get("branch", "").removeprefix("refs/heads/")
    return wt, branch or ("(detached)" if "detached" in listed[0] else "(unknown)")


def _named_path(base: Path, text: str) -> Path | None:
    """A path as git writes it in .git and gitdir files: absolute, or relative to the file's folder."""
    return (base / text).resolve() if text else None


def _points_back(admin: Path, pointer: Path) -> bool:
    """git's own record in <main>/.git/worktrees/<name>/gitdir names this worktree's .git file."""
    try:
        back = (admin / "gitdir").read_text(encoding="utf-8").strip()
    except (OSError, UnicodeDecodeError):
        return False
    return _named_path(admin, back) == pointer.resolve()


def _git(main: Path, *args: str) -> str:
    """git's output, run in the main checkout only; else Refused. An agent can run `git replace` from its worktree,
    after which git would show another commit's files under the id of the one tested."""
    env = {"PATH": SYSTEM_PATH, "LANG": "C.UTF-8", "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": "/dev/null",
           "GIT_NO_REPLACE_OBJECTS": "1"}
    try:
        done = subprocess.run([GIT, "-C", str(main), *args], env=env, stdin=subprocess.DEVNULL, capture_output=True,
                              timeout=30)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise Refused(f"git {args[0]} could not run in {main}: {exc}") from None
    if done.returncode != 0:
        raise Refused(f"git {args[0]} failed in {main}: {_quoted_end(done.stderr.decode('utf-8', 'replace'))}")
    return done.stdout.decode("utf-8", "surrogateescape")


def _git_worktrees(main: Path) -> list[dict[str, str]]:
    """`git worktree list --porcelain -z` in the main checkout, one dict per worktree (the main one first)."""
    entries: list[dict[str, str]] = [{}]
    for field in _git(main, "worktree", "list", "--porcelain", "-z").split("\0"):
        if field:
            key, _, value = field.partition(" ")
            entries[-1][key] = value
        elif entries[-1]:
            entries.append({})
    return [e for e in entries if e]


# --------------------------------------------------------------------------- the tree that was tested

LINK, FOLDER, OTHER = "120000", "040000", "000000"  # beside git's 100644 and 100755; OTHER: a pipe, socket or device
UNREADABLE = "unreadable"


@dataclass(frozen=True)
class Item:
    """One path in the worktree, as it is on disk. A link is never followed."""

    mode: str  # git's: 100644, 100755, LINK or FOLDER (OTHER for the rest)
    sha256: str  # of a file's content or a link's text; empty for the rest
    blob: str  # git's object id for the same bytes
    stamp: tuple[int, ...]  # moves on any write, even one that puts content, size and mtime back (ctime)


def read_tree(wt: Path, algorithm: str = "sha1") -> dict[str, Item]:
    """Every path in the worktree, ignored files and the .git pointer included. `algorithm`: what git's object ids
    use in this repo. Refused over TREE_BYTES, TREE_PATHS or TREE_SECONDS: an agent made these files, and no sandbox
    holds this."""
    tree: dict[str, Item] = {}
    waiting = ["."]
    size, until = 0, time.monotonic() + TREE_SECONDS
    while waiting:
        rel = waiting.pop()
        path = os.path.join(wt, rel)
        info = os.lstat(path)
        mode, sha256, blob = _git_mode(info.st_mode), "", ""
        size += info.st_size if stat.S_ISREG(info.st_mode) else 0
        over = (f"{TREE_BYTES / (1 << 30):g} GiB" if size > TREE_BYTES else
                f"{TREE_PATHS} files and folders" if len(tree) + len(waiting) >= TREE_PATHS else "")
        if over:
            raise Refused(f"the worktree holds more than {over}, with the files git ignores (seen at {_plain(rel)}):"
                          f" take out what does not belong in it")
        _in_time(until)
        try:
            if mode == FOLDER:
                with os.scandir(path) as entries:
                    waiting += [entry.name if rel == "." else f"{rel}/{entry.name}"
                                for entry in islice(entries, TREE_PATHS)]
            elif mode != OTHER:  # opening a pipe would wait for a writer
                sha256, blob = _digests(path, info, algorithm, until)
        except PermissionError:
            sha256 = UNREADABLE
        tree[rel] = Item(mode, sha256, blob,
                         (info.st_mode, info.st_size, info.st_mtime_ns, info.st_ctime_ns, info.st_ino))
    return tree


def _git_mode(mode: int) -> str:
    if stat.S_ISREG(mode):
        return "100755" if mode & stat.S_IXUSR else "100644"
    return LINK if stat.S_ISLNK(mode) else FOLDER if stat.S_ISDIR(mode) else OTHER


def _in_time(until: float) -> None:
    if time.monotonic() > until:
        raise Refused(f"reading the worktree took longer than {TREE_SECONDS:g} s: it holds too much, or something is"
                      f" still writing to it")


def _digests(path: str, info: os.stat_result, algorithm: str, until: float = float("inf")) -> tuple[str, str]:
    """(sha256, git's object id) of a file's content or a link's text, read in pieces."""
    if stat.S_ISLNK(info.st_mode):
        text = os.fsencode(os.readlink(path))
        return hashlib.sha256(text).hexdigest(), hashlib.new(algorithm, b"blob %d\0" % len(text) + text).hexdigest()
    sha256, blob = hashlib.sha256(), hashlib.new(algorithm, b"blob %d\0" % info.st_size)
    with open(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb", buffering=0) as file:
        while piece := file.read(1 << 20):
            _in_time(until)
            sha256.update(piece)
            blob.update(piece)
    return sha256.hexdigest(), blob.hexdigest()


def tree_hash(tree: dict[str, Item]) -> str:
    """sha256 over "<mode> <sha256>\\t<path>\\0" for every path but the .git pointer, in byte order, so any worktree
    that holds the same files has the same one."""
    total = hashlib.sha256()
    for rel in sorted(tree.keys() - {".", ".git"}, key=os.fsencode):
        total.update(f"{tree[rel].mode} {tree[rel].sha256}\t".encode() + os.fsencode(rel) + b"\0")
    return total.hexdigest()


def _parents(rel: str) -> list[str]:
    """The folders above a path, the topmost first: a/b/c -> a, a/b."""
    parts = rel.split("/")[:-1]
    return ["/".join(parts[:n]) for n in range(1, len(parts) + 1)]


def hidden_folders(tree: dict[str, Item]) -> list[str]:
    """The worktree folders to cover with an empty one: its own venv and node_modules, which the checks do not use,
    and every __pycache__, whose bytecode Python would run in place of the source beside it. Git ignores them all, so
    no diff shows a reviewer what is in them."""
    return sorted(rel for rel, item in tree.items()
                  if item.mode == FOLDER and (rel in NOT_USED or rel.rsplit("/", 1)[-1] == "__pycache__")
                  and not any(folder in NOT_USED for folder in _parents(rel)))


def linked_bytecode(tree: dict[str, Item]) -> list[str]:
    """Every __pycache__ that is a link: no folder can be mounted over one, so Python would run what is behind it."""
    return sorted(rel for rel, item in tree.items() if item.mode == LINK and rel.rsplit("/", 1)[-1] == "__pycache__"
                  and not any(folder in NOT_USED for folder in _parents(rel)))


def committed(main: Path, commit: str) -> dict[str, tuple[str, str]]:
    """{path: (mode, object id)} of every file in a commit, read by git in the main checkout."""
    files = {}
    for entry in _git(main, "ls-tree", "-r", "-z", "--full-tree", commit).split("\0"):
        meta, _, rel = entry.partition("\t")
        if rel and meta.split()[1] == "blob":
            files[rel] = meta.split()[0], meta.split()[2]
    return files


def differences(tree: dict[str, Item], files: dict[str, tuple[str, str]], wanted: Callable[[str], bool],
                hidden: Sequence[str]) -> list[dict[str, str]]:
    """[{path, change}] for each wanted path that is not on disk as it is in `files`; what is hidden is left out."""
    def seen(rel: str) -> bool:
        return wanted(rel) and not any(folder in hidden for folder in _parents(rel))

    now = {rel: (item.mode, item.blob) for rel, item in tree.items()
           if item.mode != FOLDER and rel != ".git" and seen(rel)}
    then = {rel: entry for rel, entry in files.items() if seen(rel)}
    return [{"path": rel, "change": "added" if rel not in then else "deleted" if rel not in now else "changed"}
            for rel in sorted(now.keys() | then.keys()) if now.get(rel) != then.get(rel)]


def uncommitted(tree: dict[str, Item], files: dict[str, tuple[str, str]],
                hidden: Sequence[str]) -> list[dict[str, str]]:
    """What the checks can read that is not as committed, ignored files included: the commit's diff does not show
    it. A folder with nothing committed in it is one line."""
    known = {folder for rel in files for folder in _parents(rel)}
    rows: dict[str, dict[str, str]] = {}
    for row in differences(tree, files, lambda rel: True, hidden):
        path = next((f"{folder}/" for folder in _parents(row["path"]) if folder not in known), row["path"])
        rows[path] = {"path": path, "change": row["change"]}
    return list(rows.values())


def changed_config(tree: dict[str, Item], main_files: dict[str, tuple[str, str]],
                   start_files: dict[str, tuple[str, str]], hidden: Sequence[str]) -> list[dict[str, str]]:
    """Check-config files that are not as in main, committed on the branch or not. "behind main": the branch left the
    file as it was when it started, and main changed it since."""
    own = {row["path"] for row in differences(tree, start_files, _is_config, hidden)}
    return [row if row["path"] in own else {**row, "change": "behind main"}
            for row in differences(tree, main_files, _is_config, hidden)]


def changes(before: dict[str, Item], after: dict[str, Item]) -> list[dict[str, str]]:
    """[{path, change}] between two readings of the worktree."""
    moved = [rel for rel in sorted(before.keys() | after.keys()) if before.get(rel) != after.get(rel)]
    above = {folder for rel in moved if rel != "." for folder in (".", *_parents(rel))}
    return [{"path": rel, "change": "added" if rel not in before else "deleted" if rel not in after else "changed"}
            for rel in moved  # a folder's times move with what is in it: name that, not the folder
            if not (rel in above and rel in before and rel in after and after[rel].mode == FOLDER)]


def _cut(rows: list[dict[str, str]]) -> list[dict[str, str]]:
    more = len(rows) - LISTED
    return rows if more <= 0 else [*rows[:LISTED], {"path": f"({more} more)", "change": NOT_LISTED}]


def _is_config(rel: str) -> bool:
    name = rel.rsplit("/", 1)[-1]
    return (any(fnmatch.fnmatchcase(name, pattern) for pattern in CONFIG_NAMES)
            or any(fnmatch.fnmatchcase(rel, pattern) for pattern in CONFIG_PATHS))


def _shown(row: dict[str, str]) -> str:
    return f"{row['change']} {_plain(row['path'])}"


# --------------------------------------------------------------------------- the run


def check_prerequisites(wt: Path, main: Path, groups: tuple[str, ...]) -> None:
    """What the sandbox binds from the main checkout, and the folders the checks run in; else Refused."""
    if not Path(BWRAP).is_file():
        raise Refused(f"bubblewrap is not installed at {BWRAP}")
    for folder in ("backend", "frontend", MOUNT_POINT):  # a mount or the cleanup could follow it somewhere else
        if (wt / folder).is_symlink():
            hint = "; the sandbox brings the main checkout's own" if folder == MOUNT_POINT else ""
            raise Refused(f"{wt / folder} is a symbolic link: remove the link first{hint}")
    venv = main / "backend" / ".venv"
    if not (venv / "bin" / "python").exists():
        raise Refused(f"no backend venv at {venv} (uv sync in the main checkout)")
    if "backend" in groups and not (wt / "backend").is_dir():
        raise Refused(f"{wt} has no backend folder")
    if "frontend" in groups:
        if not (wt / "frontend" / "package.json").is_file():
            raise Refused(f"{wt} has no frontend/package.json")
        node_modules = main / "frontend" / "node_modules"
        missing = [str(node_modules / ".bin" / tool) for tool, *_ in FRONTEND_TOOLS.values()
                   if not (node_modules / ".bin" / tool).exists()]
        missing += [str(node_modules / cache) for cache in FRONTEND_CACHES if not (node_modules / cache).is_dir()]
        if missing:  # the cache folders are mount points: bwrap cannot make them inside a read-only bind
            raise Refused(f"node_modules in the main checkout is not ready (npm ci, then the frontend checks once"
                          f" there): missing {', '.join(missing)}")


@contextlib.contextmanager
def _mount_point(wt: Path, wanted: bool) -> Iterator[bool]:
    """An empty frontend/node_modules for bwrap to mount over, made here when the worktree has none, so it does not
    count as a change during the run, and removed again. Both go through the frontend folder itself, held open: if its
    name is swapped for a link meanwhile, the cleanup does not follow it."""
    if not wanted or os.path.lexists(wt / MOUNT_POINT):
        yield False
        return
    frontend = os.open(wt / "frontend", os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.mkdir("node_modules", dir_fd=frontend)
        try:
            yield True
        finally:
            with contextlib.suppress(OSError):  # only while empty: whatever someone put there stays
                os.rmdir("node_modules", dir_fd=frontend)
    finally:
        os.close(frontend)


def _record_tree(main: Path, tree: dict[str, Item], commit: str, main_commit: str, hidden: Sequence[str],
                 say: Callable[[str], None], result: dict[str, Any]) -> None:
    """What was tested, written down before any of its code runs: the commit, a hash of the whole tree, and what a
    reviewer has to look at beside the commit's diff."""
    start = _git(main, "merge-base", main_commit, commit).strip()
    config = changed_config(tree, committed(main, main_commit), committed(main, start), hidden)
    result.update(commit=commit, tree=tree_hash(tree), main_commit=main_commit,
                  uncommitted=_cut(uncommitted(tree, committed(main, commit), hidden)), changed_config=_cut(config))
    result["needs_review"] = bool(result["uncommitted"] or result["changed_config"])
    say(f"tested: commit {commit}; tree sha256 {result['tree']}")
    for row in result["uncommitted"]:
        say(f"REVIEW  not as committed: {_shown(row)}")
    for row in result["changed_config"]:
        say(f"REVIEW  check config differs from main: {_shown(row)}")


def cmd_run(args: argparse.Namespace, run: Runner, say: Callable[[str], None], result: dict[str, Any]) -> int:
    main = main_checkout()
    wt, branch = resolve_worktree(args.worktree, main)
    result.update(worktree=str(wt), main=str(main), branch=branch)
    groups = ("backend", "frontend") if args.only == "all" else (args.only,)
    selected = [c for c in CHECKS if c.group in groups]
    if not selected:  # a run that checked nothing is never a pass
        raise Refused(f"no check selected by --only {args.only}")
    check_prerequisites(wt, main, groups)
    take_turn(str(wt))  # before anything is read: what is tested is the worktree as it is when its turn comes
    say(f"sandbox_checks: {wt} (branch {branch}; main checkout {main})")
    main_entry, *others = _git_worktrees(main)
    main_commit, commit = main_entry["HEAD"], next(e["HEAD"] for e in others if Path(e["worktree"]).resolve() == wt)
    algorithm = "sha1" if len(commit) == 40 else "sha256"
    script = result["script"]
    parallel = "backend" in groups and not args.serial and parallel_runner(main) is not None
    in_main = committed(main, main_commit)

    def as_committed(path: Path, rel: str) -> bool:
        mode, blob = in_main.get(rel, ("", ""))  # a link is not taken: its target could be anything
        return mode.startswith("100") and not path.is_symlink() and path.is_file() \
            and blob == _digests(str(path), os.lstat(path), algorithm)[1]

    own = SCRIPT == main / OWN_PLACE and as_committed(SCRIPT, OWN_PLACE)
    runner_own = not parallel or as_committed(main / RUNNER, RUNNER)
    script["main_copy"] = own and runner_own
    say(f"script: {SCRIPT}, " + ("the main checkout's committed copy" if script["main_copy"] else
                                 "NOT the main checkout's committed copy, so this run is not evidence")
        + ("" if runner_own else f" ({RUNNER} in the main checkout is not as committed)")
        + f"; sha256 {script['sha256']}")
    if "backend" in groups:
        say("backend pytest runs " + (f"in parallel, by the main checkout's {RUNNER}" if parallel else
                                      "serially: --serial" if args.serial else
                                      f"serially: no {RUNNER} could be read in the main checkout"))
    with _mount_point(wt, "frontend" in groups) as made:
        before = read_tree(wt, algorithm)
        found = {rel: item for rel, item in before.items() if not (made and rel == MOUNT_POINT)}
        unreadable = sorted(rel for rel, item in found.items() if item.sha256 == UNREADABLE)
        if unreadable:
            raise Refused(f"cannot read {unreadable[0]!r}, so the result could not say what was tested")
        linked = linked_bytecode(found)
        if linked:
            raise Refused(f"{_plain(linked[0])} is a symbolic link, and Python would run the bytecode behind it: remove"
                          f" the link first")
        hidden = hidden_folders(found)
        _record_tree(main, found, commit, main_commit, hidden, say, result)

        def changed_during(name: str) -> str:
            """Why no later check starts, once the worktree changed during `name`: its result would be about another
            tree. No check can write there, but an editor can, or an agent still at work."""
            result["changed_during_run"] = _cut(changes(before, read_tree(wt, algorithm)))
            for row in result["changed_during_run"]:
                say(f"FAIL  the worktree changed during {name}: {_shown(row)}")
            return f"not run: the worktree changed during {name}" if result["changed_during_run"] else ""

        proof = prove(wt, main, "backend" in groups, run, hidden, read_only=True)
        result["proof"] = proof
        say(f"sandbox proof: network: {' '.join(proof['interfaces'])} only · worktree: {proof['worktree']}"
            f" · .git pointer: {proof['git_pointer']}")
        if "heartbeat_console" in proof:
            say(f"heartbeat_console from {proof['heartbeat_console']} (said by the code under test: not proof)")
        blocked = changed_during("the sandbox proof")
        for check in selected:
            row: dict[str, Any] = {"name": check.name, "group": check.group, "ok": False, "exit": None, "seconds": 0.0,
                                   "summary": "", "counts": {}, "why": blocked, "tail": "", "output": None,
                                   "memory_limit": None, "not_run": False, "peak_memory_mib": None}
            if check.kind == "pytest":
                row["parallel"] = parallel
            result["checks"].append(row)
            if blocked:
                say(f"FAIL  {check.name:<16} {blocked}")
                continue
            chdir, command = check_command(check, wt, main, serial=not parallel)
            argv = sandbox_argv(wt, main, chdir, frontend=check.group == "frontend", hidden=hidden, read_only=True)
            try:
                ran = run(argv + command, CHECK_TIMEOUT)
            except ShortOfMemory as exc:
                row.update(summary="not run: too little free memory", why=str(exc), not_run=True)
                say(f"NOT RUN  {check.name:<16} {exc}")
                blocked = changed_during("the wait for memory")
                continue
            # each pytest process read the runner from disk again: compare it once more
            if check.kind == "pytest" and parallel and runner_own and not as_committed(main / RUNNER, RUNNER):
                script["main_copy"] = False
                say(f"script: {RUNNER} in the main checkout is no longer as committed, so this run is not evidence")
            counts, summary = PARSERS[check.kind](ran.output)
            ok, why = judge(check.kind, ran, counts)
            counts, summary = shown_counts(counts, summary)
            if ran.code in KILLED:  # whatever it had printed by then is no result
                counts, summary = {}, "hit its memory limit: no test result"
                row["memory_limit"] = _size(memory_limit(check.kind, memory()[0]))
            blocked = changed_during(check.name)
            if blocked:
                ok, why = False, "; ".join(filter(None, (why, "the worktree changed meanwhile")))
            hidden_output = "" if ok else _hidden_check_output(ran.output)  # once, for the tail and the kept file
            row.update(ok=ok, exit=ran.code, seconds=round(ran.seconds, 1), summary=summary, counts=counts, why=why,
                       tail=tail(hidden_output),
                       peak_memory_mib=None if ran.peak is None else ran.peak >> 20)
            say(f"{_verdict(row)}  {check.name:<16} {summary or '(no counts)':<40} {ran.seconds:6.1f} s"
                + ("" if ok else f"  ({why})"))
            if not ok:
                result["import_missing"] = result["import_missing"] or _check_missing(ran.output)
                say(f"--- {check.name}: last {TAIL_LINES} lines ---\n{row['tail']}\n---")
                if result["record"]:
                    row["output"] = _keep_output(Path(result["record"]), check, hidden_output)
                    say(f"full output: {row['output']}")
    failed = [row["name"] for row in result["checks"] if not row["ok"]]
    total = len(result["checks"])
    say(f"sandbox_checks: {total - len(failed)} of {total} checks passed"
        + (f"; not passed: {', '.join(failed)}" if failed else "")
        + ("; a reviewer must look at the REVIEW lines" if result["needs_review"] else ""))
    return EXIT_FAILED if failed else EXIT_OK


# --------------------------------------------------------------------------- the record


def _verdict(row: dict[str, Any]) -> str:
    if row.get("ok") is True:
        return "PASS"
    return "NOT RUN" if row.get("not_run") else "LIMIT" if row.get("memory_limit") else "FAIL"


def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _recorded(folder: Path) -> list[int]:
    return sorted(int(path.stem) for path in folder.glob("*.json") if path.stem.isdecimal())


def record_folder(folder: Path, worktree: Path) -> Path:
    """The folder's real path; Refused inside the worktree."""
    folder = folder.resolve()
    if folder.is_relative_to(worktree.resolve()):
        raise Refused(f"the record has to be outside the worktree, or whoever works there could change it: {folder}")
    return folder


def open_record(folder: Path, worktree: Path) -> Path:
    """A new <folder>/<n>.json, made before the run, so that one that is cut off leaves a mark. None is written over."""
    folder = record_folder(folder, worktree)
    try:
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        number = max(_recorded(folder), default=0) + 1
        while True:
            with contextlib.suppress(FileExistsError):  # another run took the number just now
                record = folder / f"{number}.json"
                os.close(os.open(record, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600))
                return record
            number += 1
    except OSError as exc:
        raise Refused(f"cannot keep a record in {folder}: {exc}") from None


def _write(path: Path, text: str) -> None:
    """All of it or nothing: a reader never sees half a record."""
    partial = path.with_name(f"{path.name}.partial")
    file = os.open(partial, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600)
    with open(file, "w", encoding="utf-8") as out:
        out.write(text)
    os.replace(partial, path)


def _keep_output(record: Path, check: Check, output: str) -> str:
    """What a failing check printed (the last OUTPUT_KEPT bytes of it), its secrets already hidden, fit for a terminal,
    in a file by the record."""
    path = record.with_name(f"{record.stem}-{check.kind}.txt")
    _write(path, tail(output, 0) + "\n")  # 0: every line
    return str(path)


def why_not(rec: dict[str, Any], tree: str | None) -> list[str]:
    """Why a recorded run says nothing about its worktree, whose tree hash now is `tree` (None: it cannot be read).
    Cameron Wells's rule in docs/SANDBOX_CHECKS.md, as far as a program can check it; reading the diff stays."""
    if not rec["finished_at"]:
        return ["the run has not finished: it is still going, or was cut off"]
    passed = {row["name"]: row["ok"] is True for row in rec["checks"]}
    failed = [name for name, ok in passed.items() if not ok]
    missing = [check.name for check in CHECKS if check.name not in passed]
    reasons = []
    if failed:
        reasons.append(f"not passed: {', '.join(failed)}")
    elif rec["ok"] is not True:
        reasons.append(str(rec["error"] or f"the run ended with exit {rec['exit']}"))
    if missing:
        reasons.append(f"not run: {', '.join(missing)}")
    if rec["script"]["main_copy"] is not True:
        runner = any(row.get("parallel") for row in rec["checks"])
        reasons.append(f"it was made by {rec['script']['path']}, which is not the main checkout's committed copy"
                       + (f", or {RUNNER} there was not as committed" if runner else ""))
    if any(row["change"] == NOT_LISTED for row in [*rec["uncommitted"], *rec["changed_config"]]):
        reasons.append(f"it names only the first {LISTED} files that a reviewer has to read")
    if tree is None:
        reasons.append("its worktree cannot be read")
    elif tree != rec["tree"]:
        reasons.append("the worktree has changed since")
    return reasons


def cmd_show(args: argparse.Namespace, run: Runner, say: Callable[[str], None], result: dict[str, Any]) -> int:
    """The last run in a record folder, and whether it counts for its worktree as it is now."""
    folder = Path(args.folder)
    numbers = _recorded(folder)
    if not numbers:
        raise Refused(f"no run is recorded in {folder}")
    path = folder / f"{numbers[-1]}.json"
    rec: Any = None
    try:
        rec = json.loads(path.read_text(encoding="utf-8"))
        try:
            tree = tree_hash(read_tree(Path(rec["worktree"])))
        except (Refused, OSError, TypeError):
            tree = None
        reasons = why_not(rec, tree)
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        reasons = [f"the record is damaged ({type(exc).__name__})"]
    result.update(record=str(path), runs=len(numbers), why_not=reasons, run=rec)
    if not isinstance(rec, dict):
        rec = {}
    rows = rec.get("checks") or []
    say(f"{path} (run {numbers[-1]}), {rec.get('started_at')} to {rec.get('finished_at')}:"
        f" {sum(row.get('ok') is True for row in rows)} of {len(rows)} checks passed")
    for row in rows:
        say(f"{_verdict(row)}  {row.get('name'):<16} {row.get('summary') or row.get('why')}")
    say(f"tested: commit {rec.get('commit')}; tree sha256 {rec.get('tree')}")
    for what, key in (("not as committed", "uncommitted"), ("check config differs from main", "changed_config")):
        for row in rec.get(key) or []:
            say(f"REVIEW  {what}: {_shown(row)}")
    say(f"it does NOT count for the worktree as it is now: {'; '.join(reasons)}" if reasons else
        "it counts for the worktree as it is now, beside a reviewed diff")
    return EXIT_FAILED if reasons else EXIT_OK


def cmd_ready(args: argparse.Namespace, run: Runner, say: Callable[[str], None], result: dict[str, Any]) -> int:
    """What a run would refuse before it starts anything: dispatch.py asks before it gives a job the command."""
    main = main_checkout()
    wt, branch = resolve_worktree(args.worktree, main)
    check_prerequisites(wt, main, ("backend", "frontend"))
    check_limits()
    if args.record is not None:
        record_folder(Path(args.record), wt)
    say(f"ready: {wt} (branch {branch}; main checkout {main})")
    return EXIT_OK


# --------------------------------------------------------------------------- the command line


class _Parser(argparse.ArgumentParser):
    def error(self, message: str):  # type: ignore[override]
        raise Usage(message)


def _parse(argv: list[str]) -> argparse.Namespace:
    parser = _Parser(prog="sandbox_checks.py", description="Run the Console's checks in bwrap (see the docstring).")
    sub = parser.add_subparsers(dest="command", parser_class=_Parser)
    run = sub.add_parser("run", help="run the checks against one linked worktree")
    run.add_argument("worktree")
    run.add_argument("--only", choices=("backend", "frontend", "all"), default="all")
    run.add_argument("--serial", action="store_true", help="run the backend tests with plain pytest, one at a time")
    run.add_argument("--record", metavar="FOLDER", help="keep the result there, outside the worktree")
    run.add_argument("--json", action="store_true")
    ready = sub.add_parser("ready", help="say what a run would refuse, and start nothing")
    ready.add_argument("worktree")
    ready.add_argument("--record", metavar="FOLDER", help="where the run is to keep its result")
    ready.add_argument("--json", action="store_true")
    show = sub.add_parser("show", help="the last recorded run, and whether it counts for its worktree as it is now")
    show.add_argument("folder")
    show.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    if not args.command:
        raise Usage("a command is required: run, ready or show")
    return args


COMMANDS = {"run": cmd_run, "ready": cmd_ready, "show": cmd_show}


def main(argv: list[str] | None = None, run: Runner = run_sandboxed, out: TextIO = sys.stdout,
         err: TextIO = sys.stderr) -> int:
    raw = list(sys.argv[1:] if argv is None else argv)
    as_json = "--json" in raw
    script = {"path": str(SCRIPT), "sha256": hashlib.sha256(SCRIPT.read_bytes()).hexdigest(), "main_copy": False}
    result: dict[str, Any] = {"ok": False, "script": script,
                              "worktree": None, "main": None, "branch": None, "commit": None, "tree": None,
                              "main_commit": None, "uncommitted": [], "changed_config": [], "needs_review": False,
                              "proof": None, "checks": [], "changed_during_run": [],
                              "import_failed": False, "import_missing": None,
                              "started_at": _now(), "finished_at": None, "record": None}
    record: Path | None = None

    def say(line: str) -> None:
        if not as_json:
            print(line, file=out, flush=True)

    error = reason = None
    try:
        args = _parse(raw)
        if args.command != "run":
            result = {"ok": False}  # not a run's answer, so it must not look like one
        elif args.record is not None:
            record = open_record(Path(args.record), Path(args.worktree))
            result.update(record=str(record), reason="unfinished")
            _write(record, json.dumps(result, indent=1) + "\n")
        code = COMMANDS[args.command](args, run, say, result)
    except Usage as exc:
        code, error = EXIT_USAGE, str(exc)
    except Refused as exc:
        code, error = EXIT_REFUSED, f"refused: {exc}"
        if isinstance(exc, ImportFailed):
            result.update(import_failed=True, import_missing=exc.missing)
    except Exception as exc:  # noqa: BLE001 - an answer, never a traceback, for whoever parses --json
        code, error, reason = EXIT_FAILED, f"unexpected {type(exc).__name__}: {exc}", "error"
    finally:
        leave_line()
    result.update(ok=code == EXIT_OK, exit=code, error=error, reason=reason or REASONS.get(code))
    if "finished_at" in result:
        result["finished_at"] = _now()
    if record is not None:
        try:
            _write(record, json.dumps(result, indent=1) + "\n")
            say(f"recorded: {record}")
        except OSError as exc:
            error = f"the run ended with exit {code}, but its result could not be recorded: {exc}"
            code = EXIT_FAILED
            result.update(ok=False, exit=code, error=error, reason="error")
    if as_json:
        print(json.dumps(result), file=out)
    elif error:
        print(f"sandbox_checks: {error}", file=err)
    return code


if __name__ == "__main__":
    raise SystemExit(main())
