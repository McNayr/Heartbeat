#!/usr/bin/env python3
"""Lanes: each Heartbeat lane joined to its Herdr space and terminals, checkpoint, cards and dispatch jobs.

The orchestrator and the Heartbeat Console (POST /api/lanes/{key}/resume) use this one script:

  lanes.py ls [--all] [--json] [--url URL]     GET /api/lanes: the lanes that need you first, then the rest in API
                                               order (--all: superseded lanes too, quiet lanes one per line;
                                               --json: the payload unchanged)
  lanes.py show <lane> [--json] [--url URL]    GET /api/lanes/<lane>: one lane in detail (--json: {"lane": row})
  lanes.py resume <lane> [--new] [--no-focus] [--dry-run] [--json] [--url URL] [--row -]
  lanes.py pin <lane> <space> [--json] [--url URL]
  lanes.py unpin <lane> [--json] [--url URL]
  lanes.py focus <terminal> [--dry-run] [--json]  show one terminal in the Herdr window (the Office's "Show in Herdr")

resume takes the lane row from stdin (--row -, the way the Console passes it) or GET /api/lanes/<lane>?fresh=1,
then does the first that applies:
  1. the lane has agent terminals (and no --new): show the best one (blocked, working, idle, done, error, no
     status; Hermes first; then list order): herdr-app do agent.focus --terminal <t>. With --no-focus nothing
     runs: action "found" only says where that agent is (the operator's screen stays as it is)
  2. no project or no home folder (unattached lanes): refused, open it yourself
  3. its space has an id: herdr-app do tab.new --space <id> --name <lane> --folder <home> --argv <A> --focus <F>
  4. no space: herdr-app do space.new --name <name> --folder <home> --tab <lane> --argv <A> --focus <F>, and the
     new space is pinned to the project (its main lane)
  5. a space without an id (read while herdr-app was down), or `herdr-app ls` fails: unavailable
<A> = ["hermes-hb","chat","-q","resume <project>[, lane <lane>]"] ($HEARTBEAT_LANES_HERMES replaces hermes-hb).
Never --task: herdr-app appends it to argv as a positional and Hermes rejects it. <F> = false with --no-focus.
--new skips 1 (with a note when an agent of the lane is working); --dry-run prints the command, runs nothing.

Double-start guard: each start (3 or 4) is recorded as {<lane>: {terminal, space_id, tab_id, at}} in
$HEARTBEAT_LANES_STARTS_FILE (default $XDG_RUNTIME_DIR/heartbeat-console/lane-starts.json when that folder
exists, else ~/.cache/heartbeat-console/lane-starts.json; records 90 s old are dropped on the next write). For
90 s a resume of that lane without --new treats that terminal as the lane's agent even before herdr-app has
detected Hermes in it (found in the row, else in `herdr-app ls`): "shown", or "found" with --no-focus, so a
double click or a second request never starts a second Hermes. Resumes run one at a time under an flock on
<that file>.lock (waiting up to 18 s); without the lock nothing starts. --dry-run reads the record, takes no lock.

focus checks that `herdr-app ls` lists the terminal, then runs herdr-app do agent.focus --terminal <t>, the call
resume's step 1 makes. The Console runs it only when the operator clicks "Show in Herdr"; --dry-run only reads ls.

pin resolves <space> in `herdr-app ls` by id, exact name, squash-equal name, then a unique squash prefix, and
writes {"version": 1, "pins": {<lane>: {space_id, space_name, pinned_at}}} to $HEARTBEAT_CONSOLE_LANES_FILE
(default ~/.config/heartbeat-console/lanes.json) through a temp file beside it and os.replace. unpin removes
the lane as given, else the lane the Console resolves it to.

herdr-app is $HERDR_APP_BIN, else herdr-app on PATH, else ~/.local/bin/herdr-app; 15 s per call, no shell.
Exit codes: 0 ok · 1 error · 2 not found · 3 ambiguous · 4 refused · 5 unavailable (the Console or the Herdr
window) · 64 usage. --json prints one result object for every resume, pin and unpin outcome and every error:
{ok, lane, project, action, space_id, tab_id, terminal, sent, message, dry_run, argv, error, reason, candidates}.
--url defaults to $HEARTBEAT_CONSOLE_URL, else http://127.0.0.1:8787. Stdlib only.
"""

from __future__ import annotations

import argparse
import contextlib
import fcntl
import http.client
import importlib.util
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, TextIO


def _load_trust() -> Any:
    """scripts/trust.py, as a module (the scripts are programs, not a package)."""
    spec = importlib.util.spec_from_file_location("heartbeat_trust", Path(__file__).resolve().with_name("trust.py"))
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


trust = _load_trust()

DEFAULT_URL = "http://127.0.0.1:8787"
CONSOLE_UP = shlex.quote(str(Path(__file__).resolve().parents[2] / "scripts" / "console_up.sh"))  # the kit's starter
HTTP_TIMEOUT = 20.0
HERDR_TIMEOUT = 15.0  # herdr-app do
LS_TIMEOUT = 4.0  # herdr-app ls (~4 ms when the window runs): ls + do stay inside the Console's 20 s for the script
NEXT_CLIP = 90
NEEDS_YOU = ("blocked", "error")
HERMES = "hermes-hb"  # $HEARTBEAT_LANES_HERMES overrides it
AGENT_ORDER = {"blocked": 0, "working": 1, "idle": 2, "done": 3, "error": 4, None: 5}  # which agent `resume` shows
HERDR_DOWN = "the Herdr window is not running; open it and retry"
PINS_VERSION = 1
TERMINAL_RE = re.compile(r"^(?:[A-Za-z0-9_-]{1,32}/)?[A-Za-z0-9_-]{1,40}$")  # t1f, or machine/t1f
START_GRACE_S = 90  # how long a start this script made counts as the lane's agent before herdr-app detects it
LOCK_WAIT_S = 18.0  # a resume waits this long for another to finish (inside the Console's 20 s for the script)

EXIT_OK = 0
EXIT_ERROR = 1
EXIT_NOT_FOUND = 2
EXIT_AMBIGUOUS = 3
EXIT_REFUSED = 4
EXIT_UNAVAILABLE = 5
EXIT_USAGE = 64
REASONS = {
    EXIT_ERROR: "error", EXIT_NOT_FOUND: "not_found", EXIT_AMBIGUOUS: "ambiguous",
    EXIT_REFUSED: "refused", EXIT_UNAVAILABLE: "unavailable", EXIT_USAGE: "usage",
}


