"""Hermes source: sessions (``state.db``) and kanban board(s) under HERMES_HOME.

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
* A board whose database cannot be read keeps its entry in ``boards``, with ``tasks: None`` and a ``reason``.
  It is never reported as a board with no cards. A database is absent only when nothing is there: a folder or a dead
  link in its place is a board that cannot be read.
* A board's ``reason`` is built from a short set of phrases, never an error's own text: SQLite can quote a card's cell.
* The server log gets each such error with its traceback (``log_error``), never with a card's value.
* Task ``updated_at`` = max(created_at, started_at, completed_at, last_heartbeat_at).
"""

from __future__ import annotations

import json
import logging
import re
import sqlite3
import stat
import time
import traceback
from pathlib import Path
from typing import Any, Callable

from .. import util

logger = logging.getLogger(__name__)

ACTIVE_WINDOW_S = 10 * 60
DEFAULT_LIMIT = 50
TRANSCRIPT_TAIL = 40
TEXT_LIMIT = 2000
SUMMARY_LIMIT = 200
SUMMARY_READ = 8192  # characters of a card's text that are masked for its summary: masking a long text is slow
SUMMARY_TOO_LONG = "(withheld: its first line is too long to check for secrets)"
SOURCE_ALIASES = {"subagent": "delegate"}


_SQLITE_REASONS = {  # by SQLite's primary result code
    3: "permission denied",  # SQLITE_PERM
    5: "database is locked",  # SQLITE_BUSY
    6: "database is locked",  # SQLITE_LOCKED
    10: "disk I/O error",  # SQLITE_IOERR
    11: "database disk image is malformed",  # SQLITE_CORRUPT
    14: "unable to open database file",  # SQLITE_CANTOPEN
    26: "file is not a database",  # SQLITE_NOTADB
}


_BAD_TEXT = re.compile(r"Could not decode to UTF-8 column '(\w+)'")
CARD_ID_MAX = 80
NOT_A_BOARD = "something is there that cannot be read as a board"  # a database that is there and is no file


def _sqlite_reason(exc: sqlite3.Error) -> str:
    """Why a board could not be read, without passing on the error's text."""
    message = str(exc)
    # Python's own error for a bad cell names the column first, then quotes the cell
    column = _BAD_TEXT.match(message)
    if column:
        return f"text in the {column[1]} column is not valid UTF-8"
    code = getattr(exc, "sqlite_errorcode", None)
    if code is not None and code & 0xFF in _SQLITE_REASONS:
        return _SQLITE_REASONS[code & 0xFF]
    if re.fullmatch(r"no such (table|column): [\w.]+", message):
        return message  # a name from our own queries or the schema
    name = getattr(exc, "sqlite_errorname", None)
    return f"the database could not be read ({name})" if name else "the database could not be read"


# errors whose message names types, positions, attributes or files, not the value that was being read
_QUOTABLE = (OSError, UnicodeDecodeError, json.JSONDecodeError, AttributeError, TypeError, OverflowError)
_QUOTES_AFTER_COLON = ("could not convert string to float", "invalid literal for int()")


def masked(text: str) -> str:
    """``text`` as the page would show it; withheld when the code that hides secrets cannot be loaded, or the chat
    gateway's key, which it may hold, cannot be read."""
    from .. import tool_calls  # here, because tool_calls imports this module

    if not text:  # nothing to withhold
        return text
    try:
        return tool_calls._mask(text)
    except tool_calls.KeyUnreadable:
        return f"(withheld: {tool_calls.KEY_UNREADABLE})"
    except Exception:  # noqa: BLE001 - unmasked text must not go out
        return "(withheld: it cannot be masked)"


def _card_label(value: Any) -> str:
    """A card's id for the log: masked, cut short and quoted, so a damaged one cannot flood or fake a log line."""
    shown = value.decode("utf-8", "replace") if isinstance(value, bytes) else str(value)
    return repr(util.truncate(masked(shown), CARD_ID_MAX))


