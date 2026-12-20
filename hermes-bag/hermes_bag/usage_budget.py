from __future__ import annotations

import json
import os
from dataclasses import dataclass
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Any, Iterable


def _iso_now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


class UsageBand(str, Enum):
    NORMAL = "normal"
    CAUTION = "caution"
    CONSERVE = "conserve"
    CRITICAL = "critical"
    EXHAUSTED = "exhausted"
    UNKNOWN = "unknown"


@dataclass(frozen=True)
class RuntimeProfile:
    """How a runtime's remaining-budget percentage maps to an operating band.

    ``abundant`` runtimes (Claude via Hermes, per the 2026-11-06 operator
    decision) only throttle near the floor and assume headroom when telemetry
    is missing; ``scarce`` runtimes (Codex Plus, Antigravity AI Pro) keep the
    original 25/10/5 bands and report ``unknown`` when telemetry is missing or
    window-less, so a false-NORMAL can never green-light scarce spend.

    ``normal_agents`` / ``caution_agents`` cap parallel agents in the healthy
    bands; ``None`` means no Hermes bag cap (the runtime's own limits, e.g.
    Hermes ``delegation.max_concurrent_children``, still apply). Operator
    decision 2026-11-09: Claude is uncapped, Codex and Antigravity get 3 (2 in
    caution). The floor bands share one ladder for every runtime: conserve 1,
    critical/exhausted 0, unknown 1.
    """

    name: str
    budget_class: str  # "abundant" | "scarce"
    caution_at: float
    conserve_at: float
    critical_at: float
    missing_band: UsageBand
    normal_agents: int | None = 3
    caution_agents: int | None = 2


ANTHROPIC_PROFILE = RuntimeProfile("anthropic", "abundant", caution_at=15.0, conserve_at=5.0, critical_at=2.0, missing_band=UsageBand.NORMAL, normal_agents=None, caution_agents=None)
CODEX_PROFILE = RuntimeProfile("codex", "scarce", caution_at=25.0, conserve_at=10.0, critical_at=5.0, missing_band=UsageBand.UNKNOWN, normal_agents=3, caution_agents=2)
ANTIGRAVITY_PROFILE = RuntimeProfile("antigravity", "scarce", caution_at=25.0, conserve_at=10.0, critical_at=5.0, missing_band=UsageBand.UNKNOWN, normal_agents=3, caution_agents=2)
RUNTIME_PROFILES: dict[str, RuntimeProfile] = {
    profile.name: profile for profile in (ANTHROPIC_PROFILE, CODEX_PROFILE, ANTIGRAVITY_PROFILE)
}


def profile_for_runtime(runtime: str | None) -> RuntimeProfile:
    return RUNTIME_PROFILES.get((runtime or "codex").lower(), CODEX_PROFILE)


def format_agent_cap(cap: int | None) -> str:
    """Render a parallel-agent cap; ``None`` is the uncapped (Claude) case."""
    return "unlimited" if cap is None else str(cap)


@dataclass(frozen=True)
class UsageWindow:
    name: str
    used_percent: float
    remaining_percent: float
    window_minutes: int | None = None
    resets_at: int | float | str | None = None


@dataclass(frozen=True)
class UsageSnapshot:
    provider: str
    source: str
    observed_at: str | None
    plan_type: str | None
    windows: tuple[UsageWindow, ...]
    rate_limit_reached_type: str | None = None
    total_token_usage: dict[str, Any] | None = None
    last_token_usage: dict[str, Any] | None = None
    model_context_window: int | None = None
    runtime: str = "codex"

    @property
    def most_constrained_remaining(self) -> float | None:
        if not self.windows:
            return None
        return min(window.remaining_percent for window in self.windows)

    @property
    def most_constrained_window(self) -> UsageWindow | None:
        if not self.windows:
            return None
        return min(self.windows, key=lambda window: window.remaining_percent)


