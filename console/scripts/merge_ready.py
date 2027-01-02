#!/usr/bin/env python3
"""Which jobs must have ended before a branch is merged, and which may go on (docs/TRUST_GUARD.md, "Which jobs must have
ended before a merge").

  merge_ready.py <branch> [--repo FOLDER] [--into main] [--json]

The rule is Cameron Wells's table (2027-01-02). "Ended" means ended and closed.

  1  any branch                                          the builder and reviewer jobs on that branch
  2  new content in files already watched                nothing else
  3  more files on the watch list                        nothing else, if they are committed and unchanged in the live checkout
  4  dispatch.py, trust.py or company.py, same commands  also any job still starting (no go-used file yet)
     and records
  5  a shorter watch list, a changed record format or    every job and session, ask jobs too
     go/check/permit command, or undoing a guard change

When it cannot tell, every job must have ended. "Same commands and records" is judged from the text of the scripts: all
that the functions in ROOTS use is the same before and after, comments and docstrings aside. Anything else is "cannot
tell".

It reads git, the job folders and the live files, and writes nothing. No code of the branch is run.

Exit codes: 0 no job has to end first · 2 some job has to end first · 1 it could not look at all (then every job must
have ended) · 64 usage. Stdlib only.
"""

from __future__ import annotations

import argparse
import ast
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from types import ModuleType
from typing import Any, NamedTuple, TextIO

sys.dont_write_bytecode = True  # read-only: loading the scripts beside this one leaves no __pycache__

SCRIPTS = Path(__file__).resolve().parent
EXIT_OK, EXIT_ERROR, EXIT_WAIT, EXIT_USAGE = 0, 1, 2, 64

ROWS = {
    1: "Any branch: the builder and reviewer jobs on that branch",
    2: "New content in files already watched: nothing else",
    3: "More files on the watch list: nothing else, if those files are committed and unchanged in the live checkout",
    4: "dispatch.py, trust.py or company.py, same commands and records: also any job still starting (no go-used file yet)",
    5: "A shorter watch list, a changed record format or go/check/permit command, or undoing a guard change: "
       "every job and session, ask jobs too",
}

# What reads or writes a record, or serves a command that a running job or the orchestrator calls. All that these use,
# directly or not, must be the same for "same commands and records". A function that writes a file is added by itself.
ROOTS = {
    "dispatch.py": ("main", "_parse", "cmd_start", "cmd_go", "cmd_check", "cmd_close", "cmd_clear", "run_permit", "build_run_sh",
                    "read_meta", "write_meta", "_save_meta", "record_end", "read_exit", "use_go_ahead"),
    "trust.py": ("begin", "finish", "save", "load", "review", "record_path", "frozen", "open_changes", "compare", "snapshot",
                 "places", "why_not", "mark", "unchecked", "last_checked", "failed_check"),
    "company.py": ("main", "parse", "cmd_init", "cmd_found", "cmd_rename", "cmd_later", "cmd_build", "cmd_persona", "cmd_pause",
                   "cmd_resume", "cmd_fire", "cmd_hire", "cmd_reviewer", "cmd_review", "append_ledger", "save_org", "load_org",
                   "persona_text", "persona_file_text", "STAGES"),
}
NOT_FOLLOWED = frozenset({"COMMANDS"})  # the table of all commands: compared as it is, its functions only where a root
WRITES = frozenset({"write_meta", "_save_meta", "append_ledger", "save_org", "open", "write_text", "write_bytes", "unlink",
                    "rename", "touch", "mkdir"})
TRUST_WRITES = frozenset({"save", "begin", "finish", "review"})
WATCH_LIST = "SCRIPTS"  # trust.py's names of watched scripts: judged as a set, so that it may grow


class CannotTell(Exception):
    pass


def _sibling(name: str) -> ModuleType:
    """A script beside this one, as a module: the live code judges, never the branch's."""
    spec = importlib.util.spec_from_file_location(f"merge_ready_{name}", SCRIPTS / f"{name}.py")
    assert spec is not None and spec.loader is not None, name
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


dispatch = _sibling("dispatch")
trust = dispatch.trust


# --------------------------------------------------------------------------- git, reading only


