"""GET and POST /api/vault/note/new and POST /api/vault/note/new/undo: create a note, and undo that.

The guards are vault_note_write.py's: off unless ``HEARTBEAT_CONSOLE_VAULT_WRITE`` names the configured vault's folder,
the workspace's ``check_writable`` must allow the path and the text, and nothing the Vault page would mask is written.

A note is only made where there is none: never over a file, not even one whose name differs in case only. The folder
must be there already. Not in dot-folders, ``Templates/`` or ``_mdbase/``, and not ``Home.md``. Nor, in any folder and
any letter case, a file that tells agents what to do (vault_note_write.py's ``INSTRUCTION_FILES``). In a project folder
that ``vault_sync.py`` keeps in two places, the folder must be there on both sides; the project's own gets the file, and
the sync brings it to the vault. Elsewhere vault_write.py's rules apply: Obsidian closed, the file is written; open,
only through its REST API's ``create``, which refuses a note that is there; when that cannot be told, nothing is
written.

Undo removes the note only while it still holds exactly what was created. A note in the vault alone is not removed while
Obsidian runs: its REST API cannot delete on that condition. No route deletes a note by its path.

Each creation is recorded beside the task changes (hash, path and time, never note text). Who clicked: guard.py refuses
agents and other origins. That is a filter, not proof.
"""

from __future__ import annotations

import logging
import os
import re
import stat
import tempfile
import uuid
from datetime import datetime
from pathlib import Path, PurePosixPath
from typing import Any

from fastapi import APIRouter, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from . import vault as vault_api, vault_note_write, vault_write
from .vault_note_write import Refused

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/vault/note/new")

# characters Obsidian or its links cannot have in a name, control characters and halves of a character
BAD_NAME = re.compile('[\\\\:*?"<>|#^\\[\\]\\x00-\\x1f\\x7f-\\x9f\\ud800-\\udfff]')

# reason -> (HTTP status of a refused request, what the page says)
REFUSALS: dict[str, tuple[int, str]] = {
    **vault_note_write.REFUSALS,
    "off": (503, "Creating notes is off: writing to this vault is not switched on."),
    "hold_list": (503, "Creating notes is off: the hold list can't be read."),
    "sync": (503, "The Console can't read which project documents are synced, so it won't create a note here."),
    "name": (422, "The Console can't use that name. Give a folder and a name, like Notes/Idea."),
    "read_only": (422, "The Console doesn't create Home or notes in templates or settings folders."),
    "instructions": (422, "A file with this name tells agents what to do, so the Console doesn't create one."),
    "no_folder": (422, "There is no such folder, and the Console doesn't create folders."),
    "only_in_vault": (422, "That folder is only in the vault: the project's own folder doesn't have it, and the "
                           "Console doesn't create folders."),
    "only_in_project": (422, "That folder is only in the project: the vault doesn't have it, and the Console doesn't "
                             "create folders."),
    "folder_unread": (503, "The Console can't read that folder, so it won't create or remove a note there."),
    "new_hold": (422, "That folder or name is under the records hold, so the Console won't create a note there."),
    "empty": (422, "Write something first: the Console doesn't create an empty note."),
    "exists": (409, "A note with this name is there already. Nothing was overwritten."),
    "project_folder": (409, "The Console won't create a note in this project folder: it is a checkout of its own, or "
                            "it is reached through a link."),
    "no_link": (409, "This disk can't create a file without risking an overwrite, so nothing was created."),
    "nothing": (409, "There is nothing to undo."),
    "changed": (409, "This note changed after it was created, so Undo leaves it."),
    "undo_open": (409, "Undo can't remove a vault note while Obsidian is running. Delete it in Obsidian."),
    "unconfirmed": (409, "The Console could not confirm this. Look for the note before trying again."),
}


def _is_folder(path: Path) -> bool:
    """Path.is_dir() also says no for a folder that cannot be read, and the page would then name the wrong side."""
    try:
        return stat.S_ISDIR(path.stat().st_mode)
    except (FileNotFoundError, NotADirectoryError):
        return False
    except OSError:
        raise Refused("folder_unread") from None


