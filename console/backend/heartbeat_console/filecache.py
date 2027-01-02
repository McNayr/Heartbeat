"""Per-file parse cache keyed on (path, mtime_ns, size, ctime_ns, inode) so unchanged transcripts are parsed once.

Threads that ask for a file while it is being parsed wait for that parse instead of starting their own. With a ``store``
file the results are also kept across restarts: they are read back once, written at once after a read that parsed a file
the store does not have yet, and otherwise (only stored files parsed again) at most every ``SAVE_EVERY_S``. A write
that was cut off leaves its temporary file; a later write removes it once it is old and no process holds it."""

from __future__ import annotations

import contextlib
import copy
import fcntl
import json
import logging
import os
import re
import stat as stat_mode
import tempfile
import threading
import time
from pathlib import Path
from typing import Any, Callable, Iterable

logger = logging.getLogger(__name__)

SAVE_EVERY_S = 300.0  # a running session's transcript changes all the time: not worth a write on every poll
WORK_S = 0.02  # a long read works this long,
REST_S = 0.005  # then sleeps this long, so that other requests get the interpreter
STALE_TEMP_S = 3600.0  # a write takes seconds: a temporary file untouched this long was left by one that was cut off

_pace = threading.local()


def breathe() -> None:
    """Called from inside long loops. One Python process serves every page, and a thread that only computes makes
    each of the others wait for the interpreter after every read they do."""
    now = time.monotonic()
    since = getattr(_pace, "since", None)
    if since is None:
        _pace.since = now
    elif now - since >= WORK_S:
        time.sleep(REST_S)
        _pace.since = time.monotonic()


Signature = tuple[int, int, int, int]  # mtime_ns, size, ctime_ns, inode


