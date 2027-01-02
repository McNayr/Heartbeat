#!/usr/bin/env python3
"""Staff message v1: read the message at the end of a staff report, and say whose desk it goes to.

Every staff report ends with one fenced block holding one JSON object:

  ```heartbeat-message
  {"kind": "fyi", "status": "done", "headline": "The runs list shows every source", "risk_class": "R1"}
  ```

A module, not a command: dispatch.py and the Office load it. It reads text and the roster, and writes nothing.

  parse(report) -> {state, reason, message, sent_kind, not_stated, acceptable}
      state       "sorted", or "unsorted" with the reason when the block is missing, broken or there is more than
                  one. An unsorted report has no message: nothing is guessed from a broken block.
      message     every field of the format. Optional fields the sender left out are None or [], and `if_nothing`
                  reads "not stated".
                  `kind` is read whatever its case, and "review" and "report" are read as "fyi". No other name is,
                  and `status` is never translated.
      sent_kind   the word the sender really wrote in `kind`; None when unsorted.
      not_stated the optional fields left out, null or blank. An empty list is an answer and is not in here:
                  "not_verified": [] says everything was verified, leaving it out says nothing.
                  One text in `not_verified` is read as a list of one.
                  `needs` (who the work goes to next) may be sent as one text or a list, and is always read as a list.
                  It is the sender's own claim and does not change route().
      acceptable  True only for a sorted message with status done. Never for partial, failed or unsorted.

  incomplete(report) -> {text, status} or None
      For showing only: one closed block that is a usable JSON object and breaks a rule. `text` is its headline, or
      else its want, as sent (unmasked, any length). `status` is "partial" or "failed" when it says so, else None.
      It is not a message: nothing is routed, accepted or approved from it. parse() still says unsorted.

  TASK_NOTE   the fields in words, for the task a staff job is given. It holds no block.

  route(org, sender, parsed) -> {to, seat, name, title, why}
      to          a staff slug, or "ceo" (then seat is None)
      R0 and R1 go to the lead, R2 to the head, R3 to the Chief of Staff, R4 to the CEO; unsorted goes to the
      sender's manager. The way up is `reports_to` in org.json. A vacant or paused desk is passed over, upwards,
      and `why` says so.

The fields, their types and the rules between them are in docs/reference/staff-message.schema.json; the test keeps
that file and this one the same. Three rules JSON Schema cannot say are only here: option ids are unique,
`recommended` names one of them, and no key appears twice in an object. The risk class is the sender's own claim
until code derives it (Heartbeat Next, Phase 3), and a message is data: nothing in it approves anything.
Stdlib only.
"""

from __future__ import annotations

import json
import re
from typing import Any

LABEL = "heartbeat-message"
KINDS = ("blocked", "approval", "decision", "fyi")
KIND_ALIASES = {"review": "fyi", "report": "fyi"}  # other names people really use, and what they are read as
STATUSES = ("done", "partial", "failed")
RISK_CLASSES = ("R0", "R1", "R2", "R3", "R4")
HEADLINE_MAX = 120
REQUIRED = ("kind", "status", "headline", "risk_class")
TEXT_FIELDS = ("want", "why", "if_nothing", "recommended", "undo", "log_line", "doc_notes")  # text or null
LIST_FIELDS = ("evidence", "not_verified")  # lists of text, or null; not_verified may also be one text
FIELDS = (*REQUIRED, *TEXT_FIELDS, *LIST_FIELDS, "needs", "options")  # needs: a text, a list of texts, or null
OPTION_FIELDS = ("id", "label", "effect")
NOT_STATED = "not stated"
# control characters and line breaks: a headline is one line
HEADLINE_BAD = r"[\x00-\x1f\x7f-\x9f\u2028\u2029]"

