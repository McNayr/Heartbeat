"""Usage source: tokens, estimated cost and rate limits across the local agent stores.

Read-only aggregation of three stores plus one CLI:

* **Hermes** ``~/.hermes/state.db`` ``session_model_usage`` (one row per session × model × task,
  cumulative counters with ``first_seen``/``last_seen``) joined to ``sessions`` for ``source``
  and ``profile_name``. A row is bucketed on the local date of ``last_seen``. ``estimated_cost_usd``
  is used as stored; ``cost_status = 'unknown'`` rows carry no cost (``None``) and legacy rows
  without a status only when the stored estimate is positive.
* **Claude Code** ``~/.claude/projects/<dir>/<session>.jsonl`` (+ ``<session>/subagents/*.jsonl``,
  folded into the parent session): every ``assistant`` line carries ``message.model`` and
  ``message.usage``; streamed lines repeat the same ``message.id`` with identical usage, so usage
  is counted **once per message id**. No pricing in the store → cost ``None``.
* **Codex** ``~/.codex/sessions/YYYY/MM/DD/rollout-*.jsonl`` ``token_count`` events whose
  ``info.total_token_usage`` is **cumulative per session** — the last snapshot is the session total
  (never summed); ``api_calls`` = number of snapshots that grew. Codex ``input_tokens`` includes the
  cached tokens, so ``tokens_in`` = input − cached to keep ``tokens_total`` comparable. Cost ``None``.
* **Rate limits** from ``python -m hermes_bag.cli usage --format json`` (Anthropic weekly) and
  ``--runtime codex`` (5 h + weekly); each shelled out with a 10 s timeout, failures tolerated.
* **Antigravity** (``agy``, when ``antigravity_home`` is given): its ``conversation_summaries.db`` holds no
  token counts (the steps are undecoded protobuf), so it never enters the token tables. A separate
  ``antigravity`` block counts conversations and their ``step_count`` per local day, each conversation on
  the day of its ``last_modified_time`` (cumulative, like Hermes rows on ``last_seen``).

Dates are bucketed in the laptop's local timezone (``tz`` injectable). Nothing here raises into
the API. A store that is there but cannot be read, wholly or in part (database, folder, transcript, or a
transcript over ``MAX_FILE_BYTES``), is named in ``unread``: its totals are incomplete, not zero. Missing
stores are not unread; malformed lines are skipped and failing commands give null. One exception: a transcript
already counted that can no longer be read, but whose time, size and inode are unchanged (its permissions changed, say),
keeps its count and is not named.

What was counted from a transcript is kept while the file is unchanged, and with ``cache_file`` across restarts too
(``filecache.py``). Stored per transcript: its full path (which includes project folder names), its file signature
(times, size, inode) and the counted facts (times, session ids, model names, provider, token and call counts). No text
of a conversation.
"""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import stat
import sys
import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone, tzinfo
from pathlib import Path
from typing import Any, Callable, Iterator
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from .. import util
from ..filecache import FileParseCache, breathe
from .antigravity import AntigravitySource
from .codex import _id_from_filename as _codex_id_from_filename

DEFAULT_DAYS = 7
MAX_DAYS = 90
USAGE_CACHE_TTL = 30.0
RATE_LIMIT_TIMEOUT_S = 10.0
RATE_LIMIT_TTL_S = 30.0
MAX_FILE_BYTES = 200 * 1024 * 1024
KNOWN_COST_STATUSES = {"estimated", "included", "actual", "exact", "reported"}
TOKEN_STORES = ("hermes", "claude_code", "codex")  # the names `unread` can hold
RATE_LIMIT_CLIS = {"anthropic": "claude", "codex": "codex"}  # each limit's runtime command, in the default gauge order

Runner = Callable[[list[str]], str | None]


@dataclass(frozen=True)
class Record:
    """One usage fact: a Hermes session×model(×task) row, a Claude Code message or a Codex session."""

    ts: float  # epoch seconds used for day bucketing
    store: str  # hermes | claude_code | codex
    source: str  # hermes:<sessions.source> | claude_code | codex
    profile: str | None  # Hermes profile_name (None for the other stores)
    session: str
    model: str
    provider: str
    api_calls: int
    tokens_in: int
    tokens_out: int
    cache_read: int
    cache_write: int
    reasoning: int
    cost: float | None  # None = no estimate available (not zero)

    @property
    def tokens_total(self) -> int:
        return self.tokens_in + self.tokens_out + self.cache_read + self.cache_write


