"""Event hub for ``GET /api/events``.

Two feeds are merged into one SSE stream per client:

* a poll ticker (every ``poll_interval`` s) emits ``agents`` then ``board`` (and ``portfolio``
  every ``PORTFOLIO_EVERY`` ticks) with ``reason: "poll"``;
* ``publish(kind, reason)`` fan-outs an immediate event to every connected client. The Herdr
  listener thread calls it with ``reason: "herdr"`` whenever the socket subscription delivers an
  event, so the UI refetches ``/api/agents`` straight away.
"""

from __future__ import annotations

import asyncio
import logging
import threading
import time
from typing import Any, AsyncIterator, Callable, Iterator

from . import util

logger = logging.getLogger(__name__)

PORTFOLIO_EVERY = 6  # ticks (30 s at the default 5 s interval)
HERDR_RETRY_S = 15.0


class EventHub:
    def __init__(self, poll_interval: float = 5.0) -> None:
        self.poll_interval = poll_interval
        self._subscribers: set[asyncio.Queue] = set()
        self._lock = threading.Lock()
        self._loop: asyncio.AbstractEventLoop | None = None

    # ------------------------------------------------------------------ lifecycle
    def bind_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        self._loop = loop

    # ------------------------------------------------------------------ publish
    @staticmethod
    def make_event(kind: str, reason: str) -> dict[str, Any]:
        return {"event": kind, "data": {"ts": util.now_iso(), "reason": reason}}

    def publish(self, kind: str, reason: str = "poll") -> None:
        """Thread-safe: may be called from the Herdr listener thread or the event loop."""
        event = self.make_event(kind, reason)
        with self._lock:
            queues = list(self._subscribers)
        loop = self._loop
        for queue in queues:
            if loop is not None and loop.is_running():
                try:
                    running = asyncio.get_running_loop()
                except RuntimeError:
                    running = None
                if running is loop:
                    queue.put_nowait(event)
                else:
                    loop.call_soon_threadsafe(queue.put_nowait, event)
            else:
                queue.put_nowait(event)

    # ------------------------------------------------------------------ stream
    async def stream(self, max_events: int | None = None) -> AsyncIterator[dict[str, Any]]:
        queue: asyncio.Queue = asyncio.Queue()
        with self._lock:
            self._subscribers.add(queue)
        sent = 0
        tick = 0
        try:
            if max_events is None or sent < max_events:
                yield self.make_event("hello", "connect")
                sent += 1
            while max_events is None or sent < max_events:
                # drain pushed events first (immediate refresh signals)
                pushed: list[dict[str, Any]] = []
                while not queue.empty():
                    pushed.append(queue.get_nowait())
                if not pushed:
                    tick += 1
                    pushed = [self.make_event("agents", "poll"), self.make_event("board", "poll")]
                    if tick % PORTFOLIO_EVERY == 0:
                        pushed.append(self.make_event("portfolio", "poll"))
                for event in pushed:
                    if max_events is not None and sent >= max_events:
                        break
                    yield event
                    sent += 1
                if max_events is not None and sent >= max_events:
                    break
                try:
                    first = await asyncio.wait_for(queue.get(), timeout=self.poll_interval)
                    queue.put_nowait(first)  # re-queue; the drain loop above emits it
                except asyncio.TimeoutError:
                    pass
        finally:
            with self._lock:
                self._subscribers.discard(queue)


class HerdrListener:
    """Background thread: keeps a Herdr event subscription open and publishes ``agents`` refreshes."""

    def __init__(self, hub: EventHub, subscribe: Callable[[], Iterator[dict[str, Any]]], retry_s: float = HERDR_RETRY_S) -> None:
        self.hub = hub
        self._subscribe = subscribe
        self.retry_s = retry_s
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        if self._thread is None:
            self._thread = threading.Thread(target=self._run, name="herdr-events", daemon=True)
            self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                for event in self._subscribe():
                    if self._stop.is_set():
                        return
                    kind = str(event.get("event") or "")
                    self.hub.publish("agents", "herdr")
                    if kind.startswith("workspace"):
                        self.hub.publish("board", "herdr")
            except Exception as exc:  # noqa: BLE001 — unavailable herdr is normal; retry later
                logger.debug("herdr subscription unavailable: %s", exc)
            # Wait before reconnecting (the subscription ended or failed).
            end = time.monotonic() + self.retry_s
            while not self._stop.is_set() and time.monotonic() < end:
                time.sleep(0.2)
