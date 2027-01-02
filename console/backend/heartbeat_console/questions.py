"""GET /api/questions and POST /api/questions/{id}/answer: Master Control's questions, and the operator's answers.

The questions are the notes under ``Hermes/Questions/`` in the Obsidian vault. An answer is saved by the workspace's
``vault_brain.py answer``, into the place the operator would type it himself, and nothing else of the note changes but
``answered_via`` and ``answered_at``. An answer approves nothing: the note's status stays.

Writing is off unless ``HEARTBEAT_CONSOLE_VAULT_WRITE`` names the configured vault's own folder (the same switch as
the task status, vault_write.py), and the workspace's hold list lets the note be changed (``check_writable``). The
Obsidian rules are vault_write.py's too: closed, the file is written; open, only through its REST API; when that
cannot be told, nothing is written.

Who answered: ``guard.AgentGuard`` refuses agents and ``guard.HostOriginGuard`` other origins. That is a filter, not
proof. An agent that can edit the vault's files can still type an answer there.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import stat
from datetime import datetime
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from . import today, vault as vault_api, vault_write

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/questions")

OPTION = re.compile(r"(\d{1,3})[.)]\s+(.+)")
NO_FOLDER = "There is no Hermes/Questions folder in the vault, so your questions cannot be read."
NOT_READ = "The questions in the vault could not be read. Details are in the server's log."
PARTIAL = "Part of the questions folder could not be read, so there may be more."
TOO_OLD = ("The Heartbeat workspace's vault_brain.py has no answer command, so questions cannot be answered here. "
           "Update the workspace.")

# reason -> (HTTP status of a refused answer, what the page says)
REFUSALS: dict[str, tuple[int, str]] = {
    "off": (503, "Answering here is off: writing to this vault is not switched on. Open the note in Obsidian to answer."),
    "hold_list": (503, "Answering here is off: the hold list can't be read. Open the note in Obsidian to answer."),
    "hold": (422, "This note is under the records hold, so the Console won't change it."),
    "secret": (422, "This note holds what looks like a password, key or token, so the Console won't change it."),
    "format": (422, "This note is saved in a format the Console can't keep. Answer it in Obsidian."),
    "properties": (422, "The note's properties are cut short by an indented --- line, so part of it would be lost. "
                        "Correct it in Obsidian."),
    "problem": (422, "The Console can't tell where the answers of this note go. Open it in Obsidian."),
    "answer_hold": (422, "Your answer names something under the records hold, and saving it would lock the note. "
                         "Type it in Obsidian if you mean to."),
    "answer_secret": (422, "Your answer holds what looks like a password, key or token. Keep those out of the vault."),
    "rejected": (422, "The vault tool would not save this answer. A heading line, an open code fence, a '> Hermes' "
                      "line or a control character can cause this."),
    "no_answer_line": (422, "This question has no **Answer:** line in the note, so nothing can be saved to it. Add the "
                            "line under the question in Obsidian."),
    "gone": (404,"This question is no longer open."),
    "twice": (409, "Two notes share this question's id. Answer in Obsidian."),
    "changed": (409, "The note changed since you started, so nothing was saved."),
    "answered": (409, "This question already has an answer, so nothing was saved."),
    "focused": (409, "This note is open in Obsidian. Switch to another note there, then try again."),
    "obsidian_unknown": (409, "The Console can't tell what Obsidian is doing, so nothing changed. Try again."),
    "unreachable": (409, "Obsidian is running, but the Console can't reach this vault. Open the vault's window."),
    "syncing": (409, "This note is still being saved. Try again in a few seconds."),
    "busy": (409, "Another change is being saved. Try again."),
    "record": (503, "Nothing changed: the Console's state folder cannot be used."),
    "vault": (503, NOT_READ),
    "unconfirmed": (409, "The answer could not be confirmed. Open the note and check it."),
}


class Refused(Exception):
    def __init__(self, reason: str, **extra: Any) -> None:
        super().__init__(reason)
        self.reason = reason
        self.extra = extra


# ---------------------------------------------------------------- reading the notes

def _notes(vault: vault_api.Vault) -> tuple[list[tuple[str, bytes, dict[str, Any]]], bool]:
    """(path, bytes, question) of each question that is not closed, and whether something could not be read."""
    brain, vb = vault.brain, vault.vb
    if not hasattr(vb, "answer"):
        raise vault_api.Unavailable(TOO_OLD)
    if not brain.has_folder(brain.path(vb.QUESTIONS)):
        raise vault_api.Unavailable(NO_FOLDER)
    found, missed = [], 0
    for rel, path in brain.iter_notes(vb.QUESTIONS):
        try:
            if not stat.S_ISREG(path.lstat().st_mode) or path.stat().st_size > vault_api.MAX_NOTE_BYTES:
                missed += 1
                continue
            data = path.read_bytes()
        except OSError:
            missed += 1
            continue
        question = vb._question(brain, rel, _shown_text(data))
        if question and question["state"] != "closed":
            found.append((rel, data, question))
    rank = {"high": 0, "normal": 1, "low": 2}
    found.sort(key=lambda n: (rank.get(n[2]["priority"], 1), n[2]["due"] or "9999", n[0].lower()))
    return found, bool(missed or brain.unread)


def _shown_text(data: bytes) -> str:
    return data.decode("utf-8-sig", errors="replace").replace("\r\n", "\n")


def _cut_short(text: str) -> bool:
    """Whether the properties seem to end at an indented ``---``, which is part of a value to Obsidian but the end to
    vault_brain.py: it would show a part of an answer only, and push the rest into the note's body."""
    lines = text.split("\n")
    if lines[0].strip() != "---":
        return False
    for line in lines[1:]:
        if line.strip() in ("---", "..."):
            return line[0] in " \t"
    return False


