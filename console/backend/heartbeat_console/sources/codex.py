"""Codex source.

Reads ``~/.codex/sessions/YYYY/MM/DD/rollout-<ts>-<id>.jsonl``. Line shapes (``type`` /
``payload``): ``session_meta`` (id, cwd, timestamp, model_provider, source), ``turn_context``
(model, cwd), ``response_item`` (``message`` with role user/assistant/developer and content
blocks ``input_text``/``output_text``; ``function_call``/``custom_tool_call`` and their
``*_output``; ``reasoning``), ``event_msg`` (``user_message``, ``agent_message``, task events).

Heuristics: ``first_prompt`` = first user text that is not an ``<environment_context>`` /
permissions preamble; ``message_count`` = user + assistant messages; ``running`` = a live
``codex`` process whose cwd matches or whose command line mentions the session id.
Malformed lines are skipped, never raised.
"""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any, Callable

from .. import procs, util
from ..filecache import FileParseCache

DEFAULT_LIMIT = 50
TRANSCRIPT_TAIL = 40
TEXT_LIMIT = 2000
PROMPT_LIMIT = 300
PROCESS_NAMES = ("codex",)
MAX_FILE_BYTES = 200 * 1024 * 1024
_PREAMBLE_RE = re.compile(r"^\s*<(environment_context|permissions|collaboration_mode|user_instructions|AGENTS)", re.IGNORECASE)
_FILENAME_RE = re.compile(r"^rollout-\d{4}-\d{2}-\d{2}T\d{2}-\d{2}-\d{2}-(.+)$")

ProcessLister = Callable[[], list[dict[str, Any]]]


def _content_text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for block in content:
            if isinstance(block, dict):
                text = block.get("text")
                if isinstance(text, str):
                    parts.append(text)
            elif isinstance(block, str):
                parts.append(block)
        return "\n".join(parts)
    return ""


def _id_from_filename(path: Path) -> str:
    m = _FILENAME_RE.match(path.stem)
    return m.group(1) if m else path.stem


def _mtime(path: Path) -> float:
    """The sort key: 0 for a transcript that cannot be looked at, such as one deleted since it was listed."""
    try:
        return path.stat().st_mtime
    except OSError:
        return 0


class CodexSource:
    def __init__(self, home: Path | str, process_lister: ProcessLister | None = None) -> None:
        self.home = Path(home)
        self._list_processes = process_lister or (lambda: procs.list_processes(PROCESS_NAMES))
        self._parse_cache = FileParseCache()

    @property
    def sessions_dir(self) -> Path:
        return self.home / "sessions"

    def available(self) -> bool:
        return self.sessions_dir.is_dir()

    # ------------------------------------------------------------------ scanning
    def _session_files(self) -> list[Path]:
        if not self.available():
            return []
        try:
            files = [p for p in self.sessions_dir.rglob("*.jsonl") if p.is_file()]
        except OSError:
            return []
        files.sort(key=_mtime, reverse=True)
        return files

    def _parse(self, path: Path, with_tail: bool) -> dict[str, Any] | None:
        try:
            if path.stat().st_size > MAX_FILE_BYTES:
                return None
        except OSError:
            return None
        session_id = _id_from_filename(path)
        cwd: str | None = None
        model: str | None = None
        first_ts: str | None = None
        last_ts: str | None = None
        first_prompt: str | None = None
        count = 0
        saw_meta = False
        tail: list[dict[str, Any]] = []

        def push(role: str, ts: Any, text: str) -> None:
            if with_tail:
                tail.append({"role": role, "ts": util.normalise_iso(ts) or ts, "text": util.truncate(text, TEXT_LIMIT) or ""})
                if len(tail) > TRANSCRIPT_TAIL:
                    del tail[0]

        for obj in util.iter_jsonl(path):
            kind = obj.get("type")
            raw_payload = obj.get("payload")
            payload: dict[str, Any] = raw_payload if isinstance(raw_payload, dict) else {}
            ts = obj.get("timestamp")
            if isinstance(ts, str):
                first_ts = first_ts or ts
                last_ts = ts if last_ts is None or ts > last_ts else last_ts
            if kind == "session_meta":
                saw_meta = True
                if isinstance(payload.get("id"), str):
                    session_id = payload["id"]
                if isinstance(payload.get("cwd"), str):
                    cwd = payload["cwd"]
                if isinstance(payload.get("model"), str):
                    model = payload["model"]
                continue
            if kind == "turn_context":
                if isinstance(payload.get("model"), str):
                    model = payload["model"]
                if isinstance(payload.get("cwd"), str):
                    cwd = payload["cwd"]
                continue
            if kind == "event_msg":
                if payload.get("type") == "user_message" and first_prompt is None:
                    msg = payload.get("message")
                    if isinstance(msg, str) and msg.strip() and not _PREAMBLE_RE.match(msg):
                        first_prompt = util.truncate(msg.strip(), PROMPT_LIMIT)
                continue
            if kind != "response_item":
                continue
            ptype = payload.get("type")
            if ptype == "message":
                role = payload.get("role")
                text = _content_text(payload.get("content"))
                if role == "user":
                    if _PREAMBLE_RE.match(text):
                        continue
                    count += 1
                    if first_prompt is None and text.strip():
                        first_prompt = util.truncate(text.strip(), PROMPT_LIMIT)
                    push("user", ts, text)
                elif role == "assistant":
                    count += 1
                    push("assistant", ts, text)
                # developer/system messages are omitted
            elif ptype in ("function_call", "custom_tool_call"):
                name = payload.get("name") or "?"
                arg = payload.get("input") if ptype == "custom_tool_call" else None
                text = f"[tool call: {name}]" + (f" {arg}" if isinstance(arg, str) and arg.strip() else "")
                push("tool", ts, text)
            elif ptype in ("function_call_output", "custom_tool_call_output"):
                out = payload.get("output")
                push("tool", ts, out if isinstance(out, str) else str(out or ""))
        if count == 0 and not saw_meta:
            return None
        return {
            "id": session_id,
            "cwd": cwd,
            "started_at": util.normalise_iso(first_ts),
            "last_active_at": util.normalise_iso(last_ts),
            "first_prompt": first_prompt,
            "message_count": count,
            "running": False,
            "model": model,
            "_tail": tail,
        }

    def _listed(self, path: Path) -> dict[str, Any] | None:
        """A rollout's line in the list, kept by the parse cache."""

        def parse(p: Path) -> dict[str, Any] | None:
            # `iter_jsonl` gives nothing for a file it cannot open: raise, so that the cache keeps what it had
            with open(p, "rb"):
                pass
            return self._parse(p, with_tail=False)

        try:
            return self._parse_cache.get(path, parse)
        except OSError:
            return None  # cannot be read, and nothing kept still holds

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
        parsed.sort(key=lambda s: s["last_active_at"] or "", reverse=True)
        parsed = parsed[:limit]
        running = self._running_ids(parsed)
        for item in parsed:
            item["running"] = item["id"] in running
        return parsed

    def session(self, session_id: str) -> dict[str, Any] | None:
        for path in self._session_files():
            if _id_from_filename(path) == session_id or path.stem.endswith(session_id):
                item = self._parse(path, with_tail=True)
                if not item or item["id"] != session_id:
                    continue
                tail = item.pop("_tail")
                item["running"] = session_id in self._running_ids([item])
                item["transcript_tail"] = tail
                return item
        return None
