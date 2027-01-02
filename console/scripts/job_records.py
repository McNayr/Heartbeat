#!/usr/bin/env python3
"""Keep finished dispatch jobs' records out of the cache folder (docs/JOB_RECORDS.md).

  job_records.py [NAME ...] [--source DIR] [--dest DIR] [--dry-run] [--json]

dispatch.py keeps every job in ~/.hermes/cache/dispatch/<name>/, and a cache folder may be emptied. This copies the
record of each finished job (RECORD) to <dest>/jobs/<name>/, laid out like the job folder, so that a reader of job
folders can be pointed at <dest>/jobs. Run it as often as wanted: a job that is kept is not copied again or updated.
A later job that got a kept job's name is copied beside that record, to <dest>/jobs/<name>~<start>-<hash>/.

A job is finished when a one-shot run has written its exit code, or when the job was closed (a session has no other
end). A start that failed is marked closed while its job may still run, so it also needs `ended_at`, or to have been
closed for FAILED_START_WAIT.

The source is only read: never through a link inside it, never waiting on a pipe. Records are copied whole and
unmasked, into folders and files that only their owner can read. Stdlib only.

Source: --source, else HEARTBEAT_DISPATCH_DIR, else ~/.hermes/cache/dispatch.
Dest:   --dest, else HEARTBEAT_JOB_RECORDS_DIR, else ~/.local/state/heartbeat-console/job-records.

Exit codes: 0 every finished job is kept · 1 something could not be copied (each is named) · 2 bad command line
· 3 a dry run found finished jobs that are not kept yet.
"""

from __future__ import annotations

import argparse
import errno
import hashlib
import json
import os
import re
import shutil
import stat
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, NamedTuple

# meta, exit, report, task. A codex run's report is its last message, last.md.
RECORD = ("meta.json", "exit", "report.md", "last.md", "task.md")
SAME_JOB = ("started_at", "runtime", "mode", "cwd")  # of meta.json: what tells two jobs of one name apart
FAILED_START_WAIT = timedelta(days=7)  # after this, a failed start with no recorded end is taken to be over

COPIED, KEPT, UNFINISHED, PROBLEM = "copied", "already_kept", "not_finished", "problem"


class File(NamedTuple):
    data: bytes
    info: os.stat_result


class Outcome(NamedTuple):
    name: str
    kind: str  # COPIED | KEPT | UNFINISHED | PROBLEM
    why: str = ""


def source_dir() -> Path:
    return Path(os.environ.get("HEARTBEAT_DISPATCH_DIR") or Path.home() / ".hermes" / "cache" / "dispatch").expanduser()


def records_dir() -> Path:
    default = Path.home() / ".local" / "state" / "heartbeat-console" / "job-records"
    return Path(os.environ.get("HEARTBEAT_JOB_RECORDS_DIR") or default).expanduser()