class Failure(Exception):
    """Ends a command with an exit code and a message; ``fields`` go into the result object."""

    def __init__(self, code: int, message: str, **fields: Any) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.fields = fields


class Usage(Exception):
    pass


# --------------------------------------------------------------------------- the Console


class ConsoleDown(Exception):
    pass


def console_base(url: str | None) -> str:
    base = (url or os.environ.get("HEARTBEAT_CONSOLE_URL") or DEFAULT_URL).rstrip("/")
    if not base.startswith(("http://", "https://")):
        raise Usage(f"the Console URL must start with http:// or https:// (got {base!r})")
    return base


def _json_or_none(data: bytes) -> Any:
    try:
        return json.loads(data.decode("utf-8", errors="replace"))
    except ValueError:
        return None


def http_get(url: str, timeout: float) -> tuple[int, Any]:
    """(status, parsed JSON body or None). No proxy: the Console is local. ConsoleDown when unreachable."""
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(url, timeout=timeout) as resp:
            return resp.status, _json_or_none(resp.read())
    except urllib.error.HTTPError as exc:
        try:
            body = exc.read()
        except OSError:
            body = b""
        finally:
            exc.close()
        return exc.code, _json_or_none(body)
    except (urllib.error.URLError, OSError, http.client.HTTPException) as exc:
        raise ConsoleDown(str(getattr(exc, "reason", None) or exc)) from exc


class Console:
    def __init__(self, base: str, get: Callable[[str, float], tuple[int, Any]] = http_get) -> None:
        self.base = base
        self._get = get

    def _call(self, path: str) -> tuple[int, Any]:
        try:
            return self._get(self.base + path, HTTP_TIMEOUT)
        except ConsoleDown as exc:
            raise Failure(EXIT_UNAVAILABLE, f"the Heartbeat Console is not reachable at {self.base} ({exc}); start it: {CONSOLE_UP}") from exc

    def _unexpected(self, path: str, status: int, body: Any) -> Failure:
        if status == 404:
            return Failure(
                EXIT_UNAVAILABLE,
                f"the Heartbeat Console at {self.base} does not serve /api/lanes (a build from before Lanes is "
                "running; restart heartbeat-console.service)",
            )
        detail = body.get("error") or body.get("detail") if isinstance(body, dict) else None
        return Failure(EXIT_ERROR, f"GET {path} answered HTTP {status}: {_shown(str(detail or body), 300)}")

    def lanes(self) -> dict[str, Any]:
        status, body = self._call("/api/lanes")
        if status == 200 and isinstance(body, dict) and isinstance(body.get("lanes"), list):
            return body
        raise self._unexpected("/api/lanes", status, body)

    def lane(self, key: str, fresh: bool = False) -> dict[str, Any]:
        """The lane row the Console resolves ``key`` to (lane slug, project slug or name, space name)."""
        path = "/api/lanes/" + urllib.parse.quote(key, safe="") + ("?fresh=1" if fresh else "")
        status, body = self._call(path)
        if status == 200 and isinstance(body, dict) and isinstance(body.get("lane"), dict):
            return body["lane"]
        if isinstance(body, dict) and isinstance(body.get("detail"), dict):
            body = body["detail"]  # the same object, raised as FastAPI's HTTPException(detail=...)
        reason = body.get("reason") if isinstance(body, dict) else None
        candidates = [str(c) for c in body.get("candidates") or []] if isinstance(body, dict) else []
        if status == 404 and reason == "not_found":
            hint = f"; did you mean: {', '.join(candidates)}?" if candidates else ""
            raise Failure(EXIT_NOT_FOUND, f"no lane matches {key!r}{hint}", candidates=candidates)
        if status == 409 and reason == "ambiguous":
            raise Failure(EXIT_AMBIGUOUS, f"{key!r} matches several lanes: {', '.join(candidates)}; name one", candidates=candidates)
        raise self._unexpected(path, status, body)


# --------------------------------------------------------------------------- herdr-app (the Herdr window)


class HerdrError(Exception):
    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


def resolve_herdr_app() -> str:
    """$HERDR_APP_BIN, else herdr-app on PATH, else ~/.local/bin/herdr-app (systemd units lack ~/.local/bin)."""
    return os.environ.get("HERDR_APP_BIN") or shutil.which("herdr-app") or os.path.expanduser("~/.local/bin/herdr-app")


def _parse_json_text(text: str | None) -> Any:
    text = (text or "").strip()
    if not text:
        return None
    try:
        return json.loads(text)
    except ValueError:
        try:
            return json.loads(text.splitlines()[-1])
        except ValueError:
            return None


def _cut_output(text: str, limit: int) -> str:
    """``text`` in at most ``limit`` characters: its beginning ending in "…", then its last line, whole when it is short,
    else that line's beginning ending in "…". A long last line that starts early gets no part of its own: the beginning
    of ``text`` already shows it.

    The Console takes the chat gateway's key out later. It knows a key cut short by the "…" after it, never one that
    lost its beginning, so no kept piece starts inside a line.
    """
    if len(text) <= limit:
        return text
    last = text.splitlines()[-1]
    if len(last) <= limit // 2:
        return f"{text[:limit - len(last) - 2]}…\n{last}"
    head = limit - limit // 2 - 1  # the beginning with its mark, when the last line gets the rest
    if len(text) - len(last) >= head:
        return f"{text[:head - 1]}…\n{last[:limit // 2 - 1]}…"
    return text[: limit - 1] + "…"


def _shown(text: str, limit: int) -> str:
    """Another program's text as it may be shown: what looks like a secret is hidden first, then it is cut."""
    return _cut_output(trust.shown_output(text), limit)


def _failure_detail(done: "subprocess.CompletedProcess[str]") -> str:
    """herdr-app prints ``{"error": "..."}`` and exits 1; else what it printed. Either is given as ``_shown`` does."""
    for stream in (done.stderr, done.stdout):
        parsed = _parse_json_text(stream)
        if isinstance(parsed, dict) and parsed.get("error"):
            return _shown(str(parsed["error"]), 300)
    tail = (done.stderr or "").strip() or (done.stdout or "").strip()
    return _shown(tail, 300) if tail else "no output"


