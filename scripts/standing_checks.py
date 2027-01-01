#!/usr/bin/env python3
"""Standing checks: read-only questions about this machine, asked on a schedule.

Every answer is pass, fail or unknown. Unknown (the check could not be run or
read) is as loud as fail. A fail or unknown opens a finding, and only a pass of
the same check id closes it.

  standing_checks.py            run the checks that are due, print open findings
  standing_checks.py --all      run every check now
  standing_checks.py --id X     run check X now (repeatable)
  standing_checks.py --json     machine-readable report
  standing_checks.py --cron     print nothing when clear; exit 0 unless the engine failed

Exit: 0 no open findings, 1 open findings, 2 the engine or its files are broken.
Checks: integrations/standing-checks/checks.json. State (outside the repo):
$XDG_STATE_HOME/heartbeat/standing-checks/ (default ~/.local/state).
"""
from __future__ import annotations

import argparse
import fcntl
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CONFIG = ROOT / "integrations" / "standing-checks" / "checks.json"
PASS, FAIL, UNKNOWN = "pass", "fail", "unknown"
SEVERITIES = ("critical", "high", "low")
UNITS = {"m": 60, "h": 3600, "d": 86400}


class EngineError(Exception):
    """checks.json or the state file cannot be used."""


def seconds(text) -> int:
    m = re.fullmatch(r"(\d+)([mhd])", str(text))
    if not m or int(m.group(1)) == 0:
        raise ValueError(f"bad duration {text!r} (use 15m, 1h, 7d)")
    return int(m.group(1)) * UNITS[m.group(2)]


def age_text(age: float) -> str:
    return f"{age / 3600:.1f}h" if age >= 3600 else f"{int(age // 60)}m"


# -- probes: each returns (result, detail). An exception becomes unknown.

def probe_command(p, timeout):
    """Run each argv from the repo root. All exit 0 = pass.
    126/127, a signal, a timeout or an `unknown_exit` code = unknown; any other exit = fail."""
    env = dict(os.environ, **p.get("env", {}))
    results, notes = [], []
    deadline = time.monotonic() + timeout
    for argv in p["commands"]:
        label = " ".join(argv[1:]) or argv[0]
        proc = subprocess.Popen(argv, cwd=ROOT, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, text=True, errors="replace", start_new_session=True)
        try:
            out, _ = proc.communicate(timeout=max(0.1, deadline - time.monotonic()))
        except subprocess.TimeoutExpired:
            os.killpg(proc.pid, signal.SIGKILL)
            proc.communicate()
            results.append(UNKNOWN)
            notes.append(f"{label}: no answer within {timeout}s")
            continue
        code = proc.returncode
        if code == 0:
            results.append(PASS)
            continue
        cannot = code < 0 or code in (126, 127) or code in p.get("unknown_exit", [])
        results.append(UNKNOWN if cannot else FAIL)
        lines = [ln.strip() for ln in out.splitlines() if ln.strip()]
        shown = [ln for ln in lines if ln.startswith("FAIL")] or lines[-1:]
        notes.append(f"{label}: exit {code}: " + " | ".join(shown[:4]))
    if not results:
        return UNKNOWN, "no commands to run"
    worst = FAIL if FAIL in results else UNKNOWN if UNKNOWN in results else PASS
    return worst, "; ".join(notes)[:600] or f"{len(results)} command(s) exited 0"


def probe_http(p, timeout):
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))  # loopback must not go via a proxy
    try:
        with opener.open(p["url"], timeout=timeout) as r:
            return (PASS if r.status == 200 else FAIL), f"HTTP {r.status}"
    except urllib.error.HTTPError as e:
        return FAIL, f"HTTP {e.code}"
    except (urllib.error.URLError, ConnectionError, TimeoutError) as e:
        return FAIL, f"no answer: {getattr(e, 'reason', e)}"