def _int(value: Any) -> int:
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def _hermes_cost(status: Any, value: Any) -> float | None:
    """Stored estimate → cost, honouring Hermes' own ``cost_status`` vocabulary."""
    if status == "unknown":
        return None
    try:
        amount = float(value or 0.0)
    except (TypeError, ValueError):
        return None
    if status in KNOWN_COST_STATUSES:
        return amount
    return amount if amount > 0 else None  # legacy rows without a status: trust a positive estimate only


def _stat(path: Path) -> os.stat_result | None:
    """None when nothing is there; raises ``OSError`` when that cannot be told."""
    try:
        return path.stat()
    except (FileNotFoundError, NotADirectoryError):
        return None


def _present(path: Path, is_kind: Callable[[int], bool]) -> bool:
    """Whether a store is there. One that cannot be looked at is not proven absent."""
    try:
        found = _stat(path)
    except OSError:
        return True
    return found is not None and is_kind(found.st_mode)


def _listing(folder: Path, failed: list[Path]) -> list[Path]:
    """The entries of a folder; one that is there but cannot be listed goes into ``failed``."""
    try:
        return list(folder.iterdir())
    except (FileNotFoundError, NotADirectoryError):
        return []
    except OSError:
        failed.append(folder)
        return []


def _fresh_enough(path: Path, since: float, failed: list[Path]) -> bool:
    """A transcript whose mtime predates the window (minus a day of slack) cannot hold usage inside it.
    One that may, but cannot be looked at or is too large to read, goes into ``failed``."""
    try:
        found = _stat(path)
    except OSError:
        failed.append(path)
        return False
    if found is None or not stat.S_ISREG(found.st_mode) or found.st_mtime < since - 86400:
        return False
    if found.st_size > MAX_FILE_BYTES:
        failed.append(path)
        return False
    return True


def _jsonl(path: Path, wanted: Callable[[str], bool] | None = None) -> Iterator[dict[str, Any]]:
    """Like `util.iter_jsonl`, but a file that cannot be read raises instead of looking empty (and is not cached).
    With `wanted`, only the lines it picks are parsed."""
    with open(path, "r", encoding="utf-8", errors="replace") as fh:
        for line in fh:
            breathe()
            if wanted is not None and not wanted(line):
                continue
            try:
                obj = json.loads(line.strip())
            except ValueError:
                continue
            if isinstance(obj, dict):
                yield obj


def system_timezone() -> tzinfo:
    """The laptop's zone as a named ``ZoneInfo`` when it can be found (``TZ``, ``/etc/localtime`` →
    ``zoneinfo/<Area>/<City>``), else the fixed current UTC offset. A named zone keeps day buckets right
    across DST changes inside a 90-day window; the fixed offset is the honest fallback."""
    candidates: list[str] = []
    env_tz = os.environ.get("TZ")
    if env_tz:
        candidates.append(env_tz.lstrip(":"))
    try:
        target = os.readlink("/etc/localtime")
    except OSError:
        target = ""
    if "zoneinfo/" in target:
        candidates.append(target.split("zoneinfo/", 1)[1])
    for name in candidates:
        try:
            return ZoneInfo(name)
        except (ZoneInfoNotFoundError, ValueError, OSError):
            continue
    return datetime.now().astimezone().tzinfo or timezone.utc


def _parser_version() -> str | None:
    """Changes with the code that turns a transcript into facts, so a stored result never outlives its parser.
    None (nothing is stored) when that code cannot be read."""
    package = Path(__file__).resolve().parents[1]
    digest = hashlib.sha256()
    try:
        for part in ("sources/usage.py", "sources/codex.py", "util.py"):
            digest.update((package / part).read_bytes())
    except OSError:
        return None
    return digest.hexdigest()


