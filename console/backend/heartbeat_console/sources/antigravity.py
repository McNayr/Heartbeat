"""Antigravity (``agy``) source.

Reads ``conversation_summaries.db`` in ``~/.gemini/antigravity-cli/`` (``HEARTBEAT_CONSOLE_AGY_DIR``
overrides the directory): the SQLite index agy keeps of its conversations, table
``conversation_summaries`` with one row per conversation (``conversation_id``, ``title``, ``preview``,
``step_count``, ``last_modified_time``, ``last_user_input_time``, ``workspace_uris``, ``status``,
``agent_name`` / ``parent_conversation_id`` / ``nesting_depth`` for subagent conversations, ``killed``,
``not_fully_idle``, ``project_id``). Timestamps are UTC text with nanoseconds
(``2026-11-18 13:19:01.514335265+00:00``); Go's zero time (``0001-01-01 ...``) means "never".
``workspace_uris`` is a JSON list of ``file://`` URIs; ``status`` is
``CASCADE_RUN_STATUS_<IDLE|RUNNING|BUSY|CANCELING|UNSPECIFIED>`` (reported lower-cased, prefix dropped).

Never read: ``raw_summary`` and ``conversations/<id>.db`` (protobuf: no transcript and no token counts
come from this store) and ``history.jsonl`` (prompt history without a conversation id). Titles and
previews are single-lined and capped at 200 characters. The table has no creation time, so
``started_at`` is ``None``.

Read-only, and nothing in ``~/.gemini`` is ever written, sidecars included. The database is opened with a
``file:...?mode=ro`` URI plus one of two flags:

* ``-wal`` present (agy has the store open, or a killed agy left its sidecars): ``readonly_shm=1``. The reader
  joins SQLite's WAL protocol through a read-only mapping of the ``-shm`` (agy maintains it; with no live
  agy SQLite reads the WAL itself into private memory), so the newest committed rows are seen. A plain
  ``mode=ro`` reader would record read marks in agy's ``-shm``, or truncate and rebuild it when no agy holds it.
* no ``-wal``: every committed row is in the main file and ``immutable=1`` reads it without locking. A plain
  ``mode=ro`` reader of a WAL database creates empty ``-wal``/``-shm`` files next to it.

Any failure (missing file or table, a lock, corruption, a ``-wal`` without its ``-shm``) is
``available: false`` plus the reason, never a database error's own text.

``active`` (best effort): a live ``agy`` process whose command line names the conversation id, or whose
cwd is a workspace of the conversation that is the newest top-level, not-killed one there; or the store
says RUNNING/BUSY/CANCELING (or not fully idle) for a conversation that is not killed and changed within
``ACTIVE_WINDOW_S`` (a crashed run keeps RUNNING forever).
"""

from __future__ import annotations

import json
import os
import re
import sqlite3
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Callable
from urllib.parse import unquote, urlparse

from .. import procs, util
from .hermes import _sqlite_reason

DB_NAME = "conversation_summaries.db"
DEFAULT_LIMIT = 50
TEXT_LIMIT = 200
ACTIVE_WINDOW_S = 10 * 60
BUSY_TIMEOUT_S = 1.0
PROCESS_NAMES = ("agy",)
STATUS_PREFIX = "CASCADE_RUN_STATUS_"
RUNNING_STATUSES = frozenset({"running", "busy", "canceling"})

ProcessLister = Callable[[], list[dict[str, Any]]]

_COLUMNS = (
    "conversation_id", "title", "preview", "step_count", "last_modified_time", "last_user_input_time", "workspace_uris",
    "status", "project_id", "agent_name", "parent_conversation_id", "nesting_depth", "killed", "not_fully_idle",
)
_SQL = f"SELECT {', '.join(_COLUMNS)} FROM conversation_summaries"  # never raw_summary (protobuf)
_TS_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})[ T](\d{2}:\d{2}:\d{2})(?:\.(\d+))?\s*(Z|[+-]\d{2}:?\d{2})?$")


