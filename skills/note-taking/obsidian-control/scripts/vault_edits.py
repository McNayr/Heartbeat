"""Version-checked multi-edit helpers for a live Obsidian vault (Local REST API, via obsidian_api.py).

Import them from a per-task publish script (apply_<topic>.py) instead of re-implementing them:

    import os, re, sys
    sys.path.insert(0, os.path.expanduser("~/.hermes/skills/note-taking/obsidian-control/scripts"))
    from vault_edits import create, edit, replace_once, lane_insert, insert_subbullet, append_to_line, chain, spot_check

    ROSTER = re.compile(r"name1|name2", re.I)          # built from the git-ignored roster
    create("Team/New note.md",                         # If-None-Match; reads back and compares
           spot_check(draft, today, "Re-read at the source: ...; not re-checked: ..."), names=ROSTER)
    edit("Team/Team board.md",
         chain(replace_once(OLD_CARD, NEW_CARD), lane_insert("## This week", CARD)),
         needles=[NEW_CARD, CARD], gone=[OLD_CARD])
    edit("Standup/2026-11-09 Standup.md",
         chain(insert_subbullet("8. **Rider rules", "   - Hermes: ..."),
               insert_subbullet("16. **Letter", "17. **New topic.** ...")),   # a new item goes after the last item's block
         needles=[...])

Built in: create never overwrites. edit makes one fresh read, refuses the note open on screen, writes once with
If-Match, then checks every needle appears exactly once and every `gone` string is absent. scan() strips URLs and
mailto: links before the ID-number regex, because digits inside URLs are false positives. It refuses local file:///
links: they are dead on other devices, and their percent-encoded digits (%202026) also look like ID numbers. Every transform is
idempotent, so a rerun is safe. Nothing here prints the API key.
"""
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import obsidian_api as oa  # noqa: E402

ID_RE = re.compile(r"\b\d{6,}\b|\b\d{2}-\d{7}\b|\b\d{3}-\d{2}-\d{4}\b")
_VAULT = None


def vault():
    """The vault the helper resolves (export OBSIDIAN_VAULT_PATH when several vaults are open)."""
    global _VAULT
    if _VAULT is None:
        _VAULT = oa.Vault(oa.resolve_vault(None))
    return _VAULT


def get(path):
    """(text, version) from a fresh markdown read; the version is the plain ETag If-Match needs."""
    _, h, b = vault().request("GET", oa.vpath(path), headers={"Accept": "text/markdown"})
    return b.decode(), oa.bare(h.get("etag"))


def active():
    """Path of the note open on screen, or None."""
    try:
        r = vault().request("GET", "/active/", headers={"Accept": "application/vnd.olrapi.note+json"})
        return json.loads(r[2]).get("path")
    except oa.ApiError:
        return None


def scan(text, label, names=None, allow=None):
    """Fail on local file:/// links, on ID-like numbers (URLs stripped first) and, when `names` (a compiled regex) is
    given, on roster names. `allow` (a compiled regex) blanks named public document numbers before the ID check,
    e.g. re.compile(r"GAO-\\d{2}-\\d{6}") for a GAO report; keep it that narrow, never a bare digit pattern."""
    assert "file:///" not in text, (label, "local file:/// link: cite vault notes as [[Note]], repo files as docs/...")
    t = re.sub(r"https?://\S+|mailto:\S+", " ", text)
    if allow is not None:
        t = allow.sub(" ", t)
    bad = ID_RE.findall(t)
    assert not bad, (label, "ID-like numbers", bad[:3])
    if names is not None:
        hits = names.findall(text)
        assert not hits, (label, "names", hits[:3])


def create(path, text, names=None, allow=None):
    """New note only (If-None-Match). Prints and returns whether the note now matches `text`."""
    scan(text, path, names, allow)
    try:
        vault().request("PUT", oa.vpath(path), text, {"Content-Type": "text/markdown", "If-None-Match": "*"})
        status = "created"
    except oa.ApiError as e:
        status = f"NOT created ({e})"
    same = get(path)[0] == text
    print(status, "| identical:", same, "|", path)
    return same