class HerdrApp:
    """``herdr-app ls`` and ``herdr-app do <command> --key value ...``, one subprocess each, no shell."""

    def __init__(self, binary: str | None = None, run: Callable[..., Any] = subprocess.run, timeout: float = HERDR_TIMEOUT) -> None:
        self.binary = binary or resolve_herdr_app()
        self._run = run
        self.timeout = timeout

    def _call(self, args: list[str], what: str, timeout: float) -> "subprocess.CompletedProcess[str]":
        try:
            return self._run([self.binary, *args], capture_output=True, text=True, timeout=timeout, stdin=subprocess.DEVNULL)
        except subprocess.TimeoutExpired as exc:
            raise HerdrError(f"{what} did not answer within {timeout:g} s; look at the Herdr window before retrying") from exc
        except OSError as exc:
            raise HerdrError(f"cannot run {self.binary}: {exc.strerror or exc}") from exc

    def ls(self) -> dict[str, Any]:
        done = self._call(["ls"], "herdr-app ls", min(self.timeout, LS_TIMEOUT))
        if done.returncode != 0:
            raise HerdrError(f"herdr-app ls exited {done.returncode}: {_failure_detail(done)}")
        answer = _parse_json_text(done.stdout)
        if not isinstance(answer, dict) or not isinstance(answer.get("spaces"), list):
            raise HerdrError(f"herdr-app ls printed no spaces: {_shown((done.stdout or '').strip(), 200)!r}")
        return answer

    def do(self, command: list[str], need_answer: bool = True) -> dict[str, Any]:
        what = f"herdr-app do {command[0]}"
        done = self._call(["do", *command], what, self.timeout)
        if done.returncode != 0:
            raise HerdrError(f"{what} failed (exit {done.returncode}): {_failure_detail(done)}")
        answer = _parse_json_text(done.stdout)
        if isinstance(answer, dict) and answer.get("error"):
            raise HerdrError(f"{what} failed: {_shown(str(answer['error']), 300)}")
        if isinstance(answer, dict):
            return answer
        if not need_answer and not (done.stdout or "").strip():
            return {}  # agent.focus makes nothing, so it may print nothing
        raise HerdrError(f"{what} printed no JSON object: {_shown((done.stdout or '').strip(), 200)!r}")


# --------------------------------------------------------------------------- the pins file (operator overrides)


def pins_path() -> Path:
    return Path(os.environ.get("HEARTBEAT_CONSOLE_LANES_FILE") or os.path.expanduser("~/.config/heartbeat-console/lanes.json"))


def load_pins(path: Path) -> dict[str, Any]:
    """The whole document; a missing file is an empty one. A file this script cannot read is never overwritten."""
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return {"version": PINS_VERSION, "pins": {}}
    except OSError as exc:
        raise Failure(EXIT_ERROR, f"cannot read the pins file {path}: {exc.strerror or exc}") from exc
    try:
        doc = json.loads(text)
    except ValueError:
        doc = None
    if not isinstance(doc, dict) or not isinstance(doc.get("pins", {}), dict):
        raise Failure(EXIT_ERROR, f"the pins file {path} is not a pins document ({{\"version\": 1, \"pins\": {{...}}}}); fix or remove it, nothing was changed")
    doc.setdefault("version", PINS_VERSION)
    doc.setdefault("pins", {})
    return doc


def save_pins(path: Path, doc: dict[str, Any]) -> None:
    """A temp file in the same folder, then os.replace: readers see the old file or the new one, never half."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(json.dumps(doc, indent=2) + "\n")
            fh.flush()
            os.fsync(fh.fileno())
        os.chmod(tmp, 0o644)
        os.replace(tmp, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp)
        raise


def iso_utc(ts: float) -> str:
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def pin_entry(space_id: str, space_name: Any, ts: float) -> dict[str, Any]:
    return {"space_id": space_id, "space_name": space_name, "pinned_at": iso_utc(ts)}


# --------------------------------------------------------------------------- start records (the double-start guard)


def starts_path() -> Path:
    """$HEARTBEAT_LANES_STARTS_FILE, else the runtime folder (cleared at boot) when it exists, else the cache."""
    override = os.environ.get("HEARTBEAT_LANES_STARTS_FILE")
    if override:
        return Path(override)
    runtime = os.environ.get("XDG_RUNTIME_DIR")
    if runtime and os.path.isdir(runtime):
        return Path(runtime) / "heartbeat-console" / "lane-starts.json"
    return Path(os.path.expanduser("~/.cache/heartbeat-console/lane-starts.json"))


def _is_fresh(record: Any, now: float) -> bool:
    """A start record ({terminal, space_id, tab_id, at}) written less than START_GRACE_S ago."""
    if not isinstance(record, dict) or not isinstance(record.get("terminal"), str) or not record["terminal"]:
        return False
    at = record.get("at")
    if isinstance(at, bool) or not isinstance(at, (int, float)):
        return False
    return -START_GRACE_S < now - at < START_GRACE_S


def load_starts(path: Path) -> dict[str, Any]:
    """The records; a missing, unreadable or broken file holds none (the records only guard, they decide nothing alone)."""
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return doc if isinstance(doc, dict) else {}


def fresh_start(path: Path, lane: str, now: float) -> dict[str, Any] | None:
    record = load_starts(path).get(lane)
    return record if _is_fresh(record, now) else None


def record_start(path: Path, lane: str, record: dict[str, Any], now: float) -> str:
    """Write the lane's start and drop the stale records: '' when written, else a sentence saying why not."""
    kept = {k: v for k, v in load_starts(path).items() if k != lane and _is_fresh(v, now)}
    kept[lane] = record
    failed = f"Could not record the start in {path} ({{}}): for {START_GRACE_S} s another resume of {lane} could start a second Hermes."
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    except OSError as exc:
        return failed.format(exc.strerror or exc)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(json.dumps(kept, indent=2) + "\n")
        os.replace(tmp, path)
    except OSError as exc:
        with contextlib.suppress(OSError):
            os.unlink(tmp)
        return failed.format(exc.strerror or exc)
    return ""


