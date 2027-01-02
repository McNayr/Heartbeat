"""GET /api/vault/task and POST /api/vault/task/{status,undo}: change a TaskNotes task's status, and undo it.

This is the one place the Console writes to the Obsidian vault. Only the ``status``, ``completedDate`` and
``dateModified`` lines of a task note change, with the field names and statuses of the TaskNotes settings.

It is off until ``HEARTBEAT_CONSOLE_VAULT_WRITE`` names the configured vault's own folder, so that pointing the Console
at a copy to try it does not also switch it on for the real vault.

The records hold and token check is not here. It is ``check_writable(brain, rel, data) -> str`` in the workspace's
``scripts/vault_brain.py``, which ``task-set`` must call too: it answers ``"ok"``, ``"hold"``, ``"secret"`` or
``"hold_list"`` (the list cannot be read). Only ``"ok"`` allows a write; anything else, no such function, or an error
from it, refuses. Writes are made under an ``flock`` on ``<state folder>/lock``, which ``task-set`` must take too.

With Obsidian closed the file is replaced atomically. With it open, the write goes through its REST API, checked with
``--if-match``, and there is no fall back to the file. A copy of a vault has the same port and key, so the API is only
asked when Obsidian's own ``obsidian.json`` lists this folder as open. When that cannot be told, nothing is written. Obsidian is never
started or quit.

Each change is recorded in the state folder (0700, files 0600): the path, statuses, both hashes and the old and new
versions of the changed lines, never other note text. Nothing is pruned.

Who clicked: ``guard.AgentGuard`` refuses agents (approvals.calling_agent) and ``guard.HostOriginGuard`` other origins.
That is a filter, not proof, so a change is recorded as ``via: console, person: not verified``.
"""

from __future__ import annotations

import fcntl
import hashlib
import json
import logging
import os
import re
import stat
import subprocess
import sys
import tempfile
import time
import uuid
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path, PurePosixPath
from typing import Any, Iterator

from fastapi import APIRouter, Query, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from . import vault as vault_api

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/vault")

LOCK_WAIT_S = 5.0
UNDO_ID = re.compile(r"[0-9a-f]{32}")
STATUS_VALUE = re.compile(r"[A-Za-z0-9_-]+")
DATE_VALUE = re.compile(r"\d{4}-\d{2}-\d{2}")
DATETIME_VALUE = re.compile(r"\d{4}-\d{2}-\d{2}(T\d{2}:\d{2}(:\d{2}(\.\d+)?)?(Z|[+-]\d{2}:?\d{2})?)?")

# reason -> (HTTP status of a refused POST, what the page says)
REFUSALS: dict[str, tuple[int, str]] = {
    "off": (503, "Vault editing is off: it is not switched on for this vault."),
    "hold_list": (503, "Vault editing is off: the hold list can't be read."),
    "settings": (503, "Vault editing is off: the TaskNotes settings can't be read."),
    "record": (503, "Nothing changed: the Console couldn't keep a record for undo."),
    "hold": (422, "This note is under the records hold, so the Console won't change it."),
    "secret": (422, "This note holds what looks like a key or token, so the Console won't change it."),
    "format": (422, "This note is saved in a format the Console can't keep. Change it in Obsidian."),
    "recurring": (422, "This task repeats. Tick it in Obsidian so the next one is scheduled."),
    "not_task": (422, "The Console can only change the status of tasks."),
    "fields": (422, "The Console can't safely edit this task's status or dates. Change it in Obsidian."),
    "status": (422, "That is not one of this task's statuses."),
    "timer": (409, "A timer is running. Stop it in Obsidian first."),
    "focused": (409, "This note is open in Obsidian. Switch to another note there, then try again."),
    "obsidian_unknown": (409, "The Console can't tell what Obsidian is doing, so nothing changed. Try again."),
    "unreachable": (409, "Obsidian is running, but the Console can't reach this vault. Open your vault's window in Obsidian."),
    "syncing": (409, "This note is still being saved. Try again in a few seconds."),
    "changed_since": (409, "This task changed after your change. Set the status by hand."),
    "nothing": (409, "There is nothing to undo."),
    "busy": (409, "Another change is being saved. Try again."),
    "unconfirmed": (409, "The change could not be confirmed. Open the note and check it."),
}


