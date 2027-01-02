"""The chat runs on disk, so a Console restart keeps them (``chat_runs.py`` decides what goes in).

One JSONL file per run, ``<run_id>.jsonl``, in ``Settings.chat_runs_dir``:

* line 1, the header (``run_id``, ``session_id``, ``message``, ``started_at``), written to a temporary file and
  renamed into place, so a file never exists without it;
* then one line per change, ``{"events": [[name, data], ...], "state": {...}}``, appended with one write.

``load`` keeps the longest good prefix of each file (whole lines of JSON whose event seqs run 0, 1, 2, …) and cuts
off the rest, such as the half line a crash left behind. Chat text is private: the directory is 0700, files 0600.

Only one Console may use a directory: the first takes ``.lock`` (released by ``close`` or process exit); another
one (a second server on another port) reads and writes nothing. Every disk error is logged and swallowed: a full
disk must not stop a turn.
"""

from __future__ import annotations

import contextlib
import errno
import fcntl
import json
import logging
import os
import tempfile
from pathlib import Path
from typing import Any
from urllib.parse import quote, unquote

from .sources.hermes import masked

logger = logging.getLogger(__name__)


class RunStore:
    """The files of one chat runs directory. The caller serialises calls (the run hub's lock)."""

    def __init__(self, directory: Path | str) -> None:
        self.directory = Path(directory)
        self._lock_fd: int | None = None
        self._closed = False

    def _owned(self) -> bool:
        """True once this store holds the directory's lock (taken on first use)."""
        if self._closed:
            return False
        if self._lock_fd is not None:
            return True
        fd: int | None = None
        try:
            self.directory.mkdir(mode=0o700, parents=True, exist_ok=True)
            fd = os.open(self.directory / ".lock", os.O_RDWR | os.O_CREAT, 0o600)
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            if fd is not None:
                with contextlib.suppress(OSError):  # the first error is the one to report
                    os.close(fd)
            logger.warning("chat runs are not saved: cannot lock their folder (%s)", _fault(exc))
            return False
        self._lock_fd = fd
        return True

    def close(self) -> None:
        """Release the directory; every later call does nothing."""
        self._closed = True
        if self._lock_fd is not None:
            os.close(self._lock_fd)
            self._lock_fd = None

    def _path(self, run_id: str) -> Path:
        return self.directory / f"{quote(run_id, safe='')}.jsonl"

    def create(self, header: dict[str, Any]) -> None:
        """Start a run's file with its header, atomically."""
        if not self._owned():
            return
        temp: str | None = None
        try:
            fd, temp = tempfile.mkstemp(dir=self.directory, suffix=".tmp")
            with os.fdopen(fd, "wb") as handle:
                handle.write(_line(header))
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temp, self._path(str(header["run_id"])))
        except (OSError, TypeError, ValueError) as exc:
            run_id = masked(str(header.get("run_id")))
            logger.warning("chat run %r: not saved: %s", run_id, _fault(exc))
            if temp is not None:
                try:
                    Path(temp).unlink(missing_ok=True)
                except OSError as left:  # the run must still be followed; ``purge`` removes the file later
                    logger.warning("chat run %r: its temporary file was not removed: %s", run_id, _fault(left))

    def append(self, run_id: str, record: dict[str, Any], *, sync: bool = False) -> None:
        """Add one change to a run's file; ``sync`` also forces it to the disk (the run's end)."""
        if not self._owned():
            return
        try:
            data = _line(record)
            fd = os.open(self._path(run_id), os.O_WRONLY | os.O_APPEND)  # no O_CREAT: never a file without a header
            try:
                view = memoryview(data)
                while view:
                    view = view[os.write(fd, view):]
                if sync:
                    os.fsync(fd)
            finally:
                os.close(fd)
        except (OSError, TypeError, ValueError) as exc:
            logger.warning("chat run %r: a change was not saved: %s", masked(str(run_id)), _fault(exc))

    def delete(self, run_id: str) -> None:
        """Retention: forget a run's file."""
        if not self._owned():
            return
        try:
            self._path(run_id).unlink(missing_ok=True)
        except (OSError, ValueError) as exc:  # ValueError: an id that cannot be encoded
            logger.warning("chat run %r: its file was not removed: %s", masked(str(run_id)), _fault(exc))

    def purge(self, keep: set[str], *, older_than: float) -> None:
        """Delete run files that belong to none of the ``keep`` run ids (unreadable saved chats), and temporary
        files a crash left, once last modified before ``older_than`` (epoch seconds)."""
        if not self._owned():
            return
        kept: set[Path] = set()
        for run_id in keep:
            with contextlib.suppress(ValueError):  # an id that cannot be encoded names no file
                kept.add(self._path(run_id))
        for path in [*self.directory.glob("*.jsonl"), *self.directory.glob("*.tmp")]:
            try:
                if path not in kept and path.stat().st_mtime < older_than:
                    path.unlink(missing_ok=True)
                    logger.info("chat run file %r: removed, unreadable or left over", _shown(path))
            except OSError as exc:
                logger.warning("chat run file %r: not removed: %s", _shown(path), _fault(exc))

    def load(self) -> list[tuple[dict[str, Any], list[dict[str, Any]]]]:
        """``(header, records)`` of every readable run. A file without a good header is skipped (``purge``
        deletes it by age)."""
        if not self._owned():
            return []
        runs = []
        for path in sorted(self.directory.glob("*.jsonl")):
            try:
                if found := _read(path):
                    runs.append(found)
            except OSError as exc:
                logger.warning("chat run file %r: unreadable: %s", _shown(path), _fault(exc))
        return runs


def _fault(exc: Exception) -> str:
    """The error's type, and its errno name when it has one (``OSError ENOSPC``): no path and no value."""
    name = errno.errorcode.get(getattr(exc, "errno", None))
    return f"{type(exc).__name__} {name}" if name else type(exc).__name__


def _shown(path: Path) -> str:
    """A run file's name for the log, masked; decoded first, else ``password%3D`` may pass the masking."""
    return masked(unquote(path.name))


def _line(value: dict[str, Any]) -> bytes:
    return (json.dumps(value, separators=(",", ":")) + "\n").encode("ascii")  # ensure_ascii: lone surrogates survive


def _read(path: Path) -> tuple[dict[str, Any], list[dict[str, Any]]] | None:
    data = path.read_bytes()
    header: dict[str, Any] | None = None
    records: list[dict[str, Any]] = []
    good = seq = 0
    for raw in data.split(b"\n")[:-1]:  # what follows the last newline is a half-written line
        try:
            value = json.loads(raw)
            if header is None:
                if not isinstance(value["run_id"], str):
                    break
                header = value
            else:
                for _name, event in value["events"]:
                    if event["seq"] != seq:
                        raise ValueError("a gap in the event seqs")
                    seq += 1
                value["state"]["status"]  # noqa: B018 - a record without it is not one
                records.append(value)
        except (ValueError, KeyError, TypeError):
            break
        good += len(raw) + 1
    if header is None:
        logger.warning("chat run file %r: no readable header", _shown(path))
        return None
    if good < len(data):
        logger.warning("chat run file %r: dropping %d unreadable bytes at its end", _shown(path), len(data) - good)
        os.truncate(path, good)  # else the next append would join the half line
    return header, records
