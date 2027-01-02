#!/usr/bin/env python3
"""Run the backend tests over several pytest processes and print one total.

  <backend venv>/bin/python scripts/parallel_tests.py [-j N] [--timeout S] [--memory-gb G] [--serial FILE]...
                                                     [-o NAME=VALUE]...

First one pytest process collects the whole suite, as a serial run would. Then every test file runs in a pytest
process of its own, N at a time, with its own TMPDIR (and so its own tmp_path). The files in SERIAL, and any named
with --serial, run afterwards, one at a time.

A run passes only if every file reported an outcome for exactly the tests the serial collection found in it and no
test failed. A process that dies, times out, collects nothing or exits non-zero is a failure.

The last line has the shape of pytest's own ("12 passed, 1 skipped in 3.21s") and counts as pytest does, so what reads
pytest's output can read this and its passed, failed and skipped are a serial run's; "N errors" adds the files that did
not report to pytest's errors. Warnings and deselected tests are not counted. The TOTAL line above it gives each test
one outcome: a setup or teardown error is failed there, an expected failure skipped.

Ctrl-C, SIGTERM and SIGHUP stop every test process first. A runner that is killed outright cannot, so each pytest
process also has a deadline of its own.

Exit codes: 0 passed, 1 not passed, 2 usage, 130 interrupted. Stdlib only; pytest comes from the interpreter that
runs this script. It removes only its own old run folders; pytest itself keeps the last three temporary folders of
each file.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import threading
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

SCRIPT = Path(__file__).resolve()

# Test files that must not share the machine with other test processes (paths relative to backend/).
SERIAL = {
    "tests/test_sandbox_checks_script.py": "starts real sandboxes, each allowed half of the machine's memory, and"
                                           " checks how fast runaway ones are stopped",
    "tests/test_voice_roundtrip.py": "the speech model uses every core and much memory, and the first run downloads it"
                                     " into a shared cache",
}
# Estimates, not one worker's peak: the serial suite took 1496 MiB with its kept folders (docs/SANDBOX_CHECKS.md), and
# tests start git, Python and node children of their own.
WORKER_MIB = 640
RESERVE_MIB = 1024
MEMORY_GB = 6.0
TIMEOUT = 600.0  # seconds for one file
GRACE = 30  # seconds a pytest process may outlive --timeout before the kernel ends it
TAIL_LINES = 40
LISTED = 30
KEPT_RUNS = 5  # run folders, with their logs
YOUNG = 3600  # seconds; a run folder changed since may belong to a run that is still going
SIGNALS = (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)


def default_jobs(cpus: int | None = None, memory_gb: float = MEMORY_GB) -> int:
    """Half of the threads, and no more workers than fit under the memory cap."""
    if cpus is None:
        cpus = os.process_cpu_count() or 1
    fit = int((memory_gb * 1024 - RESERVE_MIB) // WORKER_MIB)
    return max(1, min(cpus // 2, fit))


# --------------------------------------------------------------------------- inside a pytest process


class Recorder:
    """A pytest plugin that writes down what was collected and how each test ended."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.collected: list[str] = []
        self.outcomes: dict[str, str] = {}
        self.skips: dict[str, str] = {}
        self.collection_errors: list[str] = []
        self.categories: Counter[str] = Counter()  # as pytest's own last line counts: by report, not by test
        self.config: Any = None

    def pytest_configure(self, config: Any) -> None:
        self.config = config

    def pytest_collectreport(self, report: Any) -> None:
        if report.failed:
            self.collection_errors.append(report.nodeid)

    def pytest_collection_finish(self, session: Any) -> None:
        self.collected = [item.nodeid for item in session.items]

    def pytest_runtest_logreport(self, report: Any) -> None:
        category = self.config.hook.pytest_report_teststatus(report=report, config=self.config)[0]
        if category:  # empty for a setup or teardown that went well
            self.categories[category] += 1
        before = self.outcomes.get(report.nodeid)
        if report.failed:  # in setup, call or teardown
            self.outcomes[report.nodeid] = "failed"
        elif report.skipped and before != "failed":  # xfail included
            self.outcomes[report.nodeid] = "skipped"
            why = report.longrepr[2] if isinstance(report.longrepr, tuple) else getattr(report, "wasxfail", "")
            self.skips[report.nodeid] = str(why)
        elif report.when == "call" and before is None:
            self.outcomes[report.nodeid] = "passed"

    def pytest_sessionfinish(self, session: Any) -> None:
        report = {"collected": self.collected, "outcomes": self.outcomes, "skips": self.skips,
                  "collection_errors": self.collection_errors, "categories": self.categories}
        partial = self.path.with_suffix(".tmp")
        partial.write_text(json.dumps(report), encoding="utf-8")
        partial.replace(self.path)


