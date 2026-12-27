"""scripts/company.py: the one script that changes the company (the Office).

The roster (company/org.json), the persona files (company/staff, company/alumni) and the ledger
(company/ledger.jsonl) live in a scratch company folder per test; the agent catalog and the dispatch job
folders are scratch copies too, and closing a live job goes to a fake dispatch.py. Nothing here reaches
the operator's company, catalog, jobs or terminals.
"""

from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "company.py"
spec = importlib.util.spec_from_file_location("console_company_script", SCRIPT)
assert spec is not None and spec.loader is not None, SCRIPT
company = importlib.util.module_from_spec(spec)
spec.loader.exec_module(company)

CATALOG = {
    "architect-reviewer": ("Use when reviewing system architecture.", "Read, Grep", "inherit"),
    "code-reviewer": ("Use when reviewing code quality.", "Read, Grep, Glob", "inherit"),
    "frontend-developer": ("Use when building frontend applications.", "Read, Write, Edit", "sonnet"),
    "frontend-reviewer": ("Use when reviewing frontend code.", "Read", "haiku"),
    "penetration-tester": ("Use when testing defenses.", "Read, Bash", "inherit"),
}

ORG = {
    "schema": 1,
    "company": {"name": "Test Industries", "ceo": "You", "motto": "Loyal to Test Industries and its CEO."},
    "rules": {"judge_after": 10, "done_hours": 12},
    "rooms": [
        {"id": "ceo", "name": "Office of the CEO", "kind": "office", "head_seat": "chief-of-staff", "serves_all": True,
         "projects": [], "description": "The CEO and the Chief of Staff."},
        {"id": "tech", "name": "Technology", "kind": "department", "head_seat": "cto", "serves_all": False,
         "projects": ["console"], "description": "Software."},
        {"id": "breakroom", "name": "Breakroom", "kind": "breakroom", "head_seat": None, "serves_all": False,
         "projects": [], "description": "Paused staff wait here."},
    ],
    "seats": [
        {"id": "chief-of-staff", "title": "Chief of Staff", "tier": "management", "room": "ceo", "reports_to": None,
         "holder": {"slug": "avery-fenwick", "name": "Avery Fenwick", "kind": "profile", "agent": "orchestrator",
                    "model": None, "hired_at": "2026-12-26", "status": "active"}},
        {"id": "cto", "title": "Chief Technology Officer", "tier": "management", "room": "tech", "reports_to": None,
         "holder": {"slug": "daniel-kessler", "name": "Daniel Kessler", "kind": "catalog", "agent": "architect-reviewer",
                    "model": "inherit", "hired_at": "2026-12-26", "status": "active"}},
        {"id": "software-lead", "title": "Software Lead", "tier": "middle", "room": "tech", "reports_to": "cto",
         "holder": {"slug": "owen-mercer", "name": "Owen Mercer", "kind": "catalog", "agent": "code-reviewer",
                    "model": "inherit", "hired_at": "2026-12-26", "status": "active"}},
        {"id": "frontend-developer", "title": "Frontend Developer", "tier": "employee", "room": "tech",
         "reports_to": "software-lead",
         "holder": {"slug": "kai-nakamura", "name": "Kai Nakamura", "kind": "catalog", "agent": "frontend-developer",
                    "model": "sonnet", "hired_at": "2026-12-26", "status": "active"}},
    ],
    "alumni": [],
}

FAKE_DISPATCH = r'''
import json, os, sys
log = os.environ["FAKE_DISPATCH_LOG"]
with open(log, "a") as fh:
    fh.write(json.dumps(sys.argv[1:]) + "\n")
print(json.dumps({"ok": True, "name": sys.argv[2], "closed_at": "2026-12-26T14:00:00-04:00"}))
'''


