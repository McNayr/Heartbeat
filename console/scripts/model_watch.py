#!/usr/bin/env python3
"""Keep the models we choose on the newest version of their family (CEO directive, 2027-01-01).

  model_watch.py check [--save] [--no-refresh] [--json]      what runs on which model, and what is newer
  model_watch.py apply [--if-due HOURS] [--no-refresh] [--json]   move our Hermes profiles to the newer model

"Newest" comes from Hermes's model catalog (<hermes>/cache/model_catalog.json). It is refreshed first through Hermes's
own get_catalog(force_refresh=True), the call behind `hermes model --refresh`, which itself needs a terminal. When the
refresh fails, the copy on disk is used and the answer says so.

Each place gets an action:
  upgrade            a newer model of the same family exists
  keep               newest already, or not a Claude model of a known family
  pinned-by-persona  a staff persona directs the model (`model:` in its catalog file, or the model field in
                     company/org.json): never changed
  needs-ceo-ok       the default Hermes profile: reported, never changed

`apply` changes only model.default of our profiles. For each upgrade it first asks the new model for one word, through
the profile that is to change, because another profile may have another provider. A profile with a fallback model is
refused: its OK would not say which model answered. Only an exact OK leads to `hermes --profile <p> config set
model.default`. The setting is then read back and asked for the same word; when either fails, the old model is put back,
unless somebody set a third one meanwhile. Every change that stays is one line in company/models.jsonl (time, where,
from, to, probe, backup), also one that failed and could not be put back. Models stay in their family and never go down
a version. Pins on cron jobs and kanban cards were set on purpose, so they are reported with the command that would
move them.

`apply` may be killed at any moment. Before a change it copies the profile's config.yaml to backups/ and writes
pending-<profile>.json, both in the state folder; the second goes away when the change is confirmed or undone. The next
`apply` starts with what is still pending: it checks the model, and keeps it or puts the old one back. A profile that was
pinned or taken off our list meanwhile keeps the model it has, unchecked; only when it is on our list, has our new model
and the old one fits the pin is it checked as usual. Without a readable roster nothing is touched. When the run is not
due (--if-due), it stops after that. One `apply` runs at a time; a second one does nothing and says so.

The roster is read again right before each change and before an old model is put back, because a probe takes minutes. A
profile that is pinned by then is left as it is, except that a new model that failed is still replaced when the old one
fits the pin. A pin fits the version it names, or every version of a family when it is only that name ("opus"). Without an
org.json, `apply --if-due` refuses: the folder may be wrong. A plain `apply` goes on, since an install may have no
company, and warns.

A model that failed after the change is remembered in failed-<profile>.json. `apply --if-due` skips it until the catalog
offers another one; a plain `apply` is somebody asking by hand, and tries it again. So a schedule must use --if-due.

Environment: HERMES_HOME (a profile home counts as its root), HEARTBEAT_HERMES_BIN (else hermes on PATH, else
~/.local/bin/hermes), HEARTBEAT_MODEL_PROFILES (default "orchestrator,worker-a,worker-b"; missing ones are skipped),
HEARTBEAT_MODEL_CHECK_FILE (default ~/.config/heartbeat-console/model-check.json: the last answer, for the Console,
readable by its owner only), HEARTBEAT_MODEL_STATE_DIR (default ~/.local/state/heartbeat-console/model-watch: the lock,
pending and failed changes and backups, also for their owner only), HEARTBEAT_MODEL_KEEP_BACKUPS (how many config backups
to keep per profile; older ones are deleted after a confirmed change; not set: all are kept), and company.py's own.

Exit codes: 0 fine, 1 something could not be read, probed or set (see problems and results), 2 usage. Stdlib only.
"""

from __future__ import annotations

import argparse
import contextlib
import fcntl
import importlib.util
import json
import os
import re
import shlex
import shutil
import stat
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import IO, Any, NamedTuple

FAMILIES = "fable|opus|sonnet|haiku"
# claude-opus-5-6, anthropic/claude-opus-5.6, claude-haiku-4-5-20251001; anything longer (-fast, :free) is a variant
MODEL_RE = re.compile(rf"(?P<vendor>anthropic/)?claude-(?P<family>{FAMILIES})-(?P<major>\d{{1,2}})"
                      r"(?:[.-](?P<minor>\d{1,2}))?(?P<date>-\d{8})?")
OLD_MODEL_RE = re.compile(rf"(?P<vendor>anthropic/)?claude-(?P<major>\d)(?:[.-](?P<minor>\d))?-(?P<family>{FAMILIES})(?P<date>-\d{{8}})?")
DEFAULT_PROFILES = "orchestrator,worker-a,worker-b"
CARD_DONE = ("done", "archived")
PROBE_PROMPT = "Reply with exactly: OK"
REFRESH = "from hermes_cli.model_catalog import get_catalog; get_catalog(force_refresh=True)"
CONFIG_TIMEOUT, REFRESH_TIMEOUT, PROBE_TIMEOUT = 60.0, 90.0, 180.0


class Problem(Exception):
    pass


