#!/usr/bin/env python3
"""Two-way sync between Heartbeat project Markdown and the Vault vault.

Pairs: ~/Projects/<name>  <->  <vault>/Projects/<name>, for Heartbeat and
every `- Home:` line in PROJECTS.md (plus `extra_projects`, minus
`exclude_projects`, from integrations/obsidian/vault_sync.json). Only Markdown
takes part. Dot-folders, dependency and build trees, nested git checkouts and
symlinks are skipped, so code never enters the vault, and any other file made
in the vault stays in the vault.

For each file, the content hash recorded at the last sync decides the
direction:
  only the repo copy changed          -> copied to the vault (or deleted there)
  only the vault copy changed         -> copied to the repo (or deleted there)
  edited on one side, deleted on the other -> the edit wins on both sides
  edited on both sides                -> the newer one wins; the other is kept
                                         beside it as <name>.conflict-<time>-<side>.md
Safety:
  - every file the sync overwrites or deletes is first copied into the trash
    under the state directory (kept trash_days days);
  - a project is skipped when one of its folders is missing after earlier
    syncs, or when a run would delete more than max_deletes files on one side;
  - files modified in the last settle_seconds, and targets that change during
    a run, wait for the next run;
  - repo files that look like they hold a secret or an ID number are held back
    from the vault (listed by --status; reviewed exceptions go in allow_held).
A lost or empty state file cannot delete anything: without a recorded hash
every difference is treated as a new file or a conflict.

Usage:
  vault_sync.py --once [--dry-run] [--project NAME ...] [--allow-deletes NAME]
  vault_sync.py --watch SECONDS        (what the systemd user service runs)
  vault_sync.py --status | --list | --stage DIR
"""
from __future__ import annotations

import argparse
import collections
import datetime as dt
import fcntl
import hashlib
import json
import os
import re
import shutil
import signal
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

HERE = Path(__file__).resolve().parent
DEFAULT_CONFIG = HERE.parent / "integrations" / "obsidian" / "vault_sync.json"
HOME_LINE = re.compile(r"^- Home: `([^`]+)`", re.MULTILINE)
HOLD_PATTERNS = [
    ("private key", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
    ("AWS access key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("GitHub token", re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{36,}|github_pat_[A-Za-z0-9_]{40,})")),
    ("GitLab token", re.compile(r"\bglpat-[A-Za-z0-9_-]{20,}")),
    ("Slack token", re.compile(r"\bxox[abposr]-[A-Za-z0-9-]{10,}")),
    ("API key (sk-)", re.compile(r"\bsk-(?:ant-|proj-|svcacct-)?[A-Za-z0-9_-]{32,}")),
    ("Matrix access token", re.compile(r"\bsyt_[A-Za-z0-9_-]{20,}")),
    ("Google API key", re.compile(r"\bAIza[0-9A-Za-z_-]{35}")),
    ("Hugging Face token", re.compile(r"\bhf_[A-Za-z0-9]{30,}")),
    ("npm token", re.compile(r"\bnpm_[A-Za-z0-9]{36}\b")),
    # Starts once per run of token characters and tries only the run's first eyJ (the atomic group): starting
    # at every eyJ rescans a long run each time and can take minutes. A match includes what the run has before eyJ.
    ("JSON web token", re.compile(r"(?<![A-Za-z0-9_-])(?>[A-Za-z0-9_-]*?\beyJ)[A-Za-z0-9_-]{20,}"
                                  r"\.eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}")),
    ("SSN-like number", re.compile(r"(?<![\w-])\d{3}-\d{2}-\d{4}(?![\w-])")),
]
LOG_LIMIT = 2_000_000
STALE_AFTER_S = 600
STATUS_REFRESH_S = 300
_PRINTED_ERRORS: set[str] = set()