@pytest.fixture
def world(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    cdir, cat, jobs = tmp_path / "company", tmp_path / "catalog", tmp_path / "jobs"
    cdir.mkdir()
    cat.mkdir()
    jobs.mkdir()
    for name, (desc, tools, model) in CATALOG.items():
        (cat / f"{name}.md").write_text(
            f"---\nname: {name}\ndescription: \"{desc}\"\ntools: {tools}\nmodel: {model}\n---\n\nYou are a senior {name}.\n\n## Checklist\n- be careful\n",
            encoding="utf-8")
    (cdir / "org.json").write_text(json.dumps(ORG, indent=2, ensure_ascii=False), encoding="utf-8")
    fake = tmp_path / "fake_dispatch.py"
    fake.write_text(FAKE_DISPATCH, encoding="utf-8")
    monkeypatch.setenv("HEARTBEAT_COMPANY_DIR", str(cdir))
    monkeypatch.setenv("HEARTBEAT_AGENT_CATALOG", str(cat))
    monkeypatch.setenv("HEARTBEAT_DISPATCH_DIR", str(jobs))
    monkeypatch.setenv("HEARTBEAT_DISPATCH_SCRIPT", str(fake))
    monkeypatch.setenv("FAKE_DISPATCH_LOG", str(tmp_path / "dispatch.log"))
    return tmp_path


def run(*args: str) -> tuple[int, dict]:
    """company.main(..., --json) in process: (exit code, the JSON answer)."""
    import contextlib
    import io

    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = company.main([*args, "--json"])
    lines = [line for line in out.getvalue().splitlines() if line.strip()]
    return code, json.loads(lines[-1])


def org(world: Path) -> dict:
    return json.loads((world / "company" / "org.json").read_text(encoding="utf-8"))


def ledger(world: Path) -> list[dict]:
    path = world / "company" / "ledger.jsonl"
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()] if path.exists() else []


def make_job(world: Path, name: str, employee: str | None, *, started: str = "2026-12-26T10:00:00-04:00",
             exit_code: int | None = None, finished_mtime: float | None = None, closed: str | None = None,
             blocked_seen: bool = False, task: str = "Fix the header", project: str = "console") -> Path:
    job = world / "jobs" / name
    job.mkdir()
    meta = {"name": name, "runtime": "claude", "mode": "edit", "cwd": str(world), "project": project, "lane": project,
            "model": None, "address": f"local/{name}", "started_at": started, "closed_at": closed, "error": None,
            "employee": employee, "task": task}
    if blocked_seen:
        meta["blocked_seen"] = True
    (job / "meta.json").write_text(json.dumps(meta), encoding="utf-8")
    if exit_code is not None:
        (job / "exit").write_text(f"{exit_code}\n", encoding="utf-8")
        if finished_mtime is not None:
            os.utime(job / "exit", (finished_mtime, finished_mtime))
    return job


# --------------------------------------------------------------------------- roster, check, personas

def test_slugs_fold_accents_and_spaces():
    assert company.slugify("Avery Fenwick") == "avery-fenwick"
    assert company.slugify("Tomás Reyes") == "tomas-reyes"
    assert company.slugify("  Ana  Colón! ") == "ana-colon"


def test_check_accepts_a_good_org_and_names_each_problem(world: Path):
    code, answer = run("check")
    assert code == 0 and answer["ok"] is True and answer["problems"] == []
    broken = org(world)
    broken["seats"][3]["reports_to"] = "nobody"
    broken["seats"][2]["holder"]["agent"] = "missing-agent"
    broken["seats"][1]["holder"]["slug"] = "owen-mercer"
    (world / "company" / "org.json").write_text(json.dumps(broken), encoding="utf-8")
    code, answer = run("check")
    assert code == 1 and answer["ok"] is False
    text = " | ".join(answer["problems"])
    assert "reports to an unknown seat nobody" in text
    assert "missing-agent" in text and "not in the agent catalog" in text
    assert "owen-mercer holds more than one seat" in text


