#!/usr/bin/env python3
"""The company's personnel office: the one script that changes the staff of the operator's company.

The operator is the CEO. His agents work as named staff in seats of an org chart (`init` starts one from the
example). The Heartbeat Console's Office view reads the files below; every change goes through this script,
the way approvals go through approve.py. Only the CEO fires: the Office view's Fire button runs `fire`, and
the orchestrator runs it only on his word.

  company.py init [--name NAME] [--from FILE] [--json]    start a company from the example roster
  company.py rename --name NAME [--json]                  give the company a new name
  company.py later [--json]                               no company yet, and do not ask at startup again
  company.py found [--json]                               the Office's button only: the founding row (see below)
  company.py roster [--json]                              rooms, staff, vacancies and former staff
  company.py check [--json]                               validate org.json against the agent catalog
  company.py build [--json]                               (re)write staff/<slug>.md for everyone on staff
  company.py persona <slug>                               the persona text dispatch.py puts before a job
  company.py pause <slug> [--note TEXT] [--json]          no new jobs until resumed
  company.py resume <slug> [--json]
  company.py fire <slug> --reason TEXT [--stop-live] [--to SLUG] [--json]
  company.py hire <seat> --name NAME [--agent FILE] [--json]
  company.py reviewer <job> [--json]                      who reviews this job (their lead, by the org chart)
  company.py review <job> accept|rework|override --by WHO [--note TEXT] [--commit ID] [--escalate REASON] [--json]
                                                       records the branch and commit the job's folder is on
  company.py scorecard [<slug>] [--json]

Firing (the plan's protocol): the person is paused, which is saved with its own `paused` row before their jobs are
looked up; their running jobs finish (their reports stay in the job folders) unless --stop-live closes them through
dispatch.py; their persona file moves to alumni/ so they can be hired again; the seat stays, vacant, with candidates
from the bench; the ledger records why. Nothing is deleted. A fire that is cut off leaves them paused: run it again.

The review chain: a finished job's reviewer is the holder of the seat the person reports to (a vacant seat passes
it up); with nobody above, it is the Chief of Staff (Avery); the Chief of Staff's own job goes to the CEO. `review`
is accepted only from that reviewer, the Chief of Staff or the CEO (--by ceo, which the Console's Office buttons
pass), and never from the person whose job it is. Each ledger row records `by` and the job's `stage` after it:
  awaiting_avery  a lead accepted; the Chief of Staff's accept closes it
  sent_back      rework, or a lead's override (the Chief of Staff's override and the CEO's close it)
  escalated      --escalate REASON, for hard gates (remote or production, money, accounts, deleting data, the
                 default Hermes profile, sudo or system); only the CEO's verdict moves it on
  closed         the Chief of Staff's accept or override, the CEO's override, or the CEO's accept on a job that is
                 escalated or that he reviews
The CEO's accept on any other job is recorded without a `stage` and leaves the job where it was; his rework sends it
back, also on an escalated job. Before a verdict that places it, the stage is awaiting_lead (awaiting_avery when the
reviewer is the Chief of Staff). Rows written before stages existed read as closed, except reworks, which read as
sent_back, and the CEO's accepts, which do not place a job; rows from before --by read as `unknown`
(`review_author`).
`--by` is recorded as given: it is not a login.
`review` records nothing over a damaged, missing or empty ledger, for anyone. Damage is a line that cannot be read, or
a verdict row whose `stage` is none of the above; the refusal names the line and says how to repair it. `pause`,
`resume`, `rename`, `hire` and `fire` change nothing over a ledger that is missing, empty or cannot be opened, since
their own row would make a lost ledger look whole. `init` writes a first `founded` row, so a ledger with no rows was
lost, or the company is older than that row. One of those five commands writes the row itself, marked `auto`, when
the Console runs it (HEARTBEAT_RECORD_AUTO=1: another caller may be looking in another job folder) and nothing can
have been lost: no staff job folder, no former staff, nobody paused, and all of that readable (`never_recorded`).
Otherwise only the CEO knows which it was: he answers the question on the Office page, and its button runs `found`,
which writes the row once and is refused without the same mark. The refusals send a caller to that page and name
neither. The mark stops mistakes, not intent: every caller here is one Unix user. Rows removed from the end are not
noticed.
A last line with no line ending is not damage: the next row starts on a line of its own.

What the roster was: every row from a command that saves org.json (`paused`, `resumed`, `renamed`, `hired`, `fired`,
`founded` from `init`, `reopened`) ends with `org_before`, the sha256 of the org.json bytes the command loaded (null:
there was no file), and `org_after`, the sha256 of the bytes it wrote. `review`, `found` and the automatic `founded`
row save no roster and carry neither. The row is written straight after org.json and before the persona files, and
those commands change nothing over a ledger that cannot be written. `init` where org.json is missing but the ledger
has rows keeps them and adds `reopened`.

Naming: a company's name is 1 to 60 characters (spaces squeezed), without control characters. `init` refuses
when a company already exists. `rename` writes the new name (the default motto "Loyal to <name> and its CEO."
follows it), rewrites everyone's persona file, and records `renamed` with the old and new names. `later` leaves
a small marker (company/.name-later) so the startup check (Heartbeat's preflight.sh) stops asking; the Console's
Office keeps offering the form, and `init` removes the marker. "Configured" still means company/org.json exists.

Files, in the company folder ($HEARTBEAT_COMPANY_DIR, else $HEARTBEAT_WORKSPACE/company, else the
Heartbeat workspace's company/):
  org.json          rooms, seats and who holds each seat; alumni (former staff, with the reason)
  staff/<slug>.md   persona files: a preamble naming the person, title, manager and loyalty, then the
                    catalog agent file's body (the catalog file itself never changes)
  alumni/<slug>.md  retired persona files
  ledger.jsonl      append-only events: founded, reopened, hired, fired, paused, resumed, reviewed (with `by`), renamed
  .name-later       `later` was said: the startup check does not ask for a name (no company yet)
Personas come from the agent catalog ($HEARTBEAT_AGENT_CATALOG, else ~/.claude/agents). Staff jobs are
dispatch.py jobs started with --as <slug> ($HEARTBEAT_DISPATCH_DIR, else ~/.hermes/cache/dispatch).

Exit codes: 0 done, 1 error, 2 usage, 3 unknown person, seat or job, 4 conflict (already so, or taken).
With --json the last line of stdout is one JSON object: {ok, action, slug, message, error, reason, ...}.
"""

from __future__ import annotations

import argparse
import contextlib
import contextvars
import fcntl
import hashlib
import importlib.util
import io
import json
import os
import re
import stat
import statistics
import subprocess
import sys
import unicodedata
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Iterator, NoReturn

DEFAULT_WORKSPACE = Path(os.environ.get("HEARTBEAT_HOME") or Path(__file__).resolve().parents[2])  # the kit root holds console/

EXIT_OK, EXIT_ERROR, EXIT_USAGE, EXIT_UNKNOWN, EXIT_CONFLICT = 0, 1, 2, 3, 4
REASONS = {EXIT_ERROR: "error", EXIT_USAGE: "usage", EXIT_UNKNOWN: "unknown", EXIT_CONFLICT: "conflict"}
TIERS = ("board", "management", "middle", "employee")
ROOM_KINDS = ("office", "boardroom", "department", "breakroom")
VERDICTS = ("accept", "rework", "override")
CEO = "ceo"  # --by ceo: the operator (the Console's buttons pass it)
CHIEF_SEAT, CHIEF_PROFILE = "chief-of-staff", "orchestrator"
AWAITING_LEAD, AWAITING_AVERY, SENT_BACK, ESCALATED, CLOSED = "awaiting_lead", "awaiting_avery", "sent_back", "escalated", "closed"
STAGES = (AWAITING_LEAD, AWAITING_AVERY, SENT_BACK, ESCALATED, CLOSED)
UNKNOWN_BY = "unknown"  # the author of a verdict recorded before --by existed
SLUG_RE = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,46}[a-z0-9])?$")
JOB_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,31}$")
MAX_REASON = 500
MAX_NAME = 60
RECORD_AUTO = "HEARTBEAT_RECORD_AUTO"  # "1": the Console runs this script (office.py `_run`)
# where a refusal sends a caller: the Office page's question, which only the CEO can answer
ASK_ON_OFFICE_PAGE = ('Open the Office page in the Console and answer the question at the top: '
                      '"Has your company recorded anything before?"')