def git_bytes(repo: Path, *args: str) -> bytes:
    env = {**{k: v for k, v in os.environ.items() if not k.startswith("GIT_")}, "GIT_NO_REPLACE_OBJECTS": "1", "GIT_OPTIONAL_LOCKS": "0"}
    command = [shutil.which("git") or "/usr/bin/git", "-c", "core.fsmonitor=false", "-c", "core.hooksPath=/dev/null", *args]
    try:
        done = subprocess.run(command, cwd=repo, env=env, capture_output=True, timeout=60, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError) as exc:
        raise CannotTell(f"git {args[0]} could not run in {repo} ({type(exc).__name__})") from exc
    if done.returncode != 0:
        raise CannotTell(f"git {args[0]} failed in {repo}")
    return done.stdout


def git(repo: Path, *args: str) -> str:
    return git_bytes(repo, *args).decode("utf-8", "surrogateescape").strip()


def commit_of(repo: Path, branch: str) -> str:
    return git(repo, "rev-parse", "--verify", "--quiet", f"refs/heads/{branch}^{{commit}}")


def worktree_of(repo: Path, branch: str) -> Path | None:
    folder = None
    for line in git(repo, "worktree", "list", "--porcelain").splitlines():
        if line.startswith("worktree "):
            folder = Path(line.removeprefix("worktree ")).resolve()
        elif line == f"branch refs/heads/{branch}":
            return folder
    return None


def changed_files(repo: Path, old: str, new: str) -> dict[str, str]:
    """{path: status letter}; a rename is a deletion and an addition."""
    fields = git(repo, "diff", "--name-status", "--no-renames", "--no-ext-diff", "--no-textconv", "-z", old, new).split("\0")
    return {fields[i + 1]: fields[i] for i in range(0, len(fields) - 1, 2)}


def earlier_blobs(repo: Path, base: str, path: str) -> set[str]:
    """Every blob this path has had in the history of `base`."""
    said = git(repo, "--literal-pathspecs", "log", base, "--format=", "--raw", "--no-renames", "--no-abbrev", "-m", "--", path)
    return {blob for line in said.splitlines() if line.startswith(":") for blob in line.split()[2:4] if blob.strip("0")}


def blob_of(repo: Path, commit: str, path: str) -> str:
    return git(repo, "rev-parse", "--verify", "--quiet", f"{commit}:{path}")


# --------------------------------------------------------------------------- the three scripts


def _tree(source: bytes, name: str) -> ast.Module:
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError) as exc:
        raise CannotTell(f"{name} cannot be read as Python") from exc
    for node in ast.walk(tree):  # docstrings say nothing about what runs
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and node.body:
            first = node.body[0]
            if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant) and isinstance(first.value.value, str):
                node.body = node.body[1:] or [ast.Pass()]
    return tree