@contextlib.contextmanager
def resume_lock(path: Path, wait: float = LOCK_WAIT_S):
    """One resume at a time: the second of two requests waits for the first, then finds the first's record."""
    lock = path.with_name(path.name + ".lock")
    try:
        lock.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(lock, os.O_RDWR | os.O_CREAT, 0o600)
    except OSError as exc:
        raise Failure(EXIT_ERROR, f"cannot take the resume lock {lock}: {exc.strerror or exc}; nothing was started") from exc
    try:
        deadline = time.monotonic() + wait
        while True:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() >= deadline:
                    raise Failure(
                        EXIT_UNAVAILABLE, f"another resume still holds the lock {lock} after {wait:g} s; nothing was started, retry in a moment",
                    ) from None
                time.sleep(0.05)
        yield
    finally:
        os.close(fd)  # closing the descriptor releases the lock


def find_terminal(listing: dict[str, Any], terminal: str) -> tuple[dict[str, Any], dict[str, Any]] | None:
    """The (space, tab) holding a terminal in `herdr-app ls`, or None."""
    for space in listing.get("spaces") or []:
        for tab in (space.get("tabs") or []) if isinstance(space, dict) else []:
            for term in (tab.get("terminals") or []) if isinstance(tab, dict) else []:
                if isinstance(term, dict) and term.get("terminal") == terminal:
                    return space, tab
    return None


# --------------------------------------------------------------------------- text


def fmt_age(hours: Any) -> str | None:
    if isinstance(hours, bool) or not isinstance(hours, (int, float)):
        return None
    minutes = max(0, int(round(hours * 60)))
    if minutes < 60:
        return f"{minutes}m"
    if minutes < 24 * 60:
        return f"{minutes // 60}h"
    return f"{minutes // (24 * 60)}d"


def clip(text: Any, limit: int = NEXT_CLIP) -> str:
    flat = " ".join(str(text).split())
    return flat if len(flat) <= limit else flat[: limit - 1] + "…"


def plural(n: int, word: str) -> str:
    return f"{n} {word}{'' if n == 1 else 's'}"


def lane_label(row: dict[str, Any]) -> str:
    name = str(row.get("name") or row.get("lane") or "?")
    lane = row.get("lane")
    label = name
    if row.get("kind") in ("side", "unattached") and lane and lane != name:
        label += f" / {lane}"
    if row.get("superseded"):
        label += " (superseded)"
    return label


def space_label(space: Any) -> str:
    if not isinstance(space, dict):
        return "no space"
    label = str(space.get("name") or space.get("id") or "?")
    tab = space.get("tab")
    if isinstance(tab, dict) and tab.get("name"):
        label += f" / {tab['name']}"
    return label


def terminal_label(term: dict[str, Any]) -> str:
    words = [str(term.get("address") or "?"), str(term.get("app") or "shell")]
    if term.get("state"):
        words.append(str(term["state"]))
    return " ".join(words)


def _terminals(row: dict[str, Any]) -> list[dict[str, Any]]:
    return [t for t in row.get("terminals") or [] if isinstance(t, dict)]


def lane_line(row: dict[str, Any]) -> str:
    parts = [lane_label(row)]
    if row.get("priority") is not None:
        parts.append(f"#{row['priority']}")
    parts.append(space_label(row.get("space")))
    terms = _terminals(row)
    parts.append(str(row.get("state") or "none") + (" " + ", ".join(terminal_label(t) for t in terms) if terms else ""))
    checkpoint = row.get("checkpoint")
    if isinstance(checkpoint, dict):
        parts.append(f"ckpt {fmt_age(checkpoint.get('age_hours')) or '?'}")
    for key, word in (("cards", "card"), ("jobs", "job")):
        count = len(row.get(key) or [])
        if key == "cards" and row.get("cards_partial"):
            parts.append(f"at least {plural(count, word)}" if count else "cards unknown")
        elif count:
            parts.append(plural(count, word))
    if isinstance(checkpoint, dict) and checkpoint.get("next_step"):
        parts.append(f"next: {clip(checkpoint['next_step'])}")
    return "  ".join(parts)


def unmatched_label(spaces: Any) -> str:
    """``Game mode, Hermes (ambiguous: a, b), ~ (2 spaces)``: by name; several spaces with one name are counted
    as spaces, so nobody reads the count as terminals."""
    groups: dict[tuple[str, tuple[str, ...]], int] = {}
    for item in spaces or []:
        if isinstance(item, dict):
            key = (str(item.get("name") or item.get("id") or "?"), tuple(str(c) for c in item.get("candidates") or []))
            groups[key] = groups.get(key, 0) + 1
    labels = []
    for (name, candidates), count in sorted(groups.items(), key=lambda kv: (kv[0][0].casefold(), kv[0])):
        label = name + (f" (ambiguous: {', '.join(candidates)})" if candidates else "")
        labels.append(label + (f" ({count} spaces)" if count > 1 else ""))
    return ", ".join(labels)


def format_lanes(payload: dict[str, Any], show_all: bool = False) -> list[str]:
    rows = [r for r in payload.get("lanes") or [] if isinstance(r, dict)]
    needs = [r for r in rows if r.get("state") in NEEDS_YOU]
    quiet = [r for r in rows if r.get("quiet") and r.get("state") not in NEEDS_YOU]
    shown = [
        r for r in rows
        if r.get("state") not in NEEDS_YOU and not r.get("quiet") and (show_all or not r.get("superseded"))
    ]
    lines: list[str] = []
    if needs:
        lines += ["Needs you:"] + ["  " + lane_line(r) for r in needs]
    if shown:
        lines += ["Lanes:"] + ["  " + lane_line(r) for r in shown]
    elif not needs:
        lines.append("Lanes: none")
    if quiet and show_all:
        lines += ["Quiet:"] + ["  " + lane_line(r) for r in quiet]
    elif quiet:
        lines.append("Quiet: " + ", ".join(str(r.get("name") or r.get("lane")) for r in quiet))
    spaces = unmatched_label(payload.get("spaces_unmatched"))
    if spaces:
        lines.append(f"Spaces with no lane: {spaces}")
    lines += [f"error: {e}" for e in payload.get("errors") or []]
    return lines


def _kind_label(row: dict[str, Any]) -> str:
    kind = row.get("kind")
    if kind == "side":
        return f"side lane {row.get('lane')} of {row.get('project')}"
    if kind == "unattached":
        return f"unattached lane {row.get('lane')} (no Heartbeat project)"
    return f"main lane {row.get('lane')}"