def _script(name: str) -> Any:
    """A sibling script as a module (dispatch.py loads company.py the same way)."""
    path = Path(__file__).resolve().with_name(f"{name}.py")
    spec = importlib.util.spec_from_file_location(f"heartbeat_{name}", path)
    if spec is None or spec.loader is None:
        raise Problem(f"cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


company = _script("company")
runs_check = _script("runs_check")  # where Hermes keeps its boards, and a read-only query on one


# --------------------------------------------------------------------------- model names


class Model(NamedTuple):
    family: str
    version: tuple[int, int]
    vendor: str
    dotted: bool
    date: str


def parse_model(text: Any) -> Model | None:
    name = text.strip() if isinstance(text, str) else ""
    m = MODEL_RE.fullmatch(name) or OLD_MODEL_RE.fullmatch(name)
    if m is None:
        return None
    return Model(m["family"], (int(m["major"]), int(m["minor"] or 0)), m["vendor"] or "", "." in name, m["date"] or "")


def newest_by_family(catalog: dict[str, Any]) -> dict[str, Model]:
    newest: dict[str, Model] = {}
    for block in (catalog.get("providers") or {}).values():
        for entry in (block.get("models") if isinstance(block, dict) else None) or []:
            model = parse_model(entry.get("id") if isinstance(entry, dict) else None)
            if model and (model.family not in newest or model.version > newest[model.family].version):
                newest[model.family] = model
    return newest


def spelled_like(current: Model, new: Model) -> str:
    """The new model's id in the current one's style: claude-opus-5-6 for Anthropic, anthropic/claude-opus-5.6 for routers."""
    major, minor = new.version
    dot = current.dotted or (bool(current.vendor) and current.version[1] == 0)
    return f"{current.vendor}claude-{new.family}-{major}" + (f"{'.' if dot else '-'}{minor}" if minor else "") + new.date


def plan(current: str | None, newest: dict[str, Model]) -> tuple[str, str | None, str]:
    """(action, the newest model's id, why) for one place, before any pin is considered."""
    model = parse_model(current)
    if model is None:
        return "keep", None, "not a Claude model this script follows"
    new = newest.get(model.family)
    if new is None:
        return "keep", None, f"the catalog lists no {model.family} model"
    if new.version > model.version:
        return "upgrade", spelled_like(model, new), f"a newer {model.family} is out"
    return "keep", current, "newest" if new.version == model.version else "newer than the catalog's"


def is_upgrade(current: str | None, target: str | None) -> bool:
    """The last check before a change: same family, higher version."""
    old, new = parse_model(current), parse_model(target)
    return old is not None and new is not None and old.family == new.family and new.version > old.version


def same_model(one: str, other: str) -> bool:
    """Do two names mean the same model, however they are written? Dates do not count, as in plan()."""
    a, b = parse_model(one), parse_model(other)
    return one == other or (a is not None and b is not None and (a.family, a.version) == (b.family, b.version))


def fits_pin(name: str, pin: str) -> bool:
    """Does this model respect the pin? A bare family name ("opus") fits every version of it. Asked of the running model for
    the warning, and of the old model before it is put back: both versions can fit, and then the one that failed goes."""
    model = parse_model(name)
    return same_model(name, pin) or (model is not None and model.family == pin)


# --------------------------------------------------------------------------- Hermes


def hermes(args: list[str], *, timeout: float, cwd: str | None = None) -> subprocess.CompletedProcess[str]:
    binary = os.environ.get("HEARTBEAT_HERMES_BIN") or shutil.which("hermes") or os.path.expanduser("~/.local/bin/hermes")
    env = {k: v for k, v in os.environ.items() if k != "HERMES_INFERENCE_MODEL"}
    if env.get("HERMES_HOME"):  # inside a profile's session it names that profile, and --profile must win
        env["HERMES_HOME"] = str(runs_check.hermes_root())
    try:
        return subprocess.run([binary, *args], capture_output=True, text=True, timeout=timeout, stdin=subprocess.DEVNULL,
                              env=env, cwd=cwd or str(Path.home()), check=False)
    except (OSError, subprocess.SubprocessError) as exc:
        raise Problem(f"hermes did not run: {exc}") from exc


def _hidden(text: str) -> str:
    """What Hermes or somebody wrote, with what looks like a secret hidden. Only what this returns may be cut."""
    return runs_check._shown(text.strip())


def profile_model(profile: str) -> str:
    done = hermes(["--profile", profile, "config", "get", "model.default"], timeout=CONFIG_TIMEOUT)
    lines = [line.strip() for line in done.stdout.splitlines() if line.strip()]
    if done.returncode != 0 or not lines:
        raise Problem(f"cannot read the model of profile {profile}: {_hidden(done.stderr)[:200] or 'no answer'}")
    return lines[-1]


def has_fallback(profile: str) -> bool:
    """Does Hermes try another model when this profile's own does not answer? The two keys Hermes reads for that; their
    values can hold credentials, so they are never repeated."""
    for key in ("fallback_providers", "fallback_model"):
        done = hermes(["--profile", profile, "config", "get", key, "--json"], timeout=CONFIG_TIMEOUT)
        if done.returncode != 0 and "not set" in done.stderr:
            continue
        try:
            if done.returncode != 0:
                raise ValueError
            if json.loads(done.stdout.strip().splitlines()[-1]):
                return True
        except (ValueError, IndexError):
            raise Problem(f"cannot tell whether profile {profile} has a fallback model ({key}, exit {done.returncode})") from None
    return False


def probe(profile: str, model: str | None = None) -> str:
    """One turn of this profile on a model, or on its own setting: "OK", or what went wrong."""
    asked = [] if model is None else ["-m", model if model.startswith("anthropic/") else f"anthropic/{model}"]
    try:
        if has_fallback(profile):
            return "the profile has a fallback model, so an OK would not show which model answered"
        done = hermes(["--profile", profile, "chat", "-Q", *asked, "-q", PROBE_PROMPT], timeout=PROBE_TIMEOUT)
    except Problem as exc:
        return str(exc)
    answer = done.stdout.strip()
    if done.returncode == 0 and answer.splitlines()[-1:] == ["OK"]:
        return "OK"
    return f"exit {done.returncode}, answered {(_hidden(answer or done.stderr) or 'nothing')[-200:]!r}"


def load_catalog(refresh: bool) -> tuple[dict[str, Any], dict[str, Any], list[str]]:
    """(the catalog, facts about it, warnings)."""
    path = runs_check.hermes_root() / "cache" / "model_catalog.json"
    started, warnings, refreshed = time.time(), [], False
    if refresh:
        # timeit is only the vehicle: the launcher's --run-module takes a module, and this one runs a statement once.
        # timeit puts the current folder on sys.path, hence cwd="/".
        try:
            hermes(["--run-module", "timeit", "-n", "1", "-r", "1", REFRESH], timeout=REFRESH_TIMEOUT, cwd="/")
        except Problem as exc:
            warnings.append(str(exc))
        try:  # Hermes stamps this file when the server confirmed the copy; a failed fetch leaves the old stamp
            refreshed = float(json.loads(path.with_suffix(".confirmed.json").read_text(encoding="utf-8"))["at"]) >= started - 1
        except (OSError, ValueError, KeyError, TypeError):
            refreshed = False
    try:
        catalog = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as exc:
        raise Problem(f"cannot read Hermes's model catalog {path}: {exc}") from exc
    if not isinstance(catalog, dict) or not isinstance(catalog.get("providers"), dict):
        raise Problem(f"{path} is not a model catalog")
    if refresh and not refreshed:
        warnings.append(f"the catalog could not be refreshed; using the copy of {catalog.get('updated_at')}")
    return catalog, {"path": str(path), "updated_at": catalog.get("updated_at"), "refreshed": refreshed}, warnings


# --------------------------------------------------------------------------- where a model is chosen


def directed(model: Any) -> str | None:
    """A model somebody named; "inherit" and empty name none."""
    return model.strip() if isinstance(model, str) and model.strip() and model.strip() != "inherit" else None


def _row(where: str, kind: str, current: str | None, action: str, newest: str | None, reason: str, **more: Any) -> dict[str, Any]:
    return {"where": where, "kind": kind, "current": current, "newest": newest, "action": action, "reason": reason, **more}


def _unreached(path: Path, problems: list[str]) -> None:
    """`path` is not there. When a dead link is why, that is a problem, said once."""
    link = runs_check._dead_link(path)
    said = f"cannot read {link}: the link's target cannot be reached"
    if link and said not in problems:
        problems.append(said)


def our_profiles(problems: list[str] | None = None) -> list[str]:
    """The listed profiles that are there. One that cannot be looked at is left out and named in `problems`."""
    names = (os.environ.get("HEARTBEAT_MODEL_PROFILES") or DEFAULT_PROFILES).replace(",", " ").split()
    problems = [] if problems is None else problems
    found = []
    for name in dict.fromkeys(names):
        if name == "default":
            continue
        folder = runs_check.hermes_root() / "profiles" / name
        try:
            if stat.S_ISDIR(folder.stat().st_mode):
                found.append(name)
        except FileNotFoundError:
            _unreached(folder, problems)
        except OSError as exc:  # not is_dir(): it answers False for a folder that may not be entered
            problems.append(f"cannot read {folder}: {exc.strerror or exc}")
    return found


def read_roster(required: bool = False) -> list[dict[str, Any]]:
    """Everybody in org.json; company.Problem when it cannot be read. A missing one means an install without a company, so
    nobody, unless it is `required`."""
    org = company.require_org() if required else company.load_org()
    return [s["holder"] for s in (org or {}).get("seats", []) if isinstance(s, dict) and isinstance(s.get("holder"), dict)]


class Pin(NamedTuple):
    model: str
    why: str  # why the profile's model is not ours to change


def pinned_profiles(holders: list[dict[str, Any]]) -> dict[Any, Pin]:
    return {h.get("agent"): Pin(model, f"{h.get('name')}'s seat in org.json directs {model}")
            for h in holders if h.get("kind") == "profile" and (model := directed(h.get("model")))}


def pinned_now(profile: str, need_roster: bool) -> Pin | None:
    """The pin on this profile's model, if any, from the roster as it is at this moment: a probe takes minutes, and
    somebody may pin the profile meanwhile. Problem when the roster cannot tell."""
    try:
        return pinned_profiles(read_roster(need_roster)).get(profile)
    except company.Problem as exc:
        raise Problem(f"without the roster it is unknown whether the profile is pinned ({exc.message})") from exc


def profile_rows(newest: dict[str, Model], holders: list[dict[str, Any]], problems: list[str],
                 warnings: list[str]) -> list[dict[str, Any]]:
    pins = pinned_profiles(holders)
    rows = []
    for name in [*our_profiles(problems), "default"]:
        try:
            current = profile_model(name)
        except Problem as exc:
            problems.append(str(exc))
            continue
        action, target, reason = plan(current, newest)
        if name in pins:
            action, reason = "pinned-by-persona", pins[name].why
            if not fits_pin(current, pins[name].model):
                warnings.append(f"profile {name} runs {current}, but {reason}; this script changes neither")
        elif name == "default" and action == "upgrade":
            action, reason = "needs-ceo-ok", f"{reason}; the default profile needs the CEO's OK"
        failure = failed_before(name)
        failed = action == "upgrade" and failure.get("to") == target
        if failed:
            reason += f", but it failed after the change ({failure.get('time')}): only an apply without --if-due tries it again"
        rows.append(_row(f"profile {name}", "profile", current, action, target, reason, profile=name, failed_before=failed))
    return rows


def dispatch_rows(newest: dict[str, Model]) -> list[dict[str, Any]]:
    """dispatch.py names no model of its own today; one written into it later shows up here."""
    text = Path(__file__).resolve().with_name("dispatch.py").read_text(encoding="utf-8")
    named = sorted({w for w in re.findall(r"[\"']((?:anthropic/)?claude-[a-z0-9.-]+)[\"']", text) if parse_model(w)})
    if not named:
        return [_row("dispatch.py", "dispatch", None, "keep", None,
                     "no default of ours: a job runs on --model, the persona's model, or the tool's own default")]
    rows = []
    for name in named:
        action, target, reason = plan(name, newest)
        rows.append(_row(f"dispatch.py ({name})", "dispatch", name, action, target, reason,
                         **({"by_hand": "edit scripts/dispatch.py"} if action == "upgrade" else {})))
    return rows


def cron_rows(newest: dict[str, Model], problems: list[str]) -> list[dict[str, Any]]:
    """Pinned models of the orchestrator's cron jobs, from its jobs.json: `hermes cron list` does not print them."""
    path = runs_check.hermes_root() / "profiles" / "orchestrator" / "cron" / "jobs.json"
    try:
        jobs = json.loads(path.read_text(encoding="utf-8-sig"))["jobs"]
    except FileNotFoundError:
        _unreached(path, problems)
        return []
    except (OSError, ValueError, KeyError, TypeError) as exc:
        problems.append(f"cannot read {path}: {exc}")
        return []
    rows = []
    for job in jobs:
        if not isinstance(job, dict) or not job.get("model"):
            continue
        action, target, reason = plan(job["model"], newest)
        more = {"by_hand": shlex.join(["hermes", "--profile", "orchestrator", "cron", "edit", str(job.get("id")), "--model", str(target)])}
        rows.append(_row(f"cron {job.get('id')} ({_hidden(str(job.get('name') or ''))})", "cron", job["model"], action, target, reason,
                         **(more if action == "upgrade" else {})))
    return rows


def card_rows(newest: dict[str, Model], problems: list[str]) -> list[dict[str, Any]]:
    rows = []
    root = runs_check.hermes_root()
    try:
        boards = runs_check._boards(root)
    except runs_check.CannotTell as exc:  # the named boards are unknown; the default board's pins are still listed
        problems.append(str(exc))
        boards = runs_check._default_board(root)
    for db in boards:
        try:
            cards = runs_check._select(db, "tasks", "SELECT id, title, status, model_override, provider_override FROM tasks "
                                                    "WHERE COALESCE(model_override, '') != ''")
        except runs_check.CannotTell as exc:
            problems.append(str(exc))
            continue
        board = [] if db.parent == root else ["--board", db.parent.name]
        for card, title, status, model, provider in cards or []:
            if status in CARD_DONE:
                continue
            action, target, reason = plan(model, newest)
            by_hand = shlex.join(["hermes", "kanban", *board, "set-model", *(["--provider", provider] if provider else []),
                                  str(card), str(target)])
            rows.append(_row(f"card {card} ({_hidden(str(title or ''))})", "card", model, action, target, reason,
                             **({"by_hand": by_hand} if action == "upgrade" else {})))
    return rows


def staff_rows(holders: list[dict[str, Any]]) -> list[dict[str, Any]]:
    rows = []
    for holder in holders:
        if holder.get("kind") == "profile":
            continue  # their profile has its own row
        found = company.read_catalog(str(holder.get("agent") or ""))
        in_file, in_org = directed(found[0].get("model") if found else None), directed(holder.get("model"))
        where = f"staff {holder.get('slug')}"
        if in_file or in_org:
            source = " and ".join(s for s, m in ((f"{holder.get('agent')}.md", in_file), ("org.json", in_org)) if m)
            rows.append(_row(where, "persona", in_org or in_file, "pinned-by-persona", None, f"directed by {source}"))
        else:
            rows.append(_row(where, "persona", None, "keep", None, "the persona names no model: the tool's own default"))
    return rows


def build_check(refresh: bool, need_roster: bool = False) -> dict[str, Any]:
    problems: list[str] = []
    newest: dict[str, Model] = {}
    facts: dict[str, Any] = {"path": None, "updated_at": None, "refreshed": False}
    warnings: list[str] = []
    try:
        catalog, facts, warnings = load_catalog(refresh)
        newest = newest_by_family(catalog)
        if not newest:
            problems.append("Hermes's model catalog lists no Claude model")
    except Problem as exc:
        problems.append(str(exc))
    holders: list[dict[str, Any]] = []
    roster_read = True
    try:
        holders = read_roster(need_roster)
    except company.Problem as exc:
        problems.append(exc.message)
        roster_read = False
    _, keep_problem = backups_to_keep()
    if keep_problem:
        warnings.append(keep_problem)
    warnings += [f"the model change of profile {p.stem.removeprefix('pending-')} is not finished: an apply is running, or one "
                 "was interrupted and the next one will finish or undo it" for p in pending_changes()]
    rows = [*profile_rows(newest, holders, problems, warnings), *dispatch_rows(newest), *cron_rows(newest, problems),
            *card_rows(newest, problems), *staff_rows(holders)]
    plain = {f: spelled_like(Model(f, (0, 0), "", False, ""), m) for f, m in sorted(newest.items())}
    return {"ok": not problems, "action": "check", "checked_at": company.now_iso(), "catalog": facts, "newest": plain,
            "upgrades": sum(r["action"] == "upgrade" for r in rows), "needs_ceo_ok": sum(r["action"] == "needs-ceo-ok" for r in rows),
            "rows": rows, "warnings": warnings, "problems": problems, "roster_read": roster_read, "last_apply": saved().get("last_apply")}


# --------------------------------------------------------------------------- the saved answer


def check_file() -> Path:
    return Path(os.environ.get("HEARTBEAT_MODEL_CHECK_FILE")
                or Path.home() / ".config" / "heartbeat-console" / "model-check.json").expanduser()


def saved() -> dict[str, Any]:
    try:
        data = json.loads(check_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _write_private(path: Path, data: bytes) -> None:
    """Readable by its owner only, from the first byte, and whole or not there at all."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    tmp.unlink(missing_ok=True)  # left by a run that broke off; O_EXCL takes only a file made here, with this mode
    try:
        with open(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def _write_json(path: Path, value: dict[str, Any]) -> None:
    _write_private(path, (json.dumps(value, indent=2, ensure_ascii=False) + "\n").encode())


def save(answer: dict[str, Any]) -> None:
    """Private, because the answer holds card and job titles."""
    _write_json(check_file(), answer)


# --------------------------------------------------------------------------- changes under way


def state_dir() -> Path:
    base = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local" / "state")
    return Path(os.environ.get("HEARTBEAT_MODEL_STATE_DIR") or base / "heartbeat-console" / "model-watch").expanduser()


def pending_file(profile: str) -> Path:
    return state_dir() / f"pending-{profile}.json"


def pending_changes() -> list[Path]:
    return sorted(state_dir().glob("pending-*.json"))


def failed_file(profile: str) -> Path:
    return state_dir() / f"failed-{profile}.json"


def failed_before(profile: str) -> dict[str, Any]:
    """The last model that failed on this profile after the change (time, to, error); empty when there is none."""
    try:
        data = json.loads(failed_file(profile).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def take_lock() -> IO[str] | None:
    """The lock for a whole apply, held until the file is closed or the process dies; None when another apply has it."""
    state_dir().mkdir(mode=0o700, parents=True, exist_ok=True)
    handle = open(state_dir() / "apply.lock", "a", encoding="utf-8")
    try:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        handle.close()
        return None
    except OSError:
        handle.close()
        raise
    return handle


def begin(profile: str, old: str, new: str) -> dict[str, Any]:
    """Back up the profile's config and note the change, before it is made. OSError: then it must not be made."""
    root = runs_check.hermes_root()
    backup = state_dir() / "backups" / f"{datetime.now():%Y%m%dT%H%M%S%f}-{profile}.yaml"
    _write_private(backup, (root / "profiles" / profile / "config.yaml").read_bytes())  # private: it can hold keys
    change = {"time": company.now_iso(), "hermes_root": str(root), "profile": profile, "from": old, "to": new, "backup": str(backup)}
    _write_json(pending_file(profile), change)
    return change


def forget(profile: str) -> None:
    """The change is confirmed or undone. If the note cannot be removed, the next apply only checks once more."""
    with contextlib.suppress(OSError):
        pending_file(profile).unlink(missing_ok=True)


def backups_to_keep() -> tuple[int | None, str | None]:
    """(HEARTBEAT_MODEL_KEEP_BACKUPS, None when all are kept; what is wrong with the setting, if anything)."""
    text = os.environ.get("HEARTBEAT_MODEL_KEEP_BACKUPS", "").strip()
    if re.fullmatch(r"[1-9][0-9]{0,3}", text):
        return int(text), None
    return None, (f"HEARTBEAT_MODEL_KEEP_BACKUPS is {text[:40]!r}, not a whole number from 1 to 9999: every backup is kept"
                  if text else None)


def prune_backups(profile: str) -> None:
    """Keep the newest HEARTBEAT_MODEL_KEEP_BACKUPS backups of this profile, and no half-written copy (the lock is ours, so
    nobody is writing one). Without that setting nothing is deleted, and nothing while a pending note may name a backup."""
    keep, _ = backups_to_keep()
    if keep is None or pending_file(profile).exists():
        return
    ours = re.compile(rf"\d{{8}}T\d{{12}}-{re.escape(profile)}\.yaml(?P<half>\.\d+\.tmp)?")  # the names begin() gives
    with contextlib.suppress(OSError):  # what stays is tried again after the next change
        found = [(p, m) for p in sorted((state_dir() / "backups").iterdir()) if (m := ours.fullmatch(p.name))]
        whole = [p for p, m in found if not m["half"]]
        for path in [*(p for p, m in found if m["half"]), *whole[:-keep]]:
            path.unlink(missing_ok=True)


# --------------------------------------------------------------------------- commands


def cmd_check(args: argparse.Namespace) -> dict[str, Any]:
    answer = build_check(not args.no_refresh)
    if args.save:  # every Console start does this, and it must not wipe what the last apply reported
        before = saved()
        kept = {key: before[key] for key in ("last_apply", "results", "recovered") if key in before}
        fine = not recovery_failed(kept.get("recovered")) and not failing_change_stays(kept.get("results"))
        save({**answer, **kept, "ok": answer["ok"] and fine})
    return answer


def recovery_failed(recovered: Any) -> bool:
    """Did an interrupted change end in an error? Then the saved answer, which the health bar reads, is not ok."""
    return isinstance(recovered, list) and any(isinstance(r, dict) and r.get("error") for r in recovered)


def failing_change_stays(results: Any) -> bool:
    """Did the last apply end with a change that stays and has an error ("CHANGED AND FAILING")? Then it is not ok either."""
    return isinstance(results, list) and any(isinstance(r, dict) and r.get("changed") and r.get("error") for r in results)


def _set_model(profile: str, model: str) -> list[str]:
    return ["--profile", profile, "config", "set", "model.default", model]


def _put_back(profile: str, old: str, new: str, need_roster: bool, row: dict[str, Any]) -> tuple[bool, bool, str]:
    """(is our change gone, is the matter closed, a sentence saying so). Only our own new model, or a setting that cannot
    be read, is replaced: a third model is somebody else's choice. So is the model of a profile that is pinned by now,
    unless it has our new model and the old one fits the pin: then the undo respects the pin."""
    now = None
    try:
        now = profile_model(profile)
        if now == old:
            return True, True, f"the profile still has {old}"
        if now != new:
            return True, True, f"somebody set {now} meanwhile, it was left alone"
    except Problem:
        pass
    try:
        pin = pinned_now(profile, need_roster)
    except Problem as exc:
        return False, False, f"{old} was NOT put back: {exc}; the next apply tries again"
    if pin and now is not None and fits_pin(old, pin.model):
        row.update(action="pinned-by-persona", reason=pin.why)
    elif pin:
        return False, now is not None, f"{old} was NOT put back: {pin.why}; its model {now or '(cannot be read)'} was left alone"
    try:
        hermes(_set_model(profile, old), timeout=CONFIG_TIMEOUT)
        now = profile_model(profile)
    except Problem as exc:
        now = f"unknown ({exc})"
    if now == old:
        return True, True, f"{old} is back"
    return False, False, f"{old} is NOT back, the profile's model is {now}; by hand: {shlex.join(['hermes', *_set_model(profile, old)])}"


def _result(where: str, old: Any, new: Any, **more: Any) -> dict[str, Any]:
    return {"where": where, "from": old, "to": new, "probe": None, "changed": False, "error": None, **more}


def _record(change: dict[str, Any], log: Path, outcome: str) -> str | None:
    """One line in models.jsonl. Returns what went wrong, if anything."""
    line = {"time": company.now_iso(), "where": f"profile {change['profile']}", "from": change["from"], "to": change["to"],
            "probe": outcome, "backup": change.get("backup")}
    try:
        log.parent.mkdir(parents=True, exist_ok=True)
        with open(log, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(line) + "\n")
    except OSError as exc:
        return f"the change could not be recorded: {exc}"
    return None


def _settle(change: dict[str, Any], row: dict[str, Any], log: Path, need_roster: bool, error: str | None = None) -> dict[str, Any]:
    """The second half of a change, after the set: confirm it and record it, or put the old model back. Also where the
    next run takes up a change that was interrupted. `error` says that the set itself already failed."""
    profile, old, new = change["profile"], change["from"], change["to"]
    result = _result(f"profile {profile}", old, new)

    if error is None:
        try:
            now = profile_model(profile)
            if now == new:
                result["probe"] = probe(profile)
                if result["probe"] != "OK":
                    error = f"the check after the change failed: {result['probe']}"
                now = profile_model(profile)  # that check can take minutes, so look again, also after an OK
            if now not in (old, new):
                forget(profile)
                row.update(current=now, action="keep", reason="set by somebody else just now")
                return {**result, "error": f"{error + '; ' if error else ''}somebody set {now} meanwhile, it was left alone"}
            if now == old:
                error = error or "the new model is not set"
        except Problem as exc:
            error = f"the change could not be confirmed: {exc}"
    if error is None:
        error = _record(change, log, "OK")
    else:  # not when only the record failed: that is not the model's fault
        with contextlib.suppress(OSError):
            _write_json(failed_file(profile), {"time": company.now_iso(), "to": new, "error": error})
    if error is None:
        forget(profile)
        with contextlib.suppress(OSError):
            failed_file(profile).unlink(missing_ok=True)
        prune_backups(profile)
        row.update(current=new, action="keep", reason="upgraded just now")
        return {**result, "changed": True}
    gone, closed, sentence = _put_back(profile, old, new, need_roster, row)
    if gone:
        forget(profile)
    else:  # one line in the log is enough, also when later applies try again
        row["reason"] = "moved just now, failed the check and was not put back"
        recorded = change.get("recorded") or _record(change, log, "failed after the change, not put back") is None
        if closed:  # pinned meanwhile: the model stands
            row.update(current=new, action="pinned-by-persona")
        if closed and recorded:
            forget(profile)
        elif recorded and not change.get("recorded"):  # the note stays, so the next apply tries again
            with contextlib.suppress(OSError):
                _write_json(pending_file(profile), {**change, "recorded": True})
    return {**result, "changed": not gone, "error": f"{error}; {sentence}"}


def _finish(path: Path, log: Path, need_roster: bool) -> dict[str, Any]:
    """A change an earlier apply did not finish: keep it when the model answers, else put the old one back. Somebody may
    have pinned the profile or taken it off our list since: then its model stays as it is, unless it is our new one, on a
    profile of our list, and the old one fits the pin. Then it is checked too, and the old one put back when it fails.
    A profile folder that cannot be looked at is not a gone one, and neither is one whose `profiles` folder is missing:
    the note stays for a later apply, and the error says how to end it."""
    profile = path.stem.removeprefix("pending-")
    root = runs_check.hermes_root()
    try:
        change = json.loads(path.read_text(encoding="utf-8"))
        if change["profile"] != profile or profile == "default" or not is_upgrade(change["from"], change["to"]):
            raise ValueError("it does not describe a change of this script")
        if change["hermes_root"] != str(root):
            raise ValueError(f"it belongs to the Hermes home {change['hermes_root']}")
    except (OSError, ValueError, KeyError, TypeError) as exc:
        return _result(f"profile {profile}", None, None, error=f"cannot use {path}: {exc}; check the profile's model by hand, "
                                                               "then move that file away")
    result = _result(f"profile {profile}", change["from"], change["to"])
    try:
        pin = pinned_now(profile, need_roster)
    except Problem as exc:
        return {**result, "error": f"nothing was changed: {exc}"}
    folder = root / "profiles" / profile
    trouble: list[str] = []
    try:
        there = stat.S_ISDIR(folder.stat().st_mode)
    except FileNotFoundError:
        there = False
        _unreached(folder, trouble)
        if not trouble and not os.path.isdir(folder.parent):
            trouble.append(f"cannot read {folder.parent}: it is not there")
    except OSError as exc:  # not is_dir(): it can answer False for a folder that may not be entered
        there = False
        trouble.append(f"cannot read {folder}: {exc.strerror or exc}")
    if trouble:
        return {**result, "error": f"nothing was checked: {trouble[0]}; the next apply tries again. If the profile is gone "
                                   f"for good, move {path} away"}
    if not there:
        forget(profile)
        return {**result, "note": "the profile is gone"}
    now = None
    with contextlib.suppress(Problem):
        now = profile_model(profile)
    if now == change["from"]:
        forget(profile)
        return {**result, "note": f"the profile has {now}"}
    listed = profile in our_profiles()
    ours = now == change["to"]
    hands_off = pin.why if pin else (None if listed else "it is not in HEARTBEAT_MODEL_PROFILES")
    if hands_off is None or (pin and listed and ours and fits_pin(change["from"], pin.model)):
        return _settle(change, {}, log, need_roster)
    if now is None:
        return {**result, "error": f"nothing was changed: {hands_off}, and its model cannot be read"}
    # when it is ours, our change stays, so it belongs in the log
    if ours and not change.get("recorded") and (problem := _record(change, log, f"not checked, left alone: {hands_off}")):
        return {**result, "changed": True, "error": problem}
    forget(profile)
    return {**result, "changed": ours, "note": f"{hands_off}; its model {now} was left alone and not checked"}


def _move(row: dict[str, Any], log: Path, need_roster: bool) -> dict[str, Any]:
    """One profile to its newer model: probe, look for a new pin, back up, note, set, and then _settle."""
    profile, old, new = row["profile"], row["current"], row["newest"]
    result = _result(row["where"], old, new)
    if profile == "default" or not is_upgrade(old, new):
        return {**result, "error": "refused: not a newer model of the same family, or the default profile"}
    result["probe"] = probe(profile, new)
    if result["probe"] != "OK":
        return {**result, "error": f"the probe failed, nothing was changed: {result['probe']}"}
    try:
        if (now := profile_model(profile)) != old:
            return {**result, "error": f"somebody set {now} meanwhile, nothing was changed"}
        if pin := pinned_now(profile, need_roster):
            row.update(action="pinned-by-persona", reason=pin.why)
            return {**result, "error": f"nothing was changed: the profile was pinned meanwhile, {pin.why}"}
    except Problem as exc:
        return {**result, "error": f"nothing was changed: {exc}"}
    try:
        change = begin(profile, old, new)
    except OSError as exc:
        return {**result, "error": f"nothing was changed: no backup of the profile's config: {exc}"}
    error = None
    try:
        done = hermes(_set_model(profile, new), timeout=CONFIG_TIMEOUT)
        if done.returncode != 0:
            error = f"hermes config set failed (exit {done.returncode}): {_hidden(done.stderr)[-200:]}"
    except Problem as exc:
        error = f"the change could not be confirmed: {exc}"
    return {**_settle(change, row, log, need_roster, error), "probe": result["probe"]}


def _not_run(ok: bool, message: str) -> dict[str, Any]:
    return {"ok": ok, "action": "apply", "skipped": True, "results": [], "recovered": [], "last_apply": saved().get("last_apply"),
            "message": message}


def cmd_apply(args: argparse.Namespace) -> dict[str, Any]:
    try:
        lock = take_lock()
    except OSError as exc:
        return _not_run(False, f"nothing was changed: cannot use {state_dir()}: {exc}")
    if lock is None:
        return _not_run(True, "another apply is running; this one did nothing")
    with lock:
        return _apply(args)


def _apply(args: argparse.Namespace) -> dict[str, Any]:
    roster = company.company_dir() / "org.json"
    no_roster = not os.path.exists(roster)
    if no_roster and args.if_due is not None:  # nobody is there to notice a wrong folder
        return _not_run(False, f"nothing was changed: --if-due needs the roster, and there is no {roster}; without it nobody "
                               "knows which profiles are pinned. Check HEARTBEAT_COMPANY_DIR, or run apply by hand")
    need_roster = args.if_due is not None or os.path.lexists(roster)  # one that disappears during the run is not "no pins"
    last = company.parse_iso(saved().get("last_apply"))
    unfinished = pending_changes()  # never waits until an apply is due
    not_due = args.if_due is not None and last is not None and 0 <= time.time() - last < args.if_due * 3600
    message = f"not due: the last apply was less than {args.if_due:g} hours ago" if not_due else ""
    if not_due and not unfinished:
        return _not_run(True, message)
    log = company.company_dir() / "models.jsonl"
    recovered = [_finish(path, log, need_roster) for path in unfinished]
    if not_due:  # a note that stays must not turn every run into a full one
        fine, before = not recovery_failed(recovered), saved()
        save({**before, "ok": fine and before.get("ok") is True, "recovered": recovered})
        return {**_not_run(fine, f"{message}; only interrupted changes were looked at"), "skipped": False, "recovered": recovered}
    answer = {**build_check(not args.no_refresh, need_roster), "action": "apply", "skipped": False, "results": [],
              "recovered": recovered}
    if no_roster:
        answer["warnings"].append(f"there is no {roster}, so no profile counts as pinned; if this install has a company, "
                                  "check HEARTBEAT_COMPANY_DIR")
    failed = {r["where"] for r in recovered if r["error"]}  # not tried again in the same run
    todo = [r for r in answer["rows"] if r["kind"] == "profile" and r["action"] == "upgrade" and r["where"] not in failed]
    if args.if_due is not None:  # nobody is asking by hand
        todo = [r for r in todo if not r["failed_before"]]
    if todo and not answer["roster_read"]:
        answer["problems"].append("nothing was changed: without the roster it is unknown which profiles are pinned")
        todo = []
    if todo:
        try:  # no change without a record of it
            log.parent.mkdir(parents=True, exist_ok=True)
            open(log, "a", encoding="utf-8").close()
        except OSError as exc:
            answer["problems"].append(f"nothing was changed: cannot write {log}: {exc}")
            todo = []
    answer["results"] = [_move(row, log, need_roster) for row in todo]
    answer["upgrades"] = sum(r["action"] == "upgrade" for r in answer["rows"])
    answer["last_apply"] = company.now_iso()
    answer["ok"] = not answer["problems"] and not failed and all(r["changed"] and not r["error"] for r in answer["results"])
    save(answer)
    return answer


def text_lines(answer: dict[str, Any]) -> list[str]:
    if answer.get("skipped"):
        return [answer["message"]]
    recovered = []
    for r in answer.get("recovered", []):
        outcome = r["error"] or r.get("note") or f"{r['from']} -> {r['to']} answers and stays"
        recovered.append(f"interrupted change{' STILL OPEN' if r['changed'] and r['error'] else ''}: {r['where']}: {outcome}")
    if "rows" not in answer:  # not due, so only interrupted changes
        return [answer["message"], *recovered]
    lines = ["newest: " + (", ".join(answer["newest"].values()) or "unknown")]
    people = [r for r in answer["rows"] if r["kind"] == "persona"]
    for r in answer["rows"]:
        if r["kind"] != "persona":
            arrow = f" -> {r['newest']}" if r["action"] in ("upgrade", "needs-ceo-ok") else ""
            lines.append(f"{r['action']:<18}{r['where']}: {r['current'] or 'none'}{arrow} ({r['reason']})")
            if r.get("by_hand"):
                lines.append(f"{'':<18}by hand: {r['by_hand']}")
    pinned = sum(r["action"] == "pinned-by-persona" for r in people)
    if people:
        lines.append(f"{'pinned-by-persona':<18}{pinned} of {len(people)} staff personas direct a model; never changed")
    lines += recovered
    for r in answer.get("results", []):
        if r["error"]:
            lines.append(f"{'CHANGED AND FAILING' if r['changed'] else 'NOT changed'}: {r['where']}: {r['error']}")
        else:
            lines.append(f"changed: {r['where']} {r['from']} -> {r['to']}")
    return lines + [f"warning: {w}" for w in answer["warnings"]] + [f"problem: {p}" for p in answer["problems"]]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="model_watch.py", description="Newer models for the places we choose one.")
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("check", help="report only")
    p.add_argument("--save", action="store_true", help="also write the answer to the Console's model-check.json")
    p = sub.add_parser("apply", help="probe, then set our profiles to the newer model")
    p.add_argument("--if-due", type=float, metavar="HOURS", help="do nothing when the last apply is younger than this")
    for p in sub.choices.values():
        p.add_argument("--no-refresh", action="store_true", help="use the catalog copy on disk")
        p.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    if args.command == "apply":
        print("This release only reports newer models (model_watch.py check). Nothing was changed.")
        return 2
    answer = cmd_check(args)
    print(json.dumps(answer, ensure_ascii=False) if args.json else "\n".join(text_lines(answer)))
    return 0 if answer["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
