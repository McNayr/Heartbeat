#!/usr/bin/env python3
"""Archive the worktrees of branches that were merged and accepted over 24 h ago (Heartbeat Next Phase 4).

  worktree_sweep.py [--apply] [--json]

Without --apply it only says what it would do. With it, each candidate gets the tag archive/<folder name> on its
tip and then `git worktree remove` (never --force). The branch stays. Nothing else is deleted or moved.

A worktree is archived only when all of this holds; otherwise it is skipped, with the reason:
  - a linked worktree of the main checkout, on a branch, not locked, with an intact .git pointer;
  - merged: its tip came into main through a merge, over 24 h ago (a branch with no commits of its own is not);
  - reviewed: the accept merge_gate.py asks for (find_review), over 24 h ago;
  - not running: no dispatch job without an exit or a close, and no process, has its folder in it;
  - clean: nothing staged, changed, untracked or hidden from status, and no ignored file beyond rebuildable
    caches (an ignored .env or data file would go with the folder).

Exit codes: 0 done · 1 a removal failed · 4 a merge or another sweep is running · 5 refused · 64 usage.
HEARTBEAT_CONSOLE_MAIN names the main checkout, as for merge_gate.py. Stdlib only.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, TextIO

_spec = importlib.util.spec_from_file_location("sweep_merge_gate", Path(__file__).resolve().with_name("merge_gate.py"))
assert _spec is not None and _spec.loader is not None
gate = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = gate
_spec.loader.exec_module(gate)

MIN_AGE = 24 * 3600
REMOVE_TIMEOUT = 600  # removing a large folder takes longer than other git calls
CACHE_NAMES = {"__pycache__", "node_modules", ".venv", "dist", ".pytest_cache", ".vite", ".ruff_cache"}
CACHE_SUFFIXES = (".pyc", ".tsbuildinfo", ".egg-info")
PROC = Path("/proc")


class Skip(Exception):
    """This worktree stays, for the reason given."""


def process_cwds() -> list[Path]:
    """The working folder of every process we may look at (Linux; empty where there is no /proc)."""
    found = []
    for entry in PROC.glob("[0-9]*"):
        try:
            found.append(Path(os.readlink(entry / "cwd")))
        except OSError:
            continue
    return found


def check_not_running(wt: Path) -> None:
    for job in gate.company.list_jobs():
        if gate.company.running(job) and gate.inside(job.get("cwd"), wt):
            raise Skip(f"running: job {job['name']}")
    if any(cwd.is_relative_to(wt) for cwd in process_cwds()):
        raise Skip("running: a process is working in it")


def check_clean(wt: Path) -> None:
    if gate.changed_paths(wt):
        raise Skip("dirty: uncommitted or untracked files")
    # assume-unchanged (lower case) and skip-worktree (S) hide edits from status
    if any(line[:1].islower() or line[:1] == "S" for line in gate.git(wt, "ls-files", "-v").splitlines()):
        raise Skip("dirty: files are hidden from git status (assume-unchanged or skip-worktree)")
    # --untracked-files is named: with status.showUntrackedFiles=no, git would list no ignored file either
    listed = gate.git(wt, "status", "--porcelain", "-z", "--ignored", "--untracked-files=normal")
    for field in listed.split("\0"):
        if not field.startswith("!! "):
            continue
        name = Path(field[3:]).name
        if name not in CACHE_NAMES and not name.endswith(CACHE_SUFFIXES):
            raise Skip(f"dirty: ignored file that removal would delete: {field[3:]}")


def merged_at(main: Path, tip: str, main_sha: str) -> int:
    """When the tip came into main through a merge."""
    if gate.git_run(main, "merge-base", "--is-ancestor", tip, main_sha).returncode != 0:
        raise Skip("not merged into main")
    if tip in gate.git(main, "rev-list", "--first-parent", main_sha).split():
        raise Skip("not merged: the branch has no commits of its own in main")
    for commit in gate.git(main, "rev-list", "--first-parent", "--reverse", main_sha, f"^{tip}").split():
        if gate.git_run(main, "merge-base", "--is-ancestor", tip, commit).returncode == 0:
            return int(gate.git(main, "show", "-s", "--format=%ct", commit).strip())
    raise Skip("not merged: no merge commit found for it")


def judge(main: Path, entry: dict[str, str], main_sha: str, now: float) -> None:
    """Return when the worktree may be archived; raise Skip otherwise."""
    if "locked" in entry:
        raise Skip("locked")
    if "prunable" in entry:
        raise Skip("its folder is missing")
    ref = entry.get("branch", "")
    if not ref.startswith("refs/heads/") or ref == f"refs/heads/{gate.MAIN_BRANCH}":
        raise Skip("not on a work branch")
    try:  # read as text and checked against main's own records before git runs inside the folder
        wt, branch = gate.sandbox.resolve_worktree(entry["worktree"], main)
    except gate.sandbox.Refused as exc:
        raise Skip(str(exc)) from None
    if Path(__file__).resolve().is_relative_to(wt):
        raise Skip("running: this sweep runs from it")
    tip = entry["HEAD"]
    if now - merged_at(main, tip, main_sha) < MIN_AGE:
        raise Skip("merged less than 24 h ago")
    try:
        review = gate.find_review(branch, wt, gate.newest_commit(main, "-1", tip))
    except gate.Stop as exc:
        raise Skip(f"unreviewed: {exc.message}") from None
    if now - review["accepted_at"] < MIN_AGE:
        raise Skip("reviewed less than 24 h ago")
    check_not_running(wt)
    check_clean(wt)


def tag_for(main: Path, folder: str, tip: str) -> tuple[str, bool]:
    """(the tag to use, whether it exists already). A tag is never moved."""
    for name in (f"archive/{folder}", f"archive/{folder}-{tip[:9]}"):
        found = gate.git_run(main, "rev-parse", "--verify", "--quiet", f"refs/tags/{name}^{{commit}}")
        if found.returncode != 0:
            return name, False
        if found.stdout.strip() == tip:
            return name, True
    raise Skip(f"the tags archive/{folder} and archive/{folder}-{tip[:9]} point elsewhere")


def sweep(apply: bool, rows: list[dict[str, Any]], now: float) -> int:
    main = gate.main_checkout()
    code = gate.EXIT_OK
    with gate.merge_lock(main):
        main_sha = gate.git(main, "rev-parse", f"refs/heads/{gate.MAIN_BRANCH}").strip()
        for entry in gate.worktrees(main)[1:]:  # [0] is the main checkout
            row: dict[str, Any] = {"path": entry["worktree"], "branch": entry.get("branch", "").removeprefix("refs/heads/"),
                                   "action": "skip", "reason": "", "tag": None}
            rows.append(row)
            try:
                judge(main, entry, main_sha, now)
                tag, exists = tag_for(main, Path(entry["worktree"]).name, entry["HEAD"])
                row.update(action="would archive", tag=tag)
                if not apply:
                    continue
                if not exists:
                    gate.git(main, "-c", "tag.gpgSign=false", "tag", tag, entry["HEAD"])
                check_not_running(Path(entry["worktree"]).resolve())  # again, just before the folder goes
                try:
                    done = gate.git_run(main, "worktree", "remove", entry["worktree"], timeout=REMOVE_TIMEOUT)
                except subprocess.TimeoutExpired:
                    row.update(action="failed", reason=f"git worktree remove did not finish within {REMOVE_TIMEOUT} s; "
                                                       "the folder may be partly removed")
                    code = gate.EXIT_FAILED
                    continue
                if done.returncode != 0:
                    row.update(action="failed", reason=gate.company.trust.hidden_said(done.stderr.strip())[-300:])
                    code = gate.EXIT_FAILED
                else:
                    row["action"] = "archived"
            except Skip as exc:
                row.update(action="skip", reason=str(exc))
            except (gate.Stop, OSError, subprocess.TimeoutExpired) as exc:  # one bad worktree does not stop the rest
                row.update(action="skip", reason=f"could not be checked: {exc}")
    return code


def main(argv: list[str] | None = None, out: TextIO | None = None, err: TextIO | None = None) -> int:
    raw = list(sys.argv[1:] if argv is None else argv)
    out, err = out or sys.stdout, err or sys.stderr
    as_json = "--json" in raw
    rows: list[dict[str, Any]] = []
    error = None
    apply = False
    try:
        parser = gate._Parser(prog="worktree_sweep.py", allow_abbrev=False,
                              description="Archive merged and reviewed worktrees.")
        parser.add_argument("--apply", action="store_true", help="act; without it nothing changes")
        parser.add_argument("--json", action="store_true")
        apply = parser.parse_args(raw).apply
        code = sweep(apply, rows, time.time())
    except gate.Stop as exc:
        code, error = exc.code, exc.message
    except Exception as exc:  # noqa: BLE001 - an answer, never a traceback
        code, error = gate.EXIT_FAILED, f"unexpected {type(exc).__name__}: {exc}"
    if as_json:
        print(json.dumps({"ok": code == 0, "exit": code, "error": error, "dry_run": not apply, "worktrees": rows}),
              file=out)
        return code
    for row in rows:
        why = f": {row['reason']}" if row["reason"] else f" (tag {row['tag']})"
        print(f"{row['action']:<14} {row['path']} [{row['branch'] or 'detached'}]{why}", file=out)
    if error:
        print(f"worktree_sweep: {error}", file=err)
    elif not apply:
        print("worktree_sweep: dry run, nothing changed (--apply to archive)", file=out)
    return code


if __name__ == "__main__":
    raise SystemExit(main())