TASK_NOTE = (
    f"End your report with one fenced code block labelled {LABEL}, holding one JSON object. Use only these fields: "
    "any other name makes the whole message unreadable.\n"
    f"- Required: kind ({', '.join(KINDS)}), status ({', '.join(STATUSES)}), risk_class ({', '.join(RISK_CLASSES)}), "
    f"headline (one line, at most {HEADLINE_MAX} characters).\n"
    f"- Optional texts: {', '.join(TEXT_FIELDS)}. Optional lists of texts: {', '.join(LIST_FIELDS)}, needs. Optional "
    f"options: a list of objects with {', '.join(OPTION_FIELDS)}.\n"
    "- Unless kind is fyi, want and why are needed. A decision needs at least two options, and recommended (one "
    "option's id). A blocked message cannot have status done.\n"
    "- risk_class: R0 read only, R1 reversible edit in one project, R2 local but wider, R3 trust files, R4 CEO gate."
)

FENCE_RE = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")

# The level a risk class needs, and the level each tier sits at. The Chief of Staff is a seat, not a tier.
LEAD, HEAD, CHIEF, CEO = 1, 2, 3, 4
NEEDS = {"R0": LEAD, "R1": LEAD, "R2": HEAD, "R3": CHIEF, "R4": CEO}
TIER_LEVEL = {"middle": LEAD, "management": HEAD}  # employees and the Board decide nothing
CHIEF_SEAT = "chief-of-staff"


# --------------------------------------------------------------------------- the block

def find_blocks(report: str) -> tuple[list[str], str | None]:
    """(the text of each closed heartbeat-message block, a problem with the fences or None).

    A block quoted inside another code fence is that fence's text, not a message."""
    blocks: list[str] = []
    fence = label = None
    body: list[str] = []
    for line in re.split(r"\r\n|\n|\r", report):
        match = FENCE_RE.match(line)
        marks, info = match.groups() if match else ("", "")
        if fence is None:
            if marks and not (marks[0] == "`" and "`" in info):  # ```like this``` is inline code
                fence, label, body = marks, (info.split() or [""])[0], []
        elif marks and marks[0] == fence[0] and len(marks) >= len(fence) and not info.strip():
            if label == LABEL:
                blocks.append("\n".join(body))
            fence = None
        else:
            body.append(line)
    if fence is None:
        return blocks, None
    if label == LABEL:
        return blocks, f"the {LABEL} block is never closed"
    return blocks, "a code block is never closed, so what follows it cannot be read"