def _bindings(tree: ast.Module) -> tuple[dict[str, list[ast.stmt]], list[ast.stmt]]:
    """({top-level name: the statements that make it}, the top-level statements that make none)."""
    named: dict[str, list[ast.stmt]] = {}
    other: list[ast.stmt] = []
    for node in tree.body:
        names: list[str] = []
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names = [node.name]
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            names = [(alias.asname or alias.name).split(".")[0] for alias in node.names]
        elif isinstance(node, (ast.Assign, ast.AnnAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            if all(isinstance(t, (ast.Name, ast.Tuple)) for t in targets):
                names = [n.id for t in targets for n in ast.walk(t) if isinstance(n, ast.Name)]
        for name in names:
            named.setdefault(name, []).append(node)
        if not names:
            other.append(node)
    return named, other


def _writes(nodes: list[ast.stmt]) -> bool:
    for node in (n for statement in nodes for n in ast.walk(statement)):
        if isinstance(node, ast.Call):
            called = node.func
            if isinstance(called, ast.Name) and called.id in WRITES:
                return True
            if isinstance(called, ast.Attribute):
                if called.attr in WRITES:
                    return True
                if isinstance(called.value, ast.Name) and called.value.id == "trust" and called.attr in TRUST_WRITES:
                    return True
    return False


def _used(named: dict[str, list[ast.stmt]], roots: set[str]) -> set[str]:
    found, todo = set(), list(roots)
    while todo:
        name = todo.pop()
        if name in found or name not in named:
            continue
        found.add(name)
        if name in NOT_FOLLOWED:
            continue
        todo += [n.id for statement in named[name] for n in ast.walk(statement) if isinstance(n, ast.Name)]
    return found


def differences(script: str, old: bytes, new: bytes) -> list[str]:
    """The names behind commands and records of `script` that differ between two versions; empty: they are the same."""
    (before, before_other), (after, after_other) = _bindings(_tree(old, script)), _bindings(_tree(new, script))
    missing = [root for root in ROOTS[script] if root not in before or root not in after]
    if missing:
        raise CannotTell(f"{script} has no {', '.join(missing)} to compare")
    roots = set(ROOTS[script]) | {n for named in (before, after) for n, nodes in named.items() if _writes(nodes)}
    used = _used(before, roots) | _used(after, roots) | (NOT_FOLLOWED & {*before, *after})
    used.discard(WATCH_LIST)

    def dumped(nodes: list[ast.stmt]) -> list[str]:
        return [ast.dump(node) for node in nodes]

    differs = sorted(n for n in used if dumped(before.get(n, [])) != dumped(after.get(n, [])))
    if dumped(before_other) != dumped(after_other):
        differs.append("code at the top level")
    return differs


def beside_watch_list(source: bytes) -> list[str]:
    """All of trust.py that runs, but for its list of watched scripts."""
    tree = _tree(source, "trust.py")
    listed = _bindings(tree)[0].get(WATCH_LIST, [])
    return [ast.dump(node) for node in tree.body if node not in listed]


def watch_list(source: bytes) -> set[str]:
    """trust.py's SCRIPTS, read from its text."""
    nodes = _bindings(_tree(source, "trust.py"))[0].get(WATCH_LIST, [])
    try:
        (node,) = nodes
        value = node.value  # type: ignore[attr-defined]
        if not (isinstance(value, ast.Call) and isinstance(value.func, ast.Name) and value.func.id == "frozenset" and len(value.args) == 1):
            raise ValueError
        names = ast.literal_eval(value.args[0])
        if not all(isinstance(name, str) and re.fullmatch(r"[\w.-]+", name) for name in names):
            raise ValueError
    except (ValueError, TypeError, AttributeError, SyntaxError) as exc:
        raise CannotTell(f"the watch list ({WATCH_LIST} in trust.py) cannot be read") from exc
    return set(names)


def not_committed(roots: list[Path], names: set[str]) -> list[str]:
    """The newly watched files that a live checkout has uncommitted, changed, ignored or outside git."""
    found: list[str] = []
    for root in dict.fromkeys(roots):
        if not root.is_dir():
            continue
        checkout = trust.checkout_of(root)
        for name in sorted(names):
            if checkout is None:
                if (root / "scripts" / name).exists():
                    found.append(str(root / "scripts" / name))
                continue
            said = git(root, "status", "--porcelain", "--untracked-files=all", "--ignored", "--", f":(glob)**/scripts/{name}")
            if said:
                found.append(str(root / "scripts" / name))
    return found


# --------------------------------------------------------------------------- which row


class Verdict(NamedTuple):
    row: int | None  # None: it cannot tell
    reasons: list[str]
    notes: list[str]


def judge(repo: Path, base: str, tip: str, base_name: str, company_dir: Path, workspace: Path) -> Verdict:
    """The strictest row of the table that applies to merging `tip` into `base`."""
    fork = git(repo, "merge-base", base, tip)
    changed = changed_files(repo, fork, tip)
    moved = changed_files(repo, fork, base)
    live = {str(path.relative_to(repo)) for path, _refuse in trust.trust_files(repo)}
    folders: dict[str, set[str]] = {}
    for path in git(repo, "ls-tree", "-r", "--name-only", "-z", tip).split("\0"):
        folders.setdefault(str(Path(path).parent), set()).add(Path(path).name)

    row, reasons, notes = 1, [], []

    def at_least(number: int, reason: str) -> None:
        nonlocal row
        row = max(row, number)
        reasons.append(reason)

    watched = []
    for path, status in changed.items():
        full = repo / path
        in_company = company_dir == full or company_dir in full.parents or Path(path).parts[0] == "company"
        if in_company and (full.name == "org.json" or full.suffix == ".jsonl"):
            raise CannotTell(f"{path} is the company's roster or log: no commit explains a change to it, and the table has no row for it")
        if path in live or trust._rule_for(full, folders.get(str(Path(path).parent), set()), in_company) is not None:
            watched.append((path, status))
    if not watched:
        return Verdict(row, ["it changes no watched file"], notes)

    for path, status in watched:
        if status == "D":
            at_least(5, f"{path} is a watched file and the branch removes it")
        elif blob_of(repo, tip, path) in earlier_blobs(repo, base, path) - ({blob_of(repo, base, path)} if status != "A" else set()):
            at_least(5, f"{path} goes back to an earlier version: a guard change is undone")
        else:
            at_least(2, f"{path}: new content in a watched file")
    reverted = git(repo, "log", "--grep=^This reverts commit", "--format=", "--name-only", f"{base}..{tip}").split()
    for path in sorted({p for p, _status in watched} & set(reverted)):
        at_least(5, f"{path} is changed by a revert commit: a guard change is undone")

    for path, status in watched:
        script = Path(path).name
        if script not in ROOTS or Path(path).parent.name != "scripts" or status == "D":
            continue
        if status != "M":
            raise CannotTell(f"{path} is new or changed its kind, so there is nothing to compare it with")
        if path in moved:
            raise CannotTell(f"{path} changed on {base_name} too since the branch left it: how the merge reads is not known")
        if git(repo, "symbolic-ref", "--quiet", "HEAD") != f"refs/heads/{base_name}":
            raise CannotTell(f"the live checkout {repo} does not have {base_name} checked out")
        old = git_bytes(repo, "cat-file", "blob", f"{base}:{path}")
        new = git_bytes(repo, "cat-file", "blob", f"{tip}:{path}")
        if trust._read(repo / path) != old:
            raise CannotTell(f"{path} in the live checkout is not as {base_name} has it")
        if script == "trust.py":
            were, now = watch_list(old), watch_list(new)
            if were - now:
                at_least(5, f"the watch list gets shorter: {', '.join(sorted(were - now))}")
            if now - were:
                dirty = not_committed([repo, workspace], now - were)
                if dirty:
                    raise CannotTell(f"newly watched files are not committed and unchanged in the live checkout: {', '.join(dirty)}")
                at_least(3, f"more files on the watch list: {', '.join(sorted(now - were))}")
                notes.append("Jobs in Console worktrees may get a harmless `flagged` for the newly watched files.")
                if not were - now and beside_watch_list(old) == beside_watch_list(new):
                    continue  # adding the names is all it does: row 3, not row 4
        differs = differences(script, old, new)
        if differs:
            shown = ", ".join(differs[:6]) + (" and more" if len(differs) > 6 else "")
            at_least(5, f"{path}: cannot tell that commands and records are the same, since these differ: {shown}")
        else:
            at_least(4, f"{path}: same commands and records")
    return Verdict(row, reasons, notes)


# --------------------------------------------------------------------------- the jobs


def _names(text: str, branch: str, ahead: set[str]) -> bool:
    if re.search(rf"(?<![\w./-]){re.escape(branch)}(?![\w/-]|\.\w)", text):
        return True
    lower = text.lower()
    return any(re.search(f"(?<![0-9a-f]){commit[:7]}", lower) for commit in ahead)


def on_branch(job: Path, meta: dict[str, Any], branch: str, ahead: set[str], worktree: Path | None) -> str | None:
    """Why this is a builder or reviewer job on the branch, or None."""
    if branch in (meta.get("branch"), meta.get("end_branch")):
        return "it ran on the branch"
    cwd = meta.get("cwd")
    if worktree and isinstance(cwd, str) and Path(cwd).resolve().is_relative_to(worktree):
        return "it ran in the branch's worktree"
    if {str(meta.get("commit")), str(meta.get("end_commit"))} & ahead:
        return "it worked on a commit of the branch"
    task = dispatch.read_text(job / "task.md")
    if task is None:
        return "its task cannot be read, so it may be one of the branch's"
    return "its task names the branch or a commit of it" if _names(task, branch, ahead) else None


def jobs_not_ended(root: Path) -> list[tuple[Path, dict[str, Any] | None, str]]:
    """(folder, meta, state) of every job that is running, unclosed, unchecked or cannot be read."""
    try:
        folders = sorted(p for p in root.iterdir() if p.is_dir() and not p.name.startswith("."))
    except OSError as exc:
        raise CannotTell(f"the job folder {root} cannot be read ({type(exc).__name__}), so which jobs run is unknown") from exc
    found = []
    for job in folders:
        meta = dispatch.read_meta(job)
        if meta is None:
            found.append((job, None, "its record cannot be read"))
        elif not meta.get("closed_at"):
            found.append((job, meta, "ended, not closed" if dispatch.read_exit(job) is not None else "running"))
        elif dispatch.may_still_run(job, meta):
            found.append((job, meta, "its start failed and nothing says it is over"))
        elif trust.unchecked(trust.load(root, job.name)):
            found.append((job, meta, "closed, trust files not checked"))
    return found


def starting(job: Path, meta: dict[str, Any]) -> bool:
    """A one-shot without go-used; a session, which has none, until its start has saved the terminal's address."""
    return not meta.get("address") if meta.get("mode") == "session" else not os.path.lexists(job / dispatch.GO_USED)


def look(repo: Path, branch: str, base_name: str) -> dict[str, Any]:
    root = dispatch.jobs_root()
    jobs = jobs_not_ended(root)
    ahead: set[str] = set()
    worktree = None
    try:
        tip, base = commit_of(repo, branch), commit_of(repo, base_name)
        ahead = set(git(repo, "rev-list", f"{base}..{tip}").split())
        worktree = worktree_of(repo, branch)
        company = dispatch.load_company()
        workspace = Path(os.environ.get("HEARTBEAT_WORKSPACE") or company.DEFAULT_WORKSPACE).expanduser()
        verdict = judge(repo, base, tip, base_name, company.company_dir().resolve(), workspace.resolve())
    except CannotTell as exc:
        verdict = Verdict(None, [str(exc)], [])
    except Exception as exc:  # noqa: BLE001 - whatever goes wrong, every job must have ended
        verdict = Verdict(None, [f"{type(exc).__name__}: {exc}"], [])

    must, may = [], []
    for job, meta, state in jobs:
        why = None
        if verdict.row is None:
            why = "it cannot tell, so every job"
        elif verdict.row == 5:
            why = "row 5: every job and session"
        elif meta is None:
            why = "nobody can say whose job it is"
        else:
            why = on_branch(job, meta, branch, ahead, worktree)
            if why is None and verdict.row == 4 and starting(job, meta):
                why = "row 4: it is still starting"
        meta = meta or {}
        entry = {"name": job.name, "mode": meta.get("mode"), "employee": meta.get("employee"), "state": state}
        (must if why else may).append({**entry, "why": why} if why else entry)
    return {"ok": not must, "branch": branch, "into": base_name, "repo": str(repo), "jobs_dir": str(root), "row": verdict.row,
            "rule": ROWS[verdict.row] if verdict.row else "Cannot tell: every job must have ended",
            "reasons": verdict.reasons, "notes": verdict.notes, "must_end": must, "may_go_on": may}


def lines_of(found: dict[str, Any]) -> list[str]:
    head = f"row {found['row']}" if found["row"] else "no row"
    lines = [f"{found['branch']} into {found['into']}: {head}. {found['rule']}", *(f"  because {reason}" for reason in found["reasons"])]
    for title, key in (("Must have ended and been closed first", "must_end"), ("May go on", "may_go_on")):
        lines.append(f"{title}: {'none' if not found[key] else len(found[key])}")
        for job in found[key]:
            who = " ".join(filter(None, (job["mode"], job["employee"])))
            lines.append(f"  {job['name']}{f' ({who})' if who else ''}: {job['state']}" + (f"; {job['why']}" if job.get("why") else ""))
    return lines + [f"note: {note}" for note in found["notes"]]


def default_repo() -> Path | None:
    own = trust.checkout_of(SCRIPTS)
    return own.main if own else None


def main(argv: list[str] | None = None, out: TextIO = sys.stdout, err: TextIO = sys.stderr) -> int:
    parser = argparse.ArgumentParser(prog="merge_ready.py", description="Which jobs must have ended before a branch is merged.")
    parser.add_argument("branch")
    parser.add_argument("--repo", help="the live main checkout the merge goes into (default: the one of this script)")
    parser.add_argument("--into", default="main", help="the branch merged into (default: main)")
    parser.add_argument("--json", action="store_true")
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        return EXIT_OK if exc.code == 0 else EXIT_USAGE
    try:
        repo = Path(args.repo).expanduser().resolve() if args.repo else default_repo()
        if repo is None or not (repo / ".git").is_dir():
            raise CannotTell(f"{repo} is not a main checkout (no .git folder)")
        found = look(repo, args.branch, args.into)
    except Exception as exc:  # noqa: BLE001 - never a traceback that reads as "nothing to wait for"
        print(f"merge_ready.py: {exc}. Every job and session must have ended.", file=err)
        return EXIT_ERROR
    print(json.dumps(found) if args.json else "\n".join(lines_of(found)), file=out)
    return EXIT_WAIT if found["must_end"] else EXIT_OK


if __name__ == "__main__":
    raise SystemExit(main())