@dataclass(frozen=True)
class UsageDecision:
    band: UsageBand
    remaining_percent: float | None
    constrained_window: str | None
    should_checkpoint: bool
    max_parallel_agents: int | None  # None = no Hermes bag cap (see RuntimeProfile)
    allow_broad_research: bool
    allow_heavy_runtime_experiments: bool
    advice: tuple[str, ...]


def _to_float(value: Any, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _window_name(raw: dict[str, Any], fallback: str) -> str:
    minutes = raw.get("window_minutes")
    if minutes == 300:
        return "5h"
    if minutes == 10080:
        return "weekly"
    return fallback


def usage_snapshot_from_rate_limits(
    rate_limits: dict[str, Any],
    *,
    source: str,
    observed_at: str | None = None,
    info: dict[str, Any] | None = None,
) -> UsageSnapshot:
    windows: list[UsageWindow] = []
    for key, fallback in (("primary", "primary"), ("secondary", "secondary")):
        raw = rate_limits.get(key)
        if not isinstance(raw, dict):
            continue
        used = _to_float(raw.get("used_percent"))
        remaining = max(0.0, min(100.0, 100.0 - used))
        windows.append(
            UsageWindow(
                name=_window_name(raw, fallback),
                used_percent=used,
                remaining_percent=remaining,
                window_minutes=raw.get("window_minutes"),
                resets_at=raw.get("resets_at"),
            )
        )

    provider = str(rate_limits.get("limit_id") or "codex")
    return UsageSnapshot(
        provider=provider,
        source=source,
        observed_at=observed_at,
        plan_type=rate_limits.get("plan_type"),
        windows=tuple(windows),
        rate_limit_reached_type=rate_limits.get("rate_limit_reached_type"),
        total_token_usage=(info or {}).get("total_token_usage"),
        last_token_usage=(info or {}).get("last_token_usage"),
        model_context_window=(info or {}).get("model_context_window"),
    )


def classify_usage(snapshot: UsageSnapshot, profile: RuntimeProfile | None = None) -> UsageDecision:
    profile = profile or profile_for_runtime(snapshot.runtime)
    remaining = snapshot.most_constrained_remaining
    window = snapshot.most_constrained_window
    reached = bool(snapshot.rate_limit_reached_type)

    if reached or (remaining is not None and remaining <= 0):
        band = UsageBand.EXHAUSTED
    elif remaining is None:
        band = profile.missing_band
    elif remaining <= profile.critical_at:
        band = UsageBand.CRITICAL
    elif remaining <= profile.conserve_at:
        band = UsageBand.CONSERVE
    elif remaining <= profile.caution_at:
        band = UsageBand.CAUTION
    else:
        band = UsageBand.NORMAL

    if band == UsageBand.UNKNOWN:
        return UsageDecision(
            band=band,
            remaining_percent=None,
            constrained_window=None,
            should_checkpoint=False,
            max_parallel_agents=1,
            allow_broad_research=False,
            allow_heavy_runtime_experiments=False,
            advice=(
                f"No usable {profile.name} telemetry (missing or window-less snapshot); "
                "treat this scarce runtime as not eligible until live usage is read.",
            ),
        )

    if band == UsageBand.EXHAUSTED:
        return UsageDecision(
            band=band,
            remaining_percent=remaining,
            constrained_window=window.name if window else None,
            should_checkpoint=True,
            max_parallel_agents=0,
            allow_broad_research=False,
            allow_heavy_runtime_experiments=False,
            advice=(
                f"Stop {profile.name}-backed work and switch to offline/local or documentation-only tasks.",
                "Preserve exact resume state before attempting any provider change.",
            ),
        )
    if band == UsageBand.CRITICAL:
        return UsageDecision(
            band=band,
            remaining_percent=remaining,
            constrained_window=window.name if window else None,
            should_checkpoint=True,
            max_parallel_agents=0,
            allow_broad_research=False,
            allow_heavy_runtime_experiments=False,
            advice=(
                "Enter safe-handoff mode: checkpoint, update docs, and avoid exploratory tool loops.",
                "Only spend calls on verification needed to leave the project resumable.",
            ),
        )
    if band == UsageBand.CONSERVE:
        return UsageDecision(
            band=band,
            remaining_percent=remaining,
            constrained_window=window.name if window else None,
            should_checkpoint=True,
            max_parallel_agents=1,
            allow_broad_research=False,
            allow_heavy_runtime_experiments=False,
            advice=(
                "Conserve usage: prefer deterministic scripts, focused file reads, and one high-value agent at most.",
                "Checkpoint before risky compaction, broad refactors, or context-heavy investigation.",
            ),
        )
    if band == UsageBand.CAUTION:
        return UsageDecision(
            band=band,
            remaining_percent=remaining,
            constrained_window=window.name if window else None,
            should_checkpoint=True,
            max_parallel_agents=profile.caution_agents,
            allow_broad_research=True,
            allow_heavy_runtime_experiments=False,
            advice=(
                "Operate deliberately: batch tool calls, cap parallel agents, and avoid broad rereads."
                if profile.caution_agents is not None
                else "Operate deliberately: batch tool calls and avoid broad rereads; agent fan-out stays uncapped on this runtime.",
                "Create a checkpoint before long-running or compaction-prone work.",
            ),
        )
    return UsageDecision(
        band=band,
        remaining_percent=remaining,
        constrained_window=window.name if window else None,
        should_checkpoint=False,
        max_parallel_agents=profile.normal_agents,
        allow_broad_research=True,
        allow_heavy_runtime_experiments=True,
        advice=(
            "Normal mode: usage headroom is sufficient for agents, research, and implementation work.",
            "Still prefer packets/indexes over broad rereads to reduce unnecessary spend.",
        ),
    )


def _iter_jsonl(path: Path) -> Iterable[dict[str, Any]]:
    try:
        with path.open("r", encoding="utf-8") as handle:
            for line in handle:
                try:
                    yield json.loads(line)
                except json.JSONDecodeError:
                    continue
    except OSError:
        return


def _parse_observed_at(value: str | None) -> datetime:
    if not value:
        return datetime.fromtimestamp(0, tz=timezone.utc)
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return datetime.fromtimestamp(0, tz=timezone.utc)


def find_best_usage_snapshot(
    *,
    local_snapshot: UsageSnapshot | None = None,
    live_snapshot: UsageSnapshot | None = None,
) -> UsageSnapshot | None:
    if live_snapshot is not None:
        return live_snapshot
    return local_snapshot


def find_latest_codex_usage(codex_home: str | Path = "~/.codex") -> UsageSnapshot | None:
    root = Path(codex_home).expanduser()
    candidates = sorted((root / "sessions").glob("**/*.jsonl"), key=lambda p: p.stat().st_mtime if p.exists() else 0, reverse=True)
    latest: tuple[datetime, UsageSnapshot] | None = None
    for path in candidates:
        for event in _iter_jsonl(path):
            if event.get("type") != "event_msg":
                continue
            payload = event.get("payload")
            if not isinstance(payload, dict) or payload.get("type") != "token_count":
                continue
            rate_limits = payload.get("rate_limits")
            if not isinstance(rate_limits, dict):
                continue
            observed_at = event.get("timestamp")
            snapshot = usage_snapshot_from_rate_limits(
                rate_limits,
                source=str(path),
                observed_at=observed_at,
                info=payload.get("info") if isinstance(payload.get("info"), dict) else None,
            )
            if not snapshot.windows:
                # e.g. `limit_id: "premium"` events carry null primary/secondary
                # windows; an empty snapshot must never classify as NORMAL.
                continue
            parsed_at = _parse_observed_at(observed_at)
            if latest is None or parsed_at > latest[0]:
                latest = (parsed_at, snapshot)
    return latest[1] if latest else None


def _format_reset(value: int | float | str | None) -> str:
    if value in (None, ""):
        return "unknown"
    try:
        dt = datetime.fromtimestamp(float(value), tz=timezone.utc).astimezone()
        return dt.strftime("%Y-%m-%d %H:%M %Z")
    except (TypeError, ValueError, OSError):
        return str(value)


def is_snapshot_stale(snapshot: UsageSnapshot, *, now: datetime | None = None) -> bool:
    """Return True when the latest known usage telemetry is likely obsolete."""
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)
    if snapshot.observed_at and (current - _parse_observed_at(snapshot.observed_at)).total_seconds() > 6 * 3600:
        return True
    resets: list[datetime] = []
    for window in snapshot.windows:
        if window.resets_at in (None, ""):
            continue
        try:
            resets.append(datetime.fromtimestamp(float(window.resets_at), tz=timezone.utc))
        except (TypeError, ValueError, OSError):
            continue
    return bool(resets) and all(reset < current for reset in resets)


