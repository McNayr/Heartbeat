"""Tiny thread-safe TTL cache so the UI can poll without re-reading every store each time.

Requests for a key that arrive while it is being built wait for that build and share its result, or its error. A build
that has run for `wait` seconds is given up by the requests waiting for it: one of them builds again and the others join."""

from __future__ import annotations

import threading
import time
from typing import Any, Callable


class _Build:
    """One running compute. `value` or `error` is set before `done`."""

    def __init__(self, owner: int) -> None:
        self.owner = owner  # the thread that computes
        self.done = threading.Event()
        self.deadline = 0.0  # time.monotonic() after which nobody waits for it
        self.value: Any = None
        self.error: BaseException | None = None


class TTLCache:
    def __init__(self, ttl: float = 5.0, clock: Callable[[], float] | None = None, wait: float = 60.0) -> None:
        self.ttl = ttl
        self.wait = wait  # real seconds, whatever `clock` says
        self._clock = clock or time.monotonic
        self._lock = threading.Lock()  # never held while computing or waiting
        self._items: dict[str, tuple[float, Any]] = {}
        self._builds: dict[str, _Build] = {}  # the build a new request for the key may join
        self._waiting: dict[int, _Build] = {}  # thread -> the build it waits for

    def get_or_compute(self, key: str, compute: Callable[[], Any]) -> Any:
        me = threading.get_ident()
        while True:  # once more for every build that is given up
            now = self._clock()
            with self._lock:
                hit = self._items.get(key)
                if hit and now - hit[0] < self.ttl:
                    return hit[1]
                build = self._builds.get(key)
                mine = build is None
                if mine:
                    build = self._builds[key] = _Build(me)
                    build.deadline = time.monotonic() + self.wait
                elif self._would_lock_up(build, me):
                    build = None
                else:
                    self._waiting[me] = build
            if build is None:  # waiting would never end: compute for this caller alone, and leave the keeping to the other
                return compute()
            if mine:
                return self._run(key, build, compute)
            try:
                ended = build.done.wait(max(0.0, build.deadline - time.monotonic()))
            finally:
                with self._lock:
                    del self._waiting[me]
            if ended:
                break
            with self._lock:
                if self._builds.get(key) is build:  # else another waiter has given it up: leave the newer build
                    del self._builds[key]
        if build.error is not None:
            raise build.error
        return build.value

    def _would_lock_up(self, build: _Build, me: int) -> bool:
        """True when `build` is this thread's own, or waits (through any number of builds) for one that is. The lock is
        held. Every waiter passes here first, so the waits never form a ring. It follows threads only: a build that hands
        work to another thread, which asks for the same key, and waits for it is not seen as a ring."""
        while build.owner != me:
            awaited = self._waiting.get(build.owner)
            if awaited is None or awaited.done.is_set():
                return False
            build = awaited
        return True

    def _run(self, key: str, build: _Build, compute: Callable[[], Any]) -> Any:
        try:
            build.value = compute()
        except BaseException as exc:
            build.error = exc
            raise
        finally:
            with self._lock:
                if self._builds.get(key) is build:  # else it was given up or invalidate() ran: do not keep it
                    del self._builds[key]
                    if build.error is None:
                        self._items[key] = (self._clock(), build.value)
                build.done.set()
        return build.value

    def invalidate(self, key: str | None = None) -> None:
        """Forget what is kept. A build that is running now is not kept, and later requests do not join it."""
        with self._lock:
            if key is None:
                self._items.clear()
                self._builds.clear()
            else:
                self._items.pop(key, None)
                self._builds.pop(key, None)