class Refused(Exception):
    def __init__(self, reason: str, message: str | None = None) -> None:
        super().__init__(reason)
        self.reason = reason
        self.status, said = REFUSALS[reason]
        self.message = message or said


@dataclass
class _Task:
    rel: str
    file: Path
    data: bytes
    status: str
    cfg: Any
    labels: dict[str, str]

    @property
    def version(self) -> str:
        return _hash(self.data)


def _hash(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


# ---------------------------------------------------------------- Obsidian

def obsidian_state(vb: Any) -> str:
    """``"open"``, ``"closed"`` or ``"unknown"``: whether the operator's Obsidian runs. Unlike
    ``vault_brain.obsidian_started``, which says closed when /proc cannot be read, this says unknown."""
    operators = getattr(vb, "_operator_obsidian", None)
    if operators is None or not sys.platform.startswith("linux"):
        return "unknown"
    try:
        if not any(line.startswith("btime ") for line in Path("/proc/stat").read_text().splitlines()):
            return "unknown"
        pids = [name for name in os.listdir("/proc") if name.isdigit()]
    except OSError:
        return "unknown"
    unread = False
    for pid in pids:
        try:
            cmd = Path(f"/proc/{pid}/cmdline").read_bytes()
        except (FileNotFoundError, ProcessLookupError):  # it ended
            continue
        except OSError:
            unread = True
            continue
        if operators(cmd.replace(b"\0", b" ").decode("utf-8", "replace")):
            return "open"
    return "unknown" if unread else "closed"


def _api(vault: vault_api.Vault, *args: str, stdin: str | None = None) -> subprocess.CompletedProcess | None:
    """The obsidian-control helper through vault_brain, None when it could not be run."""
    try:
        return vault.vb._api(vault.brain, *args, stdin=stdin)
    except (OSError, subprocess.SubprocessError, UnicodeError) as exc:
        logger.warning("vault task: the Obsidian helper failed: %s", type(exc).__name__)
        return None


def _listed_open(folder: Path) -> bool:
    """Whether Obsidian's own list of vaults has `folder` open. It only ever refuses: it does not prove who answers."""
    config = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    try:
        root = folder.resolve(strict=True)
        listed = json.loads((config / "obsidian/obsidian.json").read_bytes())["vaults"].values()
        return any(v.get("open") is True and Path(v["path"]).is_absolute() and Path(v["path"]).resolve() == root
                   for v in listed)
    except Exception:  # noqa: BLE001 - a list that cannot be read shows no vault as open
        return False


def _rest_version(vault: vault_api.Vault, rel: str, before: bytes) -> str:
    """The version Obsidian's API gives `rel`, once it shows the note is not focused and reads the same as on disk."""
    if not _listed_open(vault.brain.vault):
        raise Refused("unreachable")
    port = vault.vb.rest_port(vault.brain)
    if not (port and vault.vb.port_open(port) and vault.vb.API_HELPER.is_file()):
        raise Refused("unreachable")
    active = _api(vault, "active")
    if active is None or active.returncode != 0:
        # the note Obsidian has focused is not known, so unsaved typing could be in this one
        raise Refused("obsidian_unknown")
    if active.stdout.strip() == rel:
        raise Refused("focused")
    read = _api(vault, "read", rel)
    version = re.search(r"version=(\S+)", (read.stderr or "") if read else "")
    if read is None or read.returncode != 0 or not version:
        raise Refused("unreachable")
    if read.stdout != before.decode("utf-8"):
        raise Refused("syncing")
    return version.group(1)


def _rest_write(vault: vault_api.Vault, task: _Task, version: str, after: bytes) -> None:
    written = _api(vault, "write", task.rel, "--if-match", version, "--file", "-", stdin=after.decode("utf-8"))
    if written is not None and written.returncode == 0:
        return
    if written is not None and written.returncode == 3:
        raise Refused("syncing")
    raise Refused("unreachable" if _read_back(task.file) == task.data else "unconfirmed")


# ---------------------------------------------------------------- files

def _read_note(file: Path) -> bytes:
    """The bytes of a plain file with one name; never through a symlink."""
    fd = os.open(file, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > vault_api.MAX_NOTE_BYTES:
            raise Refused("not_task")
        with os.fdopen(fd, "rb", closefd=False) as handle:
            return handle.read()
    finally:
        os.close(fd)


def _read_back(file: Path) -> bytes | None:
    try:
        return _read_note(file)
    except (OSError, Refused):
        return None


def _swap(vault: vault_api.Vault, task: _Task, after: bytes) -> None:
    """Replace the note, only while Obsidian is still closed and the file still holds what was read."""
    mode = stat.S_IMODE(task.file.stat().st_mode)
    fd, tmp = tempfile.mkstemp(prefix=".brain-", suffix=".tmp", dir=task.file.parent)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(after)
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(tmp, mode)
        if obsidian_state(vault.vb) != "closed":
            raise Refused("obsidian_unknown")
        vault.brain.path(task.rel)  # a folder may have become a symlink
        if _read_note(task.file) != task.data:
            raise Refused("changed_since", "This task changed while it was being saved. Check it and try again.")
        os.replace(tmp, task.file)
        tmp = ""
    finally:
        if tmp:
            os.unlink(tmp)


# ---------------------------------------------------------------- state folder: lock and records

def _state_folder(folder: Path) -> Path:
    try:
        try:
            info = folder.lstat()
        except FileNotFoundError:
            folder.mkdir(mode=0o700, parents=True, exist_ok=True)
            info = folder.lstat()
    except OSError:
        raise Refused("record") from None
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise Refused("record")
    return folder


@contextmanager
def _locked(folder: Path) -> Iterator[Path]:
    _state_folder(folder)
    try:
        fd = os.open(folder / "lock", os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    except OSError:
        raise Refused("record") from None
    try:
        deadline = time.monotonic() + LOCK_WAIT_S
        while True:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() >= deadline:
                    raise Refused("busy") from None
                time.sleep(0.05)
        yield folder
    finally:
        os.close(fd)  # which also unlocks


def _save_record(folder: Path, record: dict[str, Any]) -> None:
    tmp = ""
    try:
        fd, tmp = tempfile.mkstemp(prefix=".record-", suffix=".tmp", dir=folder)  # 0600
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(record, handle)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, folder / f"{record['id']}.json")
    except OSError:
        if tmp:
            Path(tmp).unlink(missing_ok=True)
        raise Refused("record") from None


def _load_record(folder: Path, undo_id: str) -> dict[str, Any]:
    if not UNDO_ID.fullmatch(undo_id):
        raise Refused("nothing")
    try:
        record = json.loads(_read_note(folder / f"{undo_id}.json"))
    except (OSError, ValueError, Refused):
        raise Refused("nothing") from None
    if not isinstance(record, dict) or record.get("state") != "written" or record.get("id") != undo_id:
        raise Refused("nothing")
    return record


# ---------------------------------------------------------------- the task note

def _open_vault(request: Request) -> vault_api.Vault:
    return vault_api.Vault(request.app.state.settings.heartbeat_workspace)


def _enabled(request: Request, vault: vault_api.Vault) -> str:
    """The vault's real folder, when writing is switched on for exactly this one."""
    allowed = request.app.state.settings.vault_write_root
    try:
        root = vault.brain.vault.resolve(strict=True)
        if allowed is None or not allowed.is_absolute() or allowed.resolve(strict=True) != root:
            raise Refused("off")
    except OSError:
        raise Refused("off") from None
    return str(root)


def _settings(vault: vault_api.Vault) -> tuple[Any, dict[str, str]]:
    """TaskNotes' settings and status labels. vault_brain falls back to defaults without them; writing must not."""
    try:
        data = vault.brain.plugin_data("tasknotes")
        labels = {str(s["value"]): str(s.get("label") or s["value"]) for s in data["customStatuses"] if s.get("value")}
        cfg = vault.vb.task_cfg(vault.brain)
    except Exception as exc:  # noqa: BLE001 - whatever is wrong with the settings, nothing is written
        vault.log("vault task: TaskNotes settings not read", exc)
        raise Refused("settings") from None
    if not labels or not cfg.folder:
        raise Refused("settings")
    return cfg, labels


def _frontmatter_end(lines: list[str]) -> int:
    if lines[0] != "---":
        raise Refused("not_task")
    for i in range(1, len(lines)):
        if lines[i].rstrip() in ("---", "..."):  # indented, it is part of a value
            return i
    raise Refused("not_task")


def _keys(vb: Any, lines: list[str]) -> list[tuple[int, str, str, str]]:
    """(line, key as written, key without quotes, value) of each top-level property."""
    found = []
    for i in range(1, _frontmatter_end(lines)):
        line = lines[i]
        match = vb.FM_KEY.match(line) if line and line[0] not in " \t-" else None
        if match:
            found.append((i, match[1], match[1].strip().strip("\"'"), (match[2] or "").strip()))
    return found


def _block(lines: list[str], at: int) -> list[str]:
    """The lines that continue the value of the property at line `at`."""
    end = _frontmatter_end(lines)
    block = []
    for line in lines[at + 1:end]:
        if line.strip() and line[0] not in " \t-":
            break
        if line.strip():
            block.append(line)
    return block


def _unquoted(value: str) -> str:
    return value[1:-1] if len(value) > 1 and value[0] == value[-1] and value[0] in "\"'" else value


def _plain_fields(vb: Any, lines: list[str], cfg: Any) -> dict[str, str]:
    """The values of the three properties this writes; refuses any that a single line edit could damage."""
    allowed = {cfg.k("status"): STATUS_VALUE, cfg.k("completedDate"): DATE_VALUE, cfg.k("dateModified"): DATETIME_VALUE}
    found: dict[str, str] = {}
    for i, written, name, value in _keys(vb, lines):
        if name not in allowed:
            continue
        value = _unquoted(value)
        if name in found or written != name or not allowed[name].fullmatch(value) or _block(lines, i):
            raise Refused("fields")
        found[name] = value
    return found


def _refuse_repeating_and_timed(vb: Any, lines: list[str], cfg: Any) -> None:
    for i, _written, name, value in _keys(vb, lines):
        block = _block(lines, i)
        if name == cfg.k("recurrence") and (block or value not in ("", "[]", "null", "~", '""', "''")):
            raise Refused("recurring")
        if name != cfg.k("timeEntries"):
            continue
        if value not in ("", "[]"):
            raise Refused("timer")
        entries: list[list[str]] = []
        for line in block:
            if line.lstrip().startswith("-") or not entries:
                entries.append([])
            entries[-1].append(line)
        for entry in entries:
            text = "\n".join(entry)
            # an entry is finished only when it plainly has an end time
            if "{" in text or not re.search(r"^\s*(?:-\s+)?endTime:[ \t]*[\"']?\d", text, re.M):
                raise Refused("timer")


def _inspect(vault: vault_api.Vault, rel: str) -> _Task:
    """The task at `rel`, once everything about it allows a status change."""
    cfg, labels = _settings(vault)
    parts = PurePosixPath(rel).parts
    if (PurePosixPath(rel).as_posix() != rel or not rel.endswith(".md") or not rel.startswith(cfg.folder + "/")
            or ".." in parts or not vault.listable(rel)):
        raise Refused("not_task")
    try:
        file = vault.brain.path(rel)
        data = _read_note(file)
    except Refused:
        raise
    except (vault.vb.BrainError, OSError, ValueError):
        raise Refused("not_task") from None
    if b"\r" in data or data.startswith(b"\xef\xbb\xbf"):
        raise Refused("format")
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        raise Refused("format") from None
    lines = text.split("\n")
    _frontmatter_end(lines)
    if not vault.vb.is_task(vault.vb.parse_frontmatter(text), cfg):
        raise Refused("not_task")
    _refuse_repeating_and_timed(vault.vb, lines, cfg)
    status = _plain_fields(vault.vb, lines, cfg).get(cfg.k("status"), cfg.default_status)
    if status not in cfg.statuses:
        raise Refused("fields")
    guard = getattr(vault.vb, "check_writable", None)
    try:
        verdict = guard(vault.brain, rel, data) if guard else "hold_list"
    except Exception as exc:  # noqa: BLE001 - a guard that fails allows nothing
        # its text may quote a held line, which vault.log would not mask
        logger.warning("vault task: the hold check failed: %s", type(exc).__name__)
        verdict = "hold_list"
    if verdict != "ok":
        raise Refused(verdict if verdict in ("hold", "secret") else "hold_list")
    return _Task(rel, file, data, status, cfg, labels)


def _apply(lines: list[str], ops: list[dict[str, Any]]) -> list[str]:
    """Each op replaces (old and new), removes (no new) or inserts (no old) the line at ``at``."""
    lines = list(lines)
    for op in ops:
        at, old, new = op["at"], op["old"], op["new"]
        if old is not None and (at >= len(lines) or lines[at] != old):
            raise Refused("changed_since")
        if old is None:
            lines.insert(at, new)
        elif new is None:
            del lines[at]
        else:
            lines[at] = new
    return lines


def _edit(vb: Any, task: _Task, status: str, now: datetime) -> tuple[bytes, list[dict[str, Any]]]:
    cfg = task.cfg
    lines = task.data.decode("utf-8").split("\n")
    ops: list[dict[str, Any]] = []

    def put(key: str, value: str | None, after: str | None = None) -> None:
        nonlocal lines
        places = {name: i for i, _written, name, _value in _keys(vb, lines)}
        at = places.get(key)
        new = None if value is None else f"{key}: {value}"
        if at is None:
            if new is None:
                return
            op = {"at": places[after] + 1 if after in places else _frontmatter_end(lines), "old": None, "new": new}
        else:
            op = {"at": at, "old": lines[at], "new": new}
        lines = _apply(lines, [op])
        ops.append(op)

    put(cfg.k("status"), status)
    completed = now.date().isoformat() if status in cfg.done else None
    put(cfg.k("completedDate"), completed, after=cfg.k("status"))
    put(cfg.k("dateModified"), now.isoformat(timespec="seconds"))
    return "\n".join(lines).encode("utf-8"), ops


def _commit(vault: vault_api.Vault, folder: Path, task: _Task, after: bytes, record: dict[str, Any],
            done: str) -> bool:
    """Write `after` over the task: record first, write, read back, record `done`. False when the note was written
    but the record could not be finished."""
    state = obsidian_state(vault.vb)
    if state not in ("open", "closed"):
        raise Refused("obsidian_unknown")
    version = _rest_version(vault, task.rel, task.data) if state == "open" else ""
    record["state"] = "prepared" if done == "written" else "undoing"
    _save_record(folder, record)
    try:
        if state == "open":
            _rest_write(vault, task, version, after)
        else:
            _swap(vault, task, after)
        if _read_back(task.file) != after:
            raise Refused("unconfirmed")
    except Exception:
        # an undo that did not happen must stay possible
        if done == "undone" and _read_back(task.file) == task.data:
            record["state"] = "written"
            try:
                _save_record(folder, record)
            except Refused:
                logger.warning("vault task %s: not undone, and its record could not be put back", record["id"])
        raise
    record["state"] = done
    try:
        _save_record(folder, record)
    except Refused:
        logger.warning("vault task %s: written, but its record could not be finished", record["id"])
        return False
    return True


def change_status(request: Request, path: str, status: str, version: str) -> dict[str, Any]:
    vault = _open_vault(request)
    root = _enabled(request, vault)
    with _locked(request.app.state.settings.vault_write_state) as folder:
        task = _inspect(vault, path)
        if version != task.version:
            label = task.labels.get(task.status, task.status)
            raise Refused("changed_since", f"This task changed. It is now {label}. Check it and try again.")
        if status not in task.cfg.statuses or not STATUS_VALUE.fullmatch(status):
            raise Refused("status")
        if status == task.status:
            return {"ok": True, "status": status, "version": task.version, "undo_id": None}
        now = datetime.now().astimezone()
        after, ops = _edit(vault.vb, task, status, now)
        record = {"id": uuid.uuid4().hex, "vault": root, "path": task.rel, "from": task.status, "to": status,
                  "before": task.version, "after": _hash(after), "lines": ops, "at": now.isoformat(timespec="seconds"),
                  "via": "console", "person": "not verified"}
        recorded = _commit(vault, folder, task, after, record, "written")
        logger.info("vault task %s: status changed, via: console, person: not verified", record["id"])
        return {"ok": True, "status": status, "version": record["after"],
                "undo_id": record["id"] if recorded else None}


def undo_change(request: Request, undo_id: str) -> dict[str, Any]:
    vault = _open_vault(request)
    root = _enabled(request, vault)
    with _locked(request.app.state.settings.vault_write_state) as folder:
        record = _load_record(folder, undo_id)
        if record.get("vault") != root:
            raise Refused("nothing")
        task = _inspect(vault, str(record["path"]))
        if task.version != record["after"]:
            raise Refused("changed_since")
        inverse = [{"at": op["at"], "old": op["new"], "new": op["old"]} for op in reversed(record["lines"])]
        before = "\n".join(_apply(task.data.decode("utf-8").split("\n"), inverse)).encode("utf-8")
        if _hash(before) != record["before"]:
            raise Refused("changed_since")
        _commit(vault, folder, task, before, record, "undone")
        logger.info("vault task %s: undone, via: console, person: not verified", undo_id)
        return {"ok": True, "status": record["from"], "version": record["before"]}


# ---------------------------------------------------------------- routes

class StatusRequest(BaseModel):
    path: str = Field(min_length=1, max_length=1000)
    status: str = Field(min_length=1, max_length=100)
    version: str = Field(pattern=r"^[0-9a-f]{64}$")


class UndoRequest(BaseModel):
    undo_id: str = Field(min_length=1, max_length=100)


def _answer(change: Any) -> JSONResponse:
    try:
        return JSONResponse(change())
    except Refused as exc:
        status, reason, message = exc.status, exc.reason, exc.message
    except vault_api.Unavailable as exc:
        status, reason, message = 503, "vault", str(exc)
    except Exception as exc:  # noqa: BLE001 - an error's own text may hold note text or a path: only its kind is logged
        logger.warning("vault task: the change failed: %s", type(exc).__name__)
        status, reason, message = 409, "unconfirmed", REFUSALS["unconfirmed"][1]
    return JSONResponse({"ok": False, "reason": reason, "message": message}, status_code=status)


@router.get("/task")
def task_info(request: Request, response: Response, path: str = Query(..., min_length=1, max_length=1000)):
    """What the control on a task card needs. Writes nothing and creates no folder."""
    response.headers["Cache-Control"] = "no-store"
    info: dict[str, Any] = {"status": None, "default_status": None, "version": None, "writable": False,
                            "reason": None, "message": None, "choices": []}
    try:
        vault = _open_vault(request)
        _enabled(request, vault)
        task = _inspect(vault, path)
    except Refused as exc:
        return {**info, "reason": exc.reason, "message": exc.message}
    except vault_api.Unavailable as exc:
        return {**info, "reason": "vault", "message": str(exc)}
    choices = [{"value": value, "label": task.labels.get(value, value), "done": value in task.cfg.done}
               for value in task.cfg.statuses]
    return {**info, "status": task.status, "default_status": task.cfg.default_status, "version": task.version,
            "writable": True, "choices": choices}


@router.post("/task/status")
def task_status(request: Request, body: StatusRequest) -> JSONResponse:
    return _answer(lambda: change_status(request, body.path, body.status, body.version))


@router.post("/task/undo")
def task_undo(request: Request, body: UndoRequest) -> JSONResponse:
    return _answer(lambda: undo_change(request, body.undo_id))
