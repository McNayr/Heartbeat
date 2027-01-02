#!/usr/bin/env python3
"""Which runtime staff jobs run on, and how a Codex staff job is tuned. Not a command: scripts/dispatch.py (`start
staff`) and scripts/handoff.py (the review) load it.

The runtime follows what is installed: an explicit setting first (HEARTBEAT_STAFF_RUNTIME, else `staff_runtime` in the
config), then Claude Code, then Codex. An explicit setting that names a runtime which is not on PATH is refused, never
replaced by another one.

The config is config/runtimes.json beside this script's folder (HEARTBEAT_RUNTIMES_CONFIG names another file). A key it
leaves out, and a missing file, mean the defaults below. A file that cannot be read is refused, as is a missing one that
HEARTBEAT_RUNTIMES_CONFIG names: it may hold the setting that says which runtime to use. Stdlib only.
"""

from __future__ import annotations

import json
import os
import re
import shutil
from pathlib import Path
from typing import Any, Callable

RUNTIMES = ("claude", "codex")  # the order in which an installed one is taken
ALIASES = {"claude": "claude", "claude-code": "claude", "codex": "codex"}
SETTING_ENV = "HEARTBEAT_STAFF_RUNTIME"
CONFIG_ENV = "HEARTBEAT_RUNTIMES_CONFIG"
CONFIG = Path(__file__).resolve().parent.parent / "config" / "runtimes.json"
CODEX_ONLY_CAP = 2  # live Codex jobs when Codex is the only runtime
TIERS = ("high", "medium", "low")
EFFORTS = ("minimal", "low", "medium", "high", "xhigh")  # Codex's model_reasoning_effort
ROUTINE_MODEL = "haiku"  # a persona whose roster model is this one does routine work
MODEL_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/@\[\]=+-]{0,127}$")

Which = Callable[[str], "str | None"]


class Problem(Exception):
    """Why no runtime can be chosen, in words for the person."""


def config_path() -> Path:
    return Path(os.environ.get(CONFIG_ENV) or CONFIG).expanduser()


def load_config() -> dict[str, Any]:
    path = config_path()
    try:
        found = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        if os.environ.get(CONFIG_ENV):
            raise Problem(f"{CONFIG_ENV} names {path}, which is not there") from exc
        return {}
    except (OSError, ValueError, RecursionError) as exc:
        raise Problem(f"cannot read {path}: {exc}") from exc
    if not isinstance(found, dict):
        raise Problem(f"{path} does not hold a JSON object")
    return found


def codex_only(which: Which = shutil.which) -> bool:
    """Codex is installed and Claude Code is not."""
    return which("claude") is None and which("codex") is not None


def resolve(which: Which = shutil.which) -> str:
    """The runtime a staff job runs on now: "claude" or "codex"."""
    said, where = os.environ.get(SETTING_ENV), SETTING_ENV
    if not said:
        said, where = load_config().get("staff_runtime"), f"staff_runtime in {config_path()}"
    if said:
        runtime = ALIASES.get(str(said).strip().lower())
        if runtime is None:
            raise Problem(f"{where} is {said!r}: use claude or codex, or leave it out")
        if which(runtime) is None:
            raise Problem(f"{where} asks for {runtime}, which is not on PATH ({os.environ.get('PATH', '')})")
        return runtime
    for runtime in RUNTIMES:
        if which(runtime) is not None:
            return runtime
    raise Problem(f"neither claude nor codex is on PATH ({os.environ.get('PATH', '')}): install one of them and sign in")


def codex_cap() -> int:
    """How many Codex jobs may be live when Codex is the only runtime."""
    cap = load_config().get("codex_only_cap", CODEX_ONLY_CAP)
    if not isinstance(cap, int) or isinstance(cap, bool) or cap < 1:
        raise Problem(f"codex_only_cap in {config_path()} must be a whole number of 1 or more, not {cap!r}")
    return cap


def tier_of(seat: dict[str, Any]) -> str:
    """The kind of work of a seat on the roster: high for heads, the board, the CISO and architecture; low for routine
    work, which the roster marks with its smallest model; medium for everyone else, who builds."""
    holder = seat.get("holder") or {}
    words = f"{seat.get('title') or ''} {holder.get('agent') or ''}".lower()
    if seat.get("tier") in ("management", "board") or seat.get("id") == "ciso" or "architect" in words:
        return "high"
    return "low" if holder.get("model") == ROUTINE_MODEL else "medium"


def codex_tuning(seat: dict[str, Any]) -> tuple[str | None, str | None]:
    """(reasoning effort, model) for a Codex job of this seat. No model: the person's own Codex model stays."""
    tier = tier_of(seat)
    tiers = load_config().get("tiers") or {}
    row = tiers.get(tier, {}) if isinstance(tiers, dict) else None
    if not isinstance(row, dict):
        raise Problem(f"tiers in {config_path()} must map {', '.join(TIERS)} to an object each")
    effort, model = row.get("effort", tier), row.get("model")
    if effort is not None and effort not in EFFORTS:
        raise Problem(f"tiers.{tier}.effort in {config_path()} must be one of {', '.join(EFFORTS)} or null, not {effort!r}")
    if model is not None and not (isinstance(model, str) and MODEL_RE.match(model)):
        raise Problem(f"tiers.{tier}.model in {config_path()} does not look like a model name: {model!r}")
    return effort, model