def format_lane(row: dict[str, Any]) -> list[str]:
    """``show``: one lane in detail."""
    head = [lane_label(row), _kind_label(row)]
    if row.get("priority") is not None:
        head.append(f"#{row['priority']}")
    if row.get("status"):
        head.append(str(row["status"]))
    lines = ["  ".join(head), f"Home: {row.get('home') or 'none'}"]
    space = row.get("space")
    if isinstance(space, dict):
        where = space_label(space) + (f" ({space['match']} match)" if space.get("match") else "")
        lines.append(f"Space: {where}  {space.get('id') or 'id unknown (herdr-app was not answering)'}")
    else:
        lines.append("Space: none")
    others = [s for s in row.get("other_spaces") or [] if isinstance(s, dict)]
    if others:
        lines.append("Also matches: " + ", ".join(f"{s.get('name')} ({s.get('id')})" for s in others))
    terms = _terminals(row)
    lines.append("Terminals:" if terms else "Terminals: none")
    lines += [
        f"  {t.get('address')}  {t.get('app') or 'shell'}  {t.get('state') or 'no status'}  tab {t.get('tab')}" for t in terms
    ]
    lines.append(f"State: {row.get('state') or 'none'}")
    checkpoint = row.get("checkpoint")
    if isinstance(checkpoint, dict):
        age = fmt_age(checkpoint.get("age_hours"))
        saved = f"saved {age} ago at {checkpoint.get('created_at')}" if age else f"saved at {checkpoint.get('created_at')}"
        lines.append(f"Checkpoint: {saved}  {checkpoint.get('path') or ''}".rstrip())
        lines.append(f"  Active task: {checkpoint.get('active_task') or '-'}")
        lines.append(f"  Next step: {checkpoint.get('next_step') or '-'}")
        blockers = [str(b) for b in checkpoint.get("blockers") or []]
        lines += ["  Blockers:"] + [f"    - {b}" for b in blockers] if blockers else ["  Blockers: none"]
    else:
        lines.append("Checkpoint: none")
    cards = [c for c in row.get("cards") or [] if isinstance(c, dict)]
    if row.get("cards_partial"):
        unread = [b for b in row.get("boards_unread") or [] if isinstance(b, dict)]
        why = "; ".join(
            f"{'the named boards' if b.get('slug') == 'named-boards' else 'the ' + str(b.get('name')) + ' board'}"
            f" could not be read: {b.get('reason')}" for b in unread
        )
        why = why or "the kanban boards could not be read"
        lines.append(f"Cards (at least {len(cards)}; {why}):" if cards else f"Cards: unknown ({why})")
    else:
        lines.append(f"Cards ({len(cards)}):" if cards else "Cards: none")
    lines += [
        f"  {c.get('id')}  {c.get('status')}  {c.get('title')}  ({c.get('assignee') or 'unassigned'}, {c.get('board')})" for c in cards
    ]
    jobs = [j for j in row.get("jobs") or [] if isinstance(j, dict)]
    lines.append(f"Jobs ({len(jobs)}):" if jobs else "Jobs: none")
    lines += [
        f"  {j.get('name')}  {j.get('runtime')} {j.get('mode')}  {j.get('address') or '-'}  started {j.get('started_at')}" for j in jobs
    ]
    preview = row.get("resume")
    if not isinstance(preview, dict):
        preview = {}
    action = str(preview.get("action") or "refused") + (f" {preview['terminal']}" if preview.get("terminal") else "")
    lines.append(f"Resume: {action} - {preview.get('hint') or ''}".rstrip(" -"))
    return lines


# --------------------------------------------------------------------------- commands


class Context:
    def __init__(self, stdin: TextIO, now: Callable[[], float], herdr: Callable[[], HerdrApp] = HerdrApp) -> None:
        self.stdin = stdin
        self.now = now
        self.herdr = herdr


Outcome = tuple[int, list[str], Any]  # exit code, text lines, what --json prints on success (None: the result)


def cmd_ls(args: argparse.Namespace, ctx: Context, result: dict[str, Any]) -> Outcome:
    payload = Console(console_base(args.url)).lanes()
    return EXIT_OK, format_lanes(payload, show_all=args.all), payload


def cmd_show(args: argparse.Namespace, ctx: Context, result: dict[str, Any]) -> Outcome:
    result["lane"] = args.lane
    row = Console(console_base(args.url)).lane(args.lane)
    return EXIT_OK, format_lane(row), {"lane": row}


def read_row(stdin: TextIO) -> dict[str, Any]:
    """``--row -``: one lane row on stdin, bare or wrapped as ``show --json`` prints it (``{"lane": row}``)."""
    try:
        row = json.loads(stdin.read())
    except ValueError as exc:
        raise Usage(f"--row -: stdin is not JSON ({exc})") from exc
    if isinstance(row, dict) and isinstance(row.get("lane"), dict):
        row = row["lane"]
    if not isinstance(row, dict) or not isinstance(row.get("lane"), str) or not row["lane"]:
        raise Usage('--row -: stdin must hold one lane row (an object with a "lane" string), as GET /api/lanes/<lane> answers it')
    return row


def pick_agent(agents: list[dict[str, Any]]) -> dict[str, Any]:
    """By state (blocked, working, idle, done, error, none), then Hermes first, then list order."""
    ranked = sorted(enumerate(agents), key=lambda it: (AGENT_ORDER.get(it[1].get("state"), 6), it[1].get("app") != "hermes", it[0]))
    return ranked[0][1]


def _where(space: dict[str, Any] | None, term: dict[str, Any]) -> str:
    name = space.get("name") if space else None
    return f"{name} / {term.get('tab')}" if name else f"tab {term.get('tab')}"


class Plan:
    """What ``resume`` does for a row: the herdr-app command, the first message, and how to say it."""

    def __init__(self, action: str, command: list[str], done: Callable[[Any], str], planned: str,
                 sent: str | None = None, agent: dict[str, Any] | None = None, note: str = "") -> None:
        self.action = action
        self.command = command
        self.done = done  # the message once herdr-app answered (given the new terminal, if any)
        self.planned = planned  # the --dry-run message
        self.sent = sent
        self.agent = agent
        self.note = note