def probe_unit_running(p, timeout):
    """A user unit is running when its cgroup holds a process. Needs no D-Bus, so it works under cron."""
    uid = os.getuid()
    root = Path(p.get("cgroup_root") or f"/sys/fs/cgroup/user.slice/user-{uid}.slice/user@{uid}.service")
    if not root.is_dir():
        return UNKNOWN, f"cannot read the user cgroup tree at {root}"
    found = [d for d in (root / p["unit"], *root.glob(f"*.slice/{p['unit']}")) if d.is_dir()]
    pids = [pid for d in found for pid in (d / "cgroup.procs").read_text().split()]
    if pids:
        return PASS, f"{len(pids)} process(es)"
    return FAIL, "not running (no process in its cgroup)"


def probe_timer_ran(p, timeout):
    """systemd touches this stamp each time a Persistent=true timer fires."""
    data = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share")
    stamp = Path(p.get("stamp") or data / "systemd/timers" / f"stamp-{p['timer']}").expanduser()
    if not stamp.exists():
        return UNKNOWN, f"no timer stamp at {stamp}"
    age = time.time() - stamp.stat().st_mtime
    if age < -300:
        return UNKNOWN, "timer stamp is in the future"
    return (PASS if age <= seconds(p["max_age"]) else FAIL), f"last fired {age_text(max(age, 0))} ago"


def probe_backup_status(p, timeout):
    """status.json written by integrations/backup/backup.py (times are local)."""
    status = json.loads(Path(p["path"]).expanduser().read_text(encoding="utf-8"))
    limit, notes, bad = seconds(p["max_age"]), [], False
    for key in ("last_build", "last_push"):
        run = status[key]
        age = time.time() - time.mktime(time.strptime(run["time"], "%Y-%m-%d %H:%M"))
        ok = run["ok"] is True
        bad = bad or not ok or age > limit
        notes.append(f"{key[5:]} {'ok' if ok else 'NOT ok'} {age_text(max(age, 0))} ago")
    return (FAIL if bad else PASS), ", ".join(notes)


def probe_disk_free(p, timeout):
    u = shutil.disk_usage(p["path"])
    percent = 100 * u.free / u.total
    return (PASS if percent > p["min_percent"] else FAIL), f"{percent:.1f}% free on {p['path']}"


PROBES = {"command": probe_command, "http": probe_http, "unit_running": probe_unit_running,
          "timer_ran": probe_timer_ran, "backup_status": probe_backup_status, "disk_free": probe_disk_free}


def answer(check):
    probe = check.get("probe")
    kind = probe.get("type") if isinstance(probe, dict) else None
    if kind not in PROBES:
        return UNKNOWN, f"no probe of type {kind!r}"
    try:
        return PROBES[kind](probe, check.get("timeout", 30))
    except Exception as e:  # noqa: BLE001 - whatever stops a check from answering is "unknown", never silence
        return UNKNOWN, f"check could not run: {type(e).__name__}: {e}"[:600]


# -- config and state

def load_checks(path: Path) -> list:
    try:
        checks = json.loads(path.read_text(encoding="utf-8"))["checks"]
        seen = set()
        for c in checks:
            if not re.fullmatch(r"[a-z0-9][a-z0-9-]*", c["id"]) or c["id"] in seen:
                raise ValueError(f"bad or duplicate id {c['id']!r}")
            seen.add(c["id"])
            if not c["question"] or c["severity"] not in SEVERITIES:
                raise ValueError(f"{c['id']}: needs a question and a severity in {SEVERITIES}")
            seconds(c["every"])
        if not checks:
            raise ValueError("no checks")
    except (OSError, ValueError, KeyError, TypeError) as e:
        raise EngineError(f"cannot use {path}: {type(e).__name__}: {e}") from e
    return checks


def state_dir() -> Path:
    base = os.environ.get("XDG_STATE_HOME") or ""
    base = Path(base) if base.startswith("/") else Path.home() / ".local/state"
    return base / "heartbeat" / "standing-checks"


def load_state(path: Path) -> dict:
    if not path.exists():
        return {"checks": {}, "findings": {}}
    try:
        state = json.loads(path.read_text(encoding="utf-8"))
        state["checks"].keys(), state["findings"].keys()
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:
        # Starting over would silently close every open finding.
        raise EngineError(f"cannot read {path} ({type(e).__name__}); repair it or move it aside") from e
    return state


