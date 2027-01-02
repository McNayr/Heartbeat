#!/usr/bin/env python3
"""Who may run what: counts the jobs a policy would refuse. NOTHING IS ENFORCED: every job starts all the same.

  policy.py        what was counted so far, and whether the policy can be read (exit 1 when not)

scripts/dispatch.py calls `record` for each job it is about to start. That writes one line to
<jobs>/.trust/policy-checks.jsonl: the job's risk class, the person's tier, the project's certified level, and whether
the policy would refuse it and why.

The policy is <company>/policy.json. Where there is none, config/policy.example.json is counted with, an example that
nobody has decided; `policy` in each line names the file and `policy_sha` its content. One that is there but cannot be
used is reported, never replaced by the example: the line then has `would_refuse` null.

Risk classes: R0 reads only, R1 a reversible edit in one project, R2 local but wider, R3 can change trust files, R4 a
CEO gate. `least_class` takes the least a job has from its mode and folder; whoever starts it may say more, never less.
It knows only what the job could reach, not what it will do. R4 cannot be seen from a folder.

The project comes from the folder (its worktree's main checkout, and the homes in PROJECTS.md), never from --project. Its
level is that of its row in AUTONOMY.md. Stdlib only.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import re
import sys
from collections import Counter
from pathlib import Path
from typing import Any

CLASSES = ("R0", "R1", "R2", "R3", "R4")
NOBODY = "none"  # the tier of a job without --as
TIERS = ("board", "management", "middle", "employee", NOBODY)  # company.py's, and NOBODY
LEVELS = ("0", "1", "2", "3", "4", "5")
UNLISTED = 1  # AUTONOMY.md: a project not in the register is Level 1
WORKSPACE_PROJECT = "Heartbeat OS"  # the workspace's own row in the register; PROJECTS.md gives it no home
EXAMPLE = Path(__file__).resolve().parents[1] / "config" / "policy.example.json"
LOG_NAME = "policy-checks.jsonl"


def _load(name: str) -> Any:
    spec = importlib.util.spec_from_file_location(f"policy_{name}", Path(__file__).resolve().with_name(f"{name}.py"))
    assert spec is not None and spec.loader is not None, name
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


trust = _load("trust")


class Problem(Exception):
    """Why the policy cannot be used, in words for the person."""


# --------------------------------------------------------------------------- the policy


def _once(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    """A JSON object whose keys come once: of two limits for one tier, a reader sees the first and JSON takes the last."""
    found = dict(pairs)
    if len(found) != len(pairs):
        raise ValueError("a key is there twice")
    return found


def policy_path(company: Path) -> Path:
    path = company / "policy.json"
    try:
        os.lstat(path)
    except (FileNotFoundError, NotADirectoryError):
        return EXAMPLE
    except OSError:
        pass  # it may be there: reading it says what is wrong
    return path


def load(path: Path) -> tuple[dict[str, Any], str]:
    """(the policy in this file, a short hash of its content). Problem when any part of it cannot be used."""
    try:
        text = trust._read_text(path)
        policy = json.loads(text, object_pairs_hook=_once)
    except FileNotFoundError as exc:
        raise Problem(f"{path} is not there, or cannot be read") from exc
    except (OSError, ValueError, RecursionError) as exc:
        raise Problem(f"cannot read {path}: {exc}") from exc
    if not isinstance(policy, dict):
        raise Problem(f"{path} does not hold a JSON object")
    unknown = sorted(set(policy) - {"version", "about", "enforced", "tiers", "levels"})
    if unknown:
        raise Problem(f"{path} has keys this version does not know: {', '.join(unknown)}")
    if type(policy.get("version")) is not int or policy["version"] != 1:
        raise Problem(f"version in {path} must be 1")
    if policy.get("enforced") is not False:
        raise Problem(f"enforced in {path} must be false: this version only counts and refuses nothing")
    for key, names in (("tiers", TIERS), ("levels", LEVELS)):
        limits = policy.get(key)
        if not isinstance(limits, dict) or set(limits) != set(names):
            raise Problem(f"{key} in {path} must give a limit for each of {', '.join(names)}, and for nothing else")
        for name, limit in limits.items():
            if limit not in CLASSES[:-1]:
                raise Problem(f"{key}.{name} in {path} must be one of {', '.join(CLASSES[:-1])}, not {limit!r} (R4 is a CEO gate)")
    return policy, hashlib.sha256(text.encode("utf-8")).hexdigest()[:12]


def refusals(policy: dict[str, Any], tier: str | None, level: int | None, risk: str) -> list[str]:
    """Why this policy would refuse such a job; empty when it would not. What cannot be told is never allowed."""
    if risk == CLASSES[-1]:
        return ["R4 is a CEO gate"]
    found = []
    for kind, limits, name in (("tier", policy["tiers"], tier), ("project level", policy["levels"], None if level is None else str(level))):
        limit = limits.get(name)
        if limit is None:
            found.append(f"the {kind} is not known")
        elif CLASSES.index(risk) > CLASSES.index(limit):
            found.append(f"{risk} is above {limit}, the limit of {kind} {name}")
    return found


# --------------------------------------------------------------------------- the job


def least_class(mode: str, cwd: Path) -> tuple[str, str]:
    """(the least risk class of a job in this folder, why).

    An empty or broken .git is no repository (`trust.repository_of`): an edit job there is R2, not R1. For a session this
    answer became laxer: only its own folder is then searched for trust files, no longer all below that .git, so it can be
    R2 where it was R3. Security accepted that while the policy only counts, and decides on it again before the policy
    ever refuses a job."""
    if mode == "ask":
        return "R0", "it only reads"
    checkout = trust.repository_of(cwd)
    # an edit job is held to its folder; a session is not, so its whole checkout counts
    folder = checkout.root if checkout and mode == "session" else cwd
    try:
        # also those that are only watched, such as guard.py: they refuse no job, but a change to one gets a Security review
        held = next((path for path, _refuse in trust.trust_files(folder)), None)
    except trust.TooBig as exc:
        return "R3", f"it may reach trust files: {exc}"
    if held is not None:
        return "R3", f"it can change trust files, such as {held.relative_to(folder)}"
    if checkout is None:
        return "R2", "its folder is in no whole git repository, so it is not one project whose changes can be undone"
    return "R1", "it can change one checkout without trust files"


def raised(least: str, asked: str | None) -> str:
    """The class that counts: the one asked for when it is higher, else the least one."""
    if asked is None:
        return least
    if asked not in CLASSES:
        raise Problem(f"a risk class is one of {', '.join(CLASSES)}, not {asked!r}")
    return max(least, asked, key=CLASSES.index)


def _text(path: Path) -> str | None:
    """A file's text; None when nothing is there. OSError or ValueError when something is and it cannot be read."""
    try:
        os.lstat(path)
    except (FileNotFoundError, NotADirectoryError):
        return None
    return trust._read_text(path)


