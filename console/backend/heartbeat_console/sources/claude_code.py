"""Claude Code source.

Reads ``~/.claude/projects/<encoded-cwd>/<session-id>.jsonl`` (one JSON object per line; the
``user``/``assistant`` lines carry ``timestamp``, ``cwd``, ``sessionId`` and ``message.content``
as a string or a list of blocks) plus ``~/.claude/history.jsonl`` (``display`` / ``timestamp`` ms /
``project`` / ``sessionId``) for the first prompt when the transcript only holds meta or tool
results. ``running`` = a live ``claude`` process whose cwd matches the session cwd or whose
command line mentions the session id (best effort). Malformed lines are skipped, never raised.
"""

from __future__ import annotations

import os
import time
from pathlib import Path
from typing import Any, Callable

from .. import procs, util
from ..filecache import FileParseCache

DEFAULT_LIMIT = 50
TRANSCRIPT_TAIL = 40
TEXT_LIMIT = 2000
PROMPT_LIMIT = 300
PROCESS_NAMES = ("claude",)
MAX_FILE_BYTES = 200 * 1024 * 1024  # skip pathological transcripts

ProcessLister = Callable[[], list[dict[str, Any]]]


def decode_project_dir(name: str) -> str:
    """``-home-fakeuser`` -> ``/home/fakeuser`` (lossy: dashes inside path segments are ambiguous)."""
    if name.startswith("-"):
        return "/" + name[1:].replace("-", "/")
    return name.replace("-", "/")


def _block_text(block: Any) -> str | None:
    if isinstance(block, str):
        return block
    if not isinstance(block, dict):
        return None
    kind = block.get("type")
    if kind == "text":
        return str(block.get("text") or "")
    if kind == "tool_use":
        return f"[tool use: {block.get('name') or '?'}]"
    if kind == "tool_result":
        content = block.get("content")
        if isinstance(content, list):
            parts = [_block_text(b) for b in content]
            return "\n".join(p for p in parts if p)
        return str(content or "")
    if kind == "image":
        return "[image]"
    return None  # thinking / unknown blocks are dropped


def message_text(message: Any) -> tuple[str, bool]:
    """(flattened text, is_tool_result) for a ``message`` object."""
    if not isinstance(message, dict):
        return "", False
    content = message.get("content")
    if isinstance(content, str):
        return content, False
    if isinstance(content, list):
        is_tool = bool(content) and all(isinstance(b, dict) and b.get("type") == "tool_result" for b in content)
        parts = [_block_text(b) for b in content]
        return "\n".join(p for p in parts if p), is_tool
    return "", False


def _mtime(path: Path) -> float:
    """The sort key: 0 for a transcript that cannot be looked at, such as one deleted since it was listed."""
    try:
        return path.stat().st_mtime
    except OSError:
        return 0