class UsageSource:
    def __init__(
        self,
        hermes_home: Path | str,
        claude_home: Path | str,
        codex_home: Path | str,
        hermes_bag_dir: Path | str,
        *,
        runner: Runner | None = None,
        now: Callable[[], float] | None = None,
        tz: tzinfo | None = None,
        python: str | None = None,
        antigravity_home: Path | str | None = None,
        which: Callable[[str], str | None] | None = None,
        cache_file: Path | str | None = None,  # keeps what was counted across restarts; None: in memory only
    ) -> None:
        self._which = which  # None: shutil.which, as `runs.installed` has it
        self.hermes_home = Path(hermes_home)
        self.claude_home = Path(claude_home)
        self.codex_home = Path(codex_home)
        self.hermes_bag_dir = Path(hermes_bag_dir)
        self.antigravity_home = Path(antigravity_home) if antigravity_home is not None else None
        self._antigravity = AntigravitySource(self.antigravity_home) if self.antigravity_home is not None else None
        self._runner = runner or self._default_runner
        self._now = now or time.time
        self._tz = tz or system_timezone()
        self._python = python or sys.executable
        self._parse_cache = FileParseCache(
            store=Path(cache_file) if cache_file is not None else None,
            version=_parser_version() if cache_file is not None else None,
            max_age_s=(MAX_DAYS + 3) * 86400.0,  # the widest window, its day of slack and the timezone's
        )
        self._rate_limits_memo: tuple[float, dict[str, Any]] | None = None

    # ------------------------------------------------------------------ availability
    @property
    def state_db(self) -> Path:
        return self.hermes_home / "state.db"

    def stores(self) -> dict[str, bool]:
        found = {
            "hermes": _present(self.state_db, stat.S_ISREG),
            "claude_code": _present(self.claude_home / "projects", stat.S_ISDIR),
            "codex": _present(self.codex_home / "sessions", stat.S_ISDIR),
        }
        if self._antigravity is not None:
            found["antigravity"] = self._antigravity.db_path.is_file()
        return found

    def available(self) -> bool:
        return any(self.stores().values())

    # ------------------------------------------------------------------ window helpers
    def _today(self) -> date:
        return datetime.fromtimestamp(self._now(), tz=self._tz).date()

    def _local_date(self, ts: float) -> date | None:
        try:
            return datetime.fromtimestamp(ts, tz=self._tz).date()
        except (OverflowError, OSError, ValueError):
            return None

    # ------------------------------------------------------------------ hermes
    _USAGE_SQL = """
        SELECT u.session_id, u.model, u.billing_provider, u.task, u.api_call_count, u.input_tokens, u.output_tokens,
               u.cache_read_tokens, u.cache_write_tokens, u.reasoning_tokens, u.estimated_cost_usd, u.cost_status,
               u.first_seen, u.last_seen, s.source, s.profile_name, s.started_at
        FROM session_model_usage u
        LEFT JOIN sessions s ON s.id = u.session_id
        WHERE COALESCE(u.last_seen, u.first_seen, s.started_at) >= ?
    """

    def _hermes_records(self, since: float, unread: set[str]) -> list[Record]:
        path = self.state_db
        try:
            found = _stat(path)
            if found is None or not stat.S_ISREG(found.st_mode):
                return []
            con = sqlite3.connect(f"file:{path.resolve().as_posix()}?mode=ro", uri=True, timeout=1.0)
        except (OSError, sqlite3.Error):
            unread.add("hermes")
            return []
        con.row_factory = sqlite3.Row
        try:
            rows = con.execute(self._USAGE_SQL, (since,)).fetchall()
        except sqlite3.Error:
            unread.add("hermes")
            return []
        finally:
            con.close()
        out: list[Record] = []
        for r in rows:
            ts = r["last_seen"] if r["last_seen"] is not None else (r["first_seen"] if r["first_seen"] is not None else r["started_at"])
            try:
                ts = float(ts)
            except (TypeError, ValueError):
                continue
            out.append(
                Record(
                    ts=ts,
                    store="hermes",
                    source=f"hermes:{r['source'] or 'unknown'}",
                    profile=r["profile_name"] or "default",
                    session=str(r["session_id"]),
                    model=r["model"] or "unknown",
                    provider=r["billing_provider"] or "unknown",
                    api_calls=_int(r["api_call_count"]),
                    tokens_in=_int(r["input_tokens"]),
                    tokens_out=_int(r["output_tokens"]),
                    cache_read=_int(r["cache_read_tokens"]),
                    cache_write=_int(r["cache_write_tokens"]),
                    reasoning=_int(r["reasoning_tokens"]),
                    cost=_hermes_cost(r["cost_status"], r["estimated_cost_usd"]),
                )
            )
        return out

    # ------------------------------------------------------------------ claude code
    def _claude_files(self, since: float, unread: set[str] | None = None) -> list[Path]:
        # listed by hand: glob skips a folder it cannot read without a word
        failed: list[Path] = []
        files: list[Path] = []
        for project in _listing(self.claude_home / "projects", failed):
            for child in _listing(project, failed):
                if child.name.endswith(".jsonl"):
                    files.append(child)
                else:
                    files.extend(p for p in _listing(child / "subagents", failed) if p.name.endswith(".jsonl"))
        fresh = [p for p in files if _fresh_enough(p, since, failed)]
        if failed and unread is not None:
            unread.add("claude_code")
        return fresh

    @staticmethod
    def _may_hold_usage(line: str) -> bool:
        """Whether a line can be an assistant message with usage, told without parsing it: tool results make up much
        of a transcript. A line with an escaped lowercase letter (``\\u0061``–``\\u007a``) could spell either word, so it
        is parsed."""
        return ('"usage"' in line and '"assistant"' in line) or "\\u006" in line or "\\u007" in line

    @classmethod
    def _parse_claude(cls, path: Path) -> list[dict[str, Any]]:
        """Per-message usage facts (deduplicated on ``message.id``) for one transcript."""
        default_session = path.parent.parent.name if path.parent.name == "subagents" else path.stem
        seen: set[str] = set()
        out: list[dict[str, Any]] = []
        for obj in _jsonl(path, cls._may_hold_usage):
            if obj.get("type") != "assistant":
                continue
            message = obj.get("message")
            if not isinstance(message, dict):
                continue
            usage = message.get("usage")
            if not isinstance(usage, dict):
                continue
            key = message.get("id") or obj.get("requestId") or obj.get("uuid")
            if not isinstance(key, str) or key in seen:
                continue
            counts = {
                "tokens_in": _int(usage.get("input_tokens")),
                "tokens_out": _int(usage.get("output_tokens")),
                "cache_read": _int(usage.get("cache_read_input_tokens")),
                "cache_write": _int(usage.get("cache_creation_input_tokens")),
            }
            if not any(counts.values()):
                continue  # synthetic / empty messages are not API calls
            seen.add(key)
            details = usage.get("output_tokens_details")
            reasoning = _int(details.get("thinking_tokens")) if isinstance(details, dict) else 0
            when = util.parse_iso(obj.get("timestamp"))
            session = obj.get("sessionId") if isinstance(obj.get("sessionId"), str) else default_session
            out.append(
                {
                    "ts": when.timestamp() if when else None,
                    "session": session,
                    "model": message.get("model") if isinstance(message.get("model"), str) else "unknown",
                    "reasoning": reasoning,
                    **counts,
                }
            )
        return out

    def _claude_records(self, files: list[Path], unread: set[str]) -> list[Record]:
        out: list[Record] = []
        for path in files:
            try:
                facts = self._parse_cache.get(path, self._parse_claude, copied=False) or []  # only read here
            except FileNotFoundError:
                continue  # deleted since it was listed
            except OSError:
                unread.add("claude_code")
                continue
            for fact in facts:
                if fact["ts"] is None:
                    continue
                out.append(
                    Record(
                        ts=fact["ts"],
                        store="claude_code",
                        source="claude_code",
                        profile=None,
                        session=fact["session"],
                        model=fact["model"],
                        provider="anthropic",
                        api_calls=1,
                        tokens_in=fact["tokens_in"],
                        tokens_out=fact["tokens_out"],
                        cache_read=fact["cache_read"],
                        cache_write=fact["cache_write"],
                        reasoning=fact["reasoning"],
                        cost=None,
                    )
                )
        return out

    # ------------------------------------------------------------------ codex
    def _codex_files(self, since: float, unread: set[str] | None = None) -> list[Path]:
        failed: list[Path] = []
        files: list[Path] = []

        def unlisted(exc: OSError) -> None:
            if not isinstance(exc, (FileNotFoundError, NotADirectoryError)):
                failed.append(Path(str(exc.filename)))

        # os.walk, not rglob: rglob skips a folder it cannot read without a word
        for folder, _, names in os.walk(self.codex_home / "sessions", onerror=unlisted):
            files.extend(Path(folder) / name for name in names if name.endswith(".jsonl"))
        fresh = [p for p in files if _fresh_enough(p, since, failed)]
        if failed and unread is not None:
            unread.add("codex")
        return fresh

    _CODEX_MARKERS = (b'"token_count"', b'"turn_context"', b'"session_meta"')

    @classmethod
    def _parse_codex(cls, path: Path) -> dict[str, Any] | None:
        """Session usage = the last cumulative ``total_token_usage`` snapshot (never a sum)."""
        session_id = _codex_id_from_filename(path)
        model: str | None = None
        provider: str | None = None
        last: dict[str, Any] | None = None
        last_ts: str | None = None
        last_total = -1
        calls = 0
        with open(path, "rb") as fh:  # an OSError goes to the caller, so a failed read is not cached as "no usage"
            for raw in fh:
                breathe()
                if not any(marker in raw for marker in cls._CODEX_MARKERS):
                    continue  # cheap pre-filter: tool outputs dominate the file
                try:
                    obj = json.loads(raw)
                except ValueError:
                    continue
                if not isinstance(obj, dict):
                    continue
                payload = obj.get("payload")
                if not isinstance(payload, dict):
                    continue
                kind = obj.get("type")
                if kind == "session_meta":
                    if isinstance(payload.get("id"), str):
                        session_id = payload["id"]
                    if isinstance(payload.get("model_provider"), str):
                        provider = payload["model_provider"]
                    if isinstance(payload.get("model"), str):
                        model = payload["model"]
                elif kind == "turn_context":
                    if isinstance(payload.get("model"), str):
                        model = payload["model"]
                elif kind == "event_msg" and payload.get("type") == "token_count":
                    info = payload.get("info")
                    totals = info.get("total_token_usage") if isinstance(info, dict) else None
                    if not isinstance(totals, dict):
                        continue
                    total = _int(totals.get("total_tokens")) or (_int(totals.get("input_tokens")) + _int(totals.get("output_tokens")))
                    if total > last_total:
                        calls += 1
                        last_total = total
                    last = totals
                    last_ts = obj.get("timestamp") if isinstance(obj.get("timestamp"), str) else last_ts
        if last is None:
            return None
        when = util.parse_iso(last_ts)
        inputs = _int(last.get("input_tokens"))
        cached = _int(last.get("cached_input_tokens"))
        return {
            "ts": when.timestamp() if when else None,
            "session": session_id,
            "model": model or "unknown",
            "provider": provider or "openai",
            "api_calls": calls,
            "tokens_in": max(0, inputs - cached),
            "tokens_out": _int(last.get("output_tokens")),
            "cache_read": cached,
            "cache_write": _int(last.get("cache_write_input_tokens")),
            "reasoning": _int(last.get("reasoning_output_tokens")),
        }

    def _codex_records(self, files: list[Path], unread: set[str]) -> list[Record]:
        out: list[Record] = []
        for path in files:
            try:
                fact = self._parse_cache.get(path, self._parse_codex, copied=False)
            except FileNotFoundError:
                continue  # deleted since it was listed
            except OSError:
                unread.add("codex")
                continue
            if not fact or fact["ts"] is None:
                continue
            out.append(
                Record(
                    ts=fact["ts"],
                    store="codex",
                    source="codex",
                    profile=None,
                    session=fact["session"],
                    model=fact["model"],
                    provider=fact["provider"],
                    api_calls=fact["api_calls"],
                    tokens_in=fact["tokens_in"],
                    tokens_out=fact["tokens_out"],
                    cache_read=fact["cache_read"],
                    cache_write=fact["cache_write"],
                    reasoning=fact["reasoning"],
                    cost=None,
                )
            )
        return out

    # ------------------------------------------------------------------ records → report
    def _records(self, since: float, unread: set[str] | None = None) -> list[Record]:
        """The records since `since`; `unread` collects the stores that could not be read, wholly or in part."""
        unread = set() if unread is None else unread
        claude, codex = self._claude_files(since, unread), self._codex_files(since, unread)
        self._parse_cache.load()
        self._parse_cache.reserve([*claude, *codex])  # both stores share the cache
        records = self._hermes_records(since, unread) + self._claude_records(claude, unread) + self._codex_records(codex, unread)
        self._parse_cache.save()
        return records

    def usage(self, days: int = DEFAULT_DAYS) -> dict[str, Any]:
        days = max(1, min(int(days), MAX_DAYS))
        today = self._today()
        start = today - timedelta(days=days - 1)
        start_epoch = datetime.combine(start, datetime.min.time(), tzinfo=self._tz).timestamp()
        dated: list[tuple[date, Record]] = []
        unread: set[str] = set()
        with ThreadPoolExecutor(max_workers=1) as pool:  # the limit commands take seconds: they run beside the reading
            limits = pool.submit(self.rate_limits)
            for rec in self._records(start_epoch - 86400, unread):
                day = self._local_date(rec.ts)
                if day is not None and start <= day <= today:
                    dated.append((day, rec))
        report = {
            "generated_at": util.now_iso(),
            "window_days": days,
            "window_start": start.isoformat(),
            "window_end": today.isoformat(),
            "timezone": str(self._tz),
            "stores": self.stores(),
            "unread": [name for name in TOKEN_STORES if name in unread],
            "totals": self._totals(dated),
            "by_model": self._by_model(dated),
            "by_day": self._by_day(dated),
            "by_source": self._by_source(dated),
            "by_profile": self._by_profile(dated),
            "rate_limits": limits.result(),
        }
        if self._antigravity is not None:
            report["antigravity"] = self._antigravity_activity(start, today)
        return report

    # ------------------------------------------------------------------ antigravity (no tokens)
    def _antigravity_activity(self, start: date, today: date) -> dict[str, Any]:
        """Conversations and steps per local day; a conversation counts on the day it was last modified."""
        assert self._antigravity is not None
        facts, error = self._antigravity.conversations()
        if error is not None:
            return {"available": False, "error": error, "totals": {"sessions": 0, "steps": 0}, "by_day": []}
        per_day: dict[date, list[int]] = defaultdict(lambda: [0, 0])
        for fact in facts:
            ts = fact["last_active_ts"]
            day = self._local_date(ts) if ts is not None else None
            if day is None or not start <= day <= today:
                continue
            per_day[day][0] += 1
            per_day[day][1] += fact["step_count"]
        by_day = [{"date": day.isoformat(), "sessions": n, "steps": steps} for day, (n, steps) in sorted(per_day.items())]
        totals = {"sessions": sum(r["sessions"] for r in by_day), "steps": sum(r["steps"] for r in by_day)}
        return {"available": True, "error": None, "totals": totals, "by_day": by_day}

    def _grouped(self, dated: list[tuple[date, Record]], key: Callable[[Record], str | None], label: str) -> list[dict[str, Any]]:
        buckets: dict[str, dict[str, Any]] = defaultdict(self._bucket)
        stores: dict[str, str] = {}
        for _, rec in dated:
            k = key(rec)
            if k is None:
                continue
            self._add(buckets[k], rec)
            stores.setdefault(k, rec.store)
        grand_total = sum(r.tokens_total for _, r in dated)
        rows = []
        for k, bucket in buckets.items():
            done = self._finish(bucket, grand_total)
            row = {label: k}
            if label == "source":
                row["store"] = stores[k]
            row.update(
                {
                    "sessions": done["sessions"],
                    "api_calls": done["api_calls"],
                    "tokens_total": done["tokens_total"],
                    "estimated_cost_usd": done["estimated_cost_usd"],
                    "share_pct": done["share_pct"],
                }
            )
            rows.append(row)
        rows.sort(key=lambda r: (-r["tokens_total"], r[label]))
        return rows

    def _by_source(self, dated: list[tuple[date, Record]]) -> list[dict[str, Any]]:
        return self._grouped(dated, lambda r: r.source, "source")

    def _by_profile(self, dated: list[tuple[date, Record]]) -> list[dict[str, Any]]:
        return self._grouped(dated, lambda r: r.profile, "profile")

    def _totals(self, dated: list[tuple[date, Record]]) -> dict[str, Any]:
        bucket = self._bucket()
        for _, rec in dated:
            self._add(bucket, rec)
        row = self._finish(bucket, sum(r.tokens_total for _, r in dated))
        row.pop("share_pct", None)
        row["sessions_without_cost"] = len(bucket["sessions_without_cost"])
        return row

    def _by_day(self, dated: list[tuple[date, Record]]) -> list[dict[str, Any]]:
        buckets: dict[tuple[date, str], dict[str, Any]] = defaultdict(self._bucket)
        for day, rec in dated:
            self._add(buckets[(day, rec.model)], rec)
        rows = []
        for (day, model), bucket in buckets.items():
            done = self._finish(bucket, 0)
            rows.append(
                {
                    "date": day.isoformat(),
                    "model": model,
                    "tokens_total": done["tokens_total"],
                    "estimated_cost_usd": done["estimated_cost_usd"],
                    "api_calls": done["api_calls"],
                }
            )
        rows.sort(key=lambda r: (r["date"], -r["tokens_total"], r["model"]))
        return rows

    @staticmethod
    def _bucket() -> dict[str, Any]:
        return {
            "sessions": set(),
            "api_calls": 0,
            "tokens_in": 0,
            "tokens_out": 0,
            "cache_read": 0,
            "cache_write": 0,
            "reasoning": 0,
            "cost": None,
            "sessions_without_cost": set(),
        }

    @staticmethod
    def _add(bucket: dict[str, Any], rec: Record) -> None:
        bucket["sessions"].add((rec.store, rec.session))
        bucket["api_calls"] += rec.api_calls
        bucket["tokens_in"] += rec.tokens_in
        bucket["tokens_out"] += rec.tokens_out
        bucket["cache_read"] += rec.cache_read
        bucket["cache_write"] += rec.cache_write
        bucket["reasoning"] += rec.reasoning
        if rec.cost is None:
            bucket["sessions_without_cost"].add((rec.store, rec.session))
        else:
            bucket["cost"] = (bucket["cost"] or 0.0) + rec.cost

    @staticmethod
    def _finish(bucket: dict[str, Any], grand_total: int) -> dict[str, Any]:
        total = bucket["tokens_in"] + bucket["tokens_out"] + bucket["cache_read"] + bucket["cache_write"]
        cost = bucket["cost"]
        return {
            "sessions": len(bucket["sessions"]),
            "api_calls": bucket["api_calls"],
            "tokens_in": bucket["tokens_in"],
            "tokens_out": bucket["tokens_out"],
            "cache_read": bucket["cache_read"],
            "cache_write": bucket["cache_write"],
            "reasoning": bucket["reasoning"],
            "tokens_total": total,
            "estimated_cost_usd": round(cost, 6) if cost is not None else None,
            "share_pct": round(100.0 * total / grand_total, 1) if grand_total else 0.0,
        }

    def _by_model(self, dated: list[tuple[date, Record]]) -> list[dict[str, Any]]:
        buckets: dict[tuple[str, str, str], dict[str, Any]] = defaultdict(self._bucket)
        for _, rec in dated:
            self._add(buckets[(rec.model, rec.provider, rec.store)], rec)
        grand_total = sum(r.tokens_total for _, r in dated)
        rows = []
        for (model, provider, store), bucket in buckets.items():
            rows.append({"model": model, "provider": provider, "source": store, **self._finish(bucket, grand_total)})
        rows.sort(key=lambda r: (-r["tokens_total"], r["model"], r["provider"], r["source"]))
        return rows

    # ------------------------------------------------------------------ rate limits
    def _default_runner(self, cmd: list[str]) -> str | None:
        return util.run(cmd, cwd=self.hermes_bag_dir if self.hermes_bag_dir.is_dir() else None, timeout=RATE_LIMIT_TIMEOUT_S)

    def _rate_limit_command(self, runtime: str) -> list[str]:
        cmd = [self._python, "-m", "hermes_bag.cli", "usage"]
        if runtime != "anthropic":
            cmd += ["--runtime", runtime]
        return cmd + ["--format", "json"]

    def _fetch_rate_limit(self, runtime: str) -> tuple[dict[str, Any] | None, str | None]:
        """(raw hermes-bag payload, error) for one runtime; never raises."""
        try:
            text = self._runner(self._rate_limit_command(runtime))
        except Exception as exc:  # noqa: BLE001 - a missing interpreter / timeout must not break the report
            return None, f"{type(exc).__name__}: {exc}"
        if not text:
            return None, "hermes-bag usage command failed or timed out"
        try:
            raw = json.loads(text)
        except ValueError:
            return None, "hermes-bag usage returned invalid JSON"
        if not isinstance(raw, dict):
            return None, "hermes-bag usage returned an unexpected shape"
        return raw, None

    @staticmethod
    def _normalise_window(window: Any) -> dict[str, Any] | None:
        if not isinstance(window, dict):
            return None
        resets = window.get("resets_at")
        resets_iso = util.epoch_to_iso(resets) if isinstance(resets, (int, float)) and not isinstance(resets, bool) else util.normalise_iso(resets)
        used = window.get("used_percent")
        remaining = window.get("remaining_percent")
        return {
            "name": str(window.get("name") or "window"),
            "used_percent": float(used) if isinstance(used, (int, float)) else None,
            "remaining_percent": float(remaining) if isinstance(remaining, (int, float)) else None,
            "window_minutes": _int(window.get("window_minutes")) or None,
            "resets_at": resets_iso,
        }

    @classmethod
    def _normalise_rate_limit(cls, raw: dict[str, Any]) -> dict[str, Any]:
        windows = [w for w in (cls._normalise_window(x) for x in (raw.get("windows") or [])) if w]
        weekly = next((w for w in windows if w["name"] == "weekly" or w["window_minutes"] == 10080), None)
        decision = raw.get("decision")
        if not isinstance(decision, dict):
            decision = {}
        observed = raw.get("observed_at")
        return {
            "provider": raw.get("provider") or raw.get("runtime"),
            "weekly_pct_used": weekly["used_percent"] if weekly else None,
            "resets_at": weekly["resets_at"] if weekly else None,
            "windows": windows,
            "plan_type": raw.get("plan_type"),
            "stale": bool(raw.get("stale")),
            "observed_at": util.normalise_iso(observed) if isinstance(observed, str) else util.epoch_to_iso(observed),
            "band": decision.get("band"),
            "most_constrained_remaining": raw.get("most_constrained_remaining"),
            "source": raw.get("source"),
        }

    def rate_limits(self) -> dict[str, Any]:
        """Anthropic + Codex rate-limit windows via hermes-bag, memoised for ``RATE_LIMIT_TTL_S``.

        A runtime is ``absent`` when its command is not found (``runs.installed``: PATH, then the per-user folders) and
        no window was read for it: that is not an error. Both are still asked, because Hermes can be signed in to a plan
        whose command is not there. ``order`` puts the plan the person has first: one with a reading, then one whose
        command is found."""
        from .. import runs  # here, as in hermes.py: runs imports the sources

        now = self._now()
        memo = self._rate_limits_memo
        if memo and now - memo[0] < RATE_LIMIT_TTL_S:
            return memo[1]
        runtimes = tuple(RATE_LIMIT_CLIS)
        with ThreadPoolExecutor(max_workers=len(runtimes)) as pool:
            fetched = dict(zip(runtimes, pool.map(self._fetch_rate_limit, runtimes)))
        blocks = {name: (self._normalise_rate_limit(raw) if raw else None) for name, (raw, _) in fetched.items()}
        installed = {name: runs.installed(cli, self._which) for name, cli in RATE_LIMIT_CLIS.items()}
        read = {name: bool(block and block["windows"]) for name, block in blocks.items()}
        absent = [name for name in runtimes if not installed[name] and not read[name]]
        blocks.update(dict.fromkeys(absent))
        result = {
            "available": any(blocks.values()),
            **blocks,
            "raw": {name: raw for name, (raw, _) in fetched.items()},
            "errors": {name: None if name in absent else err for name, (_, err) in fetched.items()},
            "absent": absent,
            "order": sorted(runtimes, key=lambda name: (not read[name], not installed[name])),
        }
        self._rate_limits_memo = (now, result)
        return result