def _blocked(vault: vault_api.Vault, rel: str, data: bytes) -> str | None:
    """Why this note may not be changed here, None when it may."""
    if b"\r" in data or data.startswith(b"\xef\xbb\xbf"):
        return "format"
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        return "format"
    if _cut_short(text):
        return "properties"
    try:
        verdict = vault.vb.check_writable(vault.brain, rel, data)
    except Exception as exc:  # noqa: BLE001 - a guard that fails allows nothing; its text may quote a held line
        logger.warning("questions: the hold check failed: %s", type(exc).__name__)
        verdict = "hold_list"
    if verdict != "ok":
        return verdict if verdict in ("hold", "secret") else "hold_list"
    if vault.mask(text)[1] or not vault.listable(rel):
        return "secret"
    try:
        vault.vb.question_answers(text)
    except vault.vb.BrainError:
        return "problem"
    return None


def _parts(lines: list[str]) -> dict[str, Any]:
    """A question's words, numbered options, suggestion and what happens while it waits."""
    text: list[str] = []
    options: list[dict[str, str]] = []
    marked: dict[str, str | None] = {"suggest": None, "until": None}
    choosing = False
    for line in lines:
        bare = line.strip()
        if bare.startswith("> Hermes"):
            continue
        if bare.startswith("**Options"):
            choosing = True
            continue
        mark = next((key for key, head in (("suggest", "**Hermes suggests:**"), ("until", "**Until you answer:**"))
                     if bare.startswith(head)), None)
        if mark:
            marked[mark] = bare.split(":**", 1)[1].strip() or None
            choosing = False
            continue
        if bare.startswith("**Answer"):  # where to type it: the page has its own box
            continue
        option = OPTION.match(bare) if choosing else None
        if option:
            options.append({"value": option[1], "label": option[2]})
            continue
        if bare and options:
            choosing = False
        text.append(line.rstrip())
    return {"text": re.sub(r"\n{3,}", "\n\n", "\n".join(text)).strip(), "options": options, **marked}


def _sections(vb: Any, text: str) -> tuple[list[str], dict[str, tuple[str, list[str]]]]:
    """The body's lines before the first ``## Qn``, other headings included, and each such section as
    (heading, lines above its answer). Nothing from ``## Resolved`` on."""
    _, body_at = vb.frontmatter_span(text)
    intro: list[str] = []
    found: dict[str, tuple[str, list[str]]] = {}
    current: list[str] | None = intro
    fence = False
    for line in text.split("\n")[body_at:]:
        if vb.FENCE.match(line):
            fence = not fence
        match = None if fence else vb.HEADING.match(line)
        if match and len(match[1]) <= 2:
            title = vb.heading_title(match)
            if len(match[1]) == 2 and title.lower().startswith("resolved"):
                break
            number = vb.QUESTION_HEAD.match(title) if len(match[1]) == 2 else None
            # before the first ## Qn a heading is part of the question's own words
            if number or current is not intro:
                current = None
                if number:
                    current = []
                    found[number[0]] = (title, current)
                continue
        if current is not None and not fence and vb.ANSWER_SLOT.match(line.strip()) and current is not intro:
            current = None  # what follows is the answer
        if current is not None:
            current.append(line)
    return intro, found


def _has_answer_line(vb: Any, text: str, slot: str) -> bool:
    """Whether a set's question has a line to answer under, by the writer's own rule."""
    try:
        vb._put_answer(text, slot, "x")  # builds the new text only; writes nothing
    except vb.BrainError:
        return False
    return True