def read_file(path: Path) -> File | None:
    """A regular file's bytes; None when nothing is there. OSError for a link, a pipe, a folder or a failed read."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        return None
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode):
            raise OSError(errno.EINVAL, "not a regular file", str(path))
        with os.fdopen(fd, "rb", closefd=False) as fh:
            return File(fh.read(), info)
    finally:
        os.close(fd)


def parse_meta(found: File | None, name: str) -> dict[str, Any] | None:
    """The job's meta.json; None unless it is an object that names its folder (dispatch.py's rule)."""
    if found is None:
        return None
    try:
        meta = json.loads(found.data.decode("utf-8"))
    except (ValueError, RecursionError):
        return None
    return meta if isinstance(meta, dict) and meta.get("name") == name else None


def _closed_long_ago(closed_at: Any) -> bool:
    try:
        closed = datetime.fromisoformat(str(closed_at).replace("Z", "+00:00"))
        return datetime.now(timezone.utc) - closed.astimezone(timezone.utc) >= FAILED_START_WAIT
    except (ValueError, OverflowError):
        return False


def is_finished(meta: dict[str, Any], exit_file: File | None) -> bool:
    """Whether nothing of the job runs any more. An exit file that holds no number yet is still being written."""
    if meta.get("mode") != "session" and exit_file is not None:
        try:
            int(exit_file.data.decode("ascii").strip())
            return True
        except ValueError:
            pass
    if not meta.get("closed_at"):
        return False
    return not meta.get("error") or bool(meta.get("ended_at")) or _closed_long_ago(meta["closed_at"])


def later_name(name: str, meta: dict[str, Any]) -> str:
    """The record of a job whose name an earlier record has: its start time and a hash of SAME_JOB, so every run finds
    the same one. No job name holds a "~"."""
    start = re.sub(r"[^0-9A-Za-z]", "", str(meta.get("started_at") or ""))[:32] or "unknown"
    digest = hashlib.sha256(json.dumps([meta.get(key) for key in SAME_JOB]).encode()).hexdigest()[:8]
    return f"{name}~{start}-{digest}"


def _place(name: str, meta: dict[str, Any], jobs: Path) -> tuple[Path, Outcome | None]:
    """Where this job's record belongs, and what there is to say of it when something is there already. The meta.json
    of every record, also a later one, names the job and not the record's folder."""
    for target in (jobs / name, jobs / later_name(name, meta)):
        if not os.path.lexists(target):
            return target, None
        try:
            kept = parse_meta(read_file(target / "meta.json"), name)
        except OSError:
            kept = None
        if kept is None:
            return target, Outcome(name, PROBLEM, f"{target} is there and holds no readable record; nothing was written")
        if all(kept.get(key) == meta.get(key) for key in SAME_JOB):
            return target, Outcome(name, KEPT)
    return target, Outcome(name, PROBLEM, f"{target} is there and holds another job's record; nothing was written")


def _write(path: Path, found: File) -> None:
    """A private copy with the source's times: readers take the exit file's as when the job finished."""
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as fh:
        fh.write(found.data)
        fh.flush()
        os.fsync(fh.fileno())
    os.utime(path, ns=(found.info.st_atime_ns, found.info.st_mtime_ns))