@dataclass
class Config:
    projects_root: Path
    vault: Path
    vault_subdir: str
    registry: Path
    always: list
    extra_projects: list
    exclude_projects: list
    suffixes: tuple
    skip_dirs: frozenset
    skip_paths: dict
    skip_nested_repos: bool
    max_file_bytes: int
    max_deletes: int
    settle_ns: int
    state_dir: Path
    trash_days: int
    allow_held: frozenset
    project_suffixes: dict  # project -> extra suffixes beyond `suffixes` (images, PDFs, .base) for that project only

    @property
    def vault_root(self) -> Path:
        return self.vault / self.vault_subdir


def load_config(path: Path) -> Config:
    raw = json.loads(Path(path).read_text(encoding="utf-8"))

    def p(value: str) -> Path:
        return Path(os.path.expanduser(value))

    if not raw.get("vault"):
        raise SystemExit(f"no vault: set 'vault' in {path} (integrations/obsidian/README.md)")
    root = p(raw["projects_root"])
    registry = p(raw.get("registry", "Heartbeat/PROJECTS.md"))
    if not registry.is_absolute():
        registry = root / registry
    return Config(
        projects_root=root,
        vault=p(raw["vault"]),
        vault_subdir=raw.get("vault_subdir", "Projects"),
        registry=registry,
        always=list(raw.get("always", [])),
        extra_projects=list(raw.get("extra_projects", [])),
        exclude_projects=list(raw.get("exclude_projects", [])),
        suffixes=tuple(s.lower() for s in raw.get("suffixes", [".md"])),
        skip_dirs=frozenset(raw.get("skip_dir_names", [])),
        skip_paths={k: [x.strip("/") for x in v] for k, v in raw.get("skip_paths", {}).items()},
        skip_nested_repos=bool(raw.get("skip_nested_repos", True)),
        max_file_bytes=int(raw.get("max_file_bytes", 5_000_000)),
        max_deletes=int(raw.get("max_deletes", 25)),
        settle_ns=int(float(raw.get("settle_seconds", 3)) * 1_000_000_000),
        state_dir=p(raw.get("state_dir", "~/.local/state/heartbeat-vault-sync")),
        trash_days=int(raw.get("trash_days", 30)),
        allow_held=frozenset(raw.get("allow_held", [])),
        project_suffixes={k: tuple(s.lower() for s in v) for k, v in raw.get("project_suffixes", {}).items()},
    )


def project_names(cfg: Config) -> list:
    names = list(cfg.always)
    text = cfg.registry.read_text(encoding="utf-8")
    for match in HOME_LINE.finditer(text):
        home = Path(os.path.expanduser(match.group(1).strip()))
        if home.parent == cfg.projects_root:
            names.append(home.name)
    names.extend(cfg.extra_projects)
    out = []
    vault = cfg.vault.resolve()
    for name in names:
        if name in out or name in cfg.exclude_projects:
            continue
        if (cfg.projects_root / name).resolve() == vault:
            continue
        out.append(name)
    return out


def scan(root: Path, cfg: Config, project: str):
    """Return ({rel: (size, mtime_ns)}, {rel: size of files over the limit})."""
    files, big = {}, {}
    skip_paths = set(cfg.skip_paths.get(project, []))
    suffixes = cfg.suffixes + cfg.project_suffixes.get(project, ())
    stack = [""]
    while stack:
        rel_dir = stack.pop()
        try:
            with os.scandir(root / rel_dir if rel_dir else root) as handle:
                entries = list(handle)
        except OSError:
            continue
        for entry in entries:
            name = entry.name
            if name.startswith("."):
                continue
            rel = f"{rel_dir}/{name}" if rel_dir else name
            if rel in skip_paths:
                continue
            try:
                if entry.is_symlink():
                    continue
                if entry.is_dir(follow_symlinks=False):
                    if name in cfg.skip_dirs:
                        continue
                    if cfg.skip_nested_repos and os.path.lexists(os.path.join(entry.path, ".git")):
                        continue
                    stack.append(rel)
                elif entry.is_file(follow_symlinks=False) and name.lower().endswith(suffixes):
                    st = entry.stat(follow_symlinks=False)
                    if st.st_size > cfg.max_file_bytes:
                        big[rel] = st.st_size
                    else:
                        files[rel] = (st.st_size, st.st_mtime_ns)
            except OSError:
                continue
    return files, big


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def hash_side(root: Path, files: dict, cache: dict, now_ns: int, settle_ns: int):
    """Hash settled files, reusing cached hashes for unchanged (size, mtime)."""
    hashes, fresh, frozen = {}, {}, set()
    for rel, (size, mtime) in files.items():
        if now_ns - mtime < settle_ns:
            frozen.add(rel)
            continue
        hit = cache.get(rel)
        if hit and hit[0] == size and hit[1] == mtime:
            value = hit[2]
        else:
            try:
                value = digest((root / rel).read_bytes())
            except OSError:
                frozen.add(rel)
                continue
        hashes[rel] = value
        fresh[rel] = [size, mtime, value]
    return hashes, fresh, frozen


