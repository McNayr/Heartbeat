"""Which project a chat is about: the ``subject`` of ``GET /api/chat/sessions/{id}``
(``docs/plans/2026-11-19-chat-auto-check.md``, rules R-SUBJ-*).

A pure function of the chat's title, its first user message and the lane rows of ``GET /api/lanes``:

* R-SUBJ-TEXT: the texts are the title, then the first user message, each as its ``lanes.tokens`` words.
* R-SUBJ-CANDIDATES: lanes with a project (``main``, ``side``), never ``unattached`` ones. A lane offers its ``name``
  and its slug, each as a word set; one shorter than 4 letters (``RF``) offers nothing.
* R-SUBJ-MATCH: a lane matches a text when every word of its name, or of its slug, is a word of the text.
* R-SUBJ-TITLE-FIRST: a title match wins over any message match; ``matched`` says which text decided.
* R-SUBJ-LONGEST: in the deciding text the match naming the most words wins, then the most characters, so a side lane
  named in full (``cove partner letter``) beats its main lane (``Cove``).
* R-SUBJ-AMBIGUOUS: a tie between lanes of different projects is no subject; a tie inside one project is its main lane.
* R-SUBJ-NONE: no match in either text is no subject.
"""

from __future__ import annotations

from typing import Any, Iterable, Mapping

from .lanes import squash, tokens

RULE_IDS = ("R-SUBJ-TEXT", "R-SUBJ-CANDIDATES", "R-SUBJ-MATCH", "R-SUBJ-TITLE-FIRST", "R-SUBJ-LONGEST", "R-SUBJ-AMBIGUOUS", "R-SUBJ-NONE")
CANDIDATE_KINDS = frozenset({"main", "side"})  # R-SUBJ-CANDIDATES: lanes with a project
MIN_NAME_CHARS = 4  # R-SUBJ-CANDIDATES: a name or slug with fewer letters and digits offers nothing


def _keys(row: Mapping[str, Any]) -> list[set[str]]:
    """R-SUBJ-CANDIDATES: the lane's name and its slug, each as a word set, skipping one shorter than 4 letters."""
    return [tokens(key) for key in (row.get("name"), row.get("lane")) if isinstance(key, str) and len(squash(key)) >= MIN_NAME_CHARS]


def _size(words: set[str]) -> tuple[int, int]:
    """R-SUBJ-LONGEST: how much of a text a match names: its words, then their characters."""
    return len(words), sum(len(word) for word in words)


def _decide(found: list[tuple[tuple[int, int], Mapping[str, Any]]], candidates: list[Mapping[str, Any]]) -> Mapping[str, Any] | None:
    """R-SUBJ-LONGEST and R-SUBJ-AMBIGUOUS over one text's matches (``(size, row)``, at least one)."""
    top = max(size for size, _ in found)
    best = [row for size, row in found if size == top]
    if len(best) == 1:
        return best[0]
    projects = {row["project"] for row in best}
    if len(projects) > 1:
        return None
    project = projects.pop()
    return next((row for row in candidates if row.get("kind") == "main" and row["project"] == project), best[0])


def chat_subject(title: str, first_message: str, lanes: Iterable[Mapping[str, Any]]) -> dict[str, Any] | None:
    """``{"lane", "project", "name", "matched": "title" | "message"}`` for the lane the chat is about, else None.

    ``lanes`` are ``GET /api/lanes`` rows (``lane``, ``project``, ``name`` and ``kind`` are read)."""
    candidates = [row for row in lanes if row.get("kind") in CANDIDATE_KINDS and row.get("project")]
    for matched, text in (("title", title), ("message", first_message)):
        words = tokens(text)
        found = [(max(_size(key) for key in keys), row) for row in candidates if (keys := [key for key in _keys(row) if key <= words])]
        if found:  # R-SUBJ-TITLE-FIRST: this text decides, even when its matches tie
            row = _decide(found, candidates)
            return None if row is None else {"lane": row["lane"], "project": row["project"], "name": row.get("name"), "matched": matched}
    return None  # R-SUBJ-NONE