def test_build_writes_persona_files_with_a_preamble_and_leaves_the_catalog_alone(world: Path):
    before = (world / "catalog" / "frontend-developer.md").read_bytes()
    code, answer = run("build")
    assert code == 0 and answer["written"] == 4
    kai = (world / "company" / "staff" / "kai-nakamura.md").read_text(encoding="utf-8")
    head, body = kai.split("\n---\n", 1)
    assert "name: kai-nakamura" in head
    assert 'description: "Kai Nakamura, Frontend Developer at Test Industries (Technology). Use when building frontend applications."' in head
    assert "tools: Read, Write, Edit" in head and "model: sonnet" in head
    assert "You are Kai Nakamura, Frontend Developer at Test Industries, in the Technology department." in body
    assert "You report to Owen Mercer, Software Lead." in body
    assert "loyal to Test Industries and its CEO" in body
    assert "You are a senior frontend-developer." in body and "## Checklist" in body
    assert (world / "catalog" / "frontend-developer.md").read_bytes() == before
    iris = (world / "company" / "staff" / "avery-fenwick.md").read_text(encoding="utf-8")
    assert "orchestrator" in iris and "Chief of Staff" in iris


def test_persona_prints_the_preamble_and_the_catalog_body_without_frontmatter(world: Path):
    text = company.persona_text(company.load_org(), "kai-nakamura")
    assert text.startswith("You are Kai Nakamura, Frontend Developer at Test Industries")
    assert "---" not in text.splitlines()[0] and "name: frontend-developer" not in text
    assert "You are a senior frontend-developer." in text
    with pytest.raises(company.Problem) as unknown:
        company.persona_text(company.load_org(), "nobody")
    assert unknown.value.code == company.EXIT_UNKNOWN


def test_roster_json_lists_rooms_staff_and_vacancies(world: Path):
    code, answer = run("roster")
    assert code == 0
    assert [r["id"] for r in answer["rooms"]] == ["ceo", "tech", "breakroom"]
    kai = next(s for s in answer["staff"] if s["slug"] == "kai-nakamura")
    assert kai["seat"] == "frontend-developer" and kai["reports_to"] == "owen-mercer" and kai["status"] == "active"
    assert answer["vacancies"] == []


# --------------------------------------------------------------------------- pause, resume, fire, hire

def test_pause_and_resume_flip_the_status_are_recorded_and_refuse_a_repeat(world: Path):
    code, answer = run("pause", "kai-nakamura", "--note", "taking a breather")
    assert code == 0 and answer["action"] == "pause" and "paused" in answer["message"]
    assert org(world)["seats"][3]["holder"]["status"] == "paused"
    assert run("pause", "kai-nakamura")[0] == company.EXIT_CONFLICT
    code, answer = run("resume", "kai-nakamura")
    assert code == 0 and org(world)["seats"][3]["holder"]["status"] == "active"
    assert run("resume", "kai-nakamura")[0] == company.EXIT_CONFLICT
    events = [e["event"] for e in ledger(world)]
    assert events == ["paused", "resumed"] and ledger(world)[0]["note"] == "taking a breather"


def test_fire_needs_a_reason_and_a_known_person(world: Path):
    code, answer = run("fire", "kai-nakamura", "--reason", "   ")
    assert code == company.EXIT_USAGE and answer["reason"] == "usage"
    code, answer = run("fire", "kai-nakamura", "--reason", "x" * 501)
    assert code == company.EXIT_USAGE
    code, answer = run("fire", "nobody", "--reason", "no such person")
    assert code == company.EXIT_UNKNOWN and answer["reason"] == "unknown"
    assert ledger(world) == []