def _introduction(lines: list[str], until_shown: bool) -> str | None:
    """A set's words before its first question. ``until_shown``: a question already shows its "Until you answer"."""
    kept = [line.rstrip() for line in lines if not line.strip().startswith("> Hermes")
            and not (until_shown and line.strip().startswith("**Until you answer:**"))]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(kept)).strip() or None


def _slots(vault: vault_api.Vault, text: str) -> tuple[str | None, list[dict[str, Any]]]:
    """A set's introduction, and one entry for each question of a note, from its masked text."""
    vb = vault.vb
    shown = vault.mask(text)[0]
    intro, sections = _sections(vb, shown)
    whole = _parts(intro)
    slots, inherited = [], False
    for key, answer in vb.question_answers(shown).items():
        heading, lines = sections.get(key, (None, intro))
        parts = _parts(lines)
        if key and not parts["until"] and whole["until"]:
            parts["until"], inherited = whole["until"], True
        fault = REFUSALS["no_answer_line"][1] if key and not _has_answer_line(vb, shown, key) else None
        slot = {"slot": key, "heading": heading, "answer": answer, "fault": fault, **parts}
        # what this one question showed: another question's answer leaves it the same
        slot["stamp"] = hashlib.sha256(json.dumps(slot, sort_keys=True).encode()).hexdigest()
        slots.append(slot)
    # a note with its own single question shows these lines as that question's words
    alone = any(not slot["slot"] for slot in slots)
    return None if alone else _introduction(intro, inherited), slots


def _stamp(vault: vault_api.Vault, data: bytes, slot: str) -> str | None:
    return next((s["stamp"] for s in _slots(vault, _shown_text(data))[1] if s["slot"] == slot), None)


def _card(vault: vault_api.Vault, names: today.QuestionNames, rel: str, data: bytes, question: dict[str, Any],
          off: bool) -> dict[str, Any]:
    text = _shown_text(data)
    reason = _blocked(vault, rel, data)
    intro, slots = None, []
    # a note that is cut short would show a part of an answer as all of it
    if reason != "properties":
        try:
            intro, slots = _slots(vault, text)
        except vault.vb.BrainError:
            reason = reason or "problem"
    if off:
        reason = "off"
    hidden = not vault.listable(rel) or names.hidden(rel)
    return {"id": names.item_id(question), "title": names.title(question), "path": None if hidden else rel,
            "priority": vault.mask(question["priority"])[0], "due": vault.mask(question["due"])[0] or None,
            "writable": reason is None, "reason": reason, "message": REFUSALS[reason][1] if reason else None,
            "version": hashlib.sha256(data).hexdigest(), "intro": intro, "slots": slots}


def _switched_off(request: Request, vault: vault_api.Vault) -> bool:
    try:
        vault_write._enabled(request, vault)
    except vault_write.Refused:
        return True
    return False


@router.get("")
def questions(request: Request, response: Response) -> dict[str, Any]:
    """The open questions. Writes nothing. A vault that cannot be read is ``available: false``, never an empty list."""
    response.headers["Cache-Control"] = "no-store"
    doc: dict[str, Any] = {"available": True, "reason": None, "set_up": True, "partial": None, "writable": False,
                           "write_message": None, "vault": None, "questions": []}
    workspace = request.app.state.settings.heartbeat_workspace
    if today.vault_never_set_up(workspace):
        return {**doc, "set_up": False}
    try:
        vault = vault_api.Vault(workspace)
        doc["vault"] = vault.brain.vault.name
        notes, partial = _notes(vault)
        names = today.QuestionNames(workspace)
        off = _switched_off(request, vault)
        cards = [_card(vault, names, rel, data, question, off) for rel, data, question in notes]
    except vault_api.Unavailable as exc:
        return {**doc, "available": False, "reason": str(exc)}
    except Exception as exc:  # noqa: BLE001 - an error's own text may hold note text or a path: only its kind is logged
        logger.warning("questions: not read: %s", type(exc).__name__)
        return {**doc, "available": False, "reason": NOT_READ}
    return {**doc, "partial": PARTIAL if partial else None, "writable": not off,
            "write_message": REFUSALS["off"][1] if off else None, "questions": cards}


# ---------------------------------------------------------------- answering

class AnswerRequest(BaseModel):
    slot: str = Field("", max_length=20, pattern=r"^(Q\d+)?$")
    text: str = Field(min_length=1, max_length=10_000)
    version: str = Field(pattern=r"^[0-9a-f]{64}$")
    replace: bool = False
    seen: str | None = Field(None, pattern=r"^[0-9a-f]{64}$")  # a set's question as it was shown: its ``stamp``


def _find(vault: vault_api.Vault, workspace: Path, question_id: str) -> tuple[str, bytes]:
    """The note a question's id means. The browser never sends a path."""
    names = today.QuestionNames(workspace)
    found = [(rel, data) for rel, data, q in _notes(vault)[0] if names.item_id(q) == question_id]
    if len(found) != 1:
        raise Refused("twice" if found else "gone")
    return found[0]