def plan_resume(row: dict[str, Any], new: bool, focus: bool) -> Plan:
    """The contract's decision, first match wins: 1 show the agent; 2 refuse; 3 open a tab in the lane's space;
    4 create a space; 5 unavailable (the row has a space but no id: herdr-app was not answering).

    ``focus`` false means "leave what the operator is looking at alone" in every branch: with an agent already in
    the lane there is nothing to start, so step 1 only says where it is (action ``found``, no herdr-app call)."""
    lane, project = str(row["lane"]), row.get("project")
    space = row.get("space") if isinstance(row.get("space"), dict) else None
    agents = [t for t in _terminals(row) if t.get("app")]
    if agents and not new:
        agent = pick_agent(agents)
        address = str(agent.get("address"))
        what = f"{agent.get('app')} ({agent.get('state') or 'no status'}) in {_where(space, agent)} ({address})"
        if not focus:
            left = f"Found {what}; left the screen as it is (--no-focus)."
            return Plan("found", [], lambda _t: left, left, agent=agent)
        return Plan("shown", ["agent.focus", "--terminal", address], lambda _t: f"Showed {what}.", f"Would show {what}.", agent=agent)
    home = row.get("home")
    if not project or not home:
        raise Failure(EXIT_REFUSED, f"{lane} is not a Heartbeat project with a home folder: open it yourself")
    if not os.path.isdir(home):
        raise Failure(EXIT_REFUSED, f"{lane}'s home folder {home} does not exist: open it yourself")
    side = row.get("kind") == "side" or (row.get("kind") is None and lane != project)
    sent = f"resume {project}, lane {lane}" if side else f"resume {project}"
    hermes = os.environ.get("HEARTBEAT_LANES_HERMES") or HERMES
    program = json.dumps([hermes, "chat", "-q", sent], ensure_ascii=False, separators=(",", ":"))  # never --task
    tail = ["--argv", program, "--focus", "true" if focus else "false"]
    working = [t for t in agents if t.get("state") == "working"]
    note = ""
    if working:
        who = ", ".join(f"{t.get('address')} ({t.get('app')})" for t in working)
        note = f" Note: {who} {'is' if len(working) == 1 else 'are'} still working in this lane."
    starting, would_start = f'Hermes is starting with "{sent}".', f'Hermes would start with "{sent}".'
    if space and space.get("id"):
        where = space.get("name") or space["id"]
        return Plan(
            "opened_tab", ["tab.new", "--space", str(space["id"]), "--name", lane, "--folder", home, *tail],
            lambda t: f"Opened tab {lane} in {where}{_paren(t)}: {starting}", f"Would open tab {lane} in {where}: {would_start}",
            sent=sent, note=note,
        )
    if space is None:
        name = str(row.get("name") or project)
        return Plan(
            "created_space", ["space.new", "--name", name, "--folder", home, "--tab", lane, *tail],
            lambda t: f"Created space {name} with tab {lane}{_paren(t)}: {starting}",
            f"Would create space {name} with tab {lane} and pin it to {project}: {would_start}",
            sent=sent, note=note,
        )
    raise Failure(EXIT_UNAVAILABLE, f"{HERDR_DOWN} (the lane's space {space.get('name')} has no id: herdr-app did not answer)")


def _paren(text: Any) -> str:
    return f" ({text})" if text else ""


def plan_starting(where: str, agent: dict[str, Any], focus: bool) -> Plan:
    """The Hermes this script started for the lane under START_GRACE_S ago: herdr-app may not have detected it yet
    (no app on the terminal), but it is the lane's agent all the same, so it is shown and nothing starts."""
    address = str(agent["address"])
    what = f"Hermes is still starting in {where} ({address})"
    if not focus:
        left = what + "; left the screen as it is (--no-focus)."
        return Plan("found", [], lambda _t: left, left, agent=agent)
    return Plan("shown", ["agent.focus", "--terminal", address], lambda _t: what + "; showed it.", what + "; would show it.", agent=agent)


def _ls(herdr: HerdrApp) -> dict[str, Any]:
    try:
        return herdr.ls()
    except HerdrError as exc:
        raise Failure(EXIT_UNAVAILABLE, f"{HERDR_DOWN} ({exc.message})") from exc


def cmd_resume(args: argparse.Namespace, ctx: Context, result: dict[str, Any]) -> Outcome:
    result.update(lane=args.lane, dry_run=bool(args.dry_run))
    if args.row is not None and args.row != "-":
        raise Usage("--row takes - (the lane row as JSON on stdin)")
    row = read_row(ctx.stdin) if args.row == "-" else Console(console_base(args.url)).lane(args.lane, fresh=True)
    result.update(lane=str(row["lane"]), project=row.get("project"))
    starts = starts_path()
    if args.dry_run:
        return _resume(args, ctx, result, row, starts)
    with resume_lock(starts):  # taken before any herdr-app call; held across deciding, starting and recording
        return _resume(args, ctx, result, row, starts)


def _starting_plan(args: argparse.Namespace, ctx: Context, row: dict[str, Any], starts: Path) -> tuple[Plan | None, HerdrApp | None, dict[str, Any] | None]:
    """The guard: a fresh start record whose terminal is in the row, else (not --dry-run) in `herdr-app ls`.
    Returns the plan (None: no recent start to show), and the herdr-app client and listing when it read ls."""
    terminals = _terminals(row)
    if args.new or any(t.get("app") for t in terminals):
        return None, None, None  # --new starts one on purpose; a detected agent is shown the usual way
    lane = str(row["lane"])
    record = fresh_start(starts, lane, ctx.now())
    if record is None:
        return None, None, None
    focus = not args.no_focus
    terminal = record["terminal"]
    raw_space = row.get("space")
    space: dict[str, Any] = raw_space if isinstance(raw_space, dict) else {}
    in_row = next((t for t in terminals if t.get("address") == terminal), None)
    if in_row is not None:
        agent = {"address": terminal, "tab_id": record.get("tab_id") or in_row.get("tab_id"), "space_id": space.get("id") or record.get("space_id")}
        return plan_starting(str(space.get("name") or space.get("id") or lane), agent, focus), None, None
    if args.dry_run:
        return None, None, None  # a dry run calls no herdr-app, so it trusts the row alone
    herdr = ctx.herdr()
    listing = _ls(herdr)
    found = find_terminal(listing, terminal)
    if found is None:
        return None, herdr, listing  # its terminal is gone: the record no longer counts
    where, tab = found
    agent = {"address": terminal, "tab_id": tab.get("id") or record.get("tab_id"), "space_id": where.get("id") or record.get("space_id")}
    return plan_starting(str(where.get("name") or where.get("id") or lane), agent, focus), herdr, listing