def run(checks, directory: Path, ids=None, run_all=False, now=None) -> dict:
    """Run what is due (or asked for), update findings, save state, return the report."""
    now = time.time() if now is None else now
    wanted = set(ids or [])
    missing = wanted - {c["id"] for c in checks}
    if missing:
        raise EngineError(f"no such check: {', '.join(sorted(missing))}")
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    with open(directory / "lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        path = directory / "state.json"
        state = load_state(path)
        ran, events = [], []
        for c in checks:
            cid = c["id"]
            if wanted:
                due = cid in wanted
            else:
                last = state["checks"].get(cid, {}).get("last_run")
                # 60s grace, so a 15m check is not skipped by a 15m scheduler that fires a little early
                due = run_all or last is None or now - last >= seconds(c["every"]) - 60 or now < last
            if not due:
                continue
            result, detail = answer(c)
            ran.append({"id": cid, "result": result, "detail": detail})
            state["checks"][cid] = {"last_run": now, "result": result, "detail": detail}
            finding = state["findings"].get(cid)
            if result == PASS:
                if finding:
                    del state["findings"][cid]
                    events.append({"at": now, "event": "resolve", "id": cid, "detail": detail})
                continue
            if not finding:
                finding = state["findings"][cid] = {"opened": now, "count": 0}
                events.append({"at": now, "event": "open", "id": cid, "result": result, "detail": detail})
            finding.update(result=result, detail=detail, last_seen=now, count=finding["count"] + 1)
        # History first: a crash here can repeat an event but cannot lose one.
        if events:
            with open(directory / "findings.jsonl", "a", encoding="utf-8") as fh:
                fh.writelines(json.dumps(e) + "\n" for e in events)
        tmp = directory / "state.json.tmp"
        tmp.write_text(json.dumps(state, indent=1) + "\n", encoding="utf-8")
        os.replace(tmp, path)
    known = {c["id"]: c for c in checks}
    findings = []
    for cid, f in state["findings"].items():
        c = known.get(cid, {})
        findings.append(dict(f, id=cid, severity=c.get("severity", "high"),
                             question=c.get("question", "(removed from checks.json; only a pass closes it)")))
    findings.sort(key=lambda f: (SEVERITIES.index(f["severity"]), f["id"]))
    never = [c["id"] for c in checks if c["id"] not in state["checks"]]
    return {"ran": ran, "findings": findings, "total": len(checks), "never_run": never,
            "resolved": [e["id"] for e in events if e["event"] == "resolve"]}


def summary(report, now=None) -> str:
    now = time.time() if now is None else now
    ran = report["ran"]
    counts = ", ".join(f"{sum(r['result'] == k for r in ran)} {k}" for k in (PASS, FAIL, UNKNOWN))
    lines = [f"Standing checks: ran {len(ran)} of {report['total']} ({counts}); {len(report['findings'])} open"]
    for f in report["findings"]:
        lines.append(f"  {f['result'].upper():7} [{f['severity']}] {f['id']}: {f['question']}")
        lines.append(f"          {f['detail']} (open {age_text(max(now - f['opened'], 0))}, seen {f['count']}x)")
    if report["resolved"]:
        lines.append("  closed by a pass: " + ", ".join(report["resolved"]))
    return "\n".join(lines)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Run the standing checks.")
    ap.add_argument("--all", action="store_true", help="run every check now")
    ap.add_argument("--id", action="append", help="run this check now (repeatable)")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--cron", action="store_true", help="silent when clear; exit 0 unless the engine failed")
    ap.add_argument("--config", type=Path, default=CONFIG)
    args = ap.parse_args(argv)
    try:
        report = run(load_checks(args.config), state_dir(), ids=args.id, run_all=args.all)
    except (EngineError, OSError) as e:
        print(f"Standing checks BROKEN: {e}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(report, indent=1))
    elif not args.cron or report["findings"] or report["resolved"]:
        print(summary(report))
    return 0 if args.cron or not report["findings"] else 1


if __name__ == "__main__":
    sys.exit(main())