class ClaudeCodeSource:
    def __init__(self, home: Path | str, process_lister: ProcessLister | None = None) -> None:
        self.home = Path(home)
        self._list_processes = process_lister or (lambda: procs.list_processes(PROCESS_NAMES))
        self._parse_cache = FileParseCache()

    @property
    def projects_dir(self) -> Path:
        return self.home / "projects"

    def available(self) -> bool:
        return self.projects_dir.is_dir()

    # ------------------------------------------------------------------ scanning
    def _session_files(self) -> list[Path]:
        if not self.available():
            return []
        files: list[Path] = []
        try:
            for project in self.projects_dir.iterdir():
                if not project.is_dir():
                    continue
                for path in project.glob("*.jsonl"):
                    if path.is_file():
                        files.append(path)
        except OSError:
            return files
        # newest first by mtime so a limit does not force parsing every transcript
        files.sort(key=_mtime, reverse=True)
        return files

    def _parse(self, path: Path, with_tail: bool) -> dict[str, Any] | None:
        try:
            if path.stat().st_size > MAX_FILE_BYTES:
                return None
        except OSError:
            return None
        session_id = path.stem
        first_ts: str | None = None
        last_ts: str | None = None
        cwd: str | None = None
        first_prompt: str | None = None
        count = 0
        tail: list[dict[str, Any]] = []
        for obj in util.iter_jsonl(path):
            kind = obj.get("type")
            if kind not in ("user", "assistant"):
                continue
            if obj.get("isMeta"):
                continue
            count += 1
            ts = obj.get("timestamp")
            if isinstance(ts, str):
                first_ts = first_ts or ts
                last_ts = ts if last_ts is None or ts > last_ts else last_ts
            if isinstance(obj.get("cwd"), str):
                cwd = obj["cwd"]
            if isinstance(obj.get("sessionId"), str):
                session_id = obj["sessionId"]
            text, is_tool = message_text(obj.get("message"))
            if kind == "user" and not is_tool and first_prompt is None and text.strip():
                first_prompt = util.truncate(text.strip(), PROMPT_LIMIT)
            if with_tail:
                role = "tool" if (kind == "user" and is_tool) else kind
                tail.append({"role": role, "ts": util.normalise_iso(ts) or ts, "text": util.truncate(text, TEXT_LIMIT) or ""})
                if len(tail) > TRANSCRIPT_TAIL:
                    del tail[0]
        if count == 0:
            return None
        return {
            "id": session_id,
            "project_dir": str(path.parent),
            "cwd": cwd or decode_project_dir(path.parent.name),
            "started_at": util.normalise_iso(first_ts),
            "last_active_at": util.normalise_iso(last_ts) or util.epoch_to_iso(path.stat().st_mtime if path.exists() else None),
            "first_prompt": first_prompt,
            "message_count": count,
            "running": False,
            "_tail": tail,
        }

    def _listed(self, path: Path) -> dict[str, Any] | None:
        """A transcript's line in the list, kept by the parse cache."""

        def parse(p: Path) -> dict[str, Any] | None:
            # `iter_jsonl` gives nothing for a file it cannot open: raise, so that the cache keeps what it had
            with open(p, "rb"):
                pass
            return self._parse(p, with_tail=False)

        try:
            return self._parse_cache.get(path, parse)
        except OSError:
            return None  # cannot be read, and nothing kept still holds

    # ------------------------------------------------------------------ history
    def _history_prompts(self) -> dict[str, str]:
        try:
            return self._parse_cache.get(self.home / "history.jsonl", self._parse_history) or {}
        except OSError:
            return {}

    @staticmethod
    def _parse_history(path: Path) -> dict[str, str]:
        """First prompt per session id. The file only grows, so it is read through the parse cache."""
        prompts: dict[str, str] = {}
        with open(path, "rb"):  # as in `_listed`: unreadable is not empty
            pass
        for obj in util.iter_jsonl(path):
            sid = obj.get("sessionId")
            display = obj.get("display")
            if isinstance(sid, str) and isinstance(display, str) and display.strip() and sid not in prompts:
                prompts[sid] = util.truncate(display.strip(), PROMPT_LIMIT) or ""
        return prompts

    # ------------------------------------------------------------------ running
    def _running_ids(self, sessions: list[dict[str, Any]]) -> set[str]:
        try:
            processes = [p for p in self._list_processes() if (p.get("name") or "").lower() in PROCESS_NAMES]
        except Exception:  # noqa: BLE001
            return set()
        running: set[str] = set()
        for proc in processes:
            cmd = proc.get("cmdline") or ""
            pcwd = proc.get("cwd")
            for s in sessions:
                if s["id"] in cmd or (pcwd and s.get("cwd") and os.path.normpath(pcwd) == os.path.normpath(s["cwd"])):
                    running.add(s["id"])
        return running

    # ------------------------------------------------------------------ public
    def sessions(self, limit: int = DEFAULT_LIMIT) -> list[dict[str, Any]]:
        limit = max(1, min(int(limit), 500))
        parsed: list[dict[str, Any]] = []
        for path in self._session_files()[: limit * 2]:
            item = self._listed(path)
            if item:
                item.pop("_tail", None)
                parsed.append(item)
        history = self._history_prompts() if any(not p["first_prompt"] for p in parsed) else {}
        for item in parsed:
            if not item["first_prompt"]:
                item["first_prompt"] = history.get(item["id"])
        parsed.sort(key=lambda s: s["last_active_at"] or "", reverse=True)
        parsed = parsed[:limit]
        running = self._running_ids(parsed)
        for item in parsed:
            item["running"] = item["id"] in running
        return parsed

    def session(self, session_id: str) -> dict[str, Any] | None:
        for path in self._session_files():
            if path.stem == session_id:
                item = self._parse(path, with_tail=True)
                if not item:
                    return None
                tail = item.pop("_tail")
                if not item["first_prompt"]:
                    item["first_prompt"] = self._history_prompts().get(session_id)
                item["running"] = session_id in self._running_ids([item])
                item["transcript_tail"] = tail
                return item
        return None