def _homes(projects: str) -> dict[Path, str]:
    """{home: project} of PROJECTS.md: a `### Name` and the `- Home:` line below it."""
    found, name = {}, None
    for line in map(str.strip, projects.splitlines()):
        if line.startswith("#"):
            name = line[4:].strip() if line.startswith("### ") else None
        elif name and (home := re.match(r"(?i)-\s*Home:\s*`?([^`]+)", line)):
            found[Path(home[1].strip()).expanduser().resolve()] = name
    return found


def _levels(autonomy: str) -> dict[str, int | None]:
    """{project in small letters: certified level} of the register in AUTONOMY.md. None: its row names no one level."""
    found: dict[str, int | None] = {}
    section = re.search(r"(?ims)^##[ \t]+Register[ \t]*$(.*?)(?=^##[ \t]|\Z)", autonomy)
    for line in (section[1] if section else "").splitlines():
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
        name = cells[0].strip("*").strip().lower()
        if not line.lstrip().startswith("|") or len(cells) < 2 or name in ("", "project") or not set(name) - set("-: "):
            continue
        number = re.match(r"\d+", cells[1])
        level = int(number[0]) if number else None
        found[name] = level if found.get(name, level) == level else None
    return found


def project_level(cwd: Path, workspace: Path) -> tuple[str | None, int | None, str | None]:
    """(project, its certified level, why the level is not known). A folder of no listed project has the level of `all
    others`, and so has every folder where there is no register."""
    checkout = trust.checkout_of(cwd)
    place = checkout.main / cwd.relative_to(checkout.root) if checkout else cwd
    try:
        projects, autonomy = _text(workspace / "PROJECTS.md"), _text(workspace / "AUTONOMY.md")
    except (OSError, ValueError) as exc:
        return None, None, f"PROJECTS.md or AUTONOMY.md cannot be read ({type(exc).__name__})"
    homes = {workspace.resolve(): WORKSPACE_PROJECT, **_homes(projects or "")}
    project = next((homes[folder] for folder in (place, *place.parents) if folder in homes), None)
    if autonomy is None:
        return project, UNLISTED, None
    levels = _levels(autonomy)
    if not levels:
        return project, None, "AUTONOMY.md has no register that can be read"
    level = levels.get((project or "").lower(), levels.get("all others", UNLISTED))
    return project, level, None if level is not None else f"the register gives no level for {project or 'all others'}"