def _place(vault: vault_api.Vault, workspace: Path, rel: str) -> tuple[Path, Path | None]:
    """The vault's file for `rel`, and the project's own when `rel` is in a synced folder. Neither needs to exist, but
    their folders do."""
    path = PurePosixPath(rel)
    if (path.as_posix() != rel or path.suffix != ".md" or path.stem != path.stem.strip() or BAD_NAME.search(rel)
            or any(part != part.strip() or part.startswith(".") for part in path.parts)
            or not vault.listable(rel)):
        raise Refused("name")
    try:
        file = vault.brain.path(rel)  # refuses absolute paths, '..', dot-folders and symlinks
    except (vault.vb.BrainError, OSError, ValueError):
        raise Refused("name") from None
    if rel.casefold() == "home.md" or (
            len(path.parts) > 1 and path.parts[0].casefold() in vault_note_write.READ_ONLY_FOLDERS):
        raise Refused("read_only")
    try:
        own = vault_note_write._project_file(vault, workspace, rel)
    except Refused as exc:
        raise Refused("project_folder" if exc.reason == "project_file" else exc.reason) from None
    in_vault = _is_folder(file.parent)
    in_project = in_vault if own is None else _is_folder(own.parent)
    if not in_vault or not in_project:
        raise Refused("only_in_vault" if in_vault else "only_in_project" if in_project else "no_folder")
    return file, own


def _taken(file: Path) -> bool:
    """Whether anything beside `file` has its name, in any case. Refuses a folder that cannot be listed."""
    wanted = file.name.casefold()
    try:
        names = os.listdir(file.parent)
    except OSError:
        raise Refused("folder_unread") from None
    return any(name.casefold() == wanted for name in names)


def _holds(file: Path, version: str) -> bool:
    data = vault_write._read_back(file)
    return data is not None and vault_write._hash(data) == version


def _write_new(vault: vault_api.Vault, workspace: Path, rel: str, target: Path, data: bytes, in_project: bool) -> None:
    """Make `target` with `data`, whole and only where nothing is: a hard link refuses a name that is taken."""
    fd, tmp = tempfile.mkstemp(prefix=".brain-", suffix=".tmp", dir=target.parent)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(tmp, 0o644)
        # asked again, as a folder may have become a symlink, or Obsidian may have started
        file, own = _place(vault, workspace, rel)
        if (own if in_project else file) != target:
            raise Refused("project_folder")
        if not in_project and vault_write.obsidian_state(vault.vb) != "closed":
            raise Refused("obsidian_unknown")
        try:
            os.link(tmp, target)
        except FileExistsError:
            raise Refused("exists") from None
        except OSError:
            raise Refused("no_link") from None
    finally:
        os.unlink(tmp)


def _rest_create(vault: vault_api.Vault, rel: str, file: Path, data: bytes) -> None:
    """Make the note through the running Obsidian, which refuses one that is there (the helper exits 3)."""
    if not vault_write._listed_open(vault.brain.vault):
        raise Refused("unreachable")
    port = vault.vb.rest_port(vault.brain)
    if not (port and vault.vb.port_open(port) and vault.vb.API_HELPER.is_file()):
        raise Refused("unreachable")
    made = vault_write._api(vault, "create", rel, "--file", "-", stdin=data.decode("utf-8"))
    if made is not None and made.returncode == 0:
        return
    if made is not None and made.returncode == 3:
        raise Refused("exists")
    raise Refused("unconfirmed" if os.path.lexists(file) else "unreachable")


def create(request: Request, path: str, text: str) -> dict[str, Any]:
    settings = request.app.state.settings
    workspace = settings.heartbeat_workspace
    vault = vault_write._open_vault(request)
    root = vault_write._enabled(request, vault)
    with vault_write._locked(settings.vault_write_state) as folder:
        file, own = _place(vault, workspace, path)
        # here and not in _place, which undo also asks: removing such a file is no danger
        if file.name.casefold() in vault_note_write.INSTRUCTION_FILES:
            raise Refused("instructions")
        held = vault_note_write._blocked(vault, path, b"")  # the path by itself
        if held:
            raise Refused("new_hold" if held == "hold" else held)
        data = vault_note_write._new_bytes(vault, path, text)
        if _taken(file) or (own is not None and _taken(own)):
            raise Refused("exists")
        state = "closed" if own is not None else vault_write.obsidian_state(vault.vb)
        if state not in ("open", "closed"):
            raise Refused("obsidian_unknown")
        # no "before": there was no note. No lines either, so the task undo refuses this record
        record = {"id": uuid.uuid4().hex, "kind": "new", "vault": root, "path": path, "in_project": own is not None,
                  "before": "", "after": vault_write._hash(data), "lines": [],
                  "at": datetime.now().astimezone().isoformat(timespec="seconds"),
                  "via": "console", "person": "not verified", "state": "prepared"}
        vault_write._save_record(folder, record)
        target = own or file
        if state == "open":
            _rest_create(vault, path, file, data)
        else:
            _write_new(vault, workspace, path, target, data, own is not None)
        if not _holds(target, record["after"]):
            raise Refused("unconfirmed")
        record["state"] = "written"
        undo_id: str | None = record["id"]
        try:
            vault_write._save_record(folder, record)
        except vault_write.Refused:
            logger.warning("vault note %s: created, but its record could not be finished", record["id"])
            undo_id = None
        logger.info("vault note %s: created, via: console, person: not verified", record["id"])
        return {"ok": True, "path": path, "in_project": own is not None, "undo_id": undo_id}


