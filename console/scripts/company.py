#!/usr/bin/env python3
"""The company's personnel office: the one script that changes the staff of the operator's company.

The operator is the CEO. His agents work as named staff in seats of an org chart (`init` starts one from the
example). The Heartbeat Console's Office view reads the files below; every change goes through this script,
the way approvals go through approve.py. Only the CEO fires: the Office view's Fire button runs `fire`, and
the orchestrator runs it only on his word.

  company.py init [--name NAME] [--from FILE] [--json]    start a company from the example roster
  company.py rename --name NAME [--json]                  give the company a new name
  company.py later [--json]                               no company yet, and do not ask at startup again
  company.py roster [--json]                              rooms, staff, vacancies and former staff
  company.py check [--json]                               validate org.json against the agent catalog
  company.py build [--json]                               (re)write staff/<slug>.md for everyone on staff
  company.py persona <slug>                               the persona text dispatch.py puts before a job
  company.py pause <slug> [--note TEXT] [--json]          no new jobs until resumed
  company.py resume <slug> [--json]
  company.py fire <slug> --reason TEXT [--stop-live] [--to SLUG] [--json]
  company.py hire <seat> --name NAME [--agent FILE] [--json]
  company.py review <job> accept|rework|override [--note TEXT] [--json]
  company.py scorecard [<slug>] [--json]

Firing (the plan's protocol): the person is paused; their running jobs finish (their reports stay in the
job folders) unless --stop-live closes them through dispatch.py; their persona file moves to alumni/ so
they can be hired again; the seat stays, vacant, with candidates from the bench; the ledger records why.
Nothing is deleted.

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
  ledger.jsonl      append-only events: hired, fired, paused, resumed, reviewed, renamed
  .name-later       `later` was said: the startup check does not ask for a name (no company yet)
Personas come from the agent catalog ($HEARTBEAT_AGENT_CATALOG, else ~/.claude/agents). Staff jobs are
dispatch.py jobs started with --as <slug> ($HEARTBEAT_DISPATCH_DIR, else ~/.hermes/cache/dispatch).

Exit codes: 0 done, 1 error, 2 usage, 3 unknown person, seat or job, 4 conflict (already so, or taken).
With --json the last line of stdout is one JSON object: {ok, action, slug, message, error, reason, ...}.
"""

from __future__ import annotations

import argparse
import contextlib
import fcntl
import json
import os
import re
import statistics
import subprocess
import sys
import unicodedata
from datetime import datetime
from pathlib import Path
from typing import Any, Iterator, NoReturn

DEFAULT_WORKSPACE = Path(os.environ.get("HEARTBEAT_HOME") or Path(__file__).resolve().parents[2])  # the kit root holds console/

EXIT_OK, EXIT_ERROR, EXIT_USAGE, EXIT_UNKNOWN, EXIT_CONFLICT = 0, 1, 2, 3, 4
REASONS = {EXIT_ERROR: "error", EXIT_USAGE: "usage", EXIT_UNKNOWN: "unknown", EXIT_CONFLICT: "conflict"}
TIERS = ("board", "management", "middle", "employee")
ROOM_KINDS = ("office", "boardroom", "department", "breakroom")
VERDICTS = ("accept", "rework", "override")
SLUG_RE = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,46}[a-z0-9])?$")
JOB_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,31}$")
MAX_REASON = 500
MAX_NAME = 60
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

def load_org(cdir: Path | None = None) -> dict[str, Any] | None:
    path = (cdir or company_dir()) / "org.json"
    try:
        org = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as exc:
        raise Problem(EXIT_ERROR, f"cannot read {path}: {exc}") from exc
    if not isinstance(org, dict) or not isinstance(org.get("seats"), list):
        raise Problem(EXIT_ERROR, f"{path} has no seats list")
    org.setdefault("rooms", [])
    org.setdefault("alumni", [])
    org.setdefault("rules", {})
    return org


def require_org(cdir: Path | None = None) -> dict[str, Any]:
    org = load_org(cdir)
    if org is None:
        raise Problem(EXIT_ERROR, f"no company yet: {(cdir or company_dir()) / 'org.json'} is missing")
    return org