def _no_repeats(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    found = dict(pairs)
    if len(found) != len(pairs):  # json would keep the last one: "failed" could hide behind "done"
        keys = [key for key, _value in pairs]
        raise ValueError(f"{next(k for k in keys if keys.count(k) > 1)!r} appears twice in one object")
    return found


# --------------------------------------------------------------------------- the fields

def _is_text(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _is_blank(value: Any) -> bool:
    return value is None or (isinstance(value, str) and not value.strip())


def _shown(value: Any) -> str:
    return f"{value!r:.60}" if isinstance(value, str) else type(value).__name__


def _read_kind(sent: Any) -> str | None:
    """The kind a sent word is read as, or None when it is refused."""
    if not (isinstance(sent, str) and sent.isascii()):  # lower() would turn a Kelvin sign into a k
        return None
    word = sent.lower()
    word = KIND_ALIASES.get(word, word)
    return word if word in KINDS else None


def validate(data: Any) -> list[str]:
    """What is wrong with a message, in plain words; empty when it is valid."""
    if not isinstance(data, dict):
        return ["the block must hold one JSON object"]
    # an unknown field is refused, not dropped: a misspelt not_verified must not vanish
    problems = [f"unknown field {_shown(key)}" for key in data if key not in FIELDS]
    problems += [f"{key} is missing" for key in REQUIRED if key not in data]
    kind = _read_kind(data.get("kind"))
    if "kind" in data and kind is None:
        problems.append(f"kind is {_shown(data['kind'])}, not one of {', '.join(KINDS)}")
    for key, allowed in (("status", STATUSES), ("risk_class", RISK_CLASSES)):
        if key in data and data[key] not in allowed:
            problems.append(f"{key} is {_shown(data[key])}, not one of {', '.join(allowed)}")
    if "headline" in data:
        headline = data["headline"]
        if not _is_text(headline):
            problems.append("headline must be text")
        else:
            if len(headline) > HEADLINE_MAX:
                problems.append(f"headline is {len(headline)} characters, at most {HEADLINE_MAX}")
            if re.search(HEADLINE_BAD, headline):
                problems.append("headline must be one line")
    for key in TEXT_FIELDS:
        if data.get(key) is not None and not isinstance(data[key], str):
            problems.append(f"{key} must be text")
    for key in LIST_FIELDS:
        value = data.get(key)
        if key == "not_verified" and _is_text(value):
            continue
        if value is not None and not (isinstance(value, list) and all(_is_text(item) for item in value)):
            problems.append(f"{key} must be a list of texts")
    needs = data.get("needs")
    if not (_is_blank(needs) or isinstance(needs, str) or (isinstance(needs, list) and all(map(_is_text, needs)))):
        problems.append("needs must be a text or a list of texts")
    problems += _option_problems(data, kind)

    if kind in ("blocked", "approval", "decision"):  # somebody has to act: on what, and why
        problems += [f"{key} is missing: {kind} messages need it" for key in ("want", "why") if _is_blank(data.get(key))]
    if kind == "blocked" and data.get("status") == "done":
        problems.append("a blocked message cannot have status done")
    return problems


def _option_problems(data: dict[str, Any], kind: str | None) -> list[str]:
    options = data.get("options")
    if options is None:
        options = []
    if not isinstance(options, list) or not all(
        isinstance(o, dict) and set(o) == set(OPTION_FIELDS) and all(_is_text(v) for v in o.values()) for o in options
    ):
        return ["options must be a list of {id, label, effect}, each a text"]
    problems = []
    ids = [o["id"] for o in options]
    if len(set(ids)) != len(ids):
        problems.append("two options share an id")
    recommended = data.get("recommended")
    if _is_text(recommended) and recommended not in ids:
        problems.append(f"recommended is {_shown(recommended)}, which is not an option's id")
    if kind == "decision":
        if len(options) < 2:
            problems.append("decision messages need at least two options")
        if _is_blank(recommended):
            problems.append("recommended is missing: decision messages need it")
    return problems


# --------------------------------------------------------------------------- the report

def unsorted(reason: str) -> dict[str, Any]:
    return {"state": "unsorted", "reason": reason, "message": None, "sent_kind": None, "not_stated": [],
            "acceptable": False}


def _load_block(report: str | None) -> tuple[Any, str | None]:
    """(the JSON in the report's one block, None), or (None, why there is none)."""
    if not (report or "").strip():
        return None, "the report is empty"
    blocks, problem = find_blocks(report or "")
    if problem:
        return None, problem
    if not blocks:
        return None, f"the report has no {LABEL} block"
    if len(blocks) > 1:
        return None, f"the report has {len(blocks)} {LABEL} blocks, not one"
    try:
        data = json.loads(blocks[0], object_pairs_hook=_no_repeats)
        json.dumps(data, ensure_ascii=False).encode("utf-8")  # half an emoji (\ud83d) would break whoever sends it on
    except UnicodeEncodeError:
        return None, f"the {LABEL} block holds characters that are not valid text"
    except json.JSONDecodeError as exc:
        return None, f"the {LABEL} block is not JSON (line {exc.lineno}: {exc.msg})"
    except ValueError as exc:
        return None, f"the {LABEL} block is not usable JSON: {exc}"
    except RecursionError:
        return None, f"the {LABEL} block is nested too deeply"
    return data, None


def incomplete(report: str | None) -> dict[str, Any] | None:
    """What may be shown of a block that breaks a rule (see the module docstring). Never raises."""
    data, reason = _load_block(report)
    if reason or not isinstance(data, dict) or not validate(data):
        return None
    text = next((data[key] for key in ("headline", "want") if _is_text(data.get(key))), None)
    if text is None:
        return None
    status = data.get("status")
    return {"text": text, "status": status if status in ("partial", "failed") else None}


def parse(report: str | None) -> dict[str, Any]:
    """The staff message in a report (see the module docstring). Never raises on what a report says."""
    data, reason = _load_block(report)
    if reason:
        return unsorted(reason)
    problems = validate(data)
    if problems:
        return unsorted("; ".join(problems))

    message: dict[str, Any] = {key: data[key] for key in REQUIRED}
    message["kind"] = _read_kind(data["kind"])
    for key in TEXT_FIELDS:
        message[key] = data[key] if _is_text(data.get(key)) else None
    for key in (*LIST_FIELDS, "options"):
        message[key] = data.get(key) or []
    if _is_text(message["not_verified"]):
        message["not_verified"] = [message["not_verified"]]
    needs = data.get("needs")
    message["needs"] = [needs] if _is_text(needs) else needs if isinstance(needs, list) else []
    not_stated = [key for key in TEXT_FIELDS if message[key] is None]
    not_stated += [key for key in (*LIST_FIELDS, "options") if data.get(key) is None]
    if _is_blank(needs):
        not_stated.append("needs")
    message["if_nothing"] = message["if_nothing"] or NOT_STATED
    return {"state": "sorted", "reason": None, "message": message, "sent_kind": data["kind"],
            "not_stated": not_stated, "acceptable": message["status"] == "done"}


# --------------------------------------------------------------------------- whose desk

def _desks_above(seats: dict[str, dict[str, Any]], sender: dict[str, Any] | None, top: str) -> list[dict[str, Any]]:
    """The managers over a seat, nearest first, ending at the Chief of Staff. A loop in the roster ends the walk."""
    desks: list[dict[str, Any]] = []
    seen = {sender["id"]} if sender else set()
    boss = seats.get(sender.get("reports_to") or "") if sender else None
    while boss is not None and boss["id"] not in seen:
        seen.add(boss["id"])
        desks.append(boss)
        boss = seats.get(boss.get("reports_to") or "")
    if top in seats and top not in seen:  # the heads' own lines stop short of her until they report to her
        desks.append(seats[top])
    return desks


def route(org: dict[str, Any] | None, sender: str | None, parsed: dict[str, Any]) -> dict[str, Any]:
    """Who gets a parsed message first (see the module docstring). `sender` is the staff slug the job ran as."""
    org = org or {}
    seats = {s["id"]: s for s in org.get("seats") or [] if isinstance(s, dict) and s.get("id")}
    top = (org.get("escalation") or {}).get("top") or CHIEF_SEAT
    seat = next((s for s in seats.values() if sender and (s.get("holder") or {}).get("slug") == sender), None)

    if parsed["state"] == "sorted":
        risk = parsed["message"]["risk_class"]
        need = NEEDS[risk]
        why = [f"{risk}, declared by the sender"]
    else:
        need = 0  # the manager, whatever their level
        why = ["unsorted report"]
    if seat is None:
        why.append("the sender is not on the staff list")

    for desk in _desks_above(seats, seat, top) if need < CEO else []:
        level = CHIEF if desk["id"] == top else TIER_LEVEL.get(desk.get("tier") or "", 0)
        if level < need:
            continue
        holder = desk.get("holder")
        title = desk.get("title") or desk["id"]
        if not holder or holder.get("status") == "paused":
            why.append(f"{title} is {'paused' if holder else 'vacant'}")
            continue
        return {"to": holder["slug"], "seat": desk["id"], "name": holder.get("name") or holder["slug"], "title": title,
                "why": "; ".join(why)}
    if need < CEO:
        why.append("no desk below the CEO can take it")
    return {"to": "ceo", "seat": None, "name": "CEO", "title": "CEO", "why": "; ".join(why)}