def plan_project(h_repo: dict, h_vault: dict, synced: dict, frozen: set):
    plan = {"to_vault": [], "to_repo": [], "del_vault": [], "del_repo": [], "conflict": []}
    settled = {}
    for rel in sorted(set(h_repo) | set(h_vault) | set(synced)):
        if rel in frozen:
            continue
        a, b, s = h_repo.get(rel), h_vault.get(rel), synced.get(rel)
        if a == b:
            settled[rel] = a  # None: gone on both sides, forget it
        elif a == s:  # repo copy unchanged since the last sync
            plan["del_repo" if b is None else "to_repo"].append(rel)
        elif b == s:  # vault copy unchanged since the last sync
            plan["del_vault" if a is None else "to_vault"].append(rel)
        elif a is None:  # deleted in the repo, edited in the vault: keep the edit
            plan["to_repo"].append(rel)
        elif b is None:  # deleted in the vault, edited in the repo: keep the edit
            plan["to_vault"].append(rel)
        else:
            plan["conflict"].append(rel)
    return plan, settled


def safe_target(root: Path, rel: str) -> bool:
    """True when writing root/rel cannot pass through a symlink or replace a non-file."""
    current = root
    for part in rel.split("/")[:-1]:
        current = current / part
        if os.path.islink(current):
            return False
        if os.path.exists(current) and not os.path.isdir(current):
            return False
    target = root / rel
    if os.path.islink(target):
        return False
    return not os.path.exists(target) or os.path.isfile(target)


def same_stat(path: Path, expected) -> bool:
    try:
        st = os.lstat(path)
    except FileNotFoundError:
        return expected is None
    return expected is not None and (st.st_size, st.st_mtime_ns) == tuple(expected)