def test_fire_retires_the_persona_vacates_the_seat_and_records_why(world: Path):
    run("build")
    code, answer = run("fire", "kai-nakamura", "--reason", "Kept breaking the build")
    assert code == 0 and answer["ok"] is True and answer["action"] == "fire"
    assert "Kai Nakamura (Frontend Developer) was let go" in answer["message"]
    assert not (world / "company" / "staff" / "kai-nakamura.md").exists()
    retired = (world / "company" / "alumni" / "kai-nakamura.md").read_text(encoding="utf-8")
    assert "You are Kai Nakamura" in retired
    now = org(world)
    assert now["seats"][3]["holder"] is None
    gone = now["alumni"][0]
    assert gone["slug"] == "kai-nakamura" and gone["seat"] == "frontend-developer" and gone["reason"] == "Kept breaking the build"
    assert gone["agent"] == "frontend-developer" and gone["left_at"]
    event = ledger(world)[-1]
    assert event["event"] == "fired" and event["slug"] == "kai-nakamura" and event["reason"] == "Kept breaking the build"
    assert "frontend-developer" in answer["candidates"]
    code, answer = run("roster")
    assert answer["vacancies"][0]["seat"] == "frontend-developer"
    assert answer["vacancies"][0]["candidates"][0] == "frontend-developer"
    assert "frontend-reviewer" in answer["vacancies"][0]["candidates"]


def test_fire_lets_running_jobs_finish_unless_stop_live_closes_them(world: Path):
    make_job(world, "kai-running-1", "kai-nakamura")
    make_job(world, "kai-finished-1", "kai-nakamura", exit_code=0)
    code, answer = run("fire", "kai-nakamura", "--reason", "Too slow")
    assert code == 0 and answer["running_jobs"] == ["kai-running-1"] and answer["stopped_jobs"] == []
    assert "1 running job will finish" in answer["message"]
    assert not (world / "dispatch.log").exists()

    run("hire", "frontend-developer", "--name", "Kai Nakamura")
    code, answer = run("fire", "kai-nakamura", "--reason", "Again", "--stop-live")
    assert code == 0 and answer["stopped_jobs"] == ["kai-running-1"]
    calls = [json.loads(line) for line in (world / "dispatch.log").read_text().splitlines()]
    assert calls == [["close", "kai-running-1", "--json"]]


def test_a_fired_person_cannot_be_fired_twice_and_can_be_hired_again(world: Path):
    run("build")
    run("fire", "kai-nakamura", "--reason", "Off-task")
    code, answer = run("fire", "kai-nakamura", "--reason", "Again")
    assert code == company.EXIT_CONFLICT and "already" in answer["message"]
    code, answer = run("hire", "frontend-developer", "--name", "Kai Nakamura")
    assert code == 0 and answer["slug"] == "kai-nakamura"
    holder = org(world)["seats"][3]["holder"]
    assert holder["agent"] == "frontend-developer" and holder["status"] == "active"
    assert (world / "company" / "staff" / "kai-nakamura.md").exists()
    assert (world / "company" / "alumni" / "kai-nakamura.md").exists()  # the old record is kept
    assert org(world)["alumni"][0]["rehired_at"]


def test_hire_fills_a_vacant_seat_only_and_needs_a_persona(world: Path):
    code, answer = run("hire", "frontend-developer", "--name", "Someone New")
    assert code == company.EXIT_CONFLICT and "Kai Nakamura" in answer["message"]
    assert run("hire", "no-such-seat", "--name", "X Y")[0] == company.EXIT_UNKNOWN
    run("fire", "owen-mercer", "--reason", "Reorganised")
    code, answer = run("hire", "software-lead", "--name", "Mina Park", "--agent", "not-in-catalog")
    assert code == company.EXIT_USAGE and "not in the agent catalog" in answer["message"]
    code, answer = run("hire", "software-lead", "--name", "Mina Park")
    assert code == 0 and org(world)["seats"][2]["holder"]["agent"] == "code-reviewer"
    assert ledger(world)[-1]["event"] == "hired"


# --------------------------------------------------------------------------- reviews and the scorecard

def test_review_records_verdicts_and_refuses_unknown_or_repeated_ones(world: Path):
    make_job(world, "kai-job-1", "kai-nakamura", exit_code=0)
    make_job(world, "loose-job", None, exit_code=0)
    code, answer = run("review", "kai-job-1", "accept", "--note", "looks right")
    assert code == 0 and answer["slug"] == "kai-nakamura" and answer["action"] == "review"
    assert run("review", "kai-job-1", "accept")[0] == company.EXIT_CONFLICT
    assert run("review", "missing-job", "accept")[0] == company.EXIT_UNKNOWN
    assert run("review", "loose-job", "accept")[0] == company.EXIT_UNKNOWN
    assert run("review", "kai-job-1", "approve")[0] == company.EXIT_USAGE
    event = ledger(world)[-1]
    assert event["event"] == "reviewed" and event["job"] == "kai-job-1" and event["verdict"] == "accept"