def edit(path, transform, needles=(), gone=()):
    """Apply transform(text) -> text to a fresh read and write it with If-Match; skip the note open on screen."""
    if path == active():
        print("SKIP (open on screen):", path)
        return False
    s, ver = get(path)
    s2 = transform(s)
    if s2 != s:
        vault().request("PUT", oa.vpath(path), s2, {"Content-Type": "text/markdown", "If-Match": f'"{ver}"'})
    t = get(path)[0]
    ok = all(t.count(n) == 1 for n in needles) and all(g not in t for g in gone)
    print("verified:" if ok else "CHECK FAILED:", path)
    return ok


def replace_once(old, new):
    """Replace exactly one occurrence of `old`. A no-op when `new` is already there and every remaining `old` sits
    inside it: covers `old` gone, and an append written as replace_once(A, A + B), which would otherwise add B again
    on a rerun because A is still present."""
    def f(s):
        if new in s and s.count(old) == s.count(new) * new.count(old):
            return s
        assert s.count(old) == 1, ("expected exactly one", old[:70], s.count(old))
        return s.replace(old, new)
    return f


def lane_insert(lane, card):
    """Append a card after the last non-blank line of a Kanban lane, including the last card's indented lines.
    The lane ends at the next '## ' heading or the '%% kanban:settings' block, which must stay last."""
    def f(s):
        if card in s:
            return s
        L = s.split("\n")
        i = L.index(lane)
        j = next((k for k in range(i + 1, len(L)) if L[k].startswith(("## ", "%%"))), len(L))
        last = max([k for k in range(i + 1, j) if L[k].strip()] or [i])
        L.insert(last + 1, card)
        return "\n".join(L)
    return f


def insert_subbullet(item_prefix, text):
    """Put `text` after the block of the numbered agenda item that starts with `item_prefix` (the item line plus
    its indented sub-bullets). Indent sub-bullets to the item's text: 3 spaces under 'N. ', 4 under 'NN. '.
    Passing a new numbered item as `text` after the last item's prefix adds the next agenda item."""
    def f(s):
        if text in s:
            return s
        L = s.split("\n")
        idx = [k for k, line in enumerate(L) if line.startswith(item_prefix)]
        assert len(idx) == 1, (item_prefix, len(idx))
        j = idx[0]
        while j + 1 < len(L) and L[j + 1].startswith((" ", "\t")) and L[j + 1].strip():
            j += 1
        L.insert(j + 1, text)
        return "\n".join(L)
    return f


def spot_check(text, date, body):
    """Put '> [!success] Spot-checked by Hermes (DATE)' with `body` (what was re-verified, what was not) right after
    the draft's '> [!summary]' callout: publishing step 3 in references/team-board-and-standups.md. A no-op when the
    callout is already there."""
    head = f"> [!success] Spot-checked by Hermes ({date})"
    if head in text:
        return text
    L = text.split("\n")
    i = next((k for k, line in enumerate(L) if line.startswith("> [!summary]")), None)
    assert i is not None, "draft has no '> [!summary]' callout"
    j = i
    while j + 1 < len(L) and L[j + 1].startswith(">"):
        j += 1
    block = ["", head, "> " + body]
    if j + 1 < len(L) and L[j + 1].strip():
        block.append("")  # a following paragraph would otherwise continue the callout
    L[j + 1:j + 1] = block
    return "\n".join(L)


def append_to_line(prefix, addition):
    """Append `addition` to the end of the one line that starts with `prefix` (e.g. Home's '> **Drafts ready for the
    team:**' line). Lines like that grow as other lanes append links, so anchor on the line's start, never on what
    used to be its last item. A no-op when the line already ends with `addition`."""
    def f(s):
        L = s.split("\n")
        idx = [k for k, line in enumerate(L) if line.startswith(prefix)]
        assert len(idx) == 1, ("line prefix must match exactly once", prefix[:70], len(idx))
        if not L[idx[0]].endswith(addition):
            L[idx[0]] += addition
        return "\n".join(L)
    return f


def chain(*transforms):
    """Compose transforms: several inserts in one note become one read and one If-Match write. Each transform
    finds its anchor in the current text, so the order of inserts doesn't matter."""
    def f(s):
        for g in transforms:
            s = g(s)
        return s
    return f