def _sync_dir(path: Path) -> None:
    fd = os.open(path, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _private_dir(path: Path) -> Path:
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    path.chmod(0o700)
    return path


def _publish(files: dict[str, File], name: str, meta: dict[str, Any], dest: Path) -> Outcome:
    """The record appears whole or not at all: written aside, then renamed into place. Of two copiers, one wins."""
    _private_dir(dest)
    jobs, staging = _private_dir(dest / "jobs"), _private_dir(dest / "staging")
    made = Path(tempfile.mkdtemp(dir=staging))  # mode 0700
    try:
        for filename, found in files.items():
            _write(made / filename, found)
        _sync_dir(made)
        for _ in range(2):  # a name another copier takes meanwhile may send a later job to its own
            target, settled = _place(name, meta, jobs)
            if settled is not None:
                return settled
            try:
                os.rename(made, target)
            except OSError as exc:
                if exc.errno not in (errno.EEXIST, errno.ENOTEMPTY):
                    raise
                continue
            _sync_dir(jobs)
            return Outcome(name, COPIED)
        return Outcome(name, PROBLEM, f"the records in {jobs} changed while this one was copied; run again")
    finally:
        if made.exists():  # this call's own half-made copy, never a job folder
            shutil.rmtree(made, ignore_errors=True)


def keep(folder: Path, dest: Path, dry_run: bool = False) -> Outcome:
    """Copy one job folder's record into `dest`, if the job is finished and not kept yet."""
    name = folder.name
    try:
        if folder.is_symlink() or not folder.is_dir():
            return Outcome(name, PROBLEM, "not a job folder")
        # the exit file first: once it is there, what is read after it is final
        exit_file = read_file(folder / "exit")
        meta_file = read_file(folder / "meta.json")
        meta = parse_meta(meta_file, name)
        if meta is None or meta_file is None:
            if meta_file is None and exit_file is None and not os.path.lexists(folder / "report.md"):
                return Outcome(name, UNFINISHED)  # being set up
            return Outcome(name, PROBLEM, "its meta.json is missing, damaged or names another job")
        _target, settled = _place(name, meta, dest / "jobs")
        if settled is not None:
            return settled
        if not is_finished(meta, exit_file):
            return Outcome(name, UNFINISHED)
        files = {"meta.json": meta_file}
        if exit_file is not None:
            files["exit"] = exit_file
        for filename in RECORD:
            if filename not in ("meta.json", "exit") and (found := read_file(folder / filename)) is not None:
                files[filename] = found
        return Outcome(name, COPIED) if dry_run else _publish(files, name, meta, dest)
    except OSError as exc:
        where = Path(exc.filename).name if isinstance(exc.filename, str) else "a file"
        return Outcome(name, PROBLEM, f"{where}: {exc.strerror or exc}")


def job_folders(source: Path) -> list[Path]:
    """The folders of `source` that may hold a job: not loose files, and not hidden ones (.trust)."""
    return sorted(entry for entry in source.iterdir() if not entry.name.startswith(".") and (entry.is_dir() or entry.is_symlink()))


def _shown(text: str) -> str:
    return text if text.isprintable() else repr(text)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="job_records.py", description="Keep finished dispatch jobs' records.")
    parser.add_argument("names", nargs="*", metavar="NAME", help="only these jobs (default: every job)")
    parser.add_argument("--source", type=Path, help="the dispatch job folders")
    parser.add_argument("--dest", type=Path, help="where the records are kept")
    parser.add_argument("--dry-run", action="store_true", help="say what would be copied, and write nothing")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    source = args.source.expanduser() if args.source else source_dir()
    dest = args.dest.expanduser() if args.dest else records_dir()

    error = ""
    outcomes: list[Outcome] = []
    real_source, real_dest = source.resolve(), dest.resolve()
    if real_dest.is_relative_to(real_source) or real_source.is_relative_to(real_dest):
        error = f"the records folder {dest} and the job folders {source} must not be inside one another"
    else:
        try:
            folders = job_folders(source)
        except OSError as exc:
            error = f"cannot read the job folders {source}: {exc.strerror or exc}"
        else:
            if args.names:
                known = {folder.name: folder for folder in folders}
                outcomes = [keep(known[name], dest, args.dry_run) if name in known else
                            Outcome(name, PROBLEM, f"no job folder of this name in {source}") for name in args.names]
            else:
                outcomes = [keep(folder, dest, args.dry_run) for folder in folders]

    by_kind = {kind: [o for o in outcomes if o.kind == kind] for kind in (COPIED, KEPT, UNFINISHED, PROBLEM)}
    code = 1 if error or by_kind[PROBLEM] else 3 if args.dry_run and by_kind[COPIED] else 0
    if args.json:
        print(json.dumps({"ok": code == 0, "error": error or None, "dry_run": args.dry_run, "source": str(source),
                          "dest": str(dest), **{kind: [o.name for o in by_kind[kind]] for kind in (COPIED, KEPT, UNFINISHED)},
                          PROBLEM: [{"name": o.name, "why": o.why} for o in by_kind[PROBLEM]]}))
        return code
    if error:
        print(_shown(error), file=sys.stderr)
        return code
    for outcome in by_kind[PROBLEM]:
        print(f"not kept: {_shown(outcome.name)}: {_shown(outcome.why)}", file=sys.stderr)
    print(f"{'would copy' if args.dry_run else 'copied'} {len(by_kind[COPIED])}, already kept {len(by_kind[KEPT])}, "
          f"not finished {len(by_kind[UNFINISHED])}, problems {len(by_kind[PROBLEM])} (records: {_shown(str(dest))})")
    return code


if __name__ == "__main__":
    sys.exit(main())