def _resume(args: argparse.Namespace, ctx: Context, result: dict[str, Any], row: dict[str, Any], starts: Path) -> Outcome:
    plan, herdr, listing = _starting_plan(args, ctx, row, starts)
    if plan is None:
        plan = plan_resume(row, new=args.new, focus=not args.no_focus)
    space = row.get("space")
    if not isinstance(space, dict):
        space = {}
    result["space_id"] = space.get("id")  # where it happens; a space it creates has no id until herdr-app answers
    if plan.agent is not None:
        result.update(tab_id=plan.agent.get("tab_id"), terminal=plan.agent.get("address"))
        if plan.agent.get("space_id"):
            result["space_id"] = plan.agent["space_id"]
    if not plan.command:  # "found" (--no-focus, the lane already has an agent): nothing to run, not even ls
        result.update(action=plan.action, message=plan.planned)
        return EXIT_OK, [result["message"]], None
    herdr = herdr or ctx.herdr()
    result["argv"] = [herdr.binary, "do", *plan.command]
    if args.dry_run:
        result.update(action=plan.action, message=plan.planned + plan.note)
        return EXIT_OK, [result["message"], "would run: " + shlex.join(result["argv"])], None
    if listing is None:
        _ls(herdr)  # the Herdr window answers before anything starts
    try:
        answer = herdr.do(plan.command, need_answer=plan.agent is None)
    except HerdrError as exc:
        raise Failure(EXIT_ERROR, exc.message) from exc
    result.update(action=plan.action, sent=plan.sent)
    if plan.agent is None:
        result.update(space_id=answer.get("space") or space.get("id"), tab_id=answer.get("tab"), terminal=answer.get("terminal"))
    message = plan.done(result["terminal"])
    if plan.action == "created_space":
        project = str(row.get("project"))
        message += " " + _pin_new_space(project, str(row.get("name") or project), result["space_id"], ctx)
    message += plan.note
    if plan.action in ("created_space", "opened_tab") and result["terminal"]:
        now = ctx.now()
        record = {"terminal": str(result["terminal"]), "space_id": result["space_id"], "tab_id": result["tab_id"], "at": now}
        unrecorded = record_start(starts, str(row["lane"]), record, now)
        if unrecorded:
            message += " " + unrecorded
    result["message"] = message
    return EXIT_OK, [result["message"]], None


def _pin_new_space(project: str, name: str, space_id: Any, ctx: Context) -> str:
    if not space_id:
        return f"herdr-app did not name the new space, so it is not pinned to {project}."
    path = pins_path()
    try:
        doc = load_pins(path)
        doc["pins"][project] = pin_entry(str(space_id), name, ctx.now())
        save_pins(path, doc)
    except Failure as exc:
        return f"Could not pin it to {project}: {exc.message}"
    except OSError as exc:
        return f"Could not pin it to {project}: cannot write {path}: {exc.strerror or exc}."
    return f"Pinned it to {project}."


def squash(text: Any) -> str:
    return re.sub(r"[^a-z0-9]", "", str(text).lower())


def resolve_space(spaces: list[Any], wanted: str) -> dict[str, Any]:
    """By exact id, else exact name, else squash-equal name, else a unique squash prefix of a name."""
    known = [s for s in spaces if isinstance(s, dict) and s.get("id")]
    key = squash(wanted)
    levels: list[Callable[[dict[str, Any]], bool]] = [
        lambda s: s.get("id") == wanted,
        lambda s: s.get("name") == wanted,
        lambda s: bool(key) and squash(s.get("name") or "") == key,
        lambda s: bool(key) and squash(s.get("name") or "").startswith(key),
    ]
    for matches in levels:
        found = [s for s in known if matches(s)]
        if len(found) == 1:
            return found[0]
        if found:
            listed = ", ".join(f"{s.get('name')} ({s['id']})" for s in found)
            raise Failure(EXIT_AMBIGUOUS, f"{wanted!r} matches several Herdr spaces: {listed}; pass the space id", candidates=[str(s["id"]) for s in found])
    names = ", ".join(str(s.get("name")) for s in known) or "none"
    raise Failure(EXIT_NOT_FOUND, f"no Herdr space matches {wanted!r} (spaces: {names})")


def _write_pins(path: Path, doc: dict[str, Any]) -> None:
    try:
        save_pins(path, doc)
    except OSError as exc:
        raise Failure(EXIT_ERROR, f"cannot write the pins file {path}: {exc.strerror or exc}") from exc


def cmd_pin(args: argparse.Namespace, ctx: Context, result: dict[str, Any]) -> Outcome:
    result["lane"] = args.lane
    row = Console(console_base(args.url)).lane(args.lane)
    lane = str(row.get("lane") or args.lane)
    result.update(lane=lane, project=row.get("project"))
    try:
        listing = ctx.herdr().ls()
    except HerdrError as exc:
        raise Failure(EXIT_UNAVAILABLE, f"{HERDR_DOWN} ({exc.message})") from exc
    space = resolve_space(listing["spaces"], args.space)
    path = pins_path()
    doc = load_pins(path)
    doc["pins"][lane] = pin_entry(str(space["id"]), space.get("name"), ctx.now())
    _write_pins(path, doc)
    result.update(action="pinned", space_id=str(space["id"]), message=f"Pinned lane {lane} to space {space.get('name')} ({space['id']}).")
    return EXIT_OK, [result["message"]], None


def cmd_unpin(args: argparse.Namespace, ctx: Context, result: dict[str, Any]) -> Outcome:
    """The pin of the lane as given, else of the lane the Console resolves it to (when the Console is up)."""
    result["lane"] = args.lane
    path = pins_path()
    doc = load_pins(path)
    pins = doc["pins"]
    key = args.lane if args.lane in pins else None
    note = ""
    if key is None:
        try:
            row = Console(console_base(args.url)).lane(args.lane)
        except Failure as exc:
            if exc.code == EXIT_AMBIGUOUS:
                raise
            if exc.code == EXIT_UNAVAILABLE:
                note = f" ({exc.message.split(';')[0]}, so {args.lane!r} was not resolved to a lane)"
        else:
            result.update(lane=row.get("lane"), project=row.get("project"))
            key = row.get("lane") if row.get("lane") in pins else None
    if key is None:
        pinned = [str(k) for k in pins]
        raise Failure(
            EXIT_NOT_FOUND, f"no pin for {result['lane']!r} in {path}{note}; pinned lanes: {', '.join(pinned) or 'none'}", candidates=pinned,
        )
    entry = pins.pop(key)
    _write_pins(path, doc)
    entry = entry if isinstance(entry, dict) else {}
    result.update(
        lane=key, action="unpinned", space_id=entry.get("space_id"),
        message=f"Unpinned lane {key} (it was pinned to space {entry.get('space_name') or entry.get('space_id') or '?'}).",
    )
    return EXIT_OK, [result["message"]], None