def note_bad_text(exc: sqlite3.Error, db: Path, table: str, *, key: str = "id", where: str = "1",
                  params: tuple = ()) -> None:
    """When ``exc`` is SQLite refusing a TEXT cell that is not UTF-8, add a note naming the first such card.

    Args:
        exc: the failed query's error.
        db: the board database.
        table: the table the query read.
        key: the column of ``table`` that holds the card id.
        where: the query's own condition, so that only rows it read are looked at.
        params: the values for ``where``.
    """
    found = _BAD_TEXT.match(str(exc))
    if not found:
        return
    column = found[1]  # letters, digits and underscores only
    try:
        con = HermesSource._connect(db)
        try:
            con.text_factory = bytes
            sql = f"SELECT {key}, {column} FROM {table} WHERE typeof({column}) = 'text' AND ({where})"
            for card_id, value in con.execute(sql, params):
                try:
                    value.decode("utf-8")
                except UnicodeDecodeError:
                    exc.add_note(f"card {_card_label(card_id)}, column {column}")
                    return
        finally:
            con.close()
    except (sqlite3.Error, OSError):
        return  # the note is a help; the first error is still the one reported


def _error_message(exc: BaseException, own_message: bool) -> str:
    if isinstance(exc, sqlite3.Error):
        return _sqlite_reason(exc)  # SQLite's own text can quote a card's cell
    text = str(exc)
    if own_message or isinstance(exc, _QUOTABLE):
        return masked(text)
    if isinstance(exc, ValueError) and text.startswith(_QUOTES_AFTER_COLON):
        return f"{text.split(':')[0]} (value withheld)"
    return "(message withheld: it can quote a value)"


def log_error(log: logging.Logger, what: str, exc: BaseException, *, own_message: bool = False) -> None:
    """Warn with ``what`` and the error's traceback. Not ``exc_info=True``: that prints every message as it is, and a
    message can quote a card. ``own_message``: the app wrote this error's text, so it is logged (masked)."""
    lines = [what]
    seen: set[int] = set()
    error: BaseException | None = exc
    while error is not None and id(error) not in seen:
        seen.add(id(error))
        notes = "".join(f" [{note}]" for note in getattr(error, "__notes__", ()))
        lines.append("Traceback (most recent call last):")
        lines.append("".join(traceback.format_tb(error.__traceback__)).rstrip())
        lines.append(f"{type(error).__name__}: {_error_message(error, own_message and error is exc)}{notes}")
        error = error.__cause__ or (None if error.__suppress_context__ else error.__context__)
    log.warning("%s", "\n".join(line for line in lines if line))


def _text(value: Any) -> Any:
    """A passed-through field, with bytes read as UTF-8: bytes that are not would fail the whole payload's JSON."""
    return value.decode("utf-8") if isinstance(value, bytes) else value


def _access_reason(exc: OSError, otherwise: str) -> str:
    """Why a file or folder could not be looked at, without its path."""
    return "permission denied" if isinstance(exc, PermissionError) else otherwise