def _now(vault: vault_api.Vault, rel: str, slot: str) -> tuple[str, str, bytes]:
    """The answer in the note now, unmasked, the note's version and its bytes."""
    data = vault.brain.path(rel).read_bytes()
    return vault.vb.question_answers(data.decode("utf-8"))[slot], hashlib.sha256(data).hexdigest(), data


def _mark(vault: vault_api.Vault, rel: str, use_api: bool) -> bool:
    """Record in the note where and when it was answered. The answer is saved by then, whatever happens here."""
    at = datetime.now().astimezone().isoformat(timespec="seconds")
    try:
        vault.vb.question_update(vault.brain, f"vault:{rel}",
                                 {"answered_via": "console", "answered_at": vault.vb.yq(at)}, use_api=use_api)
    except Exception as exc:  # noqa: BLE001
        logger.warning("questions: answered, but the note could not be marked: %s", type(exc).__name__)
        return False
    return True


def save(request: Request, question_id: str, body: AnswerRequest) -> dict[str, Any]:
    workspace = request.app.state.settings.heartbeat_workspace
    vault = vault_api.Vault(workspace)
    vault_write._enabled(request, vault)
    text = body.text.replace("\r\n", "\n").strip()
    with vault_write._locked(request.app.state.settings.vault_write_state):
        rel, data = _find(vault, workspace, question_id)
        reason = _blocked(vault, rel, data)
        if reason:
            raise Refused(reason)
        answers = vault.vb.question_answers(data.decode("utf-8"))
        if body.slot not in answers:
            raise Refused("changed")
        if body.slot and not _has_answer_line(vault.vb, data.decode("utf-8"), body.slot):
            raise Refused("no_answer_line")
        if not text:
            raise Refused("rejected")
        if vault.mask(text)[1]:
            raise Refused("answer_secret")
        if vault.vb.check_writable(vault.brain, rel, text.encode("utf-8", "replace")) == "hold":
            raise Refused("answer_hold")
        state = vault_write.obsidian_state(vault.vb)
        if state not in ("open", "closed"):
            raise Refused("obsidian_unknown")
        use_api = state == "open"
        if use_api:
            vault_write._rest_version(vault, rel, data)  # refuses unless Obsidian can be written through
        version = body.version
        # only other parts of a set changed since the draft began: its own question and answer are as they were
        if body.slot and body.seen and body.seen == _stamp(vault, data, body.slot):
            version = hashlib.sha256(data).hexdigest()
        try:
            done = vault.vb.answer(vault.brain, f"vault:{rel}", text, body.slot or None, version, body.replace,
                                   use_api=use_api)
        except vault.vb.Exists:
            current, latest, held = _now(vault, rel, body.slot)
            if current != text:
                # with Obsidian open it can refuse for words the file does not hold yet: that is a change
                reason = "answered" if current and latest == body.version else "changed"
                seen = {"seen": _stamp(vault, held, body.slot)} if body.slot else {}
                raise Refused(reason, current=vault.mask(current)[0], version=latest, **seen) from None
            done = {"result": "unchanged"}
        except vault.vb.BrainError as exc:
            logger.warning("questions: vault_brain would not answer: %s", type(exc).__name__)
            # rest_rewrite's error for a write Obsidian did not confirm: the answer's words were not refused
            failed_write = use_api and str(exc).startswith("REST write of ")
            raise Refused("unconfirmed" if failed_write else "rejected") from None
        marked = _mark(vault, rel, use_api) if done["result"] == "saved" else True
        if done["result"] == "saved":
            logger.info("question answered, via: console, person: not verified")
        return {"ok": True, "result": done["result"], "marked": marked, "version": _now(vault, rel, body.slot)[1]}


@router.post("/{question_id:path}/answer")
def answer(request: Request, question_id: str, body: AnswerRequest) -> JSONResponse:
    extra: dict[str, Any] = {}
    try:
        return JSONResponse(save(request, question_id, body))
    except (Refused, vault_write.Refused) as exc:
        reason, extra = exc.reason, getattr(exc, "extra", {})
        if reason not in REFUSALS:
            reason = "unconfirmed"
    except vault_api.Unavailable:
        reason = "vault"
    except Exception as exc:  # noqa: BLE001 - an error's own text may hold note text or a path: only its kind is logged
        logger.warning("questions: the answer failed: %s", type(exc).__name__)
        reason = "unconfirmed"
    status, message = REFUSALS[reason]
    return JSONResponse({"ok": False, "reason": reason, "message": message, **extra}, status_code=status)