LATER_MARKER = ".name-later"  # in the company folder: "not now" to naming the business (no org.json yet)
# the 30-seat starter company `init` copies: names and seats, no one's projects (docs/reference/company)
EXAMPLE = Path(__file__).resolve().parents[1] / "docs" / "reference" / "company" / "org.example.json"
# the kit ships the agent catalog beside console/: <kit>/agents/claude-code (absent in a plain Console checkout)
BUNDLED_CATALOG = Path(__file__).resolve().parents[2] / "agents" / "claude-code"
# words too common in catalog file names to say two personas do the same job
GENERIC_WORDS = {"engineer", "developer", "expert", "specialist", "pro", "manager", "lead", "analyst", "agent",
                 "architect", "auditor", "reviewer", "tester", "writer", "designer", "orchestrator"}


class Problem(Exception):
    """Ends a command with an exit code and a plain message; ``fields`` go into the --json answer."""

    def __init__(self, code: int, message: str, **fields: Any) -> None:
        super().__init__(message)
        self.code, self.message, self.fields = code, message, fields


# --------------------------------------------------------------------------- reading a job folder

def _load_trust() -> Any:
    """scripts/trust.py beside this one, for its reader that never waits."""
    spec = importlib.util.spec_from_file_location("company_trust", Path(__file__).resolve().with_name("trust.py"))
    assert spec is not None and spec.loader is not None, "trust.py"
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


trust = _load_trust()


_ONE_READ: contextvars.ContextVar[dict[tuple[str, str], Any] | None] = contextvars.ContextVar("one_read", default=None)


@contextlib.contextmanager
def one_read() -> Iterator[None]:
    """Inside it, a job folder's file and the ledger are read from disk once, and later reads get the same content. For
    one request of a page that only reads: a command that changes the company must not run in it. A read that failed is
    not kept. Nested uses share the outer one."""
    if _ONE_READ.get() is not None:
        yield
        return
    token = _ONE_READ.set({})
    try:
        yield
    finally:
        _ONE_READ.reset(token)


def _kept(kind: str, path: Path, read: Callable[[], Any]) -> Any:
    kept = _ONE_READ.get()
    if kept is None:
        return read()
    key = (kind, str(path))
    if key not in kept:
        kept[key] = read()
    return kept[key]


def read_text(path: Path) -> str:
    """A job folder's file, without waiting: opening a named pipe the usual way hangs until somebody writes to it.
    FileNotFoundError only when nothing is there; another OSError when something is and it cannot be read."""
    try:
        return _kept("text", path, lambda: trust._read_text(path))
    except FileNotFoundError:  # trust's answer for a pipe, or a file that may not be opened, too
        path.stat()
        raise OSError("not a regular file, or it cannot be read") from None


def ledger_bytes(path: Path) -> bytes:
    """The ledger's bytes, for a reader (`one_read`); OSError as `Path.read_bytes` raises it."""
    return _kept("bytes", path, path.read_bytes)


# --------------------------------------------------------------------------- places

def company_dir() -> Path:
    if os.environ.get("HEARTBEAT_COMPANY_DIR"):
        return Path(os.environ["HEARTBEAT_COMPANY_DIR"]).expanduser()
    workspace = os.environ.get("HEARTBEAT_WORKSPACE")
    return (Path(workspace).expanduser() if workspace else DEFAULT_WORKSPACE) / "company"


def catalog_dir() -> Path:
    return Path(os.environ.get("HEARTBEAT_AGENT_CATALOG") or Path.home() / ".claude" / "agents").expanduser()


def catalog_dirs() -> list[Path]:
    """Where a persona file is looked up: $HEARTBEAT_AGENT_CATALOG alone when set; else ~/.claude/agents, then the
    catalog the kit ships beside console/ (agents/claude-code), so the Office starts before the catalogs are installed."""
    if os.environ.get("HEARTBEAT_AGENT_CATALOG"):
        return [catalog_dir()]
    return [catalog_dir(), *([BUNDLED_CATALOG] if BUNDLED_CATALOG.is_dir() else [])]


def dispatch_dir() -> Path:
    return Path(os.environ.get("HEARTBEAT_DISPATCH_DIR") or Path.home() / ".hermes" / "cache" / "dispatch").expanduser()


def dispatch_script() -> Path:
    return Path(os.environ.get("HEARTBEAT_DISPATCH_SCRIPT") or Path(__file__).resolve().with_name("dispatch.py"))


def now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def parse_iso(text: Any) -> float | None:
    if not isinstance(text, str) or not text:
        return None
    try:
        return datetime.fromisoformat(text).timestamp()
    except ValueError:
        return None


def slugify(name: str) -> str:
    folded = unicodedata.normalize("NFKD", name)
    plain = "".join(ch for ch in folded if not unicodedata.combining(ch)).lower()
    return re.sub(r"[^a-z0-9]+", "-", plain).strip("-")[:48].strip("-")


# --------------------------------------------------------------------------- the roster

def _org_bytes(path: Path) -> bytes | None:
    """org.json as it is on disk, or None when there is none."""
    try:
        return path.read_bytes()
    except FileNotFoundError:
        return None
    except OSError as exc:
        raise Problem(EXIT_ERROR, f"cannot read {path}: {exc}") from exc


def _parse_org(data: bytes, path: Path) -> dict[str, Any]:
    """The roster in org.json's bytes; ``path`` is only named in a refusal."""
    try:
        org = json.loads(data.decode("utf-8"))  # decoded here: json.loads on bytes would take other encodings too
    except (ValueError, RecursionError) as exc:  # RecursionError: nested too deep
        raise Problem(EXIT_ERROR, f"cannot read {path}: {exc}") from exc
    if not isinstance(org, dict) or not isinstance(org.get("seats"), list):
        raise Problem(EXIT_ERROR, f"{path} has no seats list")
    org.setdefault("rooms", [])
    org.setdefault("alumni", [])
    org.setdefault("rules", {})
    return org


def load_org(cdir: Path | None = None) -> dict[str, Any] | None:
    path = (cdir or company_dir()) / "org.json"
    data = _org_bytes(path)
    return None if data is None else _parse_org(data, path)


def _no_company(cdir: Path) -> Problem:
    return Problem(EXIT_ERROR, f"no company yet: {cdir / 'org.json'} is missing")


def require_org(cdir: Path | None = None) -> dict[str, Any]:
    org = load_org(cdir)
    if org is None:
        raise _no_company(cdir or company_dir())
    return org


def org_to_change(cdir: Path) -> tuple[dict[str, Any], str]:
    """The roster for a command about to change it, and the sha256 of the very bytes it was read from (`org_before`).
    Hashed at the load, not at the save: an edit made and undone in between would look clean, yet be in what is saved."""
    path = cdir / "org.json"
    data = _org_bytes(path)
    if data is None:
        raise _no_company(cdir)
    return _parse_org(data, path), hashlib.sha256(data).hexdigest()