def _database(path: Path) -> tuple[bool, str | None]:
    """``(present, reason)``: absent only when there is no such file; ``reason`` when it cannot be looked at."""
    try:
        mode = path.stat().st_mode
    except (FileNotFoundError, NotADirectoryError):
        return False, None
    except OSError as exc:
        log_error(logger, f"board database {masked(str(path))} cannot be looked at", exc)
        return True, _access_reason(exc, "the database file cannot be accessed")
    return stat.S_ISREG(mode), None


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
            return self._read(path, sql, params)
        except sqlite3.Error:
            return []

    def _read(self, path: Path, sql: str, params: tuple = ()) -> list[sqlite3.Row]:
        """Like ``_query``, but a database that cannot be read raises ``sqlite3.Error``."""
        con = self._connect(path)
        try:
            return list(con.execute(sql, params).fetchall())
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
        from .. import tool_calls  # here, because tool_calls imports this module

        # before the cut, and before the tool's name hides that the text is JSON; the route does the rest (app.py)
        content = tool_calls.without_gateway_key(row["content"] or "")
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
        from .. import runs  # here, because runs imports this module

        boards = []
        default = self.home / "kanban.db"
        present, reason = _database(default)
        # a home that is itself no folder holds no database: _not_a_board names that
        if not present and self.home.is_dir() and not runs.absent(default):
            present, reason = True, NOT_A_BOARD
        if present:
            boards.append({"slug": "default", "name": "Default", "db": default, "reason": reason})
        root = self.home / "kanban" / "boards"
        try:  # not is_dir(): it answers False for a folder that cannot be looked at
            mode = root.stat().st_mode
            if not stat.S_ISDIR(mode):
                if not stat.S_ISREG(mode):  # a pipe or a socket is there instead of the folder
                    logger.warning("boards folder %s cannot be read: it is no folder", masked(str(root)))
                    reason = "the boards folder cannot be read"
                    boards.append({"slug": "named-boards", "name": "Named", "db": root, "reason": reason})
                return boards
            children = sorted(root.iterdir(), key=lambda p: p.name.lower())
        except (FileNotFoundError, NotADirectoryError) as exc:
            # a dead link, or a file where a folder belongs, hides every named board; nothing at all hides none
            if self.home.is_dir() and not runs.absent(root):
                log_error(logger, f"boards folder {masked(str(root))} cannot be read", exc)
                reason = "the boards folder cannot be read"
                boards.append({"slug": "named-boards", "name": "Named", "db": root, "reason": reason})
            return boards
        except OSError as exc:  # the named boards are unknown, which is not the same as there being none
            log_error(logger, f"boards folder {masked(str(root))} cannot be read", exc)
            reason = _access_reason(exc, "the boards folder cannot be read")
            boards.append({"slug": "named-boards", "name": "Named", "db": root, "reason": reason})
            return boards
        for child in children:
            if child.name.startswith(("_", ".")) or child.name == "default":
                continue
            db = child / "kanban.db"
            present, reason = _database(db)
            # a stray file is no board, and neither is a folder that simply has no database
            if not present and (child.is_file() or runs.absent(db)):
                continue
            meta = util.read_json(child / "board.json", default={})
            if not isinstance(meta, dict):
                logger.warning("board %s: board.json is not an object, so it is ignored", masked(child.name))
                meta = {}
            if meta.get("archived"):
                continue
            if present:
                slug, name = child.name, meta.get("name") or child.name.replace("-", " ").title()
            else:  # masked, and not title-cased first: a secret in another case is not recognised
                reason = NOT_A_BOARD
                slug, name = masked(child.name), masked(str(meta.get("name") or child.name))
            boards.append({"slug": slug, "name": name, "db": db, "reason": reason})
        return boards

    def _not_a_board(self) -> str | None:
        """When ``_boards`` found none: a Hermes home that is there all the same and cannot be read as one, or that
        should be there and is not, or None when there is nothing. A broken boards folder is listed by ``_boards``."""
        from .. import runs  # here, because runs imports this module

        if not runs.absent(self.home / "kanban.db"):
            return "kanban.db, or a folder it is in, is there but cannot be read as a board"
        if runs.absent(self.home) and not runs.hermes_never_set_up(self.home):
            return "the Hermes home is not there"
        return None

    def board(self) -> dict[str, Any]:
        boards = self._boards()
        if not boards:
            none: dict[str, Any] = {"available": False, "boards": [], "tasks": []}
            problem = self._not_a_board()
            if problem is not None:
                none["error"] = problem
            return none
        tasks: list[dict[str, Any]] = []
        entries: list[dict[str, Any]] = []
        for meta in boards:
            entry = {"slug": meta["slug"], "name": meta["name"]}
            reason = meta["reason"]
            failure: Exception | None = None
            if reason is None:
                try:
                    tasks.extend(self._tasks(meta["slug"], meta["db"]))
                except sqlite3.Error as exc:
                    failure, reason = exc, _sqlite_reason(exc)
                # a card value that cannot be used costs its own board only; the error's text would quote the value
                except UnicodeDecodeError as exc:  # before ValueError, which it is a kind of
                    failure, reason = exc, "a card has text that is not valid UTF-8"
                except (ValueError, OverflowError) as exc:
                    failure, reason = exc, "a card has a value that is not a number"
                except TypeError as exc:
                    failure, reason = exc, "a card has a value of the wrong kind"
            if failure is not None:
                log_error(logger, f"board {masked(meta['slug'])} could not be read: {reason}", failure)
            if reason is not None:
                entry.update(tasks=None, reason=reason)
            entries.append(entry)
        tasks.sort(key=lambda t: t["updated_at"] or "", reverse=True)
        payload: dict[str, Any] = {
            "available": any("reason" not in e for e in entries),
            "boards": entries,
            "tasks": tasks,
        }
        if not payload["available"]:
            payload["error"] = "; ".join(f"{e['name']}: {e['reason']}" for e in entries)
        return payload

    def _card_rows(self, db: Path) -> list[sqlite3.Row]:
        """The ``tasks`` table as the Board reads it."""
        try:
            return self._read(
                db,
                """SELECT id, title, body, assignee, status, priority, created_at, started_at, completed_at, result, last_heartbeat_at,
                          workspace_path, project_id
                   FROM tasks""",
            )
        except sqlite3.OperationalError as exc:
            if "no such column" not in str(exc):
                raise
            # Older schemas may lack workspace_path/project_id; retry without them.
            return self._read(
                db,
                """SELECT id, title, body, assignee, status, priority, created_at, started_at, completed_at, result, last_heartbeat_at,
                          NULL AS workspace_path, NULL AS project_id
                   FROM tasks""",
            )

    def _tasks(self, board_slug: str, db: Path) -> list[dict[str, Any]]:
        """One board's cards. Raises ``sqlite3.Error`` when they cannot be read, and ``ValueError``, ``TypeError`` or
        ``OverflowError`` for a card value that cannot be used, with a note naming the card and column."""
        try:
            rows = self._card_rows(db)
        except sqlite3.OperationalError as exc:
            note_bad_text(exc, db, "tasks")
            raise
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
            column = "id"
            try:
                card_id = _text(row["id"])
                latest: float | None = None
                for column in ("created_at", "started_at", "completed_at", "last_heartbeat_at"):
                    if row[column] is not None:
                        stamp = float(row[column])
                        latest = stamp if latest is None else max(latest, stamp)
                text: dict[str, Any] = {}
                for column in ("title", "status", "assignee", "workspace_path", "project_id"):
                    text[column] = _text(row[column])
                column = "priority"
                priority = int(row["priority"] or 0)
                column = "task_links"
                above = sorted(_text(p) for p in parents.get(row["id"], []))
                below = sorted(_text(c) for c in children.get(row["id"], []))
                column = "result"
                summary = self._summary(row["result"], None)
                if summary is None:
                    column = "body"
                    summary = self._summary(None, row["body"])
            except (ValueError, TypeError, OverflowError) as exc:
                exc.add_note(f"card {_card_label(row['id'])}, column {column}")
                raise
            out.append(
                {
                    "id": card_id,
                    "board": board_slug,
                    "title": text["title"],
                    "status": text["status"],
                    "assignee": text["assignee"],
                    "priority": priority,
                    "parents": above,
                    "children": below,
                    "updated_at": util.epoch_to_iso(latest),
                    "summary": summary,
                    "project_slug": None,  # filled by the API layer from the Heartbeat portfolio
                    "_workspace_path": text["workspace_path"],
                    "_project_id": text["project_id"],
                }
            )
        return out

    @staticmethod
    def _summary(result: str | None, body: str | None) -> str | None:
        """The first line of ``result``, else of ``body``, without its secrets. Masked before it is cut short: a secret
        cut in two is not recognised."""
        from .. import tool_calls  # here, because tool_calls imports this module

        for candidate in (result, body):
            if candidate and candidate.strip():
                text = candidate.strip()
                lines = [re.sub(r"\s+", " ", line).strip() for line in text[:SUMMARY_READ].splitlines()]
                if len(lines) == 1 and len(text) > SUMMARY_READ:
                    return SUMMARY_TOO_LONG  # what marks a secret, or the rest of one, may stand behind the cut
                first = masked(lines[0])
                if len(lines) > 1:
                    # The lines below can show that this one holds a password (echo x |, then docker login
                    # --password-stdin). Only what both readings show is shown, so nothing from below, or from the cut.
                    together = masked("\n".join(line for line in lines if line))
                    first = tool_calls._in_both(first, together.split("\n")[0])
                return util.truncate(first, SUMMARY_LIMIT)
        return None