def save_org(org: dict[str, Any], cdir: Path) -> None:
    path = cdir / "org.json"
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(org, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(tmp, path)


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


def write_persona(cdir: Path, org: dict[str, Any], seat: dict[str, Any]) -> Path:
    path = cdir / "staff" / f"{seat['holder']['slug']}.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(persona_file_text(org, seat), encoding="utf-8")
    return path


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
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return events
    for line in lines:
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if isinstance(event, dict):
            events.append(event)
    return events


def append_ledger(cdir: Path, event: dict[str, Any]) -> dict[str, Any]:
    event = {"at": now_iso(), **event}
    with open(cdir / "ledger.jsonl", "a", encoding="utf-8") as fh:
        fh.write(json.dumps(event, ensure_ascii=False) + "\n")
    return event


def list_jobs(ddir: Path | None = None) -> list[dict[str, Any]]:
    """Every dispatch job folder's meta.json, plus `exit` (one-shot exit code) and `finished_at`, oldest first."""
    root = ddir or dispatch_dir()
    jobs: list[dict[str, Any]] = []
    try:
        entries = sorted(root.iterdir())
    except OSError:
        return jobs
    for job in entries:
        try:
            meta = json.loads((job / "meta.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(meta, dict) or not meta.get("name"):
            continue
        exit_path = job / "exit"
        try:
            meta["exit"] = int(exit_path.read_text(encoding="utf-8").strip())
            meta["finished_at"] = datetime.fromtimestamp(exit_path.stat().st_mtime).astimezone().isoformat(timespec="seconds")
        except (OSError, ValueError):
            meta["exit"] = None
            meta["finished_at"] = meta.get("closed_at")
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


def running(job: dict[str, Any]) -> bool:
    return job.get("exit") is None and not job.get("closed_at")


def scorecard(slug: str, jobs: list[dict[str, Any]], ledger: list[dict[str, Any]], judge_after: int = 10) -> dict[str, Any]:
    """The D6 measures for one person, from their dispatch jobs and the CEO's reviews. Nothing acts on it."""
    mine = [j for j in jobs if j.get("employee") == slug]
    verdicts = reviews_by_job(ledger)
    reviewed = [verdicts[j["name"]] for j in mine if j["name"] in verdicts]
    finished = [j for j in mine if not running(j)]
    cycles = []
    for j in finished:
        start, end = parse_iso(j.get("started_at")), parse_iso(j.get("finished_at"))
        if start is not None and end is not None and end >= start:
            cycles.append((end - start) / 60.0)
    blocked = sum(1 for j in mine if j.get("blocked_seen"))
    first_pass = sum(1 for v in reviewed if v and v[0] == "accept")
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
        raise Problem(EXIT_USAGE, f"{slug!r} is not a staff name (a-z, 0-9 and dashes, like kai-nakamura)")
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
        save_org(org, cdir)
        written = [write_persona(cdir, org, seat) for seat in org["seats"] if seat.get("holder")]
        (cdir / LATER_MARKER).unlink(missing_ok=True)  # named now: the startup check has nothing to ask
    title = company_name(org)
    return ({"ok": True, "action": "init", "company": title, "name": title, "staff": len(written), "folder": str(cdir),
             "message": f"{title} is open, with {len(written)} staff."},
            [f"{title} is open with {len(written)} staff: {cdir / 'org.json'}",
             "See them in the Console's Office view, or run `company.py roster`."])


def cmd_rename(args: argparse.Namespace) -> tuple[dict[str, Any], list[str]]:
    """Give the company a new name: org.json, the default motto, every persona file, and a `renamed` event."""
    name = business_name(args.name)
    cdir = company_dir()
    with locked(cdir):
        org = require_org(cdir)
        old = company_name(org)
        if name == old:
            raise Problem(EXIT_CONFLICT, f"the company is already called {name}")
        block = dict(org.get("company") or {})
        if not block.get("motto") or block.get("motto") == default_motto(old):
            block["motto"] = default_motto(name)
        block["name"] = name
        org["company"] = block
        save_org(org, cdir)
        for seat in org["seats"]:
            if seat.get("holder"):
                write_persona(cdir, org, seat)
        append_ledger(cdir, {"event": "renamed", "old_name": old, "new_name": name})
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
        org = require_org(cdir)
        seat = _person(org, args.slug)
        holder = seat["holder"]
        if holder.get("status", "active") == status:
            raise Problem(EXIT_CONFLICT, f"{holder['name']} is already {status}")
        holder["status"] = status
        save_org(org, cdir)
        event: dict[str, Any] = {"event": "paused" if status == "paused" else "resumed", "slug": holder["slug"], "name": holder["name"]}
        if getattr(args, "note", None):
            event["note"] = args.note.strip()
        append_ledger(cdir, event)
    message = (f"{holder['name']} is paused: no new jobs until resumed" if status == "paused"
               else f"{holder['name']} is back at work")
    return {"ok": True, "action": "pause" if status == "paused" else "resume", "slug": holder["slug"], "message": message}, [message]


def cmd_pause(args: argparse.Namespace) -> tuple[dict[str, Any], list[str]]:
    return _set_status(args, "paused")


def cmd_resume(args: argparse.Namespace) -> tuple[dict[str, Any], list[str]]:
    return _set_status(args, "active")


def close_job(name: str) -> tuple[bool, str]:
    """dispatch.py close <name>: (closed, note)."""
    try:
        done = subprocess.run([sys.executable, str(dispatch_script()), "close", name, "--json"], capture_output=True,
                              text=True, timeout=60, stdin=subprocess.DEVNULL, check=False)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return False, str(exc)
    return done.returncode == 0, (done.stdout.strip().splitlines() or [done.stderr.strip()])[-1][:300]


def cmd_fire(args: argparse.Namespace) -> tuple[dict[str, Any], list[str]]:
    reason = (args.reason or "").strip()
    if not reason or len(reason) > MAX_REASON:
        raise Problem(EXIT_USAGE, f"say why, in 1 to {MAX_REASON} characters (--reason)")
    cdir = company_dir()
    with locked(cdir):
        org = require_org(cdir)
        seat = _person(org, args.slug)
        holder = seat["holder"]
        if args.to and find_staff(org, args.to) is None:
            raise Problem(EXIT_UNKNOWN, f"cannot hand the work to {args.to}: nobody on staff has that name")
        holder["status"] = "paused"  # step 1: no new jobs from here on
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
        card = scorecard(holder["slug"], list_jobs(), read_ledger(cdir), int(org["rules"].get("judge_after", 10)))
        org["alumni"].append({"slug": holder["slug"], "name": holder["name"], "title": seat["title"], "seat": seat["id"],
                              "kind": holder.get("kind", "catalog"), "agent": holder.get("agent"), "model": holder.get("model"),
                              "hired_at": holder.get("hired_at"), "left_at": left_at, "reason": reason,
                              "handed_to": args.to, "persona_file": str(retired.relative_to(cdir)), "scorecard": card})
        seat["holder"] = None
        save_org(org, cdir)
        append_ledger(cdir, {"event": "fired", "slug": holder["slug"], "name": holder["name"], "seat": seat["id"],
                             "title": seat["title"], "reason": reason, "running_jobs": left, "stopped_jobs": stopped,
                             "failed_to_stop": failed, "handed_to": args.to})
    bench = candidates(holder.get("agent"), seat["title"])
    parts = [f"{holder['name']} ({seat['title']}) was let go: {reason}."]
    if stopped:
        parts.append(f"Stopped {len(stopped)} running job{'s' if len(stopped) != 1 else ''}.")
    if left:
        parts.append(f"{len(left)} running job{' will' if len(left) == 1 else 's will'} finish; the reports stay in the job folders.")
    if failed:
        parts.append(f"Could not stop: {'; '.join(failed)}.")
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
        org = require_org(cdir)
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
        save_org(org, cdir)
        write_persona(cdir, org, seat)
        append_ledger(cdir, {"event": "hired", "slug": slug, "name": name, "seat": seat["id"], "title": seat["title"], "agent": agent})
    message = f"{name} is the new {seat['title']} ({agent})"
    return {"ok": True, "action": "hire", "slug": slug, "message": message}, [message]


def cmd_review(args: argparse.Namespace) -> tuple[dict[str, Any], list[str]]:
    if not JOB_RE.match(args.job or ""):
        raise Problem(EXIT_USAGE, f"{args.job!r} is not a job name")
    if args.verdict not in VERDICTS:
        raise Problem(EXIT_USAGE, f"the verdict is one of {', '.join(VERDICTS)}")
    cdir = company_dir()
    with locked(cdir):
        org = require_org(cdir)
        job = next((j for j in list_jobs() if j.get("name") == args.job), None)
        if job is None or not job.get("employee"):
            raise Problem(EXIT_UNKNOWN, f"no staff job is called {args.job}")
        slug = str(job["employee"])
        previous = reviews_by_job(read_ledger(cdir)).get(args.job, [])
        if previous and previous[-1] == args.verdict:
            raise Problem(EXIT_CONFLICT, f"{args.job} already has the verdict {args.verdict}")
        seat = find_staff(org, slug)
        who = seat["holder"]["name"] if seat else next((a["name"] for a in org["alumni"] if a.get("slug") == slug), slug)
        event: dict[str, Any] = {"event": "reviewed", "job": args.job, "slug": slug, "name": who, "verdict": args.verdict}
        if args.note:
            event["note"] = args.note.strip()[:MAX_REASON]
        append_ledger(cdir, event)
    words = {"accept": "accepted", "rework": "sent back for rework", "override": "recorded as overruled"}[args.verdict]
    message = f"{who}'s job {args.job} was {words}"
    return {"ok": True, "action": "review", "slug": slug, "job": args.job, "verdict": args.verdict, "message": message}, [message]


def cmd_scorecard(args: argparse.Namespace) -> tuple[dict[str, Any], list[str]]:
    org = require_org()
    judge_after = int(org["rules"].get("judge_after", 10))
    jobs, ledger = list_jobs(), read_ledger()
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
            "resume": cmd_resume, "fire": cmd_fire, "hire": cmd_hire, "review": cmd_review, "scorecard": cmd_scorecard,
            "rename": cmd_rename, "later": cmd_later}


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
    for name in ("roster", "check", "build", "later"):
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
    p = sub.add_parser("review")
    p.add_argument("job")
    p.add_argument("verdict")
    p.add_argument("--note")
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