def write_atomic(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        mode = os.lstat(path).st_mode & 0o7777
    except FileNotFoundError:
        mode = 0o644
    fd, tmp = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".vstmp", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(tmp, mode)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except FileNotFoundError:
            pass
        raise


def prune_empty_dirs(root: Path, start: Path) -> None:
    current = start
    while current != root and root in current.parents:
        try:
            current.rmdir()
        except OSError:
            return
        current = current.parent


def write_json_atomic(path: Path, data) -> None:
    write_atomic(path, (json.dumps(data, indent=1, sort_keys=True) + "\n").encode("utf-8"))


def load_state(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {"version": 1, "projects": {}}
    except (OSError, ValueError):
        aside = path.with_name(f"state.broken-{dt.datetime.now():%Y%m%d-%H%M%S}.json")
        os.replace(path, aside)
        print(f"ERROR state file unreadable; moved to {aside}; starting without history "
              "(nothing can be deleted until files sync again)", flush=True)
        return {"version": 1, "projects": {}}
    data.setdefault("projects", {})
    return data


class Runner:
    def __init__(self, cfg: Config, dry_run: bool, allow_deletes):
        self.cfg = cfg
        self.dry = dry_run
        self.allow_deletes = set(allow_deletes)
        self.started = dt.datetime.now()
        self.trash = (cfg.state_dir / "trash" / self.started.strftime("%Y-%m-%d")
                      / self.started.strftime("%H%M%S"))
        self.counts = collections.Counter()
        self.held: list = []
        self.big: list = []
        self.conflicts: list = []
        self.errors: list = []
        self.deferred = 0
        self.files_repo = 0
        self.files_vault = 0
        self.log_path = cfg.state_dir / "sync.log"

    def say(self, msg: str) -> None:
        line = f"{dt.datetime.now():%Y-%m-%d %H:%M:%S} {msg}"
        print(line, flush=True)
        if self.dry:
            return
        try:
            self.cfg.state_dir.mkdir(parents=True, exist_ok=True)
            if self.log_path.exists() and self.log_path.stat().st_size > LOG_LIMIT:
                os.replace(self.log_path, self.log_path.with_name("sync.log.1"))
            with self.log_path.open("a", encoding="utf-8") as handle:
                handle.write(line + "\n")
        except OSError:
            pass

    def error(self, msg: str) -> None:
        self.errors.append(msg)
        if msg not in _PRINTED_ERRORS:
            self.say(f"ERROR {msg}")

    def hold_reason(self, project: str, rel: str, data: bytes):
        if f"{project}/{rel}" in self.cfg.allow_held:
            return None
        text = data.decode("utf-8", errors="replace")
        for label, pattern in HOLD_PATTERNS:
            if pattern.search(text):
                return label
        return None

    def backup(self, side: str, project: str, root: Path, rel: str) -> None:
        target = self.trash / side / project / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(root / rel, target)

    def sync_project(self, project: str, pstate: dict) -> None:
        cfg = self.cfg
        repo = cfg.projects_root / project
        vault = cfg.vault_root / project
        synced = pstate.setdefault("synced", {})
        if not repo.is_dir():
            if synced:
                self.error(f"{project}: project folder {repo} is missing; skipped")
            return
        if not vault.is_dir() and synced:
            self.error(f"{project}: vault folder {vault} is missing after earlier syncs; "
                       "restore it (Obsidian Sync history or the trash), or delete this "
                       "project's entry from state.json to copy everything out again")
            return
        now = time.time_ns()
        files_a, big_a = scan(repo, cfg, project)
        files_b, big_b = scan(vault, cfg, project) if vault.is_dir() else ({}, {})
        self.files_repo += len(files_a)
        self.files_vault += len(files_b)
        h_a, cache_a, frozen_a = hash_side(repo, files_a, pstate.get("cache_repo", {}), now, cfg.settle_ns)
        h_b, cache_b, frozen_b = hash_side(vault, files_b, pstate.get("cache_vault", {}), now, cfg.settle_ns)
        too_big = set(big_a) | set(big_b)
        self.big.extend(f"{project}/{rel}" for rel in sorted(too_big))
        self.deferred += len(frozen_a | frozen_b)
        plan, settled = plan_project(h_a, h_b, synced, frozen_a | frozen_b | too_big)
        if project not in self.allow_deletes:
            for key, side in (("del_repo", "repo"), ("del_vault", "vault")):
                if len(plan[key]) > cfg.max_deletes:
                    self.error(f"{project}: refused; this run would delete {len(plan[key])} files in "
                               f"the {side} copy (limit {cfg.max_deletes}). Check why, then run: "
                               f"vault_sync.py --once --project '{project}' --allow-deletes '{project}'")
                    return
        if not self.dry:
            for rel, value in settled.items():
                if value is None:
                    synced.pop(rel, None)
                else:
                    synced[rel] = value
            pstate["cache_repo"] = cache_a
            pstate["cache_vault"] = cache_b
        for rel in plan["to_vault"]:
            if self.copy(project, rel, repo, vault, files_b, h_a[rel], "vault") and not self.dry:
                synced[rel] = h_a[rel]
        for rel in plan["to_repo"]:
            if self.copy(project, rel, vault, repo, files_a, h_b[rel], "repo") and not self.dry:
                synced[rel] = h_b[rel]
        for rel in plan["del_vault"]:
            if self.delete(project, rel, vault, files_b, "vault") and not self.dry:
                synced.pop(rel, None)
        for rel in plan["del_repo"]:
            if self.delete(project, rel, repo, files_a, "repo") and not self.dry:
                synced.pop(rel, None)
        for rel in plan["conflict"]:
            outcome = self.conflict(project, rel, repo, vault, files_a, files_b, h_a[rel], h_b[rel])
            if outcome and not self.dry:
                win_hash, conflict_rel, lose_hash = outcome
                synced[rel] = win_hash
                synced[conflict_rel] = lose_hash

    def copy(self, project, rel, src_root, dst_root, dst_files, src_hash, to_side) -> bool:
        src, dst = src_root / rel, dst_root / rel
        try:
            data = src.read_bytes()
        except OSError:
            self.deferred += 1
            return False
        if digest(data) != src_hash:
            self.deferred += 1
            return False
        if to_side == "vault":
            reason = self.hold_reason(project, rel, data)
            if reason:
                self.held.append(f"{project}/{rel} ({reason})")
                return False
        if not safe_target(dst_root, rel):
            self.error(f"{project}/{rel}: the {to_side} path runs through a symlink or a non-file; skipped")
            return False
        if not same_stat(dst, dst_files.get(rel)):
            self.deferred += 1
            return False
        arrow = "repo -> vault" if to_side == "vault" else "vault -> repo"
        if self.dry:
            self.say(f"would copy {arrow}: {project}/{rel}")
            return True
        if os.path.lexists(dst):
            self.backup(to_side, project, dst_root, rel)
        write_atomic(dst, data)
        self.counts[f"to_{to_side}"] += 1
        self.say(f"copied {arrow}: {project}/{rel}")
        return True

    def delete(self, project, rel, root, files, side) -> bool:
        path = root / rel
        if not safe_target(root, rel) or not same_stat(path, files.get(rel)):
            self.deferred += 1
            return False
        if self.dry:
            self.say(f"would delete in the {side}: {project}/{rel}")
            return True
        self.backup(side, project, root, rel)
        os.unlink(path)
        prune_empty_dirs(root, path.parent)
        self.counts[f"del_{side}"] += 1
        self.say(f"deleted in the {side} (copy kept in the trash): {project}/{rel}")
        return True

    def conflict(self, project, rel, repo, vault, files_a, files_b, hash_a, hash_b):
        try:
            data_a = (repo / rel).read_bytes()
            data_b = (vault / rel).read_bytes()
        except OSError:
            self.deferred += 1
            return None
        if digest(data_a) != hash_a or digest(data_b) != hash_b:
            self.deferred += 1
            return None
        reason = self.hold_reason(project, rel, data_a)
        if reason:
            self.held.append(f"{project}/{rel} ({reason})")
            return None
        repo_wins = files_a[rel][1] >= files_b[rel][1]
        win, lose = (data_a, data_b) if repo_wins else (data_b, data_a)
        win_side, lose_side = ("repo", "vault") if repo_wins else ("vault", "repo")
        lose_root = vault if repo_wins else repo
        stem, suffix = os.path.splitext(rel)
        conflict_rel = f"{stem}.conflict-{self.started:%Y%m%d-%H%M%S}-{lose_side}{suffix}"
        for root in (repo, vault):
            if (not safe_target(root, rel) or not safe_target(root, conflict_rel)
                    or os.path.lexists(root / conflict_rel)):
                self.error(f"{project}/{rel}: cannot place the conflict copy {conflict_rel}; skipped")
                return None
        if not same_stat(repo / rel, files_a.get(rel)) or not same_stat(vault / rel, files_b.get(rel)):
            self.deferred += 1
            return None
        label = (f"{project}/{rel}: kept the {win_side} version (newer); the {lose_side} "
                 f"version is saved as {os.path.basename(conflict_rel)}")
        if self.dry:
            self.say(f"would resolve a conflict: {label}")
            return digest(win), conflict_rel, digest(lose)
        self.backup(lose_side, project, lose_root, rel)
        write_atomic(repo / conflict_rel, lose)
        write_atomic(vault / conflict_rel, lose)
        write_atomic(lose_root / rel, win)
        self.conflicts.append(f"{project}/{rel} -> {os.path.basename(conflict_rel)}")
        self.counts["conflicts"] += 1
        self.say(f"CONFLICT {label}")
        return digest(win), conflict_rel, digest(lose)


def prune_trash(cfg: Config) -> None:
    trash = cfg.state_dir / "trash"
    if not trash.is_dir():
        return
    cutoff = (dt.date.today() - dt.timedelta(days=cfg.trash_days)).isoformat()
    for day in trash.iterdir():
        if day.is_dir() and re.fullmatch(r"\d{4}-\d{2}-\d{2}", day.name) and day.name < cutoff:
            shutil.rmtree(day, ignore_errors=True)


def write_status(cfg: Config, runner: Runner, projects: list) -> None:
    path = cfg.state_dir / "status.json"
    try:
        old = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        old = {}
    recent = list(old.get("recent_conflicts", []))
    stamp = runner.started.isoformat(timespec="seconds")
    recent = ([f"{stamp} {c}" for c in runner.conflicts] + recent)[:20]
    status = {
        "projects": len(projects),
        "files_repo": runner.files_repo,
        "files_vault": runner.files_vault,
        "last_changes": dict(runner.counts),
        "held": sorted(runner.held),
        "too_big": sorted(runner.big),
        "errors": runner.errors,
        "recent_conflicts": recent,
        "vault": str(cfg.vault_root),
    }
    if runner.counts:
        status["last_change_at"] = stamp
    else:
        status["last_change_at"] = old.get("last_change_at")
        status["last_changes"] = old.get("last_changes", {})
    comparable = {k: v for k, v in old.items() if k != "checked"}
    age = time.time() - path.stat().st_mtime if path.exists() else STATUS_REFRESH_S
    if comparable == status and age < STATUS_REFRESH_S:
        return
    if status["held"] != old.get("held", []) and status["held"]:
        runner.say(f"held back from the vault ({len(status['held'])}): " + "; ".join(status["held"]))
    status["checked"] = stamp
    write_json_atomic(path, status)


def run_once(cfg: Config, dry_run: bool = False, only=(), allow_deletes=()):
    global _PRINTED_ERRORS
    if not (cfg.vault / ".obsidian").is_dir():
        raise RuntimeError(f"{cfg.vault} is not an Obsidian vault (no .obsidian folder)")
    cfg.state_dir.mkdir(parents=True, exist_ok=True)
    with open(cfg.state_dir / "lock", "w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print("another vault_sync run holds the lock; skipped", flush=True)
            return None
        state_path = cfg.state_dir / "state.json"
        state = load_state(state_path)
        before = json.dumps(state, sort_keys=True)
        runner = Runner(cfg, dry_run, allow_deletes)
        names = project_names(cfg)
        if only:
            for name in sorted(set(only) - set(names)):
                runner.error(f"{name}: not a synced project (Heartbeat, PROJECTS.md homes, extra_projects)")
            names = [n for n in names if n in only]
        for name in names:
            pstate = json.loads(json.dumps(state["projects"].get(name, {})))
            try:
                runner.sync_project(name, pstate)
            except Exception as exc:  # one project's failure must not stop the others
                runner.error(f"{name}: {type(exc).__name__}: {exc}")
            if not dry_run:
                state["projects"][name] = pstate
        if not dry_run:
            if json.dumps(state, sort_keys=True) != before:
                write_json_atomic(state_path, state)
            prune_trash(cfg)
            write_status(cfg, runner, names)
        _PRINTED_ERRORS = set(runner.errors)
        return runner


def watch(config_path: Path, interval: int) -> int:
    stop = {"now": False}

    def _stop(signum, frame):
        stop["now"] = True

    signal.signal(signal.SIGTERM, _stop)
    signal.signal(signal.SIGINT, _stop)
    print(f"vault_sync: watching every {interval}s (config {config_path})", flush=True)
    last_error = None
    while not stop["now"]:
        try:
            run_once(load_config(config_path))
            last_error = None
        except Exception as exc:
            message = f"{type(exc).__name__}: {exc}"
            if message != last_error:
                print(f"ERROR {message}", flush=True)
            last_error = message
        for _ in range(max(1, interval)):
            if stop["now"]:
                break
            time.sleep(1)
    print("vault_sync: stopped", flush=True)
    return 0


def show_status(cfg: Config) -> int:
    path = cfg.state_dir / "status.json"
    try:
        status = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        print(f"vault sync: no status yet ({path})")
        return 1
    age = int(time.time() - path.stat().st_mtime)
    stale = age > STALE_AFTER_S
    changes = status.get("last_changes") or {}
    print(f"vault sync: {'STALE ' if stale else ''}checked {age}s ago ({status.get('checked')}), "
          f"{status.get('projects')} projects, {status.get('files_repo')} repo / "
          f"{status.get('files_vault')} vault Markdown files")
    print(f"last change {status.get('last_change_at') or 'none yet'}: "
          + (", ".join(f"{k} {v}" for k, v in sorted(changes.items())) or "nothing"))
    for key, title in (("held", "held back from the vault (secret or ID pattern)"),
                       ("too_big", "over max_file_bytes, not synced"),
                       ("errors", "errors"),
                       ("recent_conflicts", "recent conflicts")):
        items = status.get(key) or []
        print(f"{title}: {len(items)}")
        for item in items[:10]:
            print(f"  - {item}")
    return 1 if stale or status.get("errors") else 0


def list_projects(cfg: Config) -> int:
    state = load_state(cfg.state_dir / "state.json")
    total_a = total_b = 0
    for name in project_names(cfg):
        repo, vault = cfg.projects_root / name, cfg.vault_root / name
        files_a, big_a = scan(repo, cfg, name) if repo.is_dir() else ({}, {})
        files_b, big_b = scan(vault, cfg, name) if vault.is_dir() else ({}, {})
        synced = len(state["projects"].get(name, {}).get("synced", {}))
        total_a += len(files_a)
        total_b += len(files_b)
        note = "" if repo.is_dir() else "  (no project folder)"
        print(f"{name:<28} repo {len(files_a):>4}  vault {len(files_b):>4}  synced {synced:>4}"
              f"  too big {len(big_a) + len(big_b)}{note}")
    print(f"{'TOTAL':<28} repo {total_a:>4}  vault {total_b:>4}")
    return 0


def stage(cfg: Config, dest: Path) -> int:
    if dest.exists() and any(dest.iterdir()):
        print(f"{dest} is not empty", file=sys.stderr)
        return 2
    count = 0
    for name in project_names(cfg):
        repo = cfg.projects_root / name
        if not repo.is_dir():
            continue
        files, _big = scan(repo, cfg, name)
        for rel in files:
            target = dest / name / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(repo / rel, target)
            count += 1
    print(f"staged {count} files into {dest}")
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--once", action="store_true", help="run one sync pass")
    mode.add_argument("--watch", type=int, metavar="SECONDS", help="sync every SECONDS until stopped")
    mode.add_argument("--status", action="store_true", help="summarize the last run; exit 1 if stale or failing")
    mode.add_argument("--list", action="store_true", help="projects and file counts on each side")
    mode.add_argument("--stage", type=Path, metavar="DIR", help="copy the repo-side Markdown set into DIR (for scans)")
    parser.add_argument("--dry-run", action="store_true", help="with --once: print what would change")
    parser.add_argument("--project", action="append", default=[], help="with --once: only this project")
    parser.add_argument("--allow-deletes", action="append", default=[], metavar="PROJECT",
                        help="with --once: lift the max_deletes limit for PROJECT")
    args = parser.parse_args(argv)
    cfg = load_config(args.config)
    if args.watch is not None:
        return watch(args.config, args.watch)
    if args.status:
        return show_status(cfg)
    if args.list:
        return list_projects(cfg)
    if args.stage:
        return stage(cfg, args.stage)
    runner = run_once(cfg, args.dry_run, args.project, args.allow_deletes)
    if runner is None:
        return 0
    held = f", {len(runner.held)} held back" if runner.held else ""
    print(f"done: {dict(runner.counts) or 'no changes'}{held}, {len(runner.errors)} errors, "
          f"{runner.deferred} waiting for the next run")
    return 1 if runner.errors else 0


if __name__ == "__main__":
    sys.exit(main())
