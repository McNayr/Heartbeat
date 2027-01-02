"""Lanes: each Heartbeat lane joined to its Herdr space, its hermes-bag checkpoint, its open kanban cards and its
open dispatch jobs (``GET /api/lanes``; ``docs/API_CONTRACT.md`` "Lanes").

* Every Heartbeat project has one **main** lane (``lane == slug``). A hermes-bag checkpoint
  (``<hermes-bag>/checkpoints/<lane>.md``) whose lane equals a slug, in any case, is that lane's checkpoint; one
  named ``<slug>-<topic>`` is a **side** lane of that project (longest slug wins); any other is **unattached**.
* Spaces come from ``herdr-app ls`` (the desktop app). When its window is not running the terminals live on in
  herdr-core, so spaces are rebuilt, without ids, from hc's terminal list (each terminal's ``<space> / <tab>``
  label) and names still match.
* Every terminal carries its agent's own status line (``activity``) and ``last_active_at`` from hc's terminal list
  (the Herdr source's rows), joined by address; null for a terminal hc does not list or when hc is down.
* A space goes to the lane whose names it matches best (``exact`` > ``prefix`` > ``tokens``); a tie matches
  nothing. Operator pins (``lanes.json``, written only by ``scripts/lanes.py pin``) are applied first.

The readers do the I/O and ``gather`` turns each failing source into ``available[<source>] = false`` plus an
``errors`` note, so the endpoint never 500s on a source. A kanban board that cannot be read is named there, and
the main lanes' cards are marked partial (``cards_partial``, ``boards_unread``); an absent board is not unreadable,
but when no board is listed and the board reader gives an ``error``, the note is that error and the cards are partial.
``build_lanes`` is a pure function of what they read,
which is how the tests feed it the real snapshots. Nothing here writes anywhere.
"""

from __future__ import annotations

import errno
import json
import logging
import re
import shutil
import subprocess
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping, NamedTuple

from . import util
from .sources.herdr import HerdrUnavailable
from .sources.hermes import log_error, masked

logger = logging.getLogger(__name__)

SOURCES = ("portfolio", "checkpoints", "herdr_app", "board", "dispatch")  # the payload's `available` keys
SOURCE_LABELS = {"herdr_app": "herdr-app"}  # errors notes read `herdr-app: <reason>`
CHECKPOINTS_DIR = "checkpoints"  # hermes_bag.checkpoint.DEFAULT_LANES_DIR, under the hermes-bag checkout
CHECKPOINT_HEADER_LINES = 8  # read_lane_entry looks for Created/Lane in these lines only
TERMINAL_STATES = frozenset({"idle", "working", "done", "blocked", "error"})  # herdr-app's `status` values
ROLLUP_ORDER = ("blocked", "error", "working", "idle", "done")  # a lane's state: the first present, else shell / none
PICK_ORDER = {"blocked": 0, "working": 1, "idle": 2, "done": 3, "error": 4}  # which agent resume shows (null last)
MATCH_NAMES = {3: "exact", 2: "prefix", 1: "tokens"}
PIN_SCORE = 4  # a pinned space outranks every name match when a lane's primary space is picked
CLOSED_CARD_STATUSES = frozenset({"done", "archived"})
CARD_FIELDS = ("id", "board", "title", "status", "assignee", "priority", "project_slug", "updated_at")
JOB_FIELDS = ("name", "runtime", "mode", "cwd", "project", "lane", "address", "started_at", "closed_at")
HERDR_APP_LS_TIMEOUT = 5.0  # it answers in ~4 ms; a hung window must not hold the request
HERDR_APP_ERROR_MAX = 200  # characters of herdr-app's own error line
ACTIVITY_MAX_CHARS = 200  # a terminal's `activity`: the Herdr source's (sources/herdr.py) cap, kept here too
HERDR_APP_FALLBACK = Path.home() / ".local" / "bin" / "herdr-app"
UNAVAILABLE_HINT = "the Herdr window is not running; open it and retry"
MIN_PREFIX_KEY = 3  # resolver step 3: a key needs this many letters/digits to be read as a prefix
MAX_SUGGESTIONS = 5
_NONE_ITEM = re.compile(r"none(?:[.;:!]|\s*$)", re.IGNORECASE)  # a blocker bullet that only says "None."


# --------------------------------------------------------------------------- names
def squash(text: str | None) -> str:
    """Lower-case letters and digits only: ``"roku tv's"``, ``"Roku TVs"`` and ``"roku-tvs"`` are all ``rokutvs``."""
    return re.sub(r"[^a-z0-9]", "", (text or "").lower())


def tokens(text: str | None) -> set[str]:
    """The lower-case letter/digit words of ``text``."""
    return set(re.findall(r"[a-z0-9]+", (text or "").lower()))


def match_score(space_name: str, key: str) -> int:
    """How well a space name matches a lane key: 3 exact, 2 prefix, 1 tokens, 0 not at all.

    Exact = equal squashes. Prefix = one squash starts with the other, which has at least 4 characters (so
    ``"ai"`` never claims ``ai-box``). Tokens = one word set contains the other and they share a word of at
    least 4 characters (``"hybrid bike"`` -> ``Hybrid E Bike``)."""
    a, b = squash(space_name), squash(key)
    if not a or not b:
        return 0
    if a == b:
        return 3
    short, long_ = sorted((a, b), key=len)
    if len(short) >= 4 and long_.startswith(short):
        return 2
    ta, tb = tokens(space_name), tokens(key)
    if (ta <= tb or tb <= ta) and any(len(t) >= 4 for t in ta & tb):
        return 1
    return 0