def test_scorecard_counts_jobs_reviews_blocks_and_cycle_time(world: Path):
    from datetime import datetime

    start = "2026-12-26T10:00:00-04:00"
    t0 = datetime.fromisoformat(start).timestamp()
    make_job(world, "kai-a", "kai-nakamura", started=start, exit_code=0, finished_mtime=t0 + 10 * 60)
    make_job(world, "kai-b", "kai-nakamura", started=start, exit_code=0, finished_mtime=t0 + 20 * 60, blocked_seen=True)
    make_job(world, "kai-c", "kai-nakamura", started=start, exit_code=1, finished_mtime=t0 + 30 * 60)
    make_job(world, "kai-d", "kai-nakamura", started=start)  # still running
    make_job(world, "owen-a", "owen-mercer", started=start, exit_code=0)
    run("review", "kai-a", "accept")
    run("review", "kai-b", "rework")
    run("review", "kai-b", "accept")
    run("review", "kai-c", "override")
    code, answer = run("scorecard", "kai-nakamura")
    assert code == 0
    card = answer["scorecard"]
    assert card["jobs_started"] == 4 and card["jobs_finished"] == 3 and card["judge_after"] == 10
    assert card["reviewed"] == 3 and card["accepted_first_pass"] == 1
    assert card["first_pass_rate"] == 0.33 and card["rework"] == 1 and card["overrides"] == 1
    assert card["blocked"] == 1 and card["blocked_rate"] == 0.25
    assert card["median_cycle_minutes"] == 20.0 and card["tokens_per_accepted"] is None
    empty = company.scorecard("daniel-kessler", company.list_jobs(), company.read_ledger())
    assert empty["jobs_started"] == 0 and empty["first_pass_rate"] is None and empty["median_cycle_minutes"] is None


# --------------------------------------------------------------------------- as a program

def test_the_script_runs_end_to_end_as_a_program(world: Path):
    env = dict(os.environ)
    done = subprocess.run([sys.executable, str(SCRIPT), "fire", "kai-nakamura", "--reason", "Testing the CLI", "--json"],
                          capture_output=True, text=True, env=env, timeout=30, check=False)
    assert done.returncode == 0, done.stderr
    answer = json.loads(done.stdout.strip().splitlines()[-1])
    assert answer["ok"] is True and answer["slug"] == "kai-nakamura"
    bad = subprocess.run([sys.executable, str(SCRIPT), "fire", "Bad Slug!", "--reason", "x", "--json"],
                         capture_output=True, text=True, env=env, timeout=30, check=False)
    assert bad.returncode == company.EXIT_USAGE
    assert json.loads(bad.stdout.strip().splitlines()[-1])["reason"] == "usage"
    roster = subprocess.run([sys.executable, str(SCRIPT), "roster"], capture_output=True, text=True, env=env, timeout=30, check=False)
    assert roster.returncode == 0 and "Technology" in roster.stdout and "Vacant: Frontend Developer" in roster.stdout


EXAMPLE = SCRIPT.parents[1] / "docs" / "reference" / "company" / "org.example.json"