def agy_epoch(value: Any) -> float | None:
    """agy timestamp (text with up to nanoseconds, or epoch s/ms) -> epoch seconds; zero time / junk -> None."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        ts = float(value) / (1000.0 if value > 1e12 else 1.0)
        return ts if ts > 0 else None
    if not isinstance(value, str):
        return None
    m = _TS_RE.match(value.strip())
    if not m:
        return None
    day, clock, frac, tz = m.groups()
    tz = "+00:00" if tz in (None, "Z") else (tz if ":" in tz else f"{tz[:3]}:{tz[3:]}")
    try:
        dt = datetime.fromisoformat(f"{day}T{clock}.{(frac or '')[:6].ljust(6, '0')}{tz}")
    except ValueError:
        return None
    return dt.timestamp() if dt.year >= 1971 else None  # Go's zero time 0001-01-01 = never


def workspace_paths(raw: Any) -> list[str]:
    """``'["file:///home/x/My%20Dir"]'`` -> ``["/home/x/My Dir"]`` (plain paths pass through)."""
    try:
        uris = json.loads(raw) if isinstance(raw, str) else raw
    except ValueError:
        uris = raw
    if isinstance(uris, str):
        uris = [uris]
    if not isinstance(uris, list):
        return []
    out: list[str] = []
    for uri in uris:
        if not isinstance(uri, str) or not uri.strip():
            continue
        path = unquote(urlparse(uri).path) if uri.startswith("file:") else uri
        if path:
            out.append(path)
    return out


def normalise_status(raw: Any) -> str:
    text = str(raw or "").strip()
    if text.upper().startswith(STATUS_PREFIX):
        text = text[len(STATUS_PREFIX):]
    return text.lower() or "unknown"


def _clip(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    text = re.sub(r"\s+", " ", value).strip()
    return util.truncate(text, TEXT_LIMIT) if text else None


def _int(value: Any) -> int:
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def _flag(value: Any) -> bool:
    if isinstance(value, str):
        return value.strip().lower() in {"1", "true", "t", "yes"}
    return bool(value)


class AntigravitySource:
    def __init__(
        self,
        home: Path | str,
        process_lister: ProcessLister | None = None,
        now: Callable[[], float] | None = None,
        busy_timeout: float = BUSY_TIMEOUT_S,
    ) -> None:
        self.home = Path(home)
        self._list_processes = process_lister or (lambda: procs.list_processes(PROCESS_NAMES))
        self._now = now or time.time
        self._busy_timeout = busy_timeout

    @property
    def db_path(self) -> Path:
        return self.home / DB_NAME

    # ------------------------------------------------------------------ reading
    def _connect(self) -> sqlite3.Connection:
        path = self.db_path.resolve()
        uri = path.as_uri() + "?mode=ro"
        if Path(f"{path}-wal").exists():
            uri += "&readonly_shm=1"  # WAL reader that never writes agy's -shm (see the module docstring)
        else:
            uri += "&immutable=1"  # no -wal: read the main file without creating -wal/-shm in ~/.gemini
        return sqlite3.connect(uri, uri=True, timeout=self._busy_timeout)

    def _load(self) -> tuple[list[dict[str, Any]], str | None]:
        """(rows newest first, None) or ([], error). Never raises."""
        if not self.db_path.is_file():
            return [], f"{DB_NAME} not found in {self.home}"
        try:
            con = self._connect()
        except sqlite3.Error as exc:
            return [], _sqlite_reason(exc)
        except OSError as exc:
            return [], util.safe_reason(exc)
        try:
            con.row_factory = sqlite3.Row
            raw = con.execute(_SQL).fetchall()
        except sqlite3.Error as exc:
            return [], _sqlite_reason(exc)  # SQLite's own text can quote a title or preview
        finally:
            con.close()
        rows = [self._row(r) for r in raw]
        rows.sort(key=lambda r: r["_ts"] or 0.0, reverse=True)
        return rows, None

    @staticmethod
    def _row(r: sqlite3.Row) -> dict[str, Any]:
        last_ts = agy_epoch(r["last_modified_time"])
        workspaces = workspace_paths(r["workspace_uris"])
        agent_name = _clip(r["agent_name"])
        preview = _clip(r["preview"])
        title = _clip(r["title"]) or preview or (f"{agent_name} (subagent)" if agent_name else None) or "agy conversation"
        return {
            "id": str(r["conversation_id"] or ""),
            "title": util.truncate(title, TEXT_LIMIT),
            "preview": preview,
            "cwd": workspaces[0] if workspaces else None,
            "workspaces": workspaces,
            "started_at": None,
            "last_active_at": util.epoch_to_iso(last_ts),
            "last_user_input_at": util.epoch_to_iso(agy_epoch(r["last_user_input_time"])),
            "step_count": _int(r["step_count"]),
            "status": normalise_status(r["status"]),
            "active": False,
            "killed": _flag(r["killed"]),
            "agent_name": agent_name,
            "parent_id": _clip(r["parent_conversation_id"]),
            "nesting_depth": _int(r["nesting_depth"]),
            "project_id": _clip(r["project_id"]),
            "_ts": last_ts,
            "_not_fully_idle": _flag(r["not_fully_idle"]),
        }

    @staticmethod
    def _public(row: dict[str, Any]) -> dict[str, Any]:
        return {k: v for k, v in row.items() if not k.startswith("_")}

    # ------------------------------------------------------------------ active
    def _process_ids(self, rows: list[dict[str, Any]]) -> set[str]:
        try:
            processes = [p for p in self._list_processes() if (p.get("name") or "").lower() in PROCESS_NAMES]
        except Exception:  # noqa: BLE001
            return set()
        ids: set[str] = set()
        for proc in processes:
            cmd = proc.get("cmdline") or ""
            named = {r["id"] for r in rows if r["id"] and r["id"] in cmd}
            if named:
                ids |= named
                continue
            pcwd = proc.get("cwd")
            if not pcwd:
                continue
            here = os.path.normpath(pcwd)
            for r in rows:  # newest first: the conversation this process most likely runs
                if r["nesting_depth"] == 0 and not r["killed"] and any(os.path.normpath(w) == here for w in r["workspaces"]):
                    ids.add(r["id"])
                    break
        return ids

    def _mark_active(self, rows: list[dict[str, Any]]) -> None:
        now = self._now()
        live = self._process_ids(rows)
        for r in rows:
            recent = r["_ts"] is not None and now - r["_ts"] <= ACTIVE_WINDOW_S
            store_busy = (r["status"] in RUNNING_STATUSES or r["_not_fully_idle"]) and not r["killed"] and recent
            r["active"] = r["id"] in live or store_busy

    # ------------------------------------------------------------------ public
    def available(self) -> bool:
        return self._load()[1] is None

    def listing(self, limit: int = DEFAULT_LIMIT) -> dict[str, Any]:
        """``{"available", "error", "sessions"}`` for ``GET /api/agents``."""
        limit = max(1, min(int(limit), 500))
        rows, error = self._load()
        if error is not None:
            return {"available": False, "error": error, "sessions": []}
        self._mark_active(rows)
        return {"available": True, "error": None, "sessions": [self._public(r) for r in rows[:limit]]}

    def sessions(self, limit: int = DEFAULT_LIMIT) -> list[dict[str, Any]]:
        return self.listing(limit)["sessions"]

    def session(self, conversation_id: str) -> dict[str, Any] | None:
        rows, error = self._load()
        if error is not None:
            return None
        self._mark_active(rows)
        for row in rows:
            if row["id"] == conversation_id:
                detail = self._public(row)
                detail["transcript_tail"] = []  # steps are protobuf blobs; not decoded
                return detail
        return None

    def conversations(self) -> tuple[list[dict[str, Any]], str | None]:
        """(``[{id, last_active_ts, step_count, nesting_depth}]`` newest first, error) for the usage report."""
        rows, error = self._load()
        facts = [{"id": r["id"], "last_active_ts": r["_ts"], "step_count": r["step_count"], "nesting_depth": r["nesting_depth"]} for r in rows]
        return facts, error