def format_usage_markdown(snapshot: UsageSnapshot) -> str:
    decision = classify_usage(snapshot)
    lines = [
        "# Usage Budget",
        "",
        f"Source: `{snapshot.source}`",
    ]
    if snapshot.observed_at:
        lines.append(f"Observed: `{snapshot.observed_at}`")
    if snapshot.plan_type:
        lines.append(f"Plan: `{snapshot.plan_type}`")
    if is_snapshot_stale(snapshot):
        lines.append(f"Warning: latest {snapshot.runtime} telemetry appears stale; refresh from a live source before making high-stakes usage decisions.")
    lines.extend([
        f"Mode: **{decision.band.value.upper()}**",
        f"Most constrained: `{decision.constrained_window or 'unknown'}` "
        f"({decision.remaining_percent:.1f}% remaining)" if decision.remaining_percent is not None else "Most constrained: `unknown`",
        "",
        "## Windows",
    ])
    for window in snapshot.windows:
        lines.append(
            f"- {window.name}: {window.remaining_percent:.1f}% remaining "
            f"({window.used_percent:.1f}% used), resets: {_format_reset(window.resets_at)}"
        )
    lines.extend([
        "",
        "## Dynamic Operating Policy",
        f"- Checkpoint now: {'yes' if decision.should_checkpoint else 'no'}",
        f"- Max parallel agents: {format_agent_cap(decision.max_parallel_agents)}",
        f"- Broad research: {'yes' if decision.allow_broad_research else 'no'}",
        f"- Heavy runtime experiments: {'yes' if decision.allow_heavy_runtime_experiments else 'no'}",
    ])
    for item in decision.advice:
        lines.append(f"- {item}")
    lines.append("")
    return "\n".join(lines)


def snapshot_to_dict(snapshot: UsageSnapshot) -> dict[str, Any]:
    decision = classify_usage(snapshot)
    return {
        "provider": snapshot.provider,
        "runtime": snapshot.runtime,
        "source": snapshot.source,
        "observed_at": snapshot.observed_at,
        "plan_type": snapshot.plan_type,
        "windows": [window.__dict__ for window in snapshot.windows],
        "rate_limit_reached_type": snapshot.rate_limit_reached_type,
        "stale": is_snapshot_stale(snapshot),
        "most_constrained_remaining": snapshot.most_constrained_remaining,
        "decision": {
            "band": decision.band.value,
            "remaining_percent": decision.remaining_percent,
            "constrained_window": decision.constrained_window,
            "should_checkpoint": decision.should_checkpoint,
            "max_parallel_agents": decision.max_parallel_agents,
            "allow_broad_research": decision.allow_broad_research,
            "allow_heavy_runtime_experiments": decision.allow_heavy_runtime_experiments,
            "advice": list(decision.advice),
        },
        "total_token_usage": snapshot.total_token_usage,
        "last_token_usage": snapshot.last_token_usage,
        "model_context_window": snapshot.model_context_window,
    }
