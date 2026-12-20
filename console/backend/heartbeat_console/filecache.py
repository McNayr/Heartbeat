"""Per-file parse cache keyed on (path, mtime_ns, size) so unchanged transcripts are parsed once."""

from __future__ import annotations

import copy
import threading
from pathlib import Path
from typing import Any, Callable


class FileParseCache:
    def __init__(self, max_entries: int = 2000) -> None:
        self.max_entries = max_entries
        self._lock = threading.Lock()
        self._items: dict[str, tuple[int, int, Any]] = {}

    def get(self, path: Path, parse: Callable[[Path], Any]) -> Any:
        """Return ``parse(path)``, memoised until the file's mtime or size changes.

        Values are deep-copied on the way out so callers may mutate them freely.
        """
        try:
            stat = path.stat()
        except OSError:
            return None
        key = str(path)
        sig = (stat.st_mtime_ns, stat.st_size)
        with self._lock:
            hit = self._items.get(key)
            if hit and (hit[0], hit[1]) == sig:
                return copy.deepcopy(hit[2])
        value = parse(path)
        with self._lock:
            if len(self._items) >= self.max_entries:
                self._items.pop(next(iter(self._items)))
            self._items[key] = (sig[0], sig[1], copy.deepcopy(value))
        return value

    def clear(self) -> None:
        with self._lock:
            self._items.clear()