# --------------------------------------------------------------------------- checkpoints
def _first_paragraph_after(lines: list[str], heading: str) -> str:
    """hermes-bag's rule: the first non-empty line after ``heading``, stopping at the next ``## ``."""
    for index, line in enumerate(lines):
        if line.strip() == heading:
            for candidate in lines[index + 1 :]:
                text = candidate.strip()
                if text.startswith("## "):
                    break
                if text:
                    return text
            break
    return ""


def _blockers(lines: list[str]) -> list[str]:
    """Every ``- `` bullet under ``## Blockers``. hermes-bag writes ``None`` for an empty list; a bullet that
    only says None (``- None. Session paused …`` is a real one) is not a blocker either."""
    items: list[str] = []
    for index, line in enumerate(lines):
        if line.strip() != "## Blockers":
            continue
        for candidate in lines[index + 1 :]:
            text = candidate.strip()
            if text.startswith("## "):
                break
            if text.startswith("- "):
                item = text[2:].strip()
                if item and not _NONE_ITEM.match(item):
                    items.append(item)
        break
    return items


def _mtime_iso(path: Path) -> str:
    """hermes-bag's fallback ``created_at``: the file's mtime as UTC ISO with ``Z``, whole seconds."""
    return datetime.fromtimestamp(path.stat().st_mtime, timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def parse_checkpoint(path: Path) -> dict[str, Any]:
    """One checkpoint, parsed like ``hermes_bag.checkpoint.read_lane_entry`` plus ``blockers`` and ``superseded``.

    Raises ``OSError`` or ``UnicodeDecodeError`` for a file that cannot be read (hermes-bag reads strict UTF-8 too)."""
    lines = path.read_text(encoding="utf-8").splitlines()
    created = lane = ""
    for line in lines[:CHECKPOINT_HEADER_LINES]:
        if line.startswith("Created: `"):
            created = line[len("Created: `") :].rstrip("`")
        elif line.startswith("Lane: `"):
            lane = line[len("Lane: `") :].rstrip("`")
    active_task = _first_paragraph_after(lines, "## Active Task")
    return {
        "lane": lane or path.stem,
        "path": str(path),
        "created_at": created or _mtime_iso(path),
        "active_task": active_task,
        "next_step": _first_paragraph_after(lines, "## Next Step"),
        "blockers": _blockers(lines),
        "superseded": active_task.startswith("Superseded"),
    }


def read_checkpoints(directory: Path) -> tuple[list[dict[str, Any]], list[str]]:
    """Every ``*.md`` in ``directory`` (by name) plus an errors note per file that cannot be read.

    A missing directory raises ``FileNotFoundError``: hermes-bag is not where the settings say, so the whole
    source is unavailable (unlike one unreadable file, which only drops that lane)."""
    if not directory.is_dir():
        raise FileNotFoundError(errno.ENOENT, f"{directory.name} is not a directory")
    entries: list[dict[str, Any]] = []
    errors: list[str] = []
    for path in sorted(directory.glob("*.md")):
        try:
            entries.append(parse_checkpoint(path))
        except (OSError, UnicodeDecodeError) as exc:
            log_error(logger, f"checkpoints: skipped {masked(str(path))}", exc)
            errors.append(f"checkpoints: skipped {path.name}: {util.safe_reason(exc)}")
    return entries, errors


# --------------------------------------------------------------------------- pins
def read_pins(path: Path) -> tuple[dict[str, dict[str, Any]], list[str]]:
    """The operator's ``lane -> {space_id, space_name, pinned_at}`` pins from ``lanes.json`` (read-only here).

    A missing file means no pins. A malformed file means no pins and an errors note; a malformed entry is
    skipped with a note and the others still apply."""
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return {}, []
    except (OSError, UnicodeDecodeError) as exc:
        log_error(logger, f"pins: cannot read {masked(str(path))}", exc)
        return {}, [f"pins: cannot read {path.name}: {util.safe_reason(exc)}"]
    try:
        data = json.loads(text)
    except ValueError as exc:
        log_error(logger, f"pins: {masked(str(path))} is not valid JSON; no pins applied", exc)
        return {}, [f"pins: {path.name} is not valid JSON; no pins applied"]
    pins = data.get("pins") if isinstance(data, dict) else None
    if not isinstance(pins, dict):
        logger.warning('pins: %s has no "pins" object; no pins applied', masked(str(path)))
        return {}, [f'pins: {path.name} has no "pins" object; no pins applied']
    good = {
        key: value
        for key, value in pins.items()
        if isinstance(key, str) and key and isinstance(value, dict) and isinstance(value.get("space_id"), str) and value["space_id"]
    }
    for key in pins:
        if key not in good:
            logger.warning("pins: ignored the malformed pin for %r in %s", masked(str(key)), masked(str(path)))
    return good, [f"pins: ignored the malformed pin for {key!r} in {path.name}" for key in pins if key not in good]


# --------------------------------------------------------------------------- dispatch jobs
def read_dispatch_jobs(root: Path) -> tuple[list[dict[str, Any]], list[str]]:
    """Open orchestrator dispatch jobs (``<root>/<name>/meta.json`` without ``closed_at``), newest first.

    A missing ``root`` just means nothing was ever dispatched. A ``meta.json`` must name its own directory
    (``scripts/dispatch.py``'s rule); one that is not JSON is skipped with a note."""
    if not root.exists():
        return [], []
    jobs: list[dict[str, Any]] = []
    errors: list[str] = []
    for job in sorted(root.iterdir()):  # raises when root is not a readable directory
        meta_path = job / "meta.json"
        if not job.is_dir() or not meta_path.is_file():
            continue
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            log_error(logger, f"dispatch: skipped {masked(str(meta_path))}", exc)
            errors.append(f"dispatch: skipped {job.name}: {util.safe_reason(exc)}")
            continue
        if not isinstance(meta, dict) or meta.get("name") != job.name or meta.get("closed_at"):
            continue
        jobs.append({key: meta.get(key) for key in JOB_FIELDS})
    jobs.sort(key=lambda j: str(j.get("started_at") or ""), reverse=True)
    return jobs, errors


# --------------------------------------------------------------------------- Herdr spaces
class HerdrAppError(Exception):
    """``herdr-app ls`` gave no usable answer (the window is not running, a timeout, unexpected output)."""


def herdr_app_binary(configured: Path | str | None = None) -> str:
    """``HERDR_APP_BIN`` (``Settings.herdr_app_bin``), else ``herdr-app`` on ``$PATH``, else ``~/.local/bin/herdr-app``:
    the same rule as ``scripts/lanes.py``, so the backend lists the window the script acts on."""
    if configured:
        return str(configured)
    return shutil.which("herdr-app") or str(HERDR_APP_FALLBACK)


def herdr_app_ls_runner(binary: Path | str | None = None, timeout: float = HERDR_APP_LS_TIMEOUT) -> Callable[[], str]:
    """A callable that runs ``herdr-app ls`` (read-only: it lists the open window) and returns its stdout.

    The binary is resolved on every call, so installing herdr-app later needs no restart. Raises ``HerdrAppError``."""

    def run() -> str:
        exe = herdr_app_binary(binary)
        try:
            done = subprocess.run([exe, "ls"], capture_output=True, text=True, timeout=timeout, stdin=subprocess.DEVNULL, check=False)
        except subprocess.TimeoutExpired as exc:
            raise HerdrAppError(f"`herdr-app ls` did not answer within {timeout:g} s") from exc
        except OSError as exc:
            raise HerdrAppError(f"cannot run {Path(exe).name}: {util.safe_reason(exc)}") from exc
        if done.returncode != 0:
            # stderr only: stdout is the listing, with terminal names. Masked before the cut, which could split a secret.
            tail = done.stderr.strip().splitlines()
            said = util.truncate(masked(tail[-1]), HERDR_APP_ERROR_MAX) if tail else "no error output"
            raise HerdrAppError(f"`herdr-app ls` exited {done.returncode}: {said}")
        return done.stdout

    return run


def _terminal_row(address: str, tab: str, tab_id: str | None, app: Any, status: Any) -> dict[str, Any]:
    return {
        "address": address,
        "tab": tab,
        "tab_id": tab_id,
        "app": app if isinstance(app, str) and app else None,  # null = a plain shell; any name = an agent
        "state": status if status in TERMINAL_STATES else None,
        "name": None,
        "activity": None,  # these two: the Herdr source's, joined by address in build_lanes (see herdr_activity)
        "last_active_at": None,
    }


def parse_herdr_app_ls(text: str) -> list[dict[str, Any]]:
    """``herdr-app ls`` JSON -> ``[{id, name, tabs: [{id, name, terminals: [<lane terminal row>]}]}]`` in the app's
    order. Raises ``ValueError`` for output that is not such a listing."""
    data = json.loads(text)
    raw_spaces = data.get("spaces") if isinstance(data, dict) else None
    if not isinstance(raw_spaces, list):
        raise ValueError('no "spaces" list in the output')
    spaces: list[dict[str, Any]] = []
    for raw in raw_spaces:
        if not isinstance(raw, dict):
            continue
        tabs: list[dict[str, Any]] = []
        raw_tabs = raw.get("tabs")
        for tab in raw_tabs if isinstance(raw_tabs, list) else []:
            if not isinstance(tab, dict):
                continue
            tab_name, tab_id = str(tab.get("name") or ""), tab.get("id")
            raw_terms = tab.get("terminals")
            terminals = [
                {**_terminal_row(str(t["terminal"]), tab_name, tab_id, t.get("app"), t.get("status")), "name": t.get("name")}
                for t in (raw_terms if isinstance(raw_terms, list) else [])
                if isinstance(t, dict) and t.get("terminal")
            ]
            tabs.append({"id": tab_id, "name": tab_name, "terminals": terminals})
        spaces.append({"id": raw.get("id"), "name": str(raw.get("name") or ""), "tabs": tabs})
    return spaces


def spaces_from_hc_rows(rows: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    """Id-less spaces rebuilt from herdr-core terminal rows (``HerdrSource._hc_rows``), for when herdr-app is down.

    Each row's herdr-app label is split into ``workspace`` (the space) and ``tab``. Finished terminals (a closed
    space's leftovers) and terminals placed in no space are skipped; an agent is a row hc counts as one (its
    ``program`` names it); its state is hc's own OSC 7501 status."""
    spaces: dict[str, dict[str, Any]] = {}
    for row in rows:
        name = str(row.get("workspace") or "").strip()
        address = row.get("id")
        if not name or not address or row.get("lifecycle", "live") != "live":
            continue
        space = spaces.setdefault(name, {"id": None, "name": name, "tabs": []})
        tab_name = str(row.get("tab") or "").strip()
        tab = next((t for t in space["tabs"] if t["name"] == tab_name), None)
        if tab is None:
            tab = {"id": None, "name": tab_name, "terminals": []}
            space["tabs"].append(tab)
        app = (row.get("program") or "agent") if row.get("role") == "agent" else None
        tab["terminals"].append(_terminal_row(str(address), tab_name, None, app, row.get("status")))
    return list(spaces.values())


def herdr_activity(rows: Iterable[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """address -> ``{"activity", "last_active_at"}`` from the Herdr source's terminal rows (``HerdrSource._hc_rows``:
    the agent's own status line, here with its secrets masked, at most ``ACTIVITY_MAX_CHARS``, and when it last
    changed). The first row of an address wins (hc lists live terminals first); a value that is not a non-empty string
    is null."""
    out: dict[str, dict[str, Any]] = {}
    for row in rows:
        address = row.get("id") if isinstance(row, dict) else None
        if not isinstance(address, str) or not address or address in out:
            continue
        activity, last = row.get("activity"), row.get("last_active_at")
        out[address] = {
            # masked before the cut, which could split a secret
            "activity": (masked(activity.strip())[:ACTIVITY_MAX_CHARS] or None) if isinstance(activity, str) else None,
            "last_active_at": last if isinstance(last, str) and last else None,
        }
    return out


def _with_activity(spaces: list[dict[str, Any]], activity: Mapping[str, dict[str, Any]]) -> list[dict[str, Any]]:
    """The spaces with every terminal's ``activity`` / ``last_active_at`` joined by address (else null)."""
    blank = {"activity": None, "last_active_at": None}
    return [
        {**space, "tabs": [{**tab, "terminals": [{**t, **activity.get(t["address"], blank)} for t in tab["terminals"]]} for tab in space["tabs"]]}
        for space in spaces
    ]


# --------------------------------------------------------------------------- gathering the sources
def _hc_reason(exc: BaseException) -> str:
    """The Herdr source's own message says what failed (``hc socket not found``); its socket path is cut."""
    return util.without_paths(str(exc)) if isinstance(exc, HerdrUnavailable) else util.safe_reason(exc)


def _unread_boards(payload: Mapping[str, Any]) -> list[dict[str, str]]:
    """The boards the payload says it could not read (sources/hermes.py gives their entries a ``reason``)."""
    return [
        {"slug": str(b.get("slug") or ""), "name": str(b.get("name") or b.get("slug") or ""), "reason": str(b["reason"])}
        for b in payload.get("boards") or []
        if isinstance(b, dict) and "reason" in b
    ]


@dataclass
class LaneInputs:
    """Everything ``build_lanes`` joins, as the readers found it (see ``gather``)."""

    projects: list[dict[str, Any]] = field(default_factory=list)
    checkpoints: list[dict[str, Any]] = field(default_factory=list)
    spaces: list[dict[str, Any]] = field(default_factory=list)
    spaces_have_ids: bool = True  # False: rebuilt from hc (or no Herdr data at all), so pins bind by name
    pins: dict[str, dict[str, Any]] = field(default_factory=dict)
    tasks: list[dict[str, Any]] = field(default_factory=list)
    boards_unread: list[dict[str, str]] = field(default_factory=list)  # {slug, name, reason}
    cards_partial: bool = False  # True: `tasks` may be missing cards
    jobs: list[dict[str, Any]] = field(default_factory=list)
    activity: dict[str, dict[str, Any]] = field(default_factory=dict)  # address -> herdr_activity's fields
    available: dict[str, bool] = field(default_factory=lambda: dict.fromkeys(SOURCES, True))
    errors: list[str] = field(default_factory=list)

    def fail(self, source: str, reason: str) -> None:
        self.available[source] = False
        self.errors.append(f"{SOURCE_LABELS.get(source, source)}: {reason}")


def gather(
    *,
    portfolio: Callable[[], dict[str, Any]],
    board: Callable[[], dict[str, Any]],
    herdr_app_ls: Callable[[], str],
    hc_rows: Callable[[], list[dict[str, Any]]] | None,
    checkpoints_dir: Path,
    pins_file: Path,
    dispatch_dir: Path,
) -> LaneInputs:
    """Read every source once. Never raises for a source: a failure is ``available[...] = False`` plus a note.

    ``portfolio`` / ``board`` are the app's (cached) ``/api/portfolio`` and ``/api/board`` payloads;
    ``herdr_app_ls`` returns ``herdr-app ls`` output; ``hc_rows`` (herdr-core terminal rows) is read once: its
    agents' status lines join the terminals by address (``herdr_activity``), and it rebuilds the spaces when
    herdr-app fails. An hc failure is a note only then; otherwise it just leaves the status lines null."""
    inputs = LaneInputs()
    try:
        listing = portfolio()
        projects = [p for p in listing.get("projects") or [] if isinstance(p, dict) and isinstance(p.get("slug"), str) and p["slug"]]
        if projects:
            inputs.projects = projects
        else:
            inputs.fail("portfolio", "no Heartbeat projects (is the workspace readable?)")
        # what the source could not read, even with projects listed: parts of their rows are then unknown
        inputs.errors.extend(f"portfolio: {note}" for note in listing.get("errors") or [])
    except Exception as exc:  # noqa: BLE001 - one broken source must not break the join
        log_error(logger, "lanes: the portfolio source failed", exc)
        inputs.fail("portfolio", util.safe_reason(exc))

    try:
        inputs.checkpoints, notes = read_checkpoints(checkpoints_dir)
        inputs.errors.extend(notes)
    except Exception as exc:  # noqa: BLE001
        log_error(logger, "lanes: the checkpoints source failed", exc)
        inputs.fail("checkpoints", util.safe_reason(exc))

    hc: list[dict[str, Any]] | None = None
    hc_note: str | None = None
    if hc_rows is not None:
        try:
            hc = [row for row in hc_rows() if isinstance(row, dict)]
            inputs.activity = herdr_activity(hc)
        except Exception as hc_exc:  # noqa: BLE001
            log_error(logger, "lanes: hc could not be read", hc_exc, own_message=isinstance(hc_exc, HerdrUnavailable))
            hc_note = f"hc: {_hc_reason(hc_exc)}"

    try:
        inputs.spaces = parse_herdr_app_ls(herdr_app_ls())
    except Exception as exc:  # noqa: BLE001
        why = util.without_paths(str(exc)) if isinstance(exc, HerdrAppError) else f"unexpected `herdr-app ls` output: {util.safe_reason(exc)}"
        log_error(logger, "lanes: the herdr-app source failed", exc, own_message=isinstance(exc, HerdrAppError))
        inputs.fail("herdr_app", why)
        inputs.spaces_have_ids = False
        if hc is not None:
            try:
                inputs.spaces = spaces_from_hc_rows(hc)
            except Exception as hc_exc:  # noqa: BLE001
                log_error(logger, "lanes: spaces could not be rebuilt from hc", hc_exc,
                          own_message=isinstance(hc_exc, HerdrUnavailable))
                inputs.errors.append(f"hc: {_hc_reason(hc_exc)}")
        elif hc_note is not None:
            inputs.errors.append(hc_note)

    inputs.pins, notes = read_pins(pins_file)
    inputs.errors.extend(notes)

    try:
        payload = board()
        inputs.tasks = [t for t in payload.get("tasks") or [] if isinstance(t, dict)]
        inputs.boards_unread = _unread_boards(payload)
        inputs.cards_partial = bool(inputs.boards_unread)
        for b in inputs.boards_unread:  # the `named-boards` entry stands for a folder, not for one board
            what = "the named boards" if b["slug"] == "named-boards" else f"the {b['name']} board"
            inputs.errors.append(f"board: {what} could not be read: {b['reason']}")
        if payload.get("available") is False:
            absent = payload.get("boards") == []
            problem = payload.get("error") if absent else None
            if problem:  # no board is listed, yet something is there that cannot be read: the cards are unknown
                inputs.fail("board", masked(str(problem)))
                inputs.cards_partial = True
            else:
                inputs.fail("board", "no Hermes kanban board was found" if absent else "no Hermes kanban board is readable")
    except Exception as exc:  # noqa: BLE001
        log_error(logger, "lanes: the board source failed", exc)
        inputs.fail("board", util.safe_reason(exc))
        inputs.cards_partial = True

    try:
        inputs.jobs, notes = read_dispatch_jobs(dispatch_dir)
        inputs.errors.extend(notes)
    except Exception as exc:  # noqa: BLE001
        log_error(logger, "lanes: the dispatch source failed", exc)
        inputs.fail("dispatch", util.safe_reason(exc))
    return inputs


# --------------------------------------------------------------------------- the join
@dataclass
class _Lane:
    """A lane while it is being built (rendered by ``_render``)."""

    lane: str
    kind: str  # main | side | unattached
    project: dict[str, Any] | None
    checkpoint: dict[str, Any] | None = None
    claims: list[tuple[int, str, int]] = field(default_factory=list)  # (space index, match, score) it owns
    primary: int | None = None
    space: dict[str, Any] | None = None
    other_spaces: list[dict[str, Any]] = field(default_factory=list)
    terminals: list[dict[str, Any]] = field(default_factory=list)
    cards: list[dict[str, Any]] = field(default_factory=list)
    jobs: list[dict[str, Any]] = field(default_factory=list)

    @property
    def slug(self) -> str | None:
        return self.project["slug"] if self.project else None

    @property
    def name(self) -> str:
        return str(self.project.get("name") or self.project["slug"]) if self.project else self.lane


def _timestamp(value: Any) -> float:
    parsed = util.parse_iso(value)
    return parsed.timestamp() if parsed else float("-inf")


def _newest_first(lane: _Lane) -> tuple[float, str]:
    return (-_timestamp(lane.checkpoint["created_at"] if lane.checkpoint else None), lane.lane.casefold())


def _priority(project: dict[str, Any] | None) -> int | float | None:
    value = (project or {}).get("priority")
    return value if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def _lanes_from(projects: list[dict[str, Any]], checkpoints: list[dict[str, Any]]) -> tuple[dict[str, _Lane], list[_Lane], list[_Lane]]:
    """Main lanes (one per project, keyed by lower-case slug), side lanes and unattached lanes. Checkpoints are
    taken newest first, so when two files claim one lane the newest wins."""
    mains: dict[str, _Lane] = {}
    for project in projects:
        mains.setdefault(project["slug"].lower(), _Lane(lane=project["slug"], kind="main", project=project))
    by_length = sorted(mains, key=len, reverse=True)
    sides: dict[str, _Lane] = {}
    unattached: dict[str, _Lane] = {}
    for entry in sorted(checkpoints, key=lambda c: (_timestamp(c["created_at"]), c["lane"]), reverse=True):
        low = entry["lane"].lower()
        if low in mains:
            if mains[low].checkpoint is None:
                mains[low].checkpoint = entry
            continue
        owner = next((slug for slug in by_length if low.startswith(slug + "-")), None)
        bucket = sides if owner else unattached
        if low not in bucket:
            project = mains[owner].project if owner else None
            bucket[low] = _Lane(lane=entry["lane"], kind="side" if owner else "unattached", project=project, checkpoint=entry)
    return mains, list(sides.values()), list(unattached.values())


def _agent_count(space: dict[str, Any]) -> int:
    return sum(1 for tab in space["tabs"] for t in tab["terminals"] if t["app"])


def _apply_pins(
    pins: dict[str, dict[str, Any]], lanes_by_key: dict[str, _Lane], spaces: list[dict[str, Any]], have_ids: bool, errors: list[str]
) -> dict[int, tuple[_Lane, str, int]]:
    """Space index -> (lane, "pinned", score) for every pin that binds. The newest pin wins a contested space.
    Without space ids (herdr-app down) a pin binds the one space with its recorded name, silently or not at all."""
    owner: dict[int, tuple[_Lane, str, int]] = {}
    for key, pin in sorted(pins.items(), key=lambda kv: str(kv[1].get("pinned_at") or ""), reverse=True):
        lane = lanes_by_key.get(key.lower())
        label = pin.get("space_name") or pin["space_id"]
        if lane is None:
            errors.append(f"pins: {key} is not a lane (any more); its pin to space {label} is ignored")
            continue
        if have_ids:
            index = next((i for i, sp in enumerate(spaces) if sp["id"] == pin["space_id"]), None)
            if index is None:
                errors.append(f"pins: {key} is pinned to space {label} ({pin['space_id']}), which no longer exists; pin ignored")
                continue
        else:
            named = [i for i, sp in enumerate(spaces) if sp["name"] == pin.get("space_name")]
            if len(named) != 1:
                continue
            index = named[0]
        if index in owner:
            keeper = owner[index][0].lane
            errors.append(f"pins: {key} and {keeper} are both pinned to space {label}; {keeper} (the newer pin) keeps it")
            continue
        owner[index] = (lane, "pinned", PIN_SCORE)
    return owner


def _match_names(
    spaces: list[dict[str, Any]], candidates: list[tuple[_Lane, list[str]]], owner: dict[int, tuple[_Lane, str, int]]
) -> dict[int, list[str]]:
    """Give every unpinned space to its single best candidate (score >= 1); returns the unmatched ones as
    index -> tied candidates' lanes (``[]`` when nothing scored or the name squashes to nothing, like ``~``)."""
    unmatched: dict[int, list[str]] = {}
    for index, space in enumerate(spaces):
        if index in owner:
            continue
        if not squash(space["name"]):
            unmatched[index] = []
            continue
        best, winners = 0, []
        for lane, keys in candidates:
            score = max(match_score(space["name"], key) for key in keys)
            if score > best:
                best, winners = score, [lane]
            elif score == best and score > 0:
                winners.append(lane)
        if best == 0 or len(winners) > 1:
            unmatched[index] = [w.lane for w in winners] if best else []
        else:
            owner[index] = (winners[0], MATCH_NAMES[best], best)
    return unmatched


def _settle(lane: _Lane, spaces: list[dict[str, Any]]) -> None:
    """Primary space = pinned, else best score, else more agent terminals, else first in herdr-app order. The
    lane's terminals are those of all its spaces, primary first."""
    claims = sorted(lane.claims, key=lambda c: (-c[2], -_agent_count(spaces[c[0]]), c[0]))
    index, match, _ = claims[0]
    lane.primary = index
    lane.space = {"id": spaces[index]["id"], "name": spaces[index]["name"], "match": match, "tab": None}
    lane.other_spaces = [{"id": spaces[i]["id"], "name": spaces[i]["name"]} for i, _, _ in claims[1:]]
    lane.terminals = [dict(t) for i, _, _ in claims for tab in spaces[i]["tabs"] for t in tab["terminals"]]


def _borrow_space(side: _Lane, main: _Lane, spaces: list[dict[str, Any]], claimed_tabs: set[int]) -> None:
    """A side lane uses its project's primary space; a tab named after the side lane scopes it to that tab and
    takes the tab's terminals away from the main lane."""
    if main.primary is None or main.space is None:
        return
    space = spaces[main.primary]
    target = squash(side.lane)
    tab = next((t for t in space["tabs"] if id(t) not in claimed_tabs and squash(t["name"]) == target), None) if target else None
    side.space = {"id": space["id"], "name": space["name"], "match": main.space["match"], "tab": None}
    if tab is None:
        return
    claimed_tabs.add(id(tab))
    side.space["tab"] = {"id": tab["id"], "name": tab["name"]}
    side.terminals = [dict(t) for t in tab["terminals"]]
    scoped = {t["address"] for t in tab["terminals"]}
    main.terminals = [t for t in main.terminals if t["address"] not in scoped]


def rollup_state(terminals: list[dict[str, Any]]) -> str:
    """blocked > error > working > idle > done; then ``shell`` (terminals, but no agent reports a status) and
    ``none`` (no terminals)."""
    present = {t.get("state") for t in terminals}
    for state in ROLLUP_ORDER:
        if state in present:
            return state
    return "shell" if terminals else "none"


def pick_agent(agents: list[dict[str, Any]]) -> dict[str, Any]:
    """The agent terminal ``lanes.py resume`` shows: blocked, working, idle, done, error, then no status; ties go
    to Hermes, then to list order."""
    return min(
        enumerate(agents),
        key=lambda item: (PICK_ORDER.get(item[1].get("state") or "", len(PICK_ORDER)), item[1].get("app") != "hermes", item[0]),
    )[1]


def resume_message(row: Mapping[str, Any]) -> str:
    """The first message a new Hermes session gets: ``resume <project>`` (+ ``, lane <lane>`` for a side lane)."""
    if row.get("kind") == "side":
        return f"resume {row['project']}, lane {row['lane']}"
    return f"resume {row['project']}"


def resume_preview(row: Mapping[str, Any], *, herdr_app: bool = True, space_names: Mapping[str, str] | None = None) -> dict[str, Any]:
    """What ``scripts/lanes.py resume <lane>`` would do with this row (its decision order), as
    ``{action: show | open_tab | create_space | null, terminal, hint}``.

    ``herdr_app`` = ``herdr-app ls`` answered when the row was built: when it did not, nothing can be shown,
    opened or created, so the action is null with the unavailable hint (the agent is still named in
    ``terminal``). ``space_names`` maps a terminal address to its space's name, for lanes with several spaces."""
    agents = [t for t in row.get("terminals") or [] if t.get("app")]
    if agents:
        agent = pick_agent(agents)
        if not herdr_app:
            return {"action": None, "terminal": agent["address"], "hint": UNAVAILABLE_HINT}
        space = (space_names or {}).get(agent["address"]) or (row.get("space") or {}).get("name") or "its space"
        where = f"{space} / {agent['tab']}" if agent.get("tab") else space
        doing = f"is {agent['state']}" if agent.get("state") else "is"
        return {"action": "show", "terminal": agent["address"], "hint": f"{str(agent['app']).capitalize()} {doing} in {where} ({agent['address']})"}
    if not row.get("project") or not row.get("home"):
        return {"action": None, "terminal": None, "hint": f"{row['lane']} is not a Heartbeat project with a home folder: open it yourself"}
    space = row.get("space")
    if space and space.get("id"):
        return {"action": "open_tab", "terminal": None, "hint": f"Opens tab {row['lane']} in {space['name']} with Hermes: {resume_message(row)}"}
    if space is None and herdr_app:
        return {"action": "create_space", "terminal": None, "hint": f"Creates space {row['name']} (tab {row['lane']}) with Hermes: {resume_message(row)}"}
    return {"action": None, "terminal": None, "hint": UNAVAILABLE_HINT}


def _checkpoint_view(entry: dict[str, Any] | None, now: datetime) -> dict[str, Any] | None:
    if entry is None:
        return None
    created = util.parse_iso(entry["created_at"])
    age = round(max(0.0, (now - created).total_seconds()) / 3600, 1) if created else None
    return {
        "path": entry["path"],
        "created_at": entry["created_at"],
        "age_hours": age,
        "active_task": entry["active_task"],
        "next_step": entry["next_step"],
        "blockers": list(entry["blockers"]),
    }


def _render(
    lane: _Lane, now: datetime, herdr_app: bool, space_names: Mapping[str, str], cards_partial: bool, boards_unread: list[dict[str, str]]
) -> dict[str, Any]:
    project = lane.project or {}
    partial = cards_partial and lane.kind == "main"  # only main lanes carry cards
    row: dict[str, Any] = {
        "lane": lane.lane,
        "project": lane.slug,
        "name": lane.name,
        "kind": lane.kind,
        "priority": _priority(lane.project),
        "status": project.get("status"),
        "home": project.get("home") or None,
        "superseded": bool(lane.checkpoint and lane.checkpoint["superseded"]),
        "quiet": lane.kind == "main" and lane.space is None and lane.checkpoint is None and not lane.cards and not lane.jobs and not partial,
        "space": lane.space,
        "other_spaces": lane.other_spaces,
        "terminals": lane.terminals,
        "state": rollup_state(lane.terminals),
        "checkpoint": _checkpoint_view(lane.checkpoint, now),
        "cards": lane.cards,
        "cards_partial": partial,
        "boards_unread": [dict(b) for b in boards_unread] if partial else [],
        "jobs": lane.jobs,
    }
    row["resume"] = resume_preview(row, herdr_app=herdr_app, space_names=space_names)
    return row


def build_lanes(inputs: LaneInputs, *, now: datetime | None = None) -> dict[str, Any]:
    """The ``GET /api/lanes`` payload: lanes in order (main lanes by priority, each followed by its side lanes,
    newest checkpoint first; then unattached lanes, newest first) and the spaces no lane owns."""
    now = now or datetime.now(timezone.utc)
    errors = list(inputs.errors)
    spaces = _with_activity(inputs.spaces, inputs.activity)
    mains, sides, unattached = _lanes_from(inputs.projects, inputs.checkpoints)
    everyone = [*mains.values(), *sides, *unattached]
    lanes_by_key: dict[str, _Lane] = {}
    for lane in everyone:
        lanes_by_key.setdefault(lane.lane.lower(), lane)

    # spaces: pins first, then names (projects by slug and name, unattached lanes by their lane)
    owner = _apply_pins(inputs.pins, lanes_by_key, spaces, inputs.spaces_have_ids, errors)
    candidates = [(m, [m.lane, m.name]) for m in mains.values()] + [(u, [u.lane]) for u in unattached]
    unmatched = _match_names(spaces, candidates, owner)
    for index, (lane, match, score) in sorted(owner.items()):
        lane.claims.append((index, match, score))
    for lane in everyone:
        if lane.claims:
            _settle(lane, spaces)
    claimed_tabs: set[int] = set()
    for side in sides:
        if not side.claims and side.slug:
            _borrow_space(side, mains[side.slug.lower()], spaces, claimed_tabs)

    # open cards -> the project's main lane; open jobs -> their lane, else the project's main lane
    for task in inputs.tasks:
        slug = task.get("project_slug")
        if isinstance(slug, str) and slug.lower() in mains and task.get("status") not in CLOSED_CARD_STATUSES:
            mains[slug.lower()].cards.append({**{key: task.get(key) for key in CARD_FIELDS}, "title": masked(task.get("title"))})
    for job in inputs.jobs:
        target = lanes_by_key.get(str(job.get("lane") or "").lower()) if job.get("lane") else None
        if target is None and job.get("project"):
            target = mains.get(str(job["project"]).lower())
        if target is not None:
            target.jobs.append(job)

    side_lanes: dict[str, list[_Lane]] = {}
    for side in sorted(sides, key=_newest_first):
        side_lanes.setdefault(str(side.slug).lower(), []).append(side)
    ordered: list[_Lane] = []
    for main in sorted(mains.values(), key=lambda m: (_priority(m.project) is None, _priority(m.project) or 0, m.name.casefold())):
        ordered.append(main)
        ordered.extend(side_lanes.get(main.lane.lower(), []))
    ordered.extend(sorted(unattached, key=_newest_first))

    herdr_app = bool(inputs.available.get("herdr_app"))
    space_names = {t["address"]: sp["name"] for sp in spaces for tab in sp["tabs"] for t in tab["terminals"]}
    return {
        "generated_at": util.now_iso(),
        "available": dict(inputs.available),
        "errors": errors,
        "lanes": [_render(lane, now, herdr_app, space_names, inputs.cards_partial, inputs.boards_unread) for lane in ordered],
        "spaces_unmatched": [
            {"id": spaces[i]["id"], "name": spaces[i]["name"], "terminals": [dict(t) for tab in spaces[i]["tabs"] for t in tab["terminals"]],
             "candidates": tied}
            for i, tied in sorted(unmatched.items())
        ],
    }


# --------------------------------------------------------------------------- the key resolver
class Resolution(NamedTuple):
    row: dict[str, Any] | None
    reason: str | None  # None (found), "not_found" or "ambiguous"
    candidates: list[str]


def _common_prefix(a: str, b: str) -> int:
    n = 0
    for x, y in zip(a, b):
        if x != y:
            break
        n += 1
    return n


def _names(row: Mapping[str, Any]) -> list[str]:
    return [row["lane"], row.get("project") or "", row.get("name") or "", (row.get("space") or {}).get("name") or ""]


def suggest_lanes(rows: list[dict[str, Any]], key: str, limit: int = MAX_SUGGESTIONS) -> list[str]:
    """Up to ``limit`` lanes that look like ``key``: shared words, a common prefix of 2+ characters, or the key
    inside a name, best first (then API order). For a 404's ``candidates``."""
    sk, tk = squash(key), tokens(key)
    scored: list[tuple[int, int, str]] = []
    for position, row in enumerate(rows):
        names = _names(row)
        prefix = max(_common_prefix(sk, squash(n)) for n in names)
        shared = max(len(tk & tokens(n)) for n in names)
        inside = len(sk) >= MIN_PREFIX_KEY and any(sk in squash(n) for n in names)
        score = 4 * shared + prefix + (3 if inside else 0)
        if shared or prefix >= 2 or inside:
            scored.append((-score, position, row["lane"]))
    return [lane for _, _, lane in sorted(scored)[:limit]]


def _decide(hits: list[dict[str, Any]]) -> Resolution | None:
    unique: list[dict[str, Any]] = []
    for row in hits:
        if not any(row is seen for seen in unique):
            unique.append(row)
    if len(unique) == 1:
        return Resolution(unique[0], None, [])
    if len(unique) > 1:
        return Resolution(None, "ambiguous", [row["lane"] for row in unique])
    return None


def resolve_lane(rows: list[dict[str, Any]], key: str) -> Resolution:
    """``key`` (a lane, a project slug or name, or a space name) -> one lane row, or why not.

    1. a lane equal to ``key``; 2. equal squashes: a lane's ``lane``, a main lane's project slug or name (so the
    project wins over its side lanes), or the primary space name of a main/unattached lane; 3. a lane whose
    ``lane``, project slug or name squash starts with ``key``'s (3+ characters), where a main lane also hides
    its own side lanes (``hermes`` -> hermes-bag, not its LANDING notes). A tie at the deciding step is
    ambiguous; no hit is not found, with up to 5 look-alikes."""
    exact = _decide([row for row in rows if row["lane"] == key])
    if exact:
        return exact
    sk = squash(key)
    if sk:
        hits = []
        for row in rows:
            main = row.get("kind") == "main"
            owns_space = row.get("kind") in ("main", "unattached") and row.get("space")
            if (
                squash(row["lane"]) == sk
                or (main and sk in (squash(row.get("project")), squash(row.get("name"))))
                or (owns_space and squash(row["space"]["name"]) == sk)
            ):
                hits.append(row)
        found = _decide(hits)
        if found:
            return found
    if len(sk) >= MIN_PREFIX_KEY:
        hits = [
            row
            for row in rows
            if squash(row["lane"]).startswith(sk)
            or (row.get("kind") == "main" and (squash(row.get("project")).startswith(sk) or squash(row.get("name")).startswith(sk)))
        ]
        mains_hit = {row.get("project") for row in hits if row.get("kind") == "main"}
        found = _decide([row for row in hits if not (row.get("kind") == "side" and row.get("project") in mains_hit)])
        if found:
            return found
    return Resolution(None, "not_found", suggest_lanes(rows, key))