def test_init_starts_a_company_from_an_example_and_never_overwrites_one(world: Path, monkeypatch: pytest.MonkeyPatch):
    fresh = world / "fresh"
    monkeypatch.setenv("HEARTBEAT_COMPANY_DIR", str(fresh))
    example = world / "example.json"
    sample = json.loads(json.dumps(ORG))
    for seat in sample["seats"]:
        if seat.get("holder"):
            seat["holder"]["hired_at"] = None
    example.write_text(json.dumps(sample), encoding="utf-8")
    code, ans = run("init", "--name", "  Acme   Robots ", "--from", str(example))
    assert code == 0, ans
    assert ans["company"] == "Acme Robots" and ans["staff"] == 4 and ans["folder"] == str(fresh)
    made = json.loads((fresh / "org.json").read_text(encoding="utf-8"))
    assert made["company"]["name"] == "Acme Robots" and made["company"]["motto"] == "Loyal to Acme Robots and its CEO."
    assert all(s["holder"]["hired_at"] for s in made["seats"] if s.get("holder"))  # stamped with today
    assert (fresh / "staff" / "kai-nakamura.md").is_file()  # personas built
    code, ans = run("init", "--from", str(example))
    assert code == 4 and ans["reason"] == "conflict"
    code, ans = run("init", "--from", str(world / "missing.json"))
    assert code == 1 and "missing.json" in ans["message"]


def test_the_example_the_kit_ships_is_a_valid_company_without_anyones_projects(world: Path):
    example = json.loads(EXAMPLE.read_text(encoding="utf-8"))
    for seat in example["seats"]:
        holder = seat.get("holder")
        if holder and holder.get("kind") == "catalog":
            (world / "catalog" / f"{holder['agent']}.md").write_text(
                "---\nname: x\ndescription: \"d\"\nmodel: inherit\n---\n\nYou are x.\n", encoding="utf-8")
    assert company.check(example) == []
    assert all(r.get("projects") == [] for r in example["rooms"])
    assert example["alumni"] == [] and example["company"]["ceo"] == "You"
    assert all(s["holder"].get("hired_at") is None for s in example["seats"] if s.get("holder"))



# --------------------------------------------------------------------------- name your business: rename, later


def test_rename_renames_the_company_records_it_and_rewrites_the_personas(world: Path):
    run("build")
    code, ans = run("rename", "--name", "  Acme    Repairs ")
    assert code == 0, ans
    assert ans["ok"] is True and ans["action"] == "rename" and ans["old_name"] == "Test Industries" and ans["name"] == "Acme Repairs"
    assert ans["message"] == "Test Industries is now called Acme Repairs."
    made = org(world)
    assert made["company"]["name"] == "Acme Repairs"
    assert made["company"]["motto"] == "Loyal to Acme Repairs and its CEO."  # the default motto follows the name
    [event] = [e for e in ledger(world) if e["event"] == "renamed"]
    assert event["old_name"] == "Test Industries" and event["new_name"] == "Acme Repairs" and event["at"]
    personas = [p.read_text(encoding="utf-8") for p in sorted((world / "company" / "staff").glob("*.md"))]
    assert personas and all("at Acme Repairs" in text and "Test Industries" not in text for text in personas)  # everyone works for the new name


def test_rename_keeps_a_motto_the_ceo_wrote_himself(world: Path):
    custom = org(world)
    custom["company"]["motto"] = "Fix it right the first time."
    (world / "company" / "org.json").write_text(json.dumps(custom), encoding="utf-8")
    code, ans = run("rename", "--name", "Acme Repairs")
    assert code == 0, ans
    assert org(world)["company"]["motto"] == "Fix it right the first time."


@pytest.mark.parametrize("bad", ["", "   ", "x" * 61, "Acme\x07Repairs", "Acme\nRepairs"])
def test_rename_refuses_a_name_that_is_empty_too_long_or_has_control_characters(world: Path, bad: str):
    code, ans = run("rename", "--name", bad)
    assert code == 2 and ans["reason"] == "usage" and "1 to 60 characters" in ans["message"]
    assert org(world)["company"]["name"] == "Test Industries" and ledger(world) == []


def test_rename_to_the_same_name_or_without_a_company_is_refused(world: Path, monkeypatch: pytest.MonkeyPatch):
    code, ans = run("rename", "--name", "Test Industries")
    assert code == 4 and ans["reason"] == "conflict" and ledger(world) == []
    monkeypatch.setenv("HEARTBEAT_COMPANY_DIR", str(world / "nobody-here"))
    code, ans = run("rename", "--name", "Acme Repairs")
    assert code == 1 and "no company yet" in ans["message"]
    assert not (world / "nobody-here" / "org.json").exists()


