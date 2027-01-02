"""GET /api/vault/note/edit and POST /api/vault/note/save: change the text of a note that is there.

Nothing here makes, deletes or renames a note, and a note cannot be emptied. Writing is off unless
``HEARTBEAT_CONSOLE_VAULT_WRITE`` names the configured vault's own folder (the switch of vault_write.py), and the
workspace's ``check_writable`` must allow both the note as it is and the new text. A guard that fails allows nothing.

Where a save goes:

* a project's document that ``vault_sync.py`` keeps in two places: to the project's own file, and the sync brings it to
  the vault. Only while both copies are the same, as a save in between could drop what the sync has yet to bring;
* any other note: to the vault by vault_write.py's rules. Obsidian closed, the file is checked and replaced atomically;
  open, only through its REST API with ``--if-match``; when that cannot be told or reached, nothing is written.

``Home.md``, ``Templates/``, ``_mdbase/`` and ``.base`` files are read-only here, and dot-folders are not there at all.
So are the files that tell agents what to do (``INSTRUCTION_FILES``), in any folder and any letter case, in the vault
and as a project's document: who can change those can direct every agent that reads them.

A read gives the SHA-256 of the note and a save sends it back. When the note has changed since, the save is a 409 with
the note's text as it is now, and the page shows that beside the operator's own.

The page needs the note's real text, so a note in which the Vault page masks anything cannot be edited here: neither its
text nor a mask in its place may reach the editor. The page also leaves text out without masking it: a comment between
properties, or the first of two properties with the same name. A note is refused when such text would be masked as a
value of the property it stands under, which can refuse a harmless comment under ``password:`` (``_hidden_secret``).

Each save is recorded beside the task changes (hashes, path and time, never note text). Who clicked: guard.py refuses
agents and other origins. That is a filter, not proof.
"""

from __future__ import annotations

import copy
import logging
import os
import re
import stat
import tempfile
import uuid
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path, PurePosixPath
from types import SimpleNamespace
from typing import Any

from fastapi import APIRouter, Query, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from . import vault as vault_api, vault_write

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/vault/note")

READ_ONLY_FOLDERS = frozenset({"templates", "_mdbase"})  # at the vault's root, compared without case
INSTRUCTION_FILES = frozenset({"claude.md", "agents.md", "gemini.md", "skill.md"})  # anywhere, compared without case
# control characters other than tab and newline, and halves of a character, which cannot be saved as UTF-8
NOT_TEXT = re.compile("[\\x00-\\x08\\x0b-\\x1f\\x7f-\\x9f\\ud800-\\udfff]")
COMMENT = re.compile(r"\s#")  # where a comment may start inside a line
LIST_OR_COMMENT = re.compile(r"(?:[\s#]|-(?=\s|$))*")  # what stands before the text of a list item or a comment
NO_VALUE = re.compile(r"(?:[|>][0-9+-]*)?")  # nothing, or the mark of a block value: the value is on the next lines

# reason -> (HTTP status of a refused save, what the page says)
REFUSALS: dict[str, tuple[int, str]] = {
    "off": (503, "Editing here is off: writing to this vault is not switched on."),
    "hold_list": (503, "Editing here is off: the hold list can't be read."),
    "sync": (503, "The Console can't read which project documents are synced, so it won't change this one."),
    "record": (503, "Nothing changed: the Console's state folder cannot be used."),
    "vault": (503, vault_api.VAULT_UNREAD),
    "unread": (503, "This note could not be read, so it can't be edited here."),
    "not_note": (404, "There is no note here that the Console can edit."),
    "read_only": (422, "The Console doesn't edit Home, templates or base files. Change them in Obsidian."),
    "instructions": (422, "This file tells agents what to do, so it is read-only in the Console."),
    "hold": (422, "This note is under the records hold, so the Console won't change it."),
    "secret": (422, "This note holds what looks like a password, key or token, so the Console won't open it for editing."),
    "format": (422, "This note is saved in a format the Console can't keep. Change it in Obsidian."),
    "text_hold": (422, "Your text names something under the records hold, and saving it would lock the note."),
    "text_secret": (422, "Your text holds what looks like a password, key or token. Keep those out of the vault."),
    "text_format": (422, "Your text holds a control character that can't be saved."),
    "empty": (422, "The Console doesn't empty a note. Delete it in Obsidian if you mean to."),
    "large": (422, "Your text is too large for the Console to save."),
    "conflict": (409, "This note changed since you started, so nothing was saved."),
    "project_file": (409, "This is a project's document, and the project's own file is not the same as this copy. "
                          "Try again once the vault sync has run, or edit the project's file."),
    "focused": (409, "This note is open in Obsidian. Switch to another note there, then try again."),
    "obsidian_unknown": (409, "The Console can't tell what Obsidian is doing, so nothing changed. Try again."),
    "unreachable": (409, "Obsidian is running, but the Console can't reach this vault. Open the vault's window."),
    "syncing": (409, "This note is still being saved. Try again in a few seconds."),
    "busy": (409, "Another change is being saved. Try again."),
    "unconfirmed": (409, "The save could not be confirmed. Open the note and check it."),
}


