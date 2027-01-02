"""Tiny thread-safe TTL cache so the UI can poll without re-reading every store each time.

Requests for a key that arrive while it is being built wait for that build and share its result, or its error. A build
that has run for `wait` seconds is given up by the requests waiting for it: one of them builds again and the others join.

`SharedBuilds` is for the pages that are built anew each time (the Office, the Board): it keeps nothing, and a request
never takes a build that had begun before the request arrived. `ForgetAfterChanges` empties a TTLCache after a request
that changes something, so that the next read sees the change."""

from __future__ import annotations

import threading
import time
from typing import Any, Callable

from starlette.types import ASGIApp, Message, Receive, Scope, Send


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


class SharedBuilds:
    """Requests for a key that arrive together share one build, and nothing is kept after it.

    A request joins only a build that has not begun. One that arrives while a build runs waits for the next one, which
    everybody else who arrives until then shares. So a document is never built from before its request arrived, whoever
    changed the files (a button here, company.py or dispatch.py in a terminal), and for each key one build runs and at
    most one waits. What the build takes from a TTLCache is as old as that cache allows."""

    def __init__(self, wait: float = 60.0) -> None:
        self.wait = wait  # seconds a build is waited for before a request stops counting on it
        self._lock = threading.Lock()  # never held while computing or waiting
        self._open: dict[str, _Build] = {}  # the build that has not begun: a new request joins it
        self._newest: dict[str, _Build] = {}  # the last one handed out, until it is done

    def get(self, key: str, compute: Callable[[], Any]) -> Any:
        """``compute()``'s result or error, shared with the requests that wait for the same build. A build must not ask
        for its own key."""
        with self._lock:
            build = self._open.get(key)
            mine = build is None
            if mine:
                previous = self._newest.get(key)
                build = self._open[key] = self._newest[key] = _Build(threading.get_ident())
        if mine:
            return self._run(key, build, previous, compute)
        if not build.done.wait(2 * self.wait):  # its own wait for the build before it, then the build itself
            return compute()
        if build.error is not None:
            raise build.error
        return build.value

    def _run(self, key: str, build: _Build, previous: _Build | None, compute: Callable[[], Any]) -> Any:
        try:
            if previous is not None:
                previous.done.wait(self.wait)
            with self._lock:  # it begins now: who arrives from here on takes the next one
                if self._open.get(key) is build:
                    del self._open[key]
            build.value = compute()
            return build.value
        except BaseException as exc:
            build.error = exc
            raise
        finally:
            with self._lock:
                if self._open.get(key) is build:
                    del self._open[key]
                if self._newest.get(key) is build:
                    del self._newest[key]
            build.done.set()


CHANGING_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})


class ForgetAfterChanges:
    """ASGI middleware: a request that changes something (an approval, a verdict, a company change) empties the cache
    before its answer goes out, so the page's next read is built from what is there now. Also when the change failed or
    timed out: it may have been made in part."""

    def __init__(self, app: ASGIApp, cache: TTLCache) -> None:
        self.app = app
        self.cache = cache

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["method"] not in CHANGING_METHODS:
            await self.app(scope, receive, send)
            return

        async def forget_then_send(message: Message) -> None:
            if message["type"] == "http.response.start":
                self.cache.invalidate()
            await send(message)

        try:
            await self.app(scope, receive, forget_then_send)
        finally:
            self.cache.invalidate()