# --------------------------------------------------------------------------- the log


def log_path(jobs: Path) -> Path:
    return jobs / ".trust" / LOG_NAME


def _append(path: Path, row: dict[str, Any]) -> None:
    """One line in one write, so that two starts at once do not mix. O_NONBLOCK: a pipe in its place fails, not hangs."""
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
    try:
        os.write(fd, (json.dumps(row) + "\n").encode())
    finally:
        os.close(fd)


def record(jobs: Path, name: str, mode: str, cwd: Path, workspace: Path, company: Path, employee: str | None = None,
           tier: str | None = None, asked: str | None = None) -> str | None:
    """Writes down what the policy says of a job that is about to start. Returns what is wrong with the policy, or None.
    It decides nothing: the caller starts the job whatever this returns or raises."""
    least, class_why = least_class(mode, cwd)
    tier = tier if employee is not None else NOBODY
    project, level, level_problem = project_level(cwd, workspace)
    path, wrong = policy_path(company), None
    row = {"at": trust._now(), "job": name, "mode": mode, "employee": employee, "tier": tier, "project": project, "level": level,
           "least_class": least, "class": least, "class_why": class_why, "policy": str(path), "policy_sha": None, "enforced": False,
           "would_refuse": None, "reasons": [], "problems": [level_problem] if level_problem else []}
    try:
        row["class"] = raised(least, asked)
        policy, row["policy_sha"] = load(path)
        row["reasons"] = refusals(policy, tier, level, row["class"])
        row["would_refuse"] = bool(row["reasons"])
    except Problem as exc:
        wrong = str(exc)
        row["problems"].append(wrong)
    _append(log_path(jobs), row)
    return wrong


def counted(text: str) -> dict[str, Any]:
    """The log in numbers: {starts, would_refuse, not_judged, unreadable, reasons, problems}."""
    rows, unreadable = [], 0
    for line in text.splitlines():
        try:
            row = json.loads(line)
            rows.append((row["would_refuse"], list(map(str, row["reasons"])), list(map(str, row["problems"]))))
        except (ValueError, LookupError, TypeError, RecursionError):
            unreadable += 1
    return {"starts": len(rows), "would_refuse": sum(said is True for said, _r, _p in rows),
            "not_judged": sum(said is None for said, _r, _p in rows), "unreadable": unreadable,
            "reasons": Counter(reason for _s, reasons, _p in rows for reason in reasons),
            "problems": Counter(problem for _s, _r, problems in rows for problem in problems)}


def main() -> int:
    company = _load("company")
    path, log, code = policy_path(company.company_dir()), log_path(company.dispatch_dir()), 0
    print("Nothing is enforced: these are the jobs the policy would refuse. This policy stopped none of them.")
    print(f"policy: {path}{' (an example, not decided)' if path == EXAMPLE else ''}")
    try:
        load(path)
    except Problem as exc:
        print(f"PROBLEM: {exc}")
        code = 1
    try:
        text = _text(log)
    except (OSError, ValueError) as exc:
        print(f"PROBLEM: cannot read {log}: {type(exc).__name__}")
        return 1
    if text is None:
        print(f"no job counted yet ({log} is not there)")
        return code
    found = counted(text)
    print(f"{found['starts']} jobs: {found['would_refuse']} would be refused, {found['not_judged']} not judged; "
          f"{found['unreadable']} lines cannot be read")
    for title in ("reasons", "problems"):
        for words, times in found[title].most_common():
            print(f"  {title[:-1]}, {times} x: {words}")
    return code


if __name__ == "__main__":
    sys.exit(main())