class Refused(Exception):
    def __init__(self, reason: str, **extra: Any) -> None:
        super().__init__(reason)
        self.reason = reason
        self.extra = extra


@dataclass
class _Note:
    rel: str
    file: Path  # what a save writes: the project's own file, or the vault's
    data: bytes
    in_project: bool

    @property
    def version(self) -> str:
        return vault_write._hash(self.data)


# ---------------------------------------------------------------- what may be edited

def _page_masks(vault: vault_api.Vault, rel: str, text: str) -> bool:
    """Whether the Vault page would mask anything in a note at `rel` with this text.

    The page's own reader is asked, as it also reads each property's name and value together: in a list under
    ``password:`` no single line shows the secret. It is given the text in place of a file, so that the text of a save
    can be asked about before it is written."""
    file = SimpleNamespace(
        relative_to=lambda _root: PurePosixPath(rel), read_text=lambda **_: text,
        stat=lambda: SimpleNamespace(st_mode=stat.S_IFREG, st_size=len(text.encode("utf-8"))))
    page = copy.copy(vault)
    page.brain = SimpleNamespace(vault=vault.brain.vault, path=lambda _rel: file)
    found = vault_api.read_note(page, rel)
    return not isinstance(found, dict) or found["masked"] > 0  # a note the page does not show is not given here either


def _hidden_secret(vault: vault_api.Vault, text: str) -> bool:
    """Whether the note's properties hold text that would be masked as a value of the property it stands under.

    The page's reader leaves some of that text out and so never masks it: comments, and all but the last of two
    properties with the same name. Which text it leaves out is not worked out here. Every line is read, comments as if
    they were not commented out, and together with the property's name, so this can refuse more than the page masks."""
    def masked(value: str, name: str = "") -> bool:
        value = vault_api._restore_markers(value)
        name = vault_api._restore_markers(vault_api._name_read_with_value(name))
        return vault.mask(value)[1] > 0 or bool(
            name and vault_api._mask_labelled(vault_api._unescape(f"{name}: {value}"))[1])

    lines, _ = vault.vb.frontmatter_span(vault_api._shield_markers(text))
    # the property, and the last name for a password inside it or commented out, that has no value on its own line
    top = inner = ""
    for line in lines:
        prop = vault.vb.FM_KEY.match(line)
        if prop:
            top, inner, line = prop[1].strip(), "", prop[2] or ""
        for part in COMMENT.split(line):
            value = LIST_OR_COMMENT.sub("", part, count=1).strip()
            if not value:
                continue
            if masked(value, top) or inner and masked(value, inner):
                return True
            name = vault.vb.FM_KEY.match(value)
            if name and NO_VALUE.fullmatch((name[2] or "").strip()) and masked("Xk9!0000", name[1].strip()):
                inner = name[1].strip()
    return False


def _blocked(vault: vault_api.Vault, rel: str, data: bytes) -> str | None:
    """Why a note with these bytes may not be written here, None when it may."""
    if b"\r" in data or data.startswith(b"\xef\xbb\xbf"):
        return "format"
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        return "format"
    try:
        verdict = vault.vb.check_writable(vault.brain, rel, data)
    except Exception as exc:  # noqa: BLE001 - a guard that fails allows nothing; its text may quote a held line
        logger.warning("vault note: the hold check failed: %s", type(exc).__name__)
        verdict = "hold_list"
    if verdict != "ok":
        return verdict if verdict in ("hold", "secret") else "hold_list"
    return "secret" if vault.mask(text)[1] or _page_masks(vault, rel, text) or _hidden_secret(vault, text) else None