def _remove(target: Path, version: str) -> None:
    """Remove `target` only while it holds `version`: moved aside first, so that what is checked is what is removed."""
    if not _holds(target, version):
        raise Refused("changed" if os.path.lexists(target) else "nothing")
    aside = target.parent / f".brain-undo-{uuid.uuid4().hex}.tmp"  # hidden from the vault and the sync
    os.rename(target, aside)
    if _holds(aside, version):
        os.unlink(aside)
        return
    try:  # changed between the look and the move: put it back, never over another file
        os.link(aside, target)
    except OSError:
        logger.warning("vault note: not undone; the changed note is kept beside its place as %s", aside.name)
        raise Refused("unconfirmed") from None
    os.unlink(aside)
    raise Refused("changed")


def undo(request: Request, undo_id: str) -> dict[str, Any]:
    settings = request.app.state.settings
    vault = vault_write._open_vault(request)
    root = vault_write._enabled(request, vault)
    with vault_write._locked(settings.vault_write_state) as folder:
        record = vault_write._load_record(folder, undo_id)
        if record.get("kind") != "new" or record.get("vault") != root:
            raise Refused("nothing")
        rel = str(record["path"])
        file, own = _place(vault, settings.heartbeat_workspace, rel)
        if (own is not None) != record["in_project"]:
            raise Refused("changed")
        if own is None:
            state = vault_write.obsidian_state(vault.vb)
            if state != "closed":
                raise Refused("undo_open" if state == "open" else "obsidian_unknown")
        elif os.path.lexists(file) and not _holds(file, record["after"]):
            raise Refused("changed")  # the sync's copy in the vault was edited
        _remove(own or file, record["after"])
        record["state"] = "undone"
        try:
            vault_write._save_record(folder, record)
        except vault_write.Refused:
            logger.warning("vault note %s: removed, but its record could not be finished", undo_id)
        logger.info("vault note %s: creation undone, via: console, person: not verified", undo_id)
        return {"ok": True, "path": rel, "in_project": own is not None}


# ---------------------------------------------------------------- routes

class NewNoteRequest(BaseModel):
    path: str = Field(min_length=1, max_length=1000)
    text: str


class UndoCreationRequest(BaseModel):
    undo_id: str = Field(min_length=1, max_length=100)


def _answer(change: Any) -> JSONResponse:
    try:
        return JSONResponse(change())
    except (Refused, vault_write.Refused) as exc:
        reason = exc.reason if exc.reason in REFUSALS else "unconfirmed"
    except vault_api.Unavailable:
        reason = "vault"
    except Exception as exc:  # noqa: BLE001 - an error's own text may hold note text or a path: only its kind is logged
        logger.warning("vault note: not created or undone: %s", type(exc).__name__)
        reason = "unconfirmed"
    status, message = REFUSALS[reason]
    return JSONResponse({"ok": False, "reason": reason, "message": message}, status_code=status,
                        headers={"Cache-Control": "no-store"})


@router.get("")
def new_info(request: Request, response: Response) -> dict[str, Any]:
    """Whether a note can be created here at all, and why not. Writes nothing and creates no folder."""
    response.headers["Cache-Control"] = "no-store"
    try:
        vault = vault_write._open_vault(request)
        vault_write._enabled(request, vault)
        # any name will do: only whether the hold list can be read is asked
        reason = "hold_list" if vault_note_write._blocked(vault, "New note.md", b"") == "hold_list" else None
    except vault_write.Refused as exc:
        reason = exc.reason if exc.reason in REFUSALS else "unread"
    except vault_api.Unavailable as exc:
        return {"writable": False, "reason": "vault", "message": str(exc)}
    except Exception as exc:  # noqa: BLE001 - as above
        logger.warning("vault note: creating was not checked: %s", type(exc).__name__)
        reason = "vault"
    return {"writable": reason is None, "reason": reason, "message": REFUSALS[reason][1] if reason else None}


@router.post("")
def new_note(request: Request, body: NewNoteRequest) -> JSONResponse:
    return _answer(lambda: create(request, body.path, body.text))


@router.post("/undo")
def undo_new_note(request: Request, body: UndoCreationRequest) -> JSONResponse:
    return _answer(lambda: undo(request, body.undo_id))