def cmd_focus(args: argparse.Namespace, ctx: Context, result: dict[str, Any]) -> Outcome:
    """Show one terminal in the Herdr window (the Office's "Show in Herdr"): the terminal must be in `herdr-app ls`."""
    terminal = args.terminal
    if not TERMINAL_RE.match(terminal or ""):
        raise Usage(f"not a terminal address (like t1f, or machine/t1f): {terminal!r}")
    result.update(terminal=terminal, dry_run=bool(args.dry_run))
    herdr = ctx.herdr()
    found = find_terminal(_ls(herdr), terminal)
    if found is None:
        raise Failure(EXIT_NOT_FOUND, f"the Herdr window does not show terminal {terminal} any more")
    space, tab = found
    where = f"{space.get('name') or space.get('id')} / {tab.get('name') or tab.get('id')}"
    command = ["agent.focus", "--terminal", terminal]
    result.update(action="shown", space_id=space.get("id"), tab_id=tab.get("id"), argv=[herdr.binary, "do", *command])
    if args.dry_run:
        result["message"] = f"Would show {where} in Herdr."
        return EXIT_OK, [result["message"], "would run: " + shlex.join(result["argv"])], None
    try:
        herdr.do(command, need_answer=False)
    except HerdrError as exc:
        raise Failure(EXIT_ERROR, exc.message) from exc
    result["message"] = f"Showed {where} in Herdr."
    return EXIT_OK, [result["message"]], None


# --------------------------------------------------------------------------- the command line


class _Parser(argparse.ArgumentParser):
    def error(self, message: str):  # type: ignore[override]
        raise Usage(message)


def _parse(argv: list[str]) -> argparse.Namespace:
    parser = _Parser(prog="lanes.py", description="Heartbeat lanes: list, show, resume in Herdr, pin to a Herdr space.")
    sub = parser.add_subparsers(dest="command", parser_class=_Parser)
    ls = sub.add_parser("ls", help="every lane, the ones needing you first")
    ls.add_argument("--all", action="store_true", help="also superseded lanes, and quiet lanes one per line")
    show = sub.add_parser("show", help="one lane in detail")
    show.add_argument("lane", help="lane slug, project slug or name, or space name")
    resume = sub.add_parser("resume", help="show the lane's agent, or start Hermes in its Herdr space")
    resume.add_argument("lane")
    resume.add_argument("--new", action="store_true", help="start a new Hermes session even when the lane has an agent")
    resume.add_argument("--no-focus", action="store_true", help="keep the space the operator is looking at")
    resume.add_argument("--dry-run", action="store_true", help="decide and print the herdr-app command; run nothing")
    resume.add_argument("--row", default=None, help="- : read the lane row as JSON from stdin instead of the Console")
    pin = sub.add_parser("pin", help="pin a lane to a Herdr space")
    pin.add_argument("lane")
    pin.add_argument("space", help="space id or name")
    unpin = sub.add_parser("unpin", help="remove a lane's pin")
    unpin.add_argument("lane")
    focus = sub.add_parser("focus", help="show one terminal in the Herdr window")
    focus.add_argument("terminal", help="its address, like t1f")
    focus.add_argument("--dry-run", action="store_true", help="read the window and print the herdr-app command; run nothing")
    for command in (ls, show, resume, pin, unpin, focus):
        command.add_argument("--json", action="store_true", help="print JSON")
        command.add_argument("--url", default=None, help=f"Heartbeat Console base URL (default $HEARTBEAT_CONSOLE_URL or {DEFAULT_URL})")
    args = parser.parse_args(argv)
    if not args.command:
        raise Usage("a command is required: ls, show, resume, pin, unpin or focus")
    return args


def blank_result() -> dict[str, Any]:
    return {
        "ok": False, "lane": None, "project": None, "action": None, "space_id": None, "tab_id": None,
        "terminal": None, "sent": None, "message": "", "dry_run": False, "argv": None, "error": None,
        "reason": None, "candidates": [],
    }


COMMANDS: dict[str, Callable[[argparse.Namespace, Context, dict[str, Any]], Outcome]] = {
    "ls": cmd_ls, "show": cmd_show, "resume": cmd_resume, "pin": cmd_pin, "unpin": cmd_unpin, "focus": cmd_focus,
}


def main(
    argv: list[str] | None = None,
    *,
    stdin: TextIO | None = None,
    out: TextIO | None = None,
    err: TextIO | None = None,
    now: Callable[[], float] = time.time,
    herdr: Callable[[], HerdrApp] = HerdrApp,
) -> int:
    out = out or sys.stdout
    err = err or sys.stderr
    raw = list(sys.argv[1:] if argv is None else argv)
    as_json = "--json" in raw
    result = blank_result()
    lines: list[str] = []
    payload: Any = None
    try:
        args = _parse(raw)
        as_json = bool(args.json)
        code, lines, payload = COMMANDS[args.command](args, Context(stdin or sys.stdin, now, herdr), result)
    except Usage as exc:
        code, result["error"] = EXIT_USAGE, str(exc)
    except Failure as exc:
        code, result["error"] = exc.code, exc.message
        result.update(exc.fields)
    except Exception as exc:  # noqa: BLE001 - a result, never a traceback, for the Console and the orchestrator
        code, result["error"] = EXIT_ERROR, f"unexpected {type(exc).__name__}: {exc}"
    result.update(ok=code == EXIT_OK, reason=REASONS.get(code))
    if not result["message"]:
        result["message"] = result["error"] or ""
    if as_json:
        print(json.dumps(payload if code == EXIT_OK and payload is not None else result), file=out)
    elif code == EXIT_OK:
        print("\n".join(lines), file=out)
    else:
        print(f"lanes.py: {result['error']}", file=err)
    return code


if __name__ == "__main__":
    raise SystemExit(main())