def _project_file(vault: vault_api.Vault, workspace: Path, rel: str) -> Path | None:
    """The project's own file when `rel` is the vault's copy of a synced document, None when it is the vault's only.

    Which documents those are is vault_sync.py's to say: its projects, and the folders it leaves out."""
    above, parts = PurePosixPath(vault.brain.subdir).parts, PurePosixPath(rel).parts
    if parts[:len(above)] != above or len(parts) < len(above) + 2:
        return None
    project, *inside = parts[len(above):]
    folders = inside[:-1]
    try:
        sync = vault_api._load(workspace / "scripts" / vault_api.SCRIPTS[1])
        cfg = sync.load_config(workspace / "integrations" / "obsidian" / "vault_sync.json")
        if project not in sync.project_names(cfg):
            return None
        left_out = cfg.skip_paths.get(project, [])
        if (any(name in cfg.skip_dirs for name in folders)
                or any("/".join(inside[:n]) in left_out for n in range(1, len(inside) + 1))):
            return None
        home = cfg.projects_root / project
        nested = cfg.skip_nested_repos and any(
            os.path.lexists(home.joinpath(*folders[:n], ".git")) for n in range(1, len(folders) + 1))
    except Exception as exc:  # noqa: BLE001 - whatever is wrong with the settings, the wrong copy must not be written
        logger.warning("vault note: the sync's settings were not read: %s", type(exc).__name__)
        raise Refused("sync") from None
    if nested:  # a checkout of its own inside the project, which the sync leaves alone
        raise Refused("project_file")
    try:
        return vault.vb.vault_path(cfg.projects_root, PurePosixPath(project, *inside))  # refuses '..' and symlinks
    except (vault.vb.BrainError, OSError, ValueError):
        raise Refused("project_file") from None


def _inspect(vault: vault_api.Vault, workspace: Path, rel: str) -> _Note:
    """The note at `rel`, once everything about it allows an edit."""
    path = PurePosixPath(rel)
    if path.as_posix() != rel or path.suffix not in (".md", ".base") or not vault.listable(rel):
        raise Refused("not_note")
    try:
        file = vault.brain.path(rel)
    except (vault.vb.BrainError, OSError, ValueError):
        raise Refused("not_note") from None
    if (path.suffix == ".base" or rel.casefold() == "home.md"
            or len(path.parts) > 1 and path.parts[0].casefold() in READ_ONLY_FOLDERS):
        raise Refused("read_only")
    if path.name.casefold() in INSTRUCTION_FILES:
        raise Refused("instructions")
    try:
        data = vault_write._read_note(file)
    except (FileNotFoundError, NotADirectoryError, ValueError, vault_write.Refused):
        raise Refused("not_note") from None
    except OSError:
        raise Refused("unread") from None
    reason = _blocked(vault, rel, data)
    if reason:
        raise Refused(reason)
    own = _project_file(vault, workspace, rel)
    if own is None:
        return _Note(rel, file, data, False)
    if vault_write._read_back(own) != data:
        raise Refused("project_file")
    return _Note(rel, own, data, True)


def _new_bytes(vault: vault_api.Vault, rel: str, text: str) -> bytes:
    """What a save would write, once the new text may be saved."""
    text = text.replace("\r\n", "\n")
    if not text.strip():
        raise Refused("empty")
    if NOT_TEXT.search(text):
        raise Refused("text_format")
    data = text.encode("utf-8")
    if len(data) > vault_api.MAX_NOTE_BYTES:
        raise Refused("large")
    reason = _blocked(vault, rel, data)
    if reason:
        raise Refused({"hold": "text_hold", "secret": "text_secret", "format": "text_format"}.get(reason, reason))
    return data


# ---------------------------------------------------------------- saving

def _conflict(note: _Note) -> Refused:
    # the text may be shown: `_inspect` refuses a note with anything to hide
    return Refused("conflict", current=note.data.decode("utf-8"), version=note.version)


def _swap_project_file(vault: vault_api.Vault, workspace: Path, note: _Note, after: bytes) -> None:
    """Replace the project's file, only while it still holds what was read."""
    mode = stat.S_IMODE(note.file.stat().st_mode)
    fd, tmp = tempfile.mkstemp(prefix=".brain-", suffix=".tmp", dir=note.file.parent)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(after)
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(tmp, mode)
        # asked again, as a folder may have become a symlink
        if _project_file(vault, workspace, note.rel) != note.file or vault_write._read_back(note.file) != note.data:
            raise vault_write.Refused("changed_since")
        os.replace(tmp, note.file)
        tmp = ""
    finally:
        if tmp:
            os.unlink(tmp)