def save_org(org: dict[str, Any], cdir: Path) -> str:
    """Write org.json and return the sha256 of what was written (`org_after`)."""
    path = cdir / "org.json"
    tmp = path.with_suffix(".json.tmp")
    data = (json.dumps(org, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
    tmp.write_bytes(data)
    os.replace(tmp, path)
    return hashlib.sha256(data).hexdigest()


@contextlib.contextmanager
def locked(cdir: Path) -> Iterator[None]:
    """One change at a time: the Console's buttons and the orchestrator may act at once."""
    cdir.mkdir(parents=True, exist_ok=True)
    with open(cdir / ".lock", "a", encoding="utf-8") as fh:
        fcntl.flock(fh, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(fh, fcntl.LOCK_UN)


def seats_by_id(org: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {s["id"]: s for s in org["seats"] if isinstance(s, dict) and s.get("id")}


def rooms_by_id(org: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {r["id"]: r for r in org["rooms"] if isinstance(r, dict) and r.get("id")}


def find_staff(org: dict[str, Any], slug: str) -> dict[str, Any] | None:
    """The seat ``slug`` holds, or None."""
    for seat in org["seats"]:
        holder = seat.get("holder")
        if isinstance(holder, dict) and holder.get("slug") == slug:
            return seat
    return None


def manager_label(org: dict[str, Any], seat: dict[str, Any]) -> str:
    if seat.get("tier") == "board":
        return "Advises the CEO"
    boss = seats_by_id(org).get(seat.get("reports_to") or "")
    if boss is None:
        return "CEO"
    holder = boss.get("holder")
    return f"{holder['name']}, {boss['title']}" if holder else f"{boss['title']} (vacant)"


def company_name(org: dict[str, Any]) -> str:
    return str((org.get("company") or {}).get("name") or "the company")


def business_name(raw: str | None) -> str:
    """A company's name as given: spaces squeezed, 1 to MAX_NAME characters, no control characters; else usage."""
    text = raw or ""
    name = " ".join(text.split())
    if not name or len(name) > MAX_NAME or any(unicodedata.category(ch) == "Cc" for ch in text):
        raise Problem(EXIT_USAGE, f"a business name is 1 to {MAX_NAME} characters, without line breaks or control characters")
    return name


def default_motto(name: str) -> str:
    return f"Loyal to {name} and its CEO."


# --------------------------------------------------------------------------- personas

def read_catalog(agent: str) -> tuple[dict[str, str], str] | None:
    """(frontmatter, body) of a catalog agent file, or None when the catalog lacks it."""
    if not agent or "/" in agent or agent.startswith("."):
        return None
    text = None
    for folder in catalog_dirs():
        try:
            text = (folder / f"{agent}.md").read_text(encoding="utf-8")
            break
        except OSError:
            continue
    if text is None:
        return None
    meta: dict[str, str] = {}
    body = text
    if text.startswith("---\n"):
        head, sep, rest = text[4:].partition("\n---\n")
        if sep:
            body = rest
            for line in head.splitlines():
                key, colon, value = line.partition(":")
                if colon and key.strip() and not line.startswith((" ", "\t")):
                    meta[key.strip()] = value.strip().strip('"')
    return meta, body.strip("\n")


def preamble(org: dict[str, Any], seat: dict[str, Any]) -> str:
    holder = seat["holder"]
    corp = company_name(org)
    room = rooms_by_id(org).get(seat.get("room") or "", {})
    where = f", in the {room['name']} department" if room.get("kind") == "department" else ""
    if seat.get("tier") == "board":
        where = ", on the Board of Directors"
    boss = manager_label(org, seat)
    reports = {"CEO": "You report to the CEO.", "Advises the CEO": "You advise the CEO."}.get(boss, f"You report to {boss}.")
    return (
        f"You are {holder['name']}, {seat['title']} at {corp}{where}. {reports} The CEO is the operator; the "
        f"Chief of Staff passes on his directives.\n"
        f"You are loyal to {corp} and its CEO. Do the job you are given, report plainly what you did and what you "
        f"could not do, and never claim work you did not check. Stop and ask before anything that deletes data, "
        f"spends money, touches accounts, passwords or production systems, or reaches outside the job's project."
    )


def persona_text(org: dict[str, Any] | None, slug: str) -> str:
    """The preamble plus the catalog body: what dispatch.py puts before a staff job's task."""
    if org is None:
        raise Problem(EXIT_ERROR, "no company yet: org.json is missing")
    seat = find_staff(org, slug)
    if seat is None:
        raise Problem(EXIT_UNKNOWN, f"nobody on staff is called {slug}")
    holder = seat["holder"]
    if holder.get("kind") == "profile":
        return (f"{preamble(org, seat)}\n\n{holder['name']} is the Hermes profile `{holder.get('agent')}`: her own "
                f"instructions (its SOUL.md) are her working profile.")
    found = read_catalog(str(holder.get("agent") or ""))
    if found is None:
        raise Problem(EXIT_ERROR, f"{holder.get('agent')} is not in the agent catalog ({catalog_dir()})")
    _meta, body = found
    return f"{preamble(org, seat)}\n\nYour working profile follows (agent catalog: `{holder['agent']}`).\n\n{body}"


def persona_file_text(org: dict[str, Any], seat: dict[str, Any]) -> str:
    holder = seat["holder"]
    room = rooms_by_id(org).get(seat.get("room") or "", {})
    found = read_catalog(str(holder.get("agent") or "")) if holder.get("kind") != "profile" else None
    meta = found[0] if found else {}
    blurb = meta.get("description") or f"{holder['name']}'s working profile."
    desc = f"{holder['name']}, {seat['title']} at {company_name(org)} ({room.get('name', seat.get('room'))}). {blurb}"
    lines = ["---", f"name: {holder['slug']}", "description: " + json.dumps(desc, ensure_ascii=False)]
    for key in ("tools", "model"):
        if meta.get(key):
            lines.append(f"{key}: {meta[key]}")
    lines.append("---")
    return "\n".join(lines) + "\n\n" + persona_text(org, holder["slug"]) + "\n"


def _write_staff_file(cdir: Path, slug: str, text: str) -> Path:
    path = cdir / "staff" / f"{slug}.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def write_persona(cdir: Path, org: dict[str, Any], seat: dict[str, Any]) -> Path:
    return _write_staff_file(cdir, seat["holder"]["slug"], persona_file_text(org, seat))


def candidates(agent: str | None, title: str = "", limit: int = 5) -> list[str]:
    """Bench suggestions for a vacant seat: the last holder's persona first, then look-alike catalog files."""
    names = sorted(p.stem for p in catalog_dir().glob("*.md")) if catalog_dir().is_dir() else []
    words = {w for w in re.split(r"[^a-z0-9]+", f"{agent or ''} {title}".lower()) if len(w) > 2} - GENERIC_WORDS
    picks = [agent] if agent and agent in names else []
    for name in names:
        if name not in picks and words & set(name.split("-")):
            picks.append(name)
    return picks[:limit]


# --------------------------------------------------------------------------- ledger and jobs

def read_ledger(cdir: Path | None = None) -> list[dict[str, Any]]:
    path = (cdir or company_dir()) / "ledger.jsonl"
    events: list[dict[str, Any]] = []
    try:
        data = ledger_bytes(path)
    except OSError:
        return events
    # split as merge_gate.py does: str.splitlines also splits at a U+2028, which a note may hold
    for line in io.TextIOWrapper(io.BytesIO(data), encoding="utf-8").read().split("\n"):
        try:
            event = json.loads(line)
        except (ValueError, RecursionError):  # RecursionError: nested too deep
            continue
        if isinstance(event, dict):
            events.append(event)
    return events


def _parse_ledger(data: bytes) -> tuple[list[dict[str, Any]], list[int]]:
    """The events in the ledger's bytes, and the numbers (from 1) of the lines that hold none. Blank lines are neither.
    A verdict row with a `stage` that is not one of STAGES holds none: read as it stands, it would close its job.
    Lines end only at a newline or carriage return, so a U+2028 inside a note stays inside its row."""
    events: list[dict[str, Any]] = []
    damaged: list[int] = []
    for number, line in enumerate(data.splitlines(), 1):
        if not line.strip():
            continue
        try:
            event = json.loads(line.decode("utf-8"))
        except (ValueError, RecursionError):  # RecursionError: nested too deep
            event = None
        if isinstance(event, dict) and not (
                event.get("event") == "reviewed" and "stage" in event and event["stage"] not in STAGES):
            events.append(event)
        else:
            damaged.append(number)
    return events, damaged


def scan_ledger(cdir: Path | None = None) -> tuple[list[dict[str, Any]], str | None]:
    """The ledger's events and why it was not read in full, or None when it was. For a page that must not take a
    damaged ledger for one with nothing in it. No ledger yet is not a problem here (see `missing_ledger`)."""
    path = (cdir or company_dir()) / "ledger.jsonl"
    try:
        data = ledger_bytes(path)
    except FileNotFoundError:
        return [], None
    except OSError as exc:
        return [], f"cannot read {path}: {exc.strerror or exc}"
    events, damaged = _parse_ledger(data)
    return events, f"{len(damaged)} line(s) of {path.name} cannot be read" if damaged else None


def missing_ledger(cdir: Path, jobs: list[dict[str, Any]]) -> str | None:
    """Why a ledger that is not there, or holds nothing, is a problem: the company has a roster and a staff job is
    already closed, so there should be rows. None otherwise; a new company with only open jobs has none yet."""
    if not nothing_recorded(cdir / "ledger.jsonl") or not (cdir / "org.json").exists():
        return None
    if any(job.get("employee") and job.get("closed_at") for job in jobs):
        return "ledger.jsonl is missing or empty, though a staff job is already closed"
    return None


def recorded_ledger(cdir: Path) -> bytes:
    """The ledger's bytes, for a command about to change the company or rule on a job. A ledger that is missing, empty
    or cannot be opened is refused: the command's own row would make a lost ledger look whole. Call this before
    changing anything. Damaged lines pass here: they stay in the file, and `ledger_for_verdict` names them."""
    path = cdir / "ledger.jsonl"
    try:
        data = path.read_bytes()
    except FileNotFoundError:
        data = None
    except OSError as exc:
        raise Problem(EXIT_ERROR, f"the company ledger {path} cannot be read ({exc.strerror or exc}). "
                                  "Nothing was recorded or changed.") from exc
    if data is None or not data.strip():
        raise Problem(EXIT_ERROR, f"The company ledger {path} is {'missing' if data is None else 'empty'}. Nothing was "
                                  f"recorded or changed. {ASK_ON_OFFICE_PAGE} If the page asks nothing, pause and "
                                  "resume someone there: that starts the record. Then try again.")
    return data


def nothing_recorded(path: Path) -> bool:
    """Whether the ledger is missing or holds only blank lines: the one case a founding row starts it."""
    try:
        return not ledger_bytes(path).strip()
    except FileNotFoundError:
        return True
    except OSError:
        return False


def ledger_can_be_written(cdir: Path) -> None:
    """Refuse a ledger that is there but cannot be appended to, before a roster is saved that no row would record.
    A missing ledger is not created."""
    path = cdir / "ledger.jsonl"
    try:
        os.close(os.open(path, os.O_WRONLY | os.O_APPEND))
    except FileNotFoundError:
        return
    except OSError as exc:
        raise Problem(EXIT_ERROR, f"the company ledger {path} cannot be written ({exc.strerror or exc}). "
                                  "Nothing was recorded or changed.") from exc


def _absent(path: Path) -> bool:
    """Nothing is at `path`, and that could be checked: no dangling link on the way. runs.py's `absent` rule; this
    script imports nothing of the backend."""
    for step in (path, *path.parents):
        try:
            os.lstat(step)
        except FileNotFoundError:
            continue
        except OSError:
            return False
        return step != path and step.is_dir()
    return False


def never_recorded(org: dict[str, Any], ddir: Path | None = None) -> bool:
    """Whether the files alone show there is no verdict or staff change to lose, so a missing or empty ledger may be
    started without asking: no former staff, nobody paused and no staff job folder. Whatever cannot be read says no,
    a job folder without a readable meta.json included (`list_jobs` skips those, so it cannot answer this)."""
    holders = (seat.get("holder") for seat in org["seats"])
    if org["alumni"] or any(holder and holder.get("status", "active") != "active" for holder in holders):
        return False
    folder = ddir or dispatch_dir()
    try:
        entries = list(folder.iterdir())
    except FileNotFoundError:
        return _absent(folder)  # no job has been dispatched yet, unless a link on the way leads nowhere
    except OSError:
        return False
    for entry in entries:
        if entry.name.startswith("."):  # no job is named so: .trust holds the trust guard's records
            continue
        try:
            if not stat.S_ISDIR(entry.stat().st_mode):
                continue
            meta = json.loads(read_text(entry / "meta.json"))
        except (OSError, ValueError, RecursionError):
            return False
        if not isinstance(meta, dict) or meta.get("name") != entry.name or meta.get("employee"):
            return False
    return True


def ledger_for_roster_change(org: dict[str, Any], cdir: Path) -> None:
    """`recorded_ledger` for a command about to change the roster, which first starts a missing or empty ledger when
    the Console runs it (RECORD_AUTO) and `never_recorded` says nothing can be lost; the founding row is then marked
    `auto`. The ledger must also take a new row. Call this under the lock, before changing anything."""
    if os.environ.get(RECORD_AUTO) == "1" and nothing_recorded(cdir / "ledger.jsonl") and never_recorded(org):
        append_ledger(cdir, {"event": "founded", "company": company_name(org), "auto": True})
    recorded_ledger(cdir)
    ledger_can_be_written(cdir)


def ledger_for_verdict(cdir: Path) -> list[dict[str, Any]]:
    """The ledger's events for a command about to record a verdict. A ledger that is missing, empty or cannot be read
    in full is refused: what is not read may be the escalation that only the CEO closes."""
    path = cdir / "ledger.jsonl"
    events, damaged = _parse_ledger(recorded_ledger(cdir))
    if not damaged:
        return events
    shown = ", ".join(map(str, damaged[:10])) + (" and more" if len(damaged) > 10 else "")
    raise Problem(EXIT_ERROR, f"the company ledger {path} is damaged: line{'s' if len(damaged) > 1 else ''} {shown} "
                              "cannot be read. Nothing was recorded. Keep a copy of the file, and wait until no staff "
                              "job is running. Correct each line named. If you cannot tell what one said, ask the CEO before "
                              "removing it: it may be an escalation. Then give the verdict again.")


def append_ledger(cdir: Path, event: dict[str, Any]) -> dict[str, Any]:
    """Add one row, on a line of its own even when the last one has no line ending."""
    event = {"at": now_iso(), **event}
    row = (json.dumps(event, ensure_ascii=False) + "\n").encode("utf-8")
    with open(cdir / "ledger.jsonl", "a+b") as fh:  # every write goes to the end, wherever the read was
        if fh.seek(0, os.SEEK_END):
            fh.seek(-1, os.SEEK_END)
            if fh.read(1) not in (b"\n", b"\r"):
                row = b"\n" + row
        fh.write(row)
    return event


def list_jobs(ddir: Path | None = None, *, unread: list[Path] | None = None) -> list[dict[str, Any]]:
    """Every dispatch job folder's meta.json, plus `exit` (one-shot exit code) and `finished_at`, oldest first.

    A job is a real folder that its meta.json names: a link, or a meta.json naming another folder, is no job.

    It never waits on a pipe. `unread`, when given, collects what could not be read: a job folder that is left out
    (a damaged meta.json, none beside an exit code or a report, a link, or another name in it), one that is listed with
    `exit` None because its exit file cannot be opened, or the jobs folder itself. A folder that is only being set up is
    none of these."""
    root = ddir or dispatch_dir()
    unread = [] if unread is None else unread
    jobs: list[dict[str, Any]] = []
    try:
        entries = sorted(root.iterdir())
    except FileNotFoundError:
        return jobs
    except OSError:
        unread.append(root)
        return jobs
    for job in entries:
        try:
            meta = json.loads(read_text(job / "meta.json"))
        except NotADirectoryError:  # a loose file, not a job
            continue
        except FileNotFoundError:
            if (job / "exit").exists() or (job / "report.md").exists():  # merge_gate.py's rule
                unread.append(job)
            continue
        except (OSError, ValueError, RecursionError):
            meta = None
        if not isinstance(meta, dict) or meta.get("name") != job.name or job.is_symlink():
            unread.append(job)
            continue
        meta["exit"], meta["finished_at"] = None, meta.get("closed_at")
        exit_path = job / "exit"
        try:
            code = int(read_text(exit_path).strip())
            meta["finished_at"] = datetime.fromtimestamp(exit_path.stat().st_mtime).astimezone().isoformat(timespec="seconds")
            meta["exit"] = code
        except (FileNotFoundError, ValueError):  # not written yet, or being written
            pass
        except OSError:
            unread.append(job)
        meta["dir"] = str(job)
        jobs.append(meta)
    jobs.sort(key=lambda m: parse_iso(m.get("started_at")) or 0.0)
    return jobs


def reviews_by_job(ledger: list[dict[str, Any]]) -> dict[str, list[str]]:
    seen: dict[str, list[str]] = {}
    for event in ledger:
        if event.get("event") == "reviewed" and event.get("job") and event.get("verdict") in VERDICTS:
            seen.setdefault(str(event["job"]), []).append(str(event["verdict"]))
    return seen


def review_author(event: dict[str, Any]) -> str:
    """Who gave a verdict: its `by` (ceo, cli, a staff slug), else `unknown` (recorded before --by existed)."""
    by = event.get("by")
    return by if isinstance(by, str) and by else UNKNOWN_BY


def places_job(event: dict[str, Any]) -> bool:
    """Whether a verdict row sets its job's stage: all do, except a CEO accept without one (it is only recorded)."""
    return not (event.get("by") == CEO and event.get("verdict") == "accept" and event.get("stage") not in STAGES)


def latest_reviews(ledger: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """For every job, the last verdict row that set its stage (`places_job`)."""
    return {str(e["job"]): e for e in ledger
            if e.get("event") == "reviewed" and e.get("job") and e.get("verdict") in VERDICTS and places_job(e)}


def review_stage(event: dict[str, Any]) -> str:
    """The job's stage after a row that sets one. A row from before stages existed closed its job, unless it was a
    rework, which sent it back."""
    stage = event.get("stage")
    if stage in STAGES:
        return stage
    return SENT_BACK if event.get("verdict") == "rework" else CLOSED


# --------------------------------------------------------------------------- the review chain

def chief_slug(org: dict[str, Any]) -> str | None:
    """The Chief of Staff (Avery): the chief-of-staff seat's holder, else whoever runs the orchestrator profile."""
    holder = (seats_by_id(org).get(CHIEF_SEAT) or {}).get("holder")
    if not holder:
        holder = next((s["holder"] for s in org["seats"] if (s.get("holder") or {}).get("kind") == "profile"
                       and s["holder"].get("agent") == CHIEF_PROFILE), None)
    return holder["slug"] if holder else None


def reviewer_for(org: dict[str, Any], slug: str) -> str:
    """Who reviews a job of `slug`: the next holder up their reporting line, else the Chief of Staff, else the CEO."""
    seats = seats_by_id(org)
    seat = find_staff(org, slug)
    if seat is None:  # they left: their old seat's line still applies
        alum = next((a for a in reversed(org["alumni"]) if a.get("slug") == slug), {})
        seat = seats.get(alum.get("seat") or "")
    above, seen = (seat or {}).get("reports_to"), set()
    while above in seats and above not in seen:
        seen.add(above)
        holder = seats[above].get("holder")
        if holder and holder["slug"] != slug:
            return holder["slug"]
        above = seats[above].get("reports_to")
    chief = chief_slug(org)
    return chief if chief and chief != slug else CEO


def job_stage(last: dict[str, Any] | None, reviewer: str, chief: str | None) -> str:
    """Where a job stands, from its last verdict row (None: not reviewed yet)."""
    if last is not None:
        return review_stage(last)
    return AWAITING_AVERY if reviewer == chief else AWAITING_LEAD


def running(job: dict[str, Any]) -> bool:
    return job.get("exit") is None and not job.get("closed_at")


def scorecard(slug: str, jobs: list[dict[str, Any]], ledger: list[dict[str, Any]], judge_after: int = 10, *,
              verdicts: dict[str, list[str]] | None = None) -> dict[str, Any]:
    """The D6 measures for one person, from their dispatch jobs and the CEO's reviews. Nothing acts on it.
    `verdicts` is `reviews_by_job(ledger)`, for a caller that scores several people."""
    mine = [j for j in jobs if j.get("employee") == slug]
    verdicts = reviews_by_job(ledger) if verdicts is None else verdicts
    reviewed = [verdicts[j["name"]] for j in mine if j["name"] in verdicts]
    finished = [j for j in mine if not running(j)]
    cycles = []
    for j in finished:
        start, end = parse_iso(j.get("started_at")), parse_iso(j.get("finished_at"))
        if start is not None and end is not None and end >= start:
            cycles.append((end - start) / 60.0)
    blocked = sum(1 for j in mine if j.get("blocked_seen"))
    first_pass = sum(1 for v in reviewed if all(x == "accept" for x in v))  # never sent back along the chain
    return {
        "jobs_started": len(mine),
        "jobs_finished": len(finished),
        "judge_after": judge_after,
        "reviewed": len(reviewed),
        "accepted_first_pass": first_pass,
        "first_pass_rate": round(first_pass / len(reviewed), 2) if reviewed else None,
        "rework": sum(v.count("rework") for v in reviewed),
        "blocked": blocked,
        "blocked_rate": round(blocked / len(mine), 2) if mine else None,
        "median_cycle_minutes": round(statistics.median(cycles), 1) if cycles else None,
        "tokens_per_accepted": None,  # per-job tokens are not measured yet
        "overrides": sum(v.count("override") for v in reviewed),
    }


# --------------------------------------------------------------------------- checks and the roster view

def check(org: dict[str, Any]) -> list[str]:
    problems: list[str] = []
    rooms = rooms_by_id(org)
    seats = seats_by_id(org)
    if len(seats) != len(org["seats"]):
        problems.append("two seats share an id, or a seat has none")
    for room in org["rooms"]:
        if room.get("kind") not in ROOM_KINDS:
            problems.append(f"room {room.get('id')} has kind {room.get('kind')!r} (use one of {', '.join(ROOM_KINDS)})")
        if room.get("head_seat") and room["head_seat"] not in seats:
            problems.append(f"room {room.get('id')} is headed by an unknown seat {room['head_seat']}")
    holders: dict[str, int] = {}
    for seat in org["seats"]:
        sid = seat.get("id")
        if seat.get("tier") not in TIERS:
            problems.append(f"seat {sid} has tier {seat.get('tier')!r} (use one of {', '.join(TIERS)})")
        if seat.get("room") not in rooms:
            problems.append(f"seat {sid} is in an unknown room {seat.get('room')}")
        if seat.get("reports_to") and seat["reports_to"] not in seats:
            problems.append(f"seat {sid} reports to an unknown seat {seat['reports_to']}")
        holder = seat.get("holder")
        if not holder:
            continue
        slug = str(holder.get("slug") or "")
        if not SLUG_RE.match(slug):
            problems.append(f"seat {sid}: {slug!r} is not a usable name (a-z, 0-9 and dashes)")
        holders[slug] = holders.get(slug, 0) + 1
        if holder.get("status") not in ("active", "paused"):
            problems.append(f"{slug} has status {holder.get('status')!r} (active or paused)")
        if holder.get("kind") != "profile" and read_catalog(str(holder.get("agent") or "")) is None:
            problems.append(f"{slug}'s persona {holder.get('agent')} is not in the agent catalog ({catalog_dir()})")
    problems += [f"{slug} holds more than one seat" for slug, n in holders.items() if n > 1]
    return problems


def roster(org: dict[str, Any]) -> dict[str, Any]:
    staff, vacancies = [], []
    by_seat = seats_by_id(org)
    last_holder = {a.get("seat"): a for a in org["alumni"] if isinstance(a, dict)}
    for seat in org["seats"]:
        holder = seat.get("holder")
        boss = by_seat.get(seat.get("reports_to") or "")
        if holder:
            staff.append({
                "slug": holder["slug"], "name": holder["name"], "title": seat["title"], "tier": seat.get("tier"),
                "room": seat.get("room"), "seat": seat["id"], "reports_to_seat": seat.get("reports_to"),
                "reports_to": (boss.get("holder") or {}).get("slug") if boss else None,
                "manager_label": manager_label(org, seat), "agent_kind": holder.get("kind", "catalog"),
                "agent_file": holder.get("agent"), "model": holder.get("model"), "hired_at": holder.get("hired_at"),
                "status": holder.get("status", "active"),
            })
        else:
            previous = last_holder.get(seat["id"], {})
            vacancies.append({"seat": seat["id"], "title": seat["title"], "tier": seat.get("tier"), "room": seat.get("room"),
                              "reports_to_seat": seat.get("reports_to"),
                              "candidates": candidates(previous.get("agent"), seat["title"])})
    return {"company": org.get("company"), "rules": org.get("rules"), "rooms": org["rooms"], "staff": staff,
            "vacancies": vacancies, "alumni": org["alumni"]}


# --------------------------------------------------------------------------- commands

def _usage_slug(slug: str) -> str:
    if not SLUG_RE.match(slug or ""):
        raise Problem(EXIT_USAGE, f"{slug!r} is not a staff name (a-z, 0-9 and dashes, like parker-reed)")
    return slug


def _person(org: dict[str, Any], slug: str) -> dict[str, Any]:
    seat = find_staff(org, _usage_slug(slug))
    if seat is not None:
        return seat
    if any(a.get("slug") == slug and not a.get("rehired_at") for a in org["alumni"]):
        raise Problem(EXIT_CONFLICT, f"{slug} has already left the company")
    raise Problem(EXIT_UNKNOWN, f"nobody on staff is called {slug}")


def cmd_init(args: argparse.Namespace) -> tuple[dict[str, Any], list[str]]:
    """Start a company: copy an example roster into the company folder, stamp hire dates, build the personas."""
    cdir = company_dir()
    source = Path(args.source).expanduser() if args.source else EXAMPLE
    try:
        org = json.loads(source.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise Problem(EXIT_ERROR, f"cannot read the example roster {source}: {exc}") from exc
    if not isinstance(org, dict) or not isinstance(org.get("seats"), list) or not isinstance(org.get("rooms"), list):
        raise Problem(EXIT_ERROR, f"{source} is not a roster (it needs rooms and seats)")
    name = business_name(args.name) if args.name is not None else ""
    if name:
        org["company"] = {**(org.get("company") or {}), "name": name, "motto": default_motto(name)}
    org.setdefault("alumni", [])
    org.setdefault("rules", {"judge_after": 10, "done_hours": 12})
    cdir.mkdir(parents=True, exist_ok=True)
    with locked(cdir):
        if (cdir / "org.json").exists():
            raise Problem(EXIT_CONFLICT, f"{cdir / 'org.json'} already exists: change staff with hire, pause and fire")
        problems = check(org)
        if problems:
            raise Problem(EXIT_ERROR, f"{len(problems)} problem(s) in {source}", problems=problems)
        today = now_iso()[:10]
        for seat in org["seats"]:
            if seat.get("holder") and not seat["holder"].get("hired_at"):
                seat["holder"]["hired_at"] = today
        fresh = nothing_recorded(cdir / "ledger.jsonl")
        if not fresh:  # its rows are kept
            recorded_ledger(cdir)  # refuses one that cannot be opened
        ledger_can_be_written(cdir)
        after = save_org(org, cdir)
        append_ledger(cdir, {"event": "founded" if fresh else "reopened", "company": company_name(org),
                             "org_before": None, "org_after": after})
        written = [write_persona(cdir, org, seat) for seat in org["seats"] if seat.get("holder")]
        (cdir / LATER_MARKER).unlink(missing_ok=True)  # named now: the startup check has nothing to ask
    title = company_name(org)
    return ({"ok": True, "action": "init", "company": title, "name": title, "staff": len(written), "folder": str(cdir),
             "message": f"{title} is open, with {len(written)} staff."},
            [f"{title} is open with {len(written)} staff: {cdir / 'org.json'}",
             "See them in the Console's Office view, or run `company.py roster`."])


def cmd_found(args: argparse.Namespace) -> tuple[dict[str, Any], list[str]]:
    """The founding row, once, for a company that started without one. Only the CEO's Office button runs it (RECORD_AUTO):
    it is his word that a missing or empty ledger held nothing."""
    if os.environ.get(RECORD_AUTO) != "1":
        raise Problem(EXIT_ERROR, f"Nothing was recorded or changed. Only the CEO can answer this. {ASK_ON_OFFICE_PAGE}")
    cdir = company_dir()
    with locked(cdir):
        org = require_org(cdir)
        if not nothing_recorded(cdir / "ledger.jsonl"):
            if any(e.get("event") == "founded" for e in ledger_for_verdict(cdir)):
                raise Problem(EXIT_CONFLICT, "the company ledger already has its founding row")
        append_ledger(cdir, {"event": "founded", "company": company_name(org)})
    message = f"The founding row is written in {cdir / 'ledger.jsonl'}."
    return {"ok": True, "action": "found", "message": message}, [message]


def cmd_rename(args: argparse.Namespace) -> tuple[dict[str, Any], list[str]]:
    """Give the company a new name: org.json, the default motto, every persona file, and a `renamed` event."""
    name = business_name(args.name)
    cdir = company_dir()
    with locked(cdir):
        org, before = org_to_change(cdir)
        ledger_for_roster_change(org, cdir)
        old = company_name(org)
        if name == old:
            raise Problem(EXIT_CONFLICT, f"the company is already called {name}")
        block = dict(org.get("company") or {})
        if not block.get("motto") or block.get("motto") == default_motto(old):
            block["motto"] = default_motto(name)
        block["name"] = name
        org["company"] = block
        # every text is built before anything is saved: a persona missing from the catalog changes nothing
        texts = [(seat["holder"]["slug"], persona_file_text(org, seat)) for seat in org["seats"] if seat.get("holder")]
        after = save_org(org, cdir)
        append_ledger(cdir, {"event": "renamed", "old_name": old, "new_name": name,
                             "org_before": before, "org_after": after})
        for slug, text in texts:
            _write_staff_file(cdir, slug, text)
    message = f"{old} is now called {name}."
    return {"ok": True, "action": "rename", "name": name, "old_name": old, "message": message}, [message]


def cmd_later(args: argparse.Namespace) -> tuple[dict[str, Any], list[str]]:
    """No company yet, and not now: leave the marker so the startup check stops asking (the Office still offers it)."""
    cdir = company_dir()
    with locked(cdir):
        org = load_org(cdir) if (cdir / "org.json").exists() else None
        if org is not None:
            raise Problem(EXIT_CONFLICT, f"{company_name(org)} already has its name; rename it with `company.py rename --name`")
        marker = cdir / LATER_MARKER
        if not marker.exists():
            marker.write_text(f"{now_iso()} not now: name the business in the Console's Office, or run company.py init --name. "
                              "Delete this file to be asked at startup again.\n", encoding="utf-8")
    message = "Fine: the startup will not ask again. Name your business any time on the Console's Office page."
    return {"ok": True, "action": "later", "message": message, "marker": str(cdir / LATER_MARKER)}, [message]


def cmd_roster(args: argparse.Namespace) -> tuple[dict[str, Any], list[str]]:
    org = require_org()
    view = roster(org)
    lines = [f"{company_name(org)}: {len(view['staff'])} staff, {len(view['vacancies'])} vacant seats, "
             f"{len(view['alumni'])} former staff"]
    for room in org["rooms"]:
        lines.append(f"{room['name']}")
        for seat in org["seats"]:
            if seat.get("room") != room["id"]:
                continue
            holder = seat.get("holder")
            if holder:
                flag = " (paused)" if holder.get("status") == "paused" else ""
                lines.append(f"  {holder['name']}: {seat['title']}{flag}; {manager_label(org, seat)}; {holder.get('agent')}")
            else:
                lines.append(f"  Vacant: {seat['title']}")
    return {"ok": True, "action": "roster", **view}, lines


def cmd_check(args: argparse.Namespace) -> tuple[dict[str, Any], list[str]]:
    problems = check(require_org())
    if problems:
        raise Problem(EXIT_ERROR, f"{len(problems)} problem(s) in org.json", problems=problems)
    return {"ok": True, "action": "check", "problems": []}, ["org.json: OK"]


def cmd_build(args: argparse.Namespace) -> tuple[dict[str, Any], list[str]]:
    cdir = company_dir()
    with locked(cdir):
        org = require_org(cdir)
        written = [str(write_persona(cdir, org, seat)) for seat in org["seats"] if seat.get("holder")]
    return {"ok": True, "action": "build", "written": len(written), "files": written}, [f"wrote {len(written)} persona files in {cdir / 'staff'}"]


def cmd_persona(args: argparse.Namespace) -> tuple[dict[str, Any], list[str]]:
    text = persona_text(require_org(), _usage_slug(args.slug))
    return {"ok": True, "action": "persona", "slug": args.slug, "persona": text}, [text]


def _set_status(args: argparse.Namespace, status: str) -> tuple[dict[str, Any], list[str]]:
    cdir = company_dir()
    with locked(cdir):
        org, before = org_to_change(cdir)
        ledger_for_roster_change(org, cdir)
        seat = _person(org, args.slug)
        holder = seat["holder"]
        if holder.get("status", "active") == status:
            raise Problem(EXIT_CONFLICT, f"{holder['name']} is already {status}")
        holder["status"] = status
        after = save_org(org, cdir)
        event: dict[str, Any] = {"event": "paused" if status == "paused" else "resumed", "slug": holder["slug"], "name": holder["name"]}
        if getattr(args, "note", None):
            event["note"] = args.note.strip()
        append_ledger(cdir, {**event, "org_before": before, "org_after": after})
    message = (f"{holder['name']} is paused: no new jobs until resumed" if status == "paused"
               else f"{holder['name']} is back at work")
    return {"ok": True, "action": "pause" if status == "paused" else "resume", "slug": holder["slug"], "message": message}, [message]


def cmd_pause(args: argparse.Namespace) -> tuple[dict[str, Any], list[str]]:
    return _set_status(args, "paused")


def cmd_resume(args: argparse.Namespace) -> tuple[dict[str, Any], list[str]]:
    return _set_status(args, "active")


def close_job(name: str) -> tuple[bool, str]:
    """dispatch.py close <name>: (closed, note)."""
    env = {k: v for k, v in os.environ.items() if k != RECORD_AUTO}  # the Console's mark is for this script only
    try:
        done = subprocess.run([sys.executable, str(dispatch_script()), "close", name, "--json"], capture_output=True,
                              text=True, timeout=60, stdin=subprocess.DEVNULL, check=False, env=env)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return False, str(exc)
    note = (done.stdout.strip().splitlines() or [done.stderr.strip()])[-1]
    try:  # --json: much comes before the reason, which the cut below would then lose
        said = json.loads(note)
    except ValueError:
        said = None
    if isinstance(said, dict) and isinstance(said.get("error"), str) and said["error"].strip():
        # a file name that is not UTF-8 would otherwise stop the ledger row halfway through `fire`
        note = said["error"].strip().encode("utf-8", "backslashreplace").decode("utf-8")
    # "…" tells the Console the note was cut, so it also takes out a gateway key that the cut went through
    return done.returncode == 0, note if len(note) <= 300 else note[:299] + "…"


def cmd_fire(args: argparse.Namespace) -> tuple[dict[str, Any], list[str]]:
    reason = (args.reason or "").strip()
    if not reason or len(reason) > MAX_REASON:
        raise Problem(EXIT_USAGE, f"say why, in 1 to {MAX_REASON} characters (--reason)")
    cdir = company_dir()
    with locked(cdir):
        org, before = org_to_change(cdir)
        ledger_for_roster_change(org, cdir)
        seat = _person(org, args.slug)
        holder = seat["holder"]
        if args.to and find_staff(org, args.to) is None:
            raise Problem(EXIT_UNKNOWN, f"cannot hand the work to {args.to}: nobody on staff has that name")
        ledger = scan_ledger(cdir)[0]  # before anything is stopped or moved; a bad line must not end this halfway
        if holder.get("status") != "paused":  # step 1, on disk, where `dispatch.py start` reads it: no new jobs from here on
            holder["status"] = "paused"
            paused = save_org(org, cdir)
            append_ledger(cdir, {"event": "paused", "slug": holder["slug"], "name": holder["name"],
                                 "note": f"being let go: {reason}", "org_before": before, "org_after": paused})
            before = paused
        live = [j["name"] for j in list_jobs() if j.get("employee") == holder["slug"] and running(j)]
        stopped, failed = [], []
        if args.stop_live:
            for name in live:
                ok, note = close_job(name)
                (stopped if ok else failed).append(name if ok else f"{name}: {note}")
        left = [n for n in live if n not in stopped]
        staff_file = cdir / "staff" / f"{holder['slug']}.md"
        if not staff_file.exists():
            write_persona(cdir, org, seat)
        retired = cdir / "alumni" / f"{holder['slug']}.md"
        if retired.exists():
            retired = retired.with_name(f"{holder['slug']}-{datetime.now().strftime('%Y%m%d-%H%M%S')}.md")
        retired.parent.mkdir(parents=True, exist_ok=True)
        os.replace(staff_file, retired)
        left_at = now_iso()
        card = scorecard(holder["slug"], list_jobs(), ledger, int(org["rules"].get("judge_after", 10)))
        org["alumni"].append({"slug": holder["slug"], "name": holder["name"], "title": seat["title"], "seat": seat["id"],
                              "kind": holder.get("kind", "catalog"), "agent": holder.get("agent"), "model": holder.get("model"),
                              "hired_at": holder.get("hired_at"), "left_at": left_at, "reason": reason,
                              "handed_to": args.to, "persona_file": str(retired.relative_to(cdir)), "scorecard": card})
        seat["holder"] = None
        after = save_org(org, cdir)
        append_ledger(cdir, {"event": "fired", "slug": holder["slug"], "name": holder["name"], "seat": seat["id"],
                             "title": seat["title"], "reason": reason, "running_jobs": left, "stopped_jobs": stopped,
                             # the reason stays on screen: it can quote a key, and the ledger may reach a backup
                             "failed_to_stop": [f"{name}: not closed" for name in left] if args.stop_live else [],
                             "handed_to": args.to, "org_before": before, "org_after": after})
    bench = candidates(holder.get("agent"), seat["title"])
    parts = [f"{holder['name']} ({seat['title']}) was let go: {reason}."]
    if stopped:
        parts.append(f"Stopped {len(stopped)} running job{'s' if len(stopped) != 1 else ''}.")
    if left and not args.stop_live:
        parts.append(f"{len(left)} running job{' will' if len(left) == 1 else 's will'} finish; the reports stay in the job folders.")
    if failed:  # `close` may have stopped the job before it failed: it counts as running until it is closed
        again = "; ".join(f"dispatch.py close {name}" for name in left)
        parts.append(f"Not closed: {'; '.join(failed)}. It may be stopped or still running; run again: {again}.")
    if args.to:
        parts.append(f"Open work goes to {args.to}.")
    parts.append(f"The seat is vacant. Candidates: {', '.join(bench) or 'none found in the catalog'}.")
    message = " ".join(parts)
    if holder.get("kind") == "profile":
        message += " The orchestrator keeps running; name a new Chief of Staff to fill the seat."
    return {"ok": True, "action": "fire", "slug": holder["slug"], "message": message, "running_jobs": left,
            "stopped_jobs": stopped, "candidates": bench}, [message]


def cmd_hire(args: argparse.Namespace) -> tuple[dict[str, Any], list[str]]:
    name = " ".join((args.name or "").split())
    slug = slugify(name)
    if not name or not SLUG_RE.match(slug):
        raise Problem(EXIT_USAGE, "give the new person a name (--name \"First Last\")")
    cdir = company_dir()
    with locked(cdir):
        org, before = org_to_change(cdir)
        ledger_for_roster_change(org, cdir)
        seat = seats_by_id(org).get(args.seat)
        if seat is None:
            raise Problem(EXIT_UNKNOWN, f"there is no seat {args.seat}")
        if seat.get("holder"):
            raise Problem(EXIT_CONFLICT, f"{seat['holder']['name']} holds the {seat['title']} seat; fire them first, or pick a vacant seat")
        if find_staff(org, slug) is not None:
            raise Problem(EXIT_CONFLICT, f"{name} already works here")
        previous = next((a for a in reversed(org["alumni"]) if a.get("seat") == seat["id"]), {})
        kind = "profile" if (not args.agent and previous.get("kind") == "profile") else "catalog"
        agent = args.agent or previous.get("agent")
        if kind == "catalog":
            found = read_catalog(str(agent or ""))
            if found is None:
                raise Problem(EXIT_USAGE, f"{agent or 'no persona given'} is not in the agent catalog ({catalog_dir()}); pass --agent <file name>")
            model = found[0].get("model") or None
        else:
            model = None
        seat["holder"] = {"slug": slug, "name": name, "kind": kind, "agent": agent, "model": model,
                          "hired_at": datetime.now().date().isoformat(), "status": "active"}
        for alum in org["alumni"]:
            if alum.get("slug") == slug and not alum.get("rehired_at"):
                alum["rehired_at"] = now_iso()
        after = save_org(org, cdir)
        append_ledger(cdir, {"event": "hired", "slug": slug, "name": name, "seat": seat["id"], "title": seat["title"],
                             "agent": agent, "org_before": before, "org_after": after})
        write_persona(cdir, org, seat)
    message = f"{name} is the new {seat['title']} ({agent})"
    return {"ok": True, "action": "hire", "slug": slug, "message": message}, [message]


def _staff_job(name: str) -> dict[str, Any] | None:
    return next((j for j in list_jobs() if j.get("name") == name and j.get("employee")), None)


def cmd_reviewer(args: argparse.Namespace) -> tuple[dict[str, Any], list[str]]:
    if not JOB_RE.match(args.job or ""):
        raise Problem(EXIT_USAGE, f"{args.job!r} is not a job name")
    org = require_org()
    job = _staff_job(args.job)
    if job is None:
        raise Problem(EXIT_UNKNOWN, f"no staff job is called {args.job}")
    slug = str(job["employee"])
    reviewer = reviewer_for(org, slug)
    return {"ok": True, "action": "reviewer", "job": args.job, "slug": slug, "reviewer": reviewer}, [reviewer]


def reviewed_state(cwd: Any) -> dict[str, str]:
    """The branch checked out where a job ran, and its full tip: what a verdict on the job is about. Empty when
    the folder is gone, is not in a git work tree, or has no branch checked out."""
    if not isinstance(cwd, str) or not cwd:
        return {}
    drop = ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR", "GIT_OBJECT_DIRECTORY", "GIT_NAMESPACE")
    env = {k: v for k, v in os.environ.items() if k not in drop}
    answers = []
    for command in (["symbolic-ref", "--quiet", "--short", "HEAD"], ["rev-parse", "--verify", "--quiet", "HEAD"]):
        try:
            done = subprocess.run(["git", "-c", "core.fsmonitor=false", *command], cwd=cwd, env=env,
                                  stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=30)
        except (OSError, subprocess.TimeoutExpired):
            return {}
        if done.returncode != 0:
            return {}
        answers.append(done.stdout.strip())
    return {"branch": answers[0], "commit": answers[1]}


def cmd_review(args: argparse.Namespace) -> tuple[dict[str, Any], list[str]]:
    if not JOB_RE.match(args.job or ""):
        raise Problem(EXIT_USAGE, f"{args.job!r} is not a job name")
    if args.verdict not in VERDICTS:
        raise Problem(EXIT_USAGE, f"the verdict is one of {', '.join(VERDICTS)}")
    if not SLUG_RE.match(args.by or "") or args.by == UNKNOWN_BY:
        raise Problem(EXIT_USAGE, f"--by names who gives the verdict in a-z, 0-9 and dashes, like ceo or morgan-hale "
                                  f"({UNKNOWN_BY!r} marks verdicts from before --by); got {args.by!r}")
    if args.commit is not None and not re.fullmatch(r"[0-9a-f]{40,64}", args.commit):
        raise Problem(EXIT_USAGE, f"--commit is the full commit id that was reviewed; got {args.commit!r}")
    escalate = None
    if args.escalate is not None:
        escalate = " ".join(args.escalate.split())[:MAX_REASON]
        if not escalate:
            raise Problem(EXIT_USAGE, "say why it goes to the CEO (--escalate \"<reason>\")")
        if args.by == CEO:
            raise Problem(EXIT_USAGE, "the CEO has the last word; there is nobody to escalate to")
    cdir = company_dir()
    with locked(cdir):
        org = require_org(cdir)
        events = ledger_for_verdict(cdir)
        last = latest_reviews(events).get(args.job)  # the row that set the job's stage
        newest = next((e for e in reversed(events) if e.get("event") == "reviewed" and e.get("job") == args.job), None)
        job = _staff_job(args.job)
        if job is None and args.by == CEO and last is not None and review_stage(last) == ESCALATED:
            job = {"employee": last.get("slug")}  # the job folder is gone; the CEO can still clear the escalation
        if job is None:
            raise Problem(EXIT_UNKNOWN, f"no staff job is called {args.job}")
        slug = str(job["employee"])
        if args.by == slug:
            raise Problem(EXIT_CONFLICT, f"nobody reviews their own job: {args.job} is {slug}'s")
        chief, reviewer = chief_slug(org), reviewer_for(org, slug)
        if args.by not in (CEO, chief, reviewer):
            raise Problem(EXIT_CONFLICT, f"{args.by} may not review {args.job}: only {reviewer} (its reviewer), "
                                         f"{chief or 'the Chief of Staff'} or the CEO")
        if last is not None and args.by != CEO:
            if review_stage(last) == ESCALATED:
                raise Problem(EXIT_CONFLICT, f"{args.job} is escalated: only the CEO's verdict closes it")
            if review_stage(last) == CLOSED and not args.by == chief == last.get("by"):
                raise Problem(EXIT_CONFLICT, f"{args.job} is already closed")
        state = reviewed_state((job or {}).get("cwd"))
        if args.commit is not None and state.get("commit") != args.commit:
            raise Problem(EXIT_CONFLICT, f"{args.job}'s branch is at {state.get('commit') or 'no readable commit'}, not "
                                         f"{args.commit}: review what is there now")
        # the same words about a newer commit are a new verdict
        said = (args.verdict, args.by, escalate, state.get("commit"))
        if any(row and (row.get("verdict"), row.get("by"), row.get("escalate"), row.get("commit")) == said
               for row in (last, newest)):
            raise Problem(EXIT_CONFLICT, f"{args.job} already has the verdict {args.verdict} from {args.by}")
        stage: str | None  # None: recorded only, the job stays where it was
        if args.by == CEO:
            if args.verdict == "rework":
                stage = SENT_BACK
            elif args.verdict == "override" or reviewer == CEO or (last is not None and review_stage(last) == ESCALATED):
                stage = CLOSED
            else:
                stage = None
        elif escalate:
            stage = ESCALATED
        elif args.by == chief:
            stage = SENT_BACK if args.verdict == "rework" else CLOSED
        else:
            stage = AWAITING_AVERY if args.verdict == "accept" else SENT_BACK
        seat = find_staff(org, slug)
        who = seat["holder"]["name"] if seat else next((a["name"] for a in org["alumni"] if a.get("slug") == slug), slug)
        event: dict[str, Any] = {"event": "reviewed", "job": args.job, "slug": slug, "name": who, "verdict": args.verdict,
                                 "by": args.by, **state}
        if stage:
            event["stage"] = stage
        if args.note:
            event["note"] = args.note.strip()[:MAX_REASON]
        if escalate:
            event["escalate"] = escalate
        append_ledger(cdir, event)
    words = {"accept": "accepted", "rework": "sent back for rework", "override": "recorded as overruled"}[args.verdict]
    message = f"{who}'s job {args.job} was {words}" + (" and escalated to the CEO" if stage == ESCALATED else "")
    if stage is None:
        stage = job_stage(last, reviewer, chief)
        if stage != CLOSED:
            message += "; its stage has not changed"
    return {"ok": True, "action": "review", "slug": slug, "job": args.job, "verdict": args.verdict, "by": args.by,
            "stage": stage, "message": message}, [message]


def cmd_scorecard(args: argparse.Namespace) -> tuple[dict[str, Any], list[str]]:
    org = require_org()
    judge_after = int(org["rules"].get("judge_after", 10))
    jobs, ledger = list_jobs(), scan_ledger()[0]
    if args.slug:
        seat = _person(org, args.slug)
        card = scorecard(args.slug, jobs, ledger, judge_after)
        lines = [f"{seat['holder']['name']} ({seat['title']}): {card['jobs_finished']} of {judge_after} finished jobs"]
        lines += [f"  {k}: {'not measured yet' if k == 'tokens_per_accepted' else v}" for k, v in card.items() if k != "judge_after"]
        return {"ok": True, "action": "scorecard", "slug": args.slug, "scorecard": card}, lines
    cards = {s["holder"]["slug"]: scorecard(s["holder"]["slug"], jobs, ledger, judge_after) for s in org["seats"] if s.get("holder")}
    lines = [f"{slug}: {c['jobs_finished']} finished, {c['reviewed']} reviewed, first pass {c['first_pass_rate']}" for slug, c in cards.items()]
    return {"ok": True, "action": "scorecard", "scorecards": cards}, lines


COMMANDS = {"init": cmd_init, "roster": cmd_roster, "check": cmd_check, "build": cmd_build, "persona": cmd_persona, "pause": cmd_pause,
            "resume": cmd_resume, "fire": cmd_fire, "hire": cmd_hire, "review": cmd_review, "reviewer": cmd_reviewer, "scorecard": cmd_scorecard,
            "rename": cmd_rename, "later": cmd_later, "found": cmd_found}


class Parser(argparse.ArgumentParser):
    def error(self, message: str) -> NoReturn:  # a usage error is an answer, not a crash
        raise Problem(EXIT_USAGE, message)


def parse(argv: list[str]) -> argparse.Namespace:
    parser = Parser(prog="company.py", description="The company's personnel office (see the module docstring).")
    sub = parser.add_subparsers(dest="command", required=True, parser_class=Parser)
    p = sub.add_parser("init")
    p.add_argument("--name", help="the company's name (default: the example's)")
    p.add_argument("--from", dest="source", help="a roster to start from (default: the shipped example)")
    p.add_argument("--json", action="store_true")
    p = sub.add_parser("rename")
    p.add_argument("--name", required=True, help=f"the company's new name (1 to {MAX_NAME} characters)")
    p.add_argument("--json", action="store_true")
    for name in ("roster", "check", "build", "later", "found"):
        sub.add_parser(name).add_argument("--json", action="store_true")
    p = sub.add_parser("persona")
    p.add_argument("slug")
    p.add_argument("--json", action="store_true")
    p = sub.add_parser("pause")
    p.add_argument("slug")
    p.add_argument("--note")
    p.add_argument("--json", action="store_true")
    p = sub.add_parser("resume")
    p.add_argument("slug")
    p.add_argument("--json", action="store_true")
    p = sub.add_parser("fire")
    p.add_argument("slug")
    p.add_argument("--reason", required=True)
    p.add_argument("--stop-live", action="store_true", help="close the person's running jobs now")
    p.add_argument("--to", help="the staff member who takes over their open work")
    p.add_argument("--json", action="store_true")
    p = sub.add_parser("hire")
    p.add_argument("seat")
    p.add_argument("--name", required=True)
    p.add_argument("--agent", help="catalog persona file name; default: the seat's last holder's")
    p.add_argument("--json", action="store_true")
    p = sub.add_parser("reviewer")
    p.add_argument("job")
    p.add_argument("--json", action="store_true")
    p = sub.add_parser("review")
    p.add_argument("job")
    p.add_argument("verdict")
    p.add_argument("--by", default="", help="who gives the verdict: the job's reviewer, the Chief of Staff, or ceo")
    p.add_argument("--note")
    p.add_argument("--commit", help="the full commit id you reviewed; refused if the job's branch is elsewhere")
    p.add_argument("--escalate", metavar="REASON", help="send it to the CEO (hard-gate items only)")
    p.add_argument("--json", action="store_true")
    p = sub.add_parser("scorecard")
    p.add_argument("slug", nargs="?")
    p.add_argument("--json", action="store_true")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    want_json = "--json" in argv
    command, slug = (argv[0] if argv else None), (argv[1] if len(argv) > 1 and not argv[1].startswith("-") else None)
    try:
        args = parse(argv)
        answer, lines = COMMANDS[args.command](args)
        code = EXIT_OK
    except Problem as exc:
        code = exc.code
        answer = {"ok": False, "action": command, "slug": slug, "message": exc.message, "error": exc.message,
                  "reason": REASONS.get(exc.code, "error"), **exc.fields}
        lines = [f"company.py: {exc.message}", *[f"  - {p}" for p in exc.fields.get("problems", [])]]
    if want_json:
        answer.setdefault("error", None)
        answer.setdefault("reason", None)
        answer.setdefault("slug", slug)
        print(json.dumps(answer, ensure_ascii=False))
    else:
        stream = sys.stdout if code == EXIT_OK else sys.stderr
        print("\n".join(lines), file=stream)
    return code


if __name__ == "__main__":
    sys.exit(main())
