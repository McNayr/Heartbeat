"""Hermes source: sessions (``state.db``), kanban board(s) and runtime files under HERMES_HOME.

Everything is read-only: SQLite is opened with ``file:...?mode=ro`` URIs, JSON files are
only read. Heuristics:

* ``last_active_at`` = ``sessions.last_activity_at`` if set, else the newest
  ``messages.timestamp`` for the session, else ``started_at`` (most historical rows have a
  NULL ``last_activity_at``).
* ``active`` = ``ended_at IS NULL`` **and** ``last_active_at`` within ``ACTIVE_WINDOW_S``
  (10 minutes) of now.
* ``source``: Hermes' ``subagent`` is reported as ``delegate`` (contract vocabulary); other
  values (cli, matrix, cron, local, acp, oneshot, kanban…) pass through unchanged.
* Boards: ``default`` lives at ``<home>/kanban.db``; additional boards at
  ``<home>/kanban/boards/<slug>/kanban.db`` with ``board.json`` metadata (archived boards skipped).
* Task ``updated_at`` = max(created_at, started_at, completed_at, last_heartbeat_at).
"""

from __future__ import annotations

import json
import re
import sqlite3
import time
from pathlib import Path
from typing import Any, Callable

from .. import util

ACTIVE_WINDOW_S = 10 * 60
DEFAULT_LIMIT = 50
TRANSCRIPT_TAIL = 40
TEXT_LIMIT = 2000
SUMMARY_LIMIT = 200
SOURCE_ALIASES = {"subagent": "delegate"}