class FileParseCache:
    """Holds ``max_entries`` files and drops the least recently read first. A caller that walks a known set
    of files calls ``reserve`` before the walk, so that the walk cannot evict its own files.

    ``store`` keeps the results on disk (JSON, so only for parsers whose results survive a JSON round trip unchanged).
    A stored result is used only when ``version`` matches, which must change whenever the parser does, and when the
    file's signature matches. Files older than ``max_age_s``, or gone, are not written."""

    def __init__(self, max_entries: int = 2000, *, store: Path | None = None, version: str | None = None,
                 max_age_s: float | None = None) -> None:
        self.max_entries = max_entries
        self._lock = threading.Lock()
        self._items: dict[str, tuple[Signature, Any]] = {}  # least recently read first
        self._parsing: dict[str, threading.Event] = {}
        self._store = store if version else None
        self._version = version
        self._max_age_s = max_age_s
        self._disk = threading.Lock()  # taken before `_lock`, never after it
        self._loaded = False
        self._dirty = False
        self._saved_keys: set[str] = set()  # read from the store, or handed to a write of it
        self._new_file = False  # a file outside `_saved_keys` was parsed: the next save does not wait
        self._saved_at: float | None = None

    @property
    def store(self) -> Path | None:
        """Where the results are kept on disk; None when they are kept in memory only."""
        return self._store

    def reserve(self, paths: Iterable[Path]) -> None:
        """Make room for all of ``paths`` and keep those already held until last.

        The limit only grows: a 1-day window must not drop what the 90-day window will read next.
        """
        keys = {str(path) for path in paths}
        with self._lock:
            self.max_entries = max(self.max_entries, len(keys))
            for key in keys & self._items.keys():
                self._items[key] = self._items.pop(key)

    def get(self, path: Path, parse: Callable[[Path], Any], *, copied: bool = True) -> Any:
        """Return ``parse(path)``, memoised until the file changes.

        Values are deep-copied on the way out so callers may mutate them freely. ``copied=False`` hands out the kept
        value itself, for callers that only read it: copying many thousands of small dicts is slow.
        """
        try:
            stat = path.stat()
        except OSError:
            return None
        key = str(path)
        sig = (stat.st_mtime_ns, stat.st_size, stat.st_ctime_ns, stat.st_ino)
        while True:
            with self._lock:
                hit = self._items.get(key)
                if hit and hit[0] == sig:
                    self._items[key] = self._items.pop(key)  # now the most recently read
                    value = hit[1]
                    break
                running = self._parsing.get(key)
                if running is None:
                    mine = self._parsing[key] = threading.Event()
            if running is not None:
                running.wait()  # then look again; after a failed parse this thread tries for itself
                continue
            try:
                try:
                    value = parse(path)
                except FileNotFoundError:
                    raise  # deleted since the look above: never counted from the cache
                except OSError:
                    # Only its ctime changed (its permissions, say): what was counted still holds.
                    if hit and (hit[0][0], hit[0][1], hit[0][3]) == (sig[0], sig[1], sig[3]):
                        return copy.deepcopy(hit[1]) if copied else hit[1]
                    raise
                kept = copy.deepcopy(value) if copied else value
                with self._lock:
                    self._items.pop(key, None)  # a changed file takes its own place, not another file's
                    if len(self._items) >= self.max_entries:
                        self._items.pop(next(iter(self._items)))
                    self._items[key] = (sig, kept)
                    self._dirty = True
                    if key not in self._saved_keys:
                        self._new_file = True
                return value
            finally:
                with self._lock:
                    del self._parsing[key]
                mine.set()
        return copy.deepcopy(value) if copied else value

    def load(self) -> None:
        """Read the stored results, once. What is missing or damaged is simply parsed again."""
        if self._store is None or self._loaded:  # looked first: another read's write must not be waited for
            return
        with self._disk:
            if self._loaded:
                return
            try:
                with open(self._store, "r", encoding="utf-8") as fh:
                    if json.loads(fh.readline()) == {"version": self._version}:
                        for line in fh:
                            breathe()
                            try:
                                key, mtime, size, ctime, inode, value = json.loads(line)
                            except (ValueError, TypeError):
                                continue
                            if isinstance(key, str):
                                with self._lock:
                                    self._items.setdefault(key, ((mtime, size, ctime, inode), value))
                                    self._saved_keys.add(key)
            except FileNotFoundError:
                pass
            except (OSError, ValueError) as exc:
                logger.warning("parse cache: %s cannot be read (%s)", self._store, type(exc).__name__)
            with self._lock:
                self.max_entries = max(self.max_entries, len(self._items))
            self._loaded = True

    def save(self) -> None:
        """Write the results if any are new. A file not saved before is written at once: a wider window ends just after
        a narrower one saved, and a restart would lose it. Files parsed again wait ``SAVE_EVERY_S``. Never raises on a
        failed write."""
        if self._store is None or not self._due():  # looked first: with nothing to write, no wait behind a write
            return
        with self._disk:
            if not self._due():
                return
            now = time.monotonic()
            with self._lock:
                items = list(self._items.items())
                self._saved_keys.update(self._items)  # before the write: a failing one is not retried on every poll
                self._dirty = self._new_file = False
            self._saved_at = now
            self._remove_left_overs()
            oldest_ns = (time.time() - self._max_age_s) * 1e9 if self._max_age_s is not None else None
            temp: str | None = None
            try:
                self._store.parent.mkdir(parents=True, exist_ok=True)
                fd, temp = tempfile.mkstemp(dir=self._store.parent, prefix=self._store.name, suffix=".tmp")
                with os.fdopen(fd, "w", encoding="utf-8") as fh:
                    with contextlib.suppress(OSError):  # no locks here: then nobody can lock it to remove it either
                        fcntl.flock(fh, fcntl.LOCK_EX)
                    fh.write(json.dumps({"version": self._version}) + "\n")
                    for key, (sig, value) in items:
                        breathe()
                        if (oldest_ns is not None and sig[0] < oldest_ns) or not os.path.exists(key):
                            continue
                        fh.write(json.dumps([key, *sig, value]) + "\n")
                    fh.flush()
                    os.replace(temp, self._store)  # still locked: no other process can take it for a left-over
            except (OSError, TypeError, ValueError) as exc:
                self._dirty = True
                logger.warning("parse cache: %s not written (%s)", self._store, type(exc).__name__)
                if temp is not None:
                    try:
                        os.unlink(temp)  # this write's own temporary file
                    except OSError:
                        pass

    def _due(self) -> bool:
        recent = self._saved_at is not None and time.monotonic() - self._saved_at < SAVE_EVERY_S
        return self._dirty and (self._new_file or not recent)

    def _remove_left_overs(self) -> None:
        """Remove the temporary files of writes that never finished: only this store's own names, only old ones, and
        only with the lock a live writer holds."""
        ours = re.compile(re.escape(self._store.name) + r"[a-z0-9_]{8}\.tmp")  # as `mkstemp` names them
        try:
            names = os.listdir(self._store.parent)
        except OSError:
            return
        for name in filter(ours.fullmatch, names):
            left = self._store.parent / name
            try:
                fd = os.open(left, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
            except OSError:
                continue
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)  # refused while its writer is at work
                found = os.fstat(fd)
                if stat_mode.S_ISREG(found.st_mode) and time.time() - found.st_mtime > STALE_TEMP_S:
                    os.unlink(left)
            except OSError:
                pass
            finally:
                os.close(fd)

    def clear(self) -> None:
        with self._lock:
            self._items.clear()
