"""What a Hermes approval means, in plain words: the ``explain`` object the Console sends with every approval.

The texts are in ``approval_risks.json``, keyed by the name Hermes gives each kind of flagged command. That name is
both the description on the prompt and what "Always allow" saves, so the texts are about the kind, never about the
command on the screen. A kind without an entry gives ``None``: no explanation is better than a reassuring guess.

Stdlib only and without package imports: ``scripts/permission_check.py`` loads this file by its path.
"""

from __future__ import annotations

import functools
import json
import logging
from collections.abc import Iterable
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

RISKS_FILE = Path(__file__).with_name("approval_risks.json")
LEVELS = ("routine", "careful", "dangerous")  # least risky first
FIELDS = ("level", "what", "worst", "always", "always_ok")
MASTER_CONTROL = "Master Control"
# Hermes saves a permission in a profile's settings, and a pane does not say which profile it runs as.
ANY_AGENT = "this agent and any other agent sharing its settings"

MACHINE = "[machine:"  # starts the description of a command on another machine, and the texts say "this computer"
HERMES = "hermes"  # the only program these texts are about: others save permissions elsewhere, in other ways
# True of every kind that is a rule about commands ("alone" in the file lists the others).
OTHER_STEPS = ("Hermes often asks only about the first risk it finds, so other risky steps in the same command could run "
               "without a question too.")


def load(path: Path = RISKS_FILE) -> tuple[dict[str, dict[str, Any]], dict[str, str]]:
    """(kind -> its explanation, kind -> how its prompt starts). Raises on a file that is not usable."""
    doc = json.loads(path.read_text(encoding="utf-8"))
    kinds: dict[str, dict[str, Any]] = {}
    alone = set(doc.get("alone", []))
    for group in doc["groups"]:
        entry = {field: group[field] for field in FIELDS} | {"alone": alone.issuperset(group["kinds"])}
        if entry["level"] not in LEVELS or not isinstance(entry["always_ok"], bool):
            raise ValueError(f"bad level or always_ok for {group['kinds']}")
        for kind in group["kinds"]:
            if kind in kinds:
                raise ValueError(f"{kind!r} is listed twice")
            kinds[kind] = entry
    return kinds, doc["opens"]


@functools.cache
def _risks() -> tuple[dict[str, dict[str, Any]], dict[str, str]]:
    """``load()``, once. A broken file must not stop an approval from showing, so it only loses the explanations."""
    try:
        return load()
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        logger.exception("approval explanations are unavailable")
        return {}, {}


def explain(kinds: Iterable[str], agent: str = ANY_AGENT) -> dict[str, Any] | None:
    """The explanation of a prompt that asks for these kinds at once (Always saves all of them): the riskiest level,
    every kind's sentences with the riskiest first (and ``OTHER_STEPS`` once, where it is true), and ``always_ok`` only
    when it holds for all. ``None`` when there is no kind or one of them is unknown."""
    known = _risks()[0]
    entries = []
    for kind in dict.fromkeys(kinds):
        if kind not in known:
            return None
        entries.append(known[kind])
    if not entries:
        return None
    entries.sort(key=lambda entry: LEVELS.index(entry["level"]), reverse=True)

    def said(field: str) -> str:
        return " ".join(dict.fromkeys(entry[field] for entry in entries))

    always = said("always").replace("{agent}", agent)
    if not all(entry["alone"] for entry in entries):
        always += f" {OTHER_STEPS}"
    return {"level": entries[0]["level"], "what": said("what"), "worst": said("worst"), "always": always,
            "always_ok": all(entry["always_ok"] for entry in entries)}


def kinds_in(text: str, *, command_follows: bool = False) -> list[str] | None:
    """The kinds a prompt's text names ("a", "a; b"); with ``command_follows`` also "a: <command>", as a pane's status
    message has it. ``None`` unless the whole description is known: nothing is read from the command, and a description
    that names another machine is not known."""
    known, opens = _risks()
    ends = {"", "; "} | ({": "} if command_follows else set())
    rest, found = text.strip(), []
    while True:
        for kind, start in opens.items():
            if rest.startswith(start):  # free text follows, so nothing after it can be read as another kind
                return [*found, kind]
        kind = max((k for k in known if rest.startswith(k) and rest[len(k):][:2] in ends), key=len, default=None)
        if kind is None:
            return None
        found.append(kind)
        rest = rest[len(kind):]
        if not rest.startswith("; "):
            return found
        rest = rest[2:]


def explain_request(payload: dict[str, Any], agent: str = ANY_AGENT) -> dict[str, Any] | None:
    """The explanation of an ``approval.request`` frame, from its description and, when it has them, its pattern keys.
    A gateway with a session authority sends the description only. ``None`` when any key is unknown, whatever the
    description says (Always saves every key; a plugin's own rule is such a key), and for another machine."""
    keys = payload.get("pattern_keys") or [key for key in [payload.get("pattern_key")] if key]
    description = str(payload.get("description") or "").strip()
    if description.startswith(MACHINE) or not isinstance(keys, list):
        return None
    if any(not isinstance(key, str) or key not in _risks()[0] for key in keys):
        return None
    return explain([*keys, *(kinds_in(description) or [])], agent)


def explain_pane(activity: Any, blocked_kind: Any, program: Any, agent: str = ANY_AGENT) -> dict[str, Any] | None:
    """The explanation of the approval a blocked terminal waits on, from its status message "<description>:
    <command>" (Hermes's program-status plugin). ``None`` for a question, a password and any program but Hermes."""
    if not isinstance(activity, str) or blocked_kind not in (None, "permission") or program != HERMES:
        return None
    return explain(kinds_in(activity, command_follows=True) or [], agent)