def _commit_project_file(vault: vault_api.Vault, workspace: Path, folder: Path, note: _Note, after: bytes,
                         record: dict[str, Any]) -> None:
    """As vault_write._commit: record first, write, read back, finish the record. Obsidian has no part in it."""
    record["state"] = "prepared"
    vault_write._save_record(folder, record)
    _swap_project_file(vault, workspace, note, after)
    if vault_write._read_back(note.file) != after:
        raise Refused("unconfirmed")
    record["state"] = "written"
    try:
        vault_write._save_record(folder, record)
    except vault_write.Refused:
        logger.warning("vault note %s: written, but its record could not be finished", record["id"])


def save(request: Request, path: str, text: str, version: str) -> dict[str, Any]:
    settings = request.app.state.settings
    workspace = settings.heartbeat_workspace
    vault = vault_write._open_vault(request)
    root = vault_write._enabled(request, vault)
    with vault_write._locked(settings.vault_write_state) as folder:
        note = _inspect(vault, workspace, path)
        after = _new_bytes(vault, path, text)
        done = {"ok": True, "version": vault_write._hash(after), "in_project": note.in_project}
        if after == note.data:  # also the same save sent again
            return {**done, "result": "unchanged"}
        if version != note.version:
            raise _conflict(note)
        # no lines are kept, so vault_write's undo, which puts lines back, refuses this record
        record = {"id": uuid.uuid4().hex, "kind": "note", "vault": root, "path": note.rel,
                  "in_project": note.in_project, "before": note.version, "after": done["version"], "lines": [],
                  "at": datetime.now().astimezone().isoformat(timespec="seconds"),
                  "via": "console", "person": "not verified"}
        try:
            if note.in_project:
                _commit_project_file(vault, workspace, folder, note, after, record)
            else:
                task = vault_write._Task(note.rel, note.file, note.data, "", None, {})
                vault_write._commit(vault, folder, task, after, record, "written")
        except vault_write.Refused as exc:
            if exc.reason != "changed_since":
                raise
            raise _conflict(_inspect(vault, workspace, path)) from None  # changed between the check and the swap
        logger.info("vault note %s: saved, via: console, person: not verified", record["id"])
        return {**done, "result": "saved"}


# ---------------------------------------------------------------- routes

class SaveRequest(BaseModel):
    path: str = Field(min_length=1, max_length=1000)
    text: str
    version: str = Field(pattern=r"^[0-9a-f]{64}$")


@router.get("/edit")
def edit_info(request: Request, response: Response, path: str = Query(..., min_length=1, max_length=1000)) -> dict[str, Any]:
    """The note's text to edit, or why it cannot be edited here. Writes nothing and creates no folder."""
    response.headers["Cache-Control"] = "no-store"
    info: dict[str, Any] = {"writable": False, "reason": None, "message": None, "text": None, "version": None,
                            "in_project": False}
    try:
        vault = vault_write._open_vault(request)
        vault_write._enabled(request, vault)
        note = _inspect(vault, request.app.state.settings.heartbeat_workspace, path)
    except (Refused, vault_write.Refused) as exc:
        reason = exc.reason if exc.reason in REFUSALS else "unread"
        return {**info, "reason": reason, "message": REFUSALS[reason][1]}
    except vault_api.Unavailable as exc:
        return {**info, "reason": "vault", "message": str(exc)}
    except Exception as exc:  # noqa: BLE001 - an error's own text may hold note text or a path: only its kind is logged
        logger.warning("vault note: not read for editing: %s", type(exc).__name__)
        return {**info, "reason": "unread", "message": REFUSALS["unread"][1]}
    return {**info, "writable": True, "text": note.data.decode("utf-8"), "version": note.version,
            "in_project": note.in_project}


@router.post("/save")
def save_note(request: Request, body: SaveRequest) -> JSONResponse:
    extra: dict[str, Any] = {}
    try:
        return JSONResponse(save(request, body.path, body.text, body.version))
    except (Refused, vault_write.Refused) as exc:
        reason, extra = exc.reason, getattr(exc, "extra", {})
        if reason not in REFUSALS:
            reason = "unconfirmed"
    except vault_api.Unavailable:
        reason = "vault"
    except Exception as exc:  # noqa: BLE001 - as above
        logger.warning("vault note: the save failed: %s", type(exc).__name__)
        reason = "unconfirmed"
    status, message = REFUSALS[reason]
    return JSONResponse({"ok": False, "reason": reason, "message": message, **extra}, status_code=status,
                        headers={"Cache-Control": "no-store"})