class HermesSource:
    def __init__(self, home: Path | str, now: Callable[[], float] | None = None) -> None:
        self.home = Path(home)
        self._now = now or time.time

    # ------------------------------------------------------------------ plumbing
    @property
    def state_db(self) -> Path:
        return self.home / "state.db"

    def available(self) -> bool:
        return self.state_db.is_file()

    @staticmethod
    def _connect(path: Path) -> sqlite3.Connection:
        uri = f"file:{path.resolve().as_posix()}?mode=ro"
        con = sqlite3.connect(uri, uri=True, timeout=1.0)
        con.row_factory = sqlite3.Row
        return con

    def _query(self, path: Path, sql: str, params: tuple = ()) -> list[sqlite3.Row]:
        if not path.is_file():
            return []
        try:
            con = self._connect(path)
        except sqlite3.Error:
            return []
        try:
            return list(con.execute(sql, params).fetchall())
        except sqlite3.Error:
            return []
        finally:
            con.close()

    # ------------------------------------------------------------------ sessions
    _SESSION_SQL = """
        SELECT s.id, s.title, s.source, s.model, s.profile_name, s.started_at, s.ended_at, s.message_count, s.cwd,
               COALESCE(s.last_activity_at, (SELECT MAX(m.timestamp) FROM messages m WHERE m.session_id = s.id), s.started_at) AS last_active
        FROM sessions s
        WHERE COALESCE(s.hidden, 0) = 0 AND COALESCE(s.archived, 0) = 0
        ORDER BY last_active DESC, s.started_at DESC
        LIMIT ?
    """

    def _row_to_session(self, row: sqlite3.Row) -> dict[str, Any]:
        last_active = row["last_active"]
        ended = row["ended_at"]
        active = ended is None and last_active is not None and (self._now() - float(last_active)) <= ACTIVE_WINDOW_S
        source = row["source"] or "unknown"
        return {
            "id": row["id"],
            "title": row["title"] or f"{source} session",
            "source": SOURCE_ALIASES.get(source, source),
            "profile": row["profile_name"] or "default",
            "model": row["model"],
            "started_at": util.epoch_to_iso(row["started_at"]),
            "last_active_at": util.epoch_to_iso(last_active),
            "active": bool(active),
            "message_count": int(row["message_count"] or 0),
            "cwd": row["cwd"],
        }

    def sessions(self, limit: int = DEFAULT_LIMIT) -> list[dict[str, Any]]:
        limit = max(1, min(int(limit), 500))
        rows = self._query(self.state_db, self._SESSION_SQL, (limit,))
        return [self._row_to_session(r) for r in rows]

    def session(self, session_id: str) -> dict[str, Any] | None:
        rows = self._query(
            self.state_db,
            self._SESSION_SQL.replace("WHERE COALESCE(s.hidden, 0) = 0 AND COALESCE(s.archived, 0) = 0", "WHERE s.id = ?"),
            (session_id, 1),
        )
        if not rows:
            return None
        detail = self._row_to_session(rows[0])
        detail["transcript_tail"] = self._transcript_tail(session_id)
        return detail

    def _transcript_tail(self, session_id: str) -> list[dict[str, Any]]:
        rows = self._query(
            self.state_db,
            """SELECT role, content, tool_calls, tool_name, timestamp FROM messages
               WHERE session_id = ? AND role IN ('user', 'assistant', 'tool', 'system')
               ORDER BY timestamp DESC, id DESC LIMIT ?""",
            (session_id, TRANSCRIPT_TAIL),
        )
        out = []
        for row in reversed(rows):
            out.append({"role": row["role"], "ts": util.epoch_to_iso(row["timestamp"]), "text": self._message_text(row)})
        return out

    @staticmethod
    def _message_text(row: sqlite3.Row) -> str:
        content = row["content"] or ""
        if row["role"] == "tool":
            name = row["tool_name"] or "tool"
            return util.truncate(f"{name}: {content}", TEXT_LIMIT) or ""
        if not content.strip() and row["tool_calls"]:
            try:
                calls = json.loads(row["tool_calls"])
                names = [c.get("function", {}).get("name") or c.get("name") or "?" for c in calls if isinstance(c, dict)]
            except (ValueError, AttributeError):
                names = ["?"]
            return f"[tool calls: {', '.join(names)}]"
        return util.truncate(content, TEXT_LIMIT) or ""

    # ------------------------------------------------------------------ board
    def _boards(self) -> list[dict[str, Any]]:
        boards = []
        if (self.home / "kanban.db").is_file():
            boards.append({"slug": "default", "name": "Default", "db": self.home / "kanban.db"})
        root = self.home / "kanban" / "boards"
        if root.is_dir():
            for child in sorted(root.iterdir(), key=lambda p: p.name.lower()):
                if not child.is_dir() or child.name.startswith(("_", ".")) or child.name == "default":
                    continue
                db = child / "kanban.db"
                if not db.is_file():
                    continue
                meta = util.read_json(child / "board.json", default={}) or {}
                if meta.get("archived"):
                    continue
                name = meta.get("name") or child.name.replace("-", " ").title()
                boards.append({"slug": child.name, "name": name, "db": db})
        return boards

    def board(self) -> dict[str, Any]:
        boards = self._boards()
        if not boards:
            return {"available": False, "boards": [], "tasks": []}
        tasks: list[dict[str, Any]] = []
        for meta in boards:
            tasks.extend(self._tasks(meta["slug"], meta["db"]))
        tasks.sort(key=lambda t: t["updated_at"] or "", reverse=True)
        return {
            "available": True,
            "boards": [{"slug": b["slug"], "name": b["name"]} for b in boards],
            "tasks": tasks,
        }

    def _tasks(self, board_slug: str, db: Path) -> list[dict[str, Any]]:
        rows = self._query(
            db,
            """SELECT id, title, body, assignee, status, priority, created_at, started_at, completed_at, result, last_heartbeat_at,
                      workspace_path, project_id
               FROM tasks""",
        )
        if not rows:
            # Older schemas may lack workspace_path/project_id; retry without them.
            rows = self._query(
                db,
                """SELECT id, title, body, assignee, status, priority, created_at, started_at, completed_at, result, last_heartbeat_at,
                          NULL AS workspace_path, NULL AS project_id
                   FROM tasks""",
            )
        if not rows:
            return []
        links = self._query(db, "SELECT parent_id, child_id FROM task_links")
        parents: dict[str, list[str]] = {}
        children: dict[str, list[str]] = {}
        for link in links:
            parents.setdefault(link["child_id"], []).append(link["parent_id"])
            children.setdefault(link["parent_id"], []).append(link["child_id"])
        out = []
        for row in rows:
            stamps = [row["created_at"], row["started_at"], row["completed_at"], row["last_heartbeat_at"]]
            latest = max((float(s) for s in stamps if s is not None), default=None)
            out.append(
                {
                    "id": row["id"],
                    "board": board_slug,
                    "title": row["title"],
                    "status": row["status"],
                    "assignee": row["assignee"],
                    "priority": int(row["priority"] or 0),
                    "parents": sorted(parents.get(row["id"], [])),
                    "children": sorted(children.get(row["id"], [])),
                    "updated_at": util.epoch_to_iso(latest),
                    "summary": self._summary(row["result"], row["body"]),
                    "project_slug": None,  # filled by the API layer from the Heartbeat portfolio
                    "_workspace_path": row["workspace_path"],
                    "_project_id": row["project_id"],
                }
            )
        return out

    @staticmethod
    def _summary(result: str | None, body: str | None) -> str | None:
        for candidate in (result, body):
            if candidate and candidate.strip():
                first = next((ln.strip() for ln in candidate.splitlines() if ln.strip()), "")
                first = re.sub(r"\s+", " ", first)
                return util.truncate(first, SUMMARY_LIMIT)
        return None

    # ------------------------------------------------------------------ runtime files
    def runtime(self) -> dict[str, Any]:
        gw = util.read_json(self.home / "gateway_state.json")
        gateway = None
        if isinstance(gw, dict):
            platforms = gw.get("platforms") or {}
            gateway = {
                "pid": gw.get("pid"),
                "state": gw.get("gateway_state"),
                "active_agents": gw.get("active_agents"),
                "platforms": {k: (v or {}).get("state") for k, v in platforms.items() if isinstance(v, dict)},
                "updated_at": util.normalise_iso(gw.get("updated_at")),
                "version": gw.get("code_version"),
            }
        jobs_doc = util.read_json(self.home / "cron" / "jobs.json")
        jobs = jobs_doc.get("jobs", []) if isinstance(jobs_doc, dict) else (jobs_doc if isinstance(jobs_doc, list) else [])
        jobs = [j for j in jobs if isinstance(j, dict)]
        processes = util.read_json(self.home / "processes.json", default=[])
        ledger = util.read_json(self.home / "spawn-ledger.json", default=[])
        return {
            "gateway": gateway,
            "cron": {"jobs": len(jobs), "enabled": sum(1 for j in jobs if j.get("enabled", True))},
            "processes": processes if isinstance(processes, list) else [],
            "spawn_ledger": [
                {
                    "pid": e.get("pid"),
                    "purpose": e.get("purpose"),
                    "profile": e.get("profile") or "default",
                    "argv": e.get("argv"),
                    "registered_at": util.epoch_to_iso(e.get("registered_at")),
                }
                for e in (ledger if isinstance(ledger, list) else [])
                if isinstance(e, dict)
            ],
        }