def worker(report: str, deadline: str, args: list[str]) -> int:
    # For a runner that was killed and so can stop nothing. The kernel acts on the alarm, so a stuck process dies
    # too; pytest's faulthandler would not do, as pytest cancels that timer after a failing test.
    signal.signal(signal.SIGALRM, signal.SIG_DFL)
    signal.alarm(int(deadline))
    sys.path[0] = os.getcwd()  # as `python -m pytest` has it, not this script's folder
    sys.argv = ["pytest", *args]
    import pytest

    return int(pytest.main(args, plugins=[Recorder(Path(report))]))


# --------------------------------------------------------------------------- running the processes


@dataclass
class Ran:
    code: int
    seconds: float
    timed_out: bool
    report: dict[str, Any] | None
    log: Path


class Processes:
    """Starts pytest processes, each the leader of a process group, so a stuck one dies with what it started."""

    def __init__(self, backend: Path, run_dir: Path, temp_root: Path, timeout: float, ini: list[str]) -> None:
        self.backend, self.run_dir, self.temp_root, self.timeout = backend, run_dir, temp_root, timeout
        self.ini = [word for value in ini for word in ("-o", value)]
        self.live: set[subprocess.Popen[bytes]] = set()
        self.lock = threading.Lock()
        self.stopping = False

    def run(self, slot: str, args: list[str]) -> Ran:
        temp = self.temp_root / slot
        temp.mkdir(mode=0o700, exist_ok=True)
        report, log = self.run_dir / f"{slot}.json", self.run_dir / f"{slot}.log"
        deadline = str(int(self.timeout) + GRACE)
        argv = [sys.executable, str(SCRIPT), "--worker", str(report), deadline, "-p", "no:cacheprovider", *self.ini, *args]
        env = {**os.environ, "TMPDIR": str(temp)}
        start, timed_out = time.monotonic(), False
        with log.open("wb") as out:  # a file, not a pipe: a child left behind cannot keep us waiting
            with self.lock:
                if self.stopping:
                    return Ran(-signal.SIGKILL, 0.0, False, None, log)
                proc = subprocess.Popen(argv, cwd=self.backend, env=env, stdin=subprocess.DEVNULL, stdout=out,
                                        stderr=subprocess.STDOUT, start_new_session=True)
                self.live.add(proc)
            try:
                code = proc.wait(self.timeout)
            except subprocess.TimeoutExpired:
                timed_out = True
                _kill(proc)
                code = proc.wait()
            finally:
                _kill(proc)  # whatever the file's tests left running in its group
                with self.lock:
                    self.live.discard(proc)
        try:
            found = json.loads(report.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            found = None
        return Ran(code, time.monotonic() - start, timed_out, found, log)

    def stop(self) -> None:
        with self.lock:
            self.stopping = True
            for proc in self.live:
                _kill(proc)


def _kill(proc: subprocess.Popen[bytes]) -> None:
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass


# --------------------------------------------------------------------------- judging


@dataclass
class FileResult:
    name: str
    counts: Counter[str] = field(default_factory=Counter)
    problem: str = ""  # why the file did not report in full
    failed: list[str] = field(default_factory=list)
    skips: list[str] = field(default_factory=list)
    categories: Counter[str] = field(default_factory=Counter)

    @property
    def ok(self) -> bool:
        return not self.problem and not self.failed


def judge(name: str, expected: set[str], ran: Ran, timeout: float) -> FileResult:
    result = FileResult(name)
    if ran.timed_out:
        result.problem = f"timed out after {timeout:g} s"
        return result
    if ran.report is None:
        how = f"killed by signal {-ran.code}" if ran.code < 0 else f"exit {ran.code}"
        result.problem = f"did not report ({how})"
        return result
    outcomes: dict[str, str] = ran.report["outcomes"]
    result.counts.update(outcomes.values())
    result.categories.update(ran.report["categories"])
    result.failed = sorted(node for node, outcome in outcomes.items() if outcome == "failed")
    result.skips = [why for node, why in ran.report["skips"].items() if outcomes.get(node) == "skipped"]
    missing, extra = expected - outcomes.keys(), outcomes.keys() - expected
    if ran.report["collection_errors"]:
        result.problem = "collection error"
    elif not expected and not outcomes:
        result.problem = "collected nothing"
    elif missing:
        result.problem = f"{len(missing)} of {len(expected)} tests never ran (exit {ran.code})"
    elif extra:
        result.problem = f"{len(extra)} tests that the serial collection did not have, such as {min(extra)}"
    elif ran.code != 0 and not result.failed:
        result.problem = f"exit {ran.code} with no failing test"
    return result


# --------------------------------------------------------------------------- the run


def temp_root() -> Path:
    """One folder of ours under TMPDIR, used again by every run so that pytest can prune what is old in it."""
    root = Path(tempfile.gettempdir()) / f"pt-{os.getuid()}"
    root.mkdir(mode=0o700, exist_ok=True)
    info = os.lstat(root)
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid():
        raise SystemExit(f"parallel_tests: {root} is not a folder of yours")
    return root


def prune(root: Path, current: Path) -> None:
    """Keep the newest KEPT_RUNS run folders, and any other that is still young."""
    old: list[tuple[float, Path]] = []
    for path in root.glob("run-*"):
        with contextlib.suppress(OSError):  # another run may be pruning too
            info = os.lstat(path)
            if path != current and stat.S_ISDIR(info.st_mode):
                old.append((info.st_mtime, path))
    for changed, path in sorted(old, reverse=True)[KEPT_RUNS - 1:]:
        if time.time() - changed > YOUNG:
            shutil.rmtree(path, ignore_errors=True)


def test_files(backend: Path) -> set[str]:
    """The files pytest's default patterns name, so one that collects nothing is noticed."""
    return {path.relative_to(backend).as_posix()
            for pattern in ("test_*.py", "*_test.py") for path in (backend / "tests").rglob(pattern)}


def run(backend: Path, jobs: int, timeout: float, serial: set[str], ini: list[str]) -> int:
    root = temp_root()
    run_dir = Path(tempfile.mkdtemp(prefix="run-", dir=root))
    prune(root, run_dir)
    processes = Processes(backend, run_dir, root, timeout, ini)
    # Every pytest process is started from a pool thread. An interrupt is raised in this thread only, so it cannot
    # land between starting a process and recording it.
    pool = ThreadPoolExecutor(jobs)
    try:
        return _run(processes, pool, jobs, serial)
    except KeyboardInterrupt:
        processes.stop()
        with contextlib.suppress(OSError):  # after a hangup there may be nowhere to print
            print("parallel_tests: interrupted; this run says nothing about the tests", flush=True)
        return 130
    finally:  # also when printing fails: nothing is left running
        processes.stop()
        pool.shutdown(cancel_futures=True)


def _run(processes: Processes, pool: ThreadPoolExecutor, jobs: int, serial: set[str]) -> int:
    start = time.monotonic()
    backend, timeout = processes.backend, processes.timeout
    collection = pool.submit(processes.run, "collect", ["--collect-only", "-q"]).result()
    if collection.report is None:
        print(_tail(collection.log))
        print(f"parallel_tests: the serial collection did not report (exit {collection.code}); nothing was run")
        print(f"1 errors in {time.monotonic() - start:.2f}s")
        return 1
    expected: dict[str, set[str]] = {name: set() for name in test_files(backend)}
    for node in collection.report["collected"]:
        expected.setdefault(node.partition("::")[0], set()).add(node)
    for name in collection.report["collection_errors"]:
        if name.endswith(".py"):
            expected.setdefault(name, set())
    total = len(collection.report["collected"])

    order = sorted(expected, key=lambda name: (-len(expected[name]), name))
    slots = {name: f"f{number:02d}" for number, name in enumerate(sorted(expected))}
    alone = [name for name in order if name in serial]
    together = [name for name in order if name not in serial]
    print(f"parallel_tests: {total} tests in {len(order)} files; {jobs} processes, then {len(alone)} files one at a"
          f" time; logs in {processes.run_dir}", flush=True)

    results: list[FileResult] = []
    tails: dict[str, str] = {}

    def one(name: str) -> tuple[FileResult, Ran]:
        ran = processes.run(slots[name], [name, "-q", "-rs"])
        return judge(name, expected[name], ran, timeout), ran

    def done(result: FileResult, ran: Ran) -> None:
        results.append(result)
        counts = ", ".join(f"{result.counts[word]} {word}" for word in ("passed", "failed", "skipped")
                           if result.counts[word])
        print(f"{'ok  ' if result.ok else 'FAIL'}  {result.name}  {counts or '-'}  {ran.seconds:.1f} s"
              + (f"  ({result.problem})" if result.problem else ""), flush=True)
        if not result.ok:
            tails[result.name] = _tail(ran.log)
            _print_tail(result.name, tails[result.name])

    for future in as_completed([pool.submit(one, name) for name in together]):
        done(*future.result())
    for name in alone:
        done(*pool.submit(one, name).result())
    # Again, after every file: what keeps only the end of the output must still have the failures.
    for name, tail in sorted(tails.items()):
        _print_tail(name, tail)
    return summarise(total, results, collection.report["collection_errors"], time.monotonic() - start)


def summarise(total: int, results: list[FileResult], collection_errors: list[str], seconds: float) -> int:
    results = sorted(results, key=lambda r: r.name)
    counts: Counter[str] = sum((r.counts for r in results), Counter())
    accounted = sum(counts.values())
    unreported = [r for r in results if r.problem]
    for why, number in sorted(Counter(why for r in results for why in r.skips).items()):
        print(f"SKIPPED [{number}] {why}")
    failed = [node for r in results for node in r.failed]
    for node in failed[:LISTED]:
        print(f"FAILED {node}")
    if len(failed) > LISTED:
        print(f"({len(failed) - LISTED} more failed)")
    for r in unreported:
        print(f"NOT REPORTED {r.name}: {r.problem}")

    broken = len(unreported)
    if not broken and (accounted != total or collection_errors or not total):
        broken = 1
    print(f"parallel_tests: {total} tests collected serially, {accounted} accounted for")
    print(f"TOTAL: passed {counts['passed']}, failed {counts['failed']}, skipped {counts['skipped']},"
          f" files not reported {len(unreported)}")
    categories: Counter[str] = sum((r.categories for r in results), Counter())
    parts = [f"{number} {word}" for word, number in
             (*((word, categories[word]) for word in ("failed", "passed", "skipped", "xfailed", "xpassed")),
              ("errors", categories["error"] + broken)) if number]
    print(f"{', '.join(parts)} in {seconds:.2f}s")
    return 1 if broken or counts["failed"] else 0


def _tail(log: Path) -> str:
    try:
        lines = log.read_text(encoding="utf-8", errors="replace").rstrip().splitlines()
    except OSError:
        return ""
    return "\n".join(lines[-TAIL_LINES:])


def _print_tail(name: str, tail: str) -> None:
    print(f"--- {name}: last {TAIL_LINES} lines ---\n{tail}\n---", flush=True)


def _interrupt(*_: object) -> None:
    for number in SIGNALS:  # a second one must not cut the clean-up short
        signal.signal(number, signal.SIG_IGN)
    raise KeyboardInterrupt


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv[:1] == ["--worker"]:
        return worker(argv[1], argv[2], argv[3:])
    parser = argparse.ArgumentParser(prog="parallel_tests.py", description="The backend tests, in parallel.")
    parser.add_argument("-j", "--jobs", type=int, help="pytest processes at once (default: fits --memory-gb)")
    parser.add_argument("--memory-gb", type=float, default=MEMORY_GB, help="what the default -j must fit (6)")
    parser.add_argument("--timeout", type=float, default=TIMEOUT, help="seconds for one file (600)")
    parser.add_argument("--serial", action="append", default=[], metavar="FILE",
                        help="also run this file alone (relative to backend/)")
    parser.add_argument("-o", dest="ini", action="append", default=[], metavar="NAME=VALUE",
                        help="pytest ini option for every pytest process")
    parser.add_argument("--backend", type=Path, default=SCRIPT.parents[1] / "backend")
    args = parser.parse_args(argv)
    if args.jobs is not None and args.jobs < 1:
        parser.error("--jobs must be at least 1")
    backend = args.backend.resolve()
    if not (backend / "tests").is_dir():
        parser.error(f"no tests folder in {backend}")
    for number in SIGNALS:
        if signal.getsignal(number) != signal.SIG_IGN:  # nohup, and a shell's background job, stay deaf
            signal.signal(number, _interrupt)
    jobs = args.jobs or default_jobs(memory_gb=args.memory_gb)
    return run(backend, jobs, args.timeout, {*SERIAL, *args.serial}, args.ini)


if __name__ == "__main__":
    raise SystemExit(main())