def test_later_leaves_a_marker_only_while_there_is_no_company_and_init_clears_it(world: Path, monkeypatch: pytest.MonkeyPatch):
    code, ans = run("later")
    assert code == 4 and ans["reason"] == "conflict"  # a company exists: nothing to put off
    assert not (world / "company" / company.LATER_MARKER).exists()
    fresh = world / "fresh"
    monkeypatch.setenv("HEARTBEAT_COMPANY_DIR", str(fresh))
    code, ans = run("later")
    assert code == 0 and ans["ok"] is True and ans["action"] == "later"
    assert ans["message"] == "Fine: the startup will not ask again. Name your business any time on the Console's Office page."
    marker = fresh / company.LATER_MARKER
    assert marker.is_file() and not (fresh / "org.json").exists()  # "configured" still means org.json exists
    assert run("later")[0] == 0  # saying it twice is fine
    example = world / "example.json"
    example.write_text(json.dumps(ORG), encoding="utf-8")
    code, ans = run("init", "--name", "Acme Repairs", "--from", str(example))
    assert code == 0, ans
    assert not marker.exists()


@pytest.mark.parametrize("bad", ["x" * 61, "Acme\tRepairs"])
def test_init_refuses_a_name_that_is_too_long_or_has_control_characters(world: Path, monkeypatch: pytest.MonkeyPatch, bad: str):
    fresh = world / "fresh"
    monkeypatch.setenv("HEARTBEAT_COMPANY_DIR", str(fresh))
    example = world / "example.json"
    example.write_text(json.dumps(ORG), encoding="utf-8")
    code, ans = run("init", "--name", bad, "--from", str(example))
    assert code == 2 and ans["reason"] == "usage"
    assert not (fresh / "org.json").exists()


def test_init_says_in_one_line_that_the_company_is_open(world: Path, monkeypatch: pytest.MonkeyPatch):
    fresh = world / "fresh"
    monkeypatch.setenv("HEARTBEAT_COMPANY_DIR", str(fresh))
    example = world / "example.json"
    example.write_text(json.dumps(ORG), encoding="utf-8")
    code, ans = run("init", "--name", "Acme Repairs", "--from", str(example))
    assert code == 0 and ans["message"] == "Acme Repairs is open, with 4 staff." and ans["name"] == "Acme Repairs"



def test_without_a_catalog_setting_a_persona_missing_at_home_comes_from_the_kits_own_catalog(world: Path, monkeypatch: pytest.MonkeyPatch):
    """A kit user who skipped installing the agent catalogs can still start the Office: the kit ships them beside console/."""
    kit = world / "kit"
    bundled = kit / "agents" / "claude-code"
    bundled.mkdir(parents=True)
    (bundled / "mechanic.md").write_text("---\nname: mechanic\ndescription: \"Fixes bikes.\"\nmodel: inherit\n---\n\nYou fix bikes.\n", encoding="utf-8")
    home = world / "home"
    (home / ".claude" / "agents").mkdir(parents=True)  # Claude Code's own folder, without the catalog
    monkeypatch.delenv("HEARTBEAT_AGENT_CATALOG")
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setattr(company, "BUNDLED_CATALOG", bundled)
    front, body = company.read_catalog("mechanic")
    assert front["name"] == "mechanic" and "You fix bikes." in body
    assert company.read_catalog("not-anywhere") is None
    (home / ".claude" / "agents" / "mechanic.md").write_text("---\nname: mechanic\ndescription: \"Mine.\"\n---\n\nMy own mechanic.\n", encoding="utf-8")
    assert "My own mechanic." in company.read_catalog("mechanic")[1]  # the user's own file wins
    monkeypatch.setenv("HEARTBEAT_AGENT_CATALOG", str(world / "catalog"))
    assert company.read_catalog("mechanic") is None  # an explicit catalog is the only one
