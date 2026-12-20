from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .log_analyzer import LogAnalysis, analysis_to_dict
from .usage_budget import (
    RUNTIME_PROFILES,
    UsageBand,
    UsageSnapshot,
    classify_usage,
    format_agent_cap,
    is_snapshot_stale,
    profile_for_runtime,
    snapshot_to_dict,
)

DEFAULT_PRIMARY_RUNTIME = "anthropic"
# Mode rails cap every runtime, Claude included: conserve 1 agent, safe_handoff none.
_MODE_AGENT_RAILS = {"safe_handoff": 0, "conserve": 1}


@dataclass(frozen=True)
class RuntimeAdvice:
    """Advisory eligibility line for a scarce runtime; never sets the global mode."""

    runtime: str
    band: str
    remaining_percent: float | None
    constrained_window: str | None
    stale: bool
    eligible: bool
    note: str
    max_parallel_agents: int | None = 0


@dataclass(frozen=True)
class StatusReport:
    mode: str
    should_checkpoint: bool
    max_parallel_agents: int | None  # primary runtime; None = no Hermes bag cap
    allow_broad_research: bool
    allow_heavy_runtime_experiments: bool
    reasons: tuple[str, ...]
    recommendations: tuple[str, ...]
    usage_snapshot: UsageSnapshot | None = None
    log_analysis: LogAnalysis | None = None
    primary_runtime: str = DEFAULT_PRIMARY_RUNTIME
    primary_snapshot: UsageSnapshot | None = None
    advisory: tuple[RuntimeAdvice, ...] = ()
    runtime_agent_caps: tuple[tuple[str, int | None], ...] = ()  # primary first


def _min_cap(a: int | None, b: int | None) -> int | None:
    """The stricter of two parallel-agent caps, where ``None`` means uncapped."""
    if a is None:
        return b
    if b is None:
        return a
    return min(a, b)


def runtime_agent_caps(
    primary_runtime: str,
    primary_cap: int | None,
    mode: str,
    advisory: tuple[RuntimeAdvice, ...] = (),
) -> tuple[tuple[str, int | None], ...]:
    """Per-runtime parallel-agent caps, primary first (operator decision 2026-11-09).

    Every other known runtime gets its profile ceiling (Claude uncapped, Codex
    and Antigravity 3) or, when its telemetry was read, the advisory's band
    cap; the mode rails (conserve 1, safe_handoff 0) apply to all of them.
    """
    rail = _MODE_AGENT_RAILS.get(mode.lower())
    read = {advice.runtime: advice.max_parallel_agents for advice in advisory}
    caps: list[tuple[str, int | None]] = [(primary_runtime, primary_cap)]
    for name, profile in RUNTIME_PROFILES.items():
        if name != primary_runtime:
            caps.append((name, _min_cap(read[name] if name in read else profile.normal_agents, rail)))
    return tuple(caps)


def format_agent_caps(caps: tuple[tuple[str, int | None], ...]) -> str:
    """`unlimited (anthropic); codex 3, antigravity 3` — the primary runtime first."""
    (primary, cap), *others = caps
    head = f"{format_agent_cap(cap)} ({primary})"
    if not others:
        return head
    return head + "; " + ", ".join(f"{name} {format_agent_cap(value)}" for name, value in others)


def _usage_mode(snapshot: UsageSnapshot | None, runtime: str) -> tuple[str, list[str], list[str], bool, int | None, bool, bool]:
    profile = profile_for_runtime(runtime)
    if snapshot is None:
        if profile.budget_class == "abundant":
            return (
                "normal",
                [f"usage:{runtime}:assumed-normal"],
                [f"No {runtime} telemetry was read; treating the abundant primary runtime as normal (run `hermes usage --json` to confirm)."],
                False,
                profile.normal_agents,
                True,
                True,
            )
        return "unknown", [f"usage:{runtime}:missing"], ["Run `python -m hermes_bag.cli usage --format markdown` when network/auth access is available."], False, 1, False, False
    decision = classify_usage(snapshot, profile)
    reasons = [f"usage:{decision.band.value}"]
    return (
        decision.band.value,
        reasons,
        list(decision.advice),
        decision.should_checkpoint,
        decision.max_parallel_agents,
        decision.allow_broad_research,
        decision.allow_heavy_runtime_experiments,
    )


def _log_mode(analysis: LogAnalysis | None) -> tuple[str, list[str], list[str], bool, int | None, bool | None, bool | None]:
    if analysis is None:
        return "unknown", ["logs:missing"], ["Run `python -m hermes_bag.cli logs --format markdown` to check compression risk."], False, None, None, None
    risk = analysis.risk_level
    recommendations = analysis.recommendations
    checkpoint = risk in {"high", "critical"}
    max_agents = 0 if risk == "critical" else 1 if risk == "high" else None
    allow_broad = False if risk in {"high", "critical"} else None
    allow_runtime = False if risk in {"high", "critical"} else None
    return risk, [f"logs:{risk}"], recommendations, checkpoint, max_agents, allow_broad, allow_runtime


def _combined_mode(usage_mode: str, log_mode: str) -> str:
    if usage_mode in {UsageBand.EXHAUSTED.value, UsageBand.CRITICAL.value} or log_mode == "critical":
        return "safe_handoff"
    if usage_mode == UsageBand.CONSERVE.value and log_mode in {"high", "critical"}:
        return "safe_handoff"
    if usage_mode == UsageBand.CONSERVE.value or log_mode == "high":
        return "conserve"
    if usage_mode == UsageBand.CAUTION.value or log_mode == "watch":
        return "caution"
    if usage_mode == "normal" and log_mode in {"unknown", "watch"}:
        return "normal"
    if usage_mode == "normal" and log_mode == "unknown":
        return "normal"
    if usage_mode == "unknown" and log_mode == "unknown":
        return "unknown"
    return usage_mode if usage_mode != "unknown" else log_mode


def advise_scarce_runtime(runtime: str, snapshot: UsageSnapshot | None) -> RuntimeAdvice:
    """Eligibility on a scarce runtime (Codex, Antigravity): up to its band cap, 3 (2 in caution)."""
    if snapshot is None:
        return RuntimeAdvice(runtime, "unknown", None, None, False, False, f"{runtime}: no telemetry; not eligible for bounded work")
    decision = classify_usage(snapshot, profile_for_runtime(runtime))
    stale = is_snapshot_stale(snapshot)
    band = decision.band.value
    if stale and band not in {UsageBand.EXHAUSTED.value, UsageBand.UNKNOWN.value}:
        band = "unknown"
    eligible = band in {UsageBand.NORMAL.value, UsageBand.CAUTION.value}
    cap = decision.max_parallel_agents if eligible else 0
    if band == "unknown":
        why = "stale telemetry" if stale else "no usable windows"
        note = f"{runtime}: unknown ({why}); not eligible until live usage is read"
    elif eligible:
        note = (
            f"{runtime}: {band} ({decision.remaining_percent:.0f}% remaining, {decision.constrained_window}); "
            f"eligible for up to {format_agent_cap(cap)} parallel agents"
        )
    else:
        note = f"{runtime}: {band}; not eligible"
    return RuntimeAdvice(runtime, band, decision.remaining_percent, decision.constrained_window, stale, eligible, note, cap)


def build_status_report(
    *,
    usage_snapshot: UsageSnapshot | None,
    log_analysis: LogAnalysis | None,
    primary_runtime: str = DEFAULT_PRIMARY_RUNTIME,
    primary_snapshot: UsageSnapshot | None = None,
    scarce_runtimes: tuple[str, ...] = ("codex",),
) -> StatusReport:
    """Global mode = primary-runtime band AND log risk.

    ``usage_snapshot`` is the Codex snapshot (kept for compatibility). When the
    primary runtime is ``codex`` it drives the mode as before; otherwise it is
    reduced to an advisory eligibility line (one per ``scarce_runtimes`` entry;
    pass ``()`` when scarce telemetry was deliberately not read) and
    ``primary_snapshot`` drives.
    """
    primary_runtime = (primary_runtime or DEFAULT_PRIMARY_RUNTIME).lower()
    if primary_runtime == "codex":
        driving = usage_snapshot
        advisory: tuple[RuntimeAdvice, ...] = ()
    else:
        driving = primary_snapshot
        advisory = tuple(
            advise_scarce_runtime(runtime, usage_snapshot if runtime == "codex" else None)
            for runtime in scarce_runtimes
            if runtime != primary_runtime
        )

    usage_mode, usage_reasons, usage_recs, usage_checkpoint, usage_agents, usage_broad, usage_runtime = _usage_mode(driving, primary_runtime)
    log_mode, log_reasons, log_recs, log_checkpoint, log_agents, log_broad, log_runtime = _log_mode(log_analysis)
    mode = _combined_mode(usage_mode, log_mode)

    max_agents = usage_agents
    if log_agents is not None:
        max_agents = _min_cap(max_agents, log_agents)
    if mode == "safe_handoff":
        max_agents = 0

    allow_broad = usage_broad if log_broad is None else (usage_broad and log_broad)
    allow_runtime = usage_runtime if log_runtime is None else (usage_runtime and log_runtime)
    if mode in {"safe_handoff", "conserve"}:
        allow_runtime = False
    if mode == "safe_handoff":
        allow_broad = False

    recommendations: list[str] = []
    if mode == "safe_handoff":
        recommendations.append("Write or refresh SESSION_CONTEXT_CHECKPOINT.md before continuing exploratory work.")
    elif mode == "conserve":
        recommendations.append("Use focused deterministic commands; avoid broad rereads and cap agent fan-out.")
    elif mode == "caution":
        recommendations.append("Batch tool calls and checkpoint before long-running or context-heavy work.")
    elif mode == "normal":
        recommendations.append("Proceed normally, but prefer packet/query commands over full-file rereads.")
    else:
        recommendations.append("Gather usage and log telemetry before deciding on broad work or agent fan-out.")

    for item in usage_recs + log_recs:
        if item not in recommendations:
            recommendations.append(item)
    for advice in advisory:
        recommendations.append(advice.note)

    reasons = [f"primary:{primary_runtime}"] + usage_reasons + [f"{a.runtime}:{a.band}" for a in advisory] + log_reasons
    return StatusReport(
        mode=mode,
        should_checkpoint=usage_checkpoint or log_checkpoint or mode == "safe_handoff",
        max_parallel_agents=max_agents,
        allow_broad_research=allow_broad,
        allow_heavy_runtime_experiments=allow_runtime,
        reasons=tuple(reasons),
        recommendations=tuple(recommendations),
        usage_snapshot=usage_snapshot,
        log_analysis=log_analysis,
        primary_runtime=primary_runtime,
        primary_snapshot=primary_snapshot,
        advisory=advisory,
        runtime_agent_caps=runtime_agent_caps(primary_runtime, max_agents, mode, advisory),
    )


def status_to_dict(report: StatusReport) -> dict[str, Any]:
    return {
        "mode": report.mode,
        "should_checkpoint": report.should_checkpoint,
        "max_parallel_agents": report.max_parallel_agents,
        "runtime_agent_caps": dict(report.runtime_agent_caps),
        "allow_broad_research": report.allow_broad_research,
        "allow_heavy_runtime_experiments": report.allow_heavy_runtime_experiments,
        "reasons": list(report.reasons),
        "recommendations": list(report.recommendations),
        "primary_runtime": report.primary_runtime,
        "primary_usage": snapshot_to_dict(report.primary_snapshot) if report.primary_snapshot else None,
        "advisory": [
            {
                "runtime": a.runtime,
                "band": a.band,
                "remaining_percent": a.remaining_percent,
                "constrained_window": a.constrained_window,
                "stale": a.stale,
                "eligible": a.eligible,
                "max_parallel_agents": a.max_parallel_agents,
                "note": a.note,
            }
            for a in report.advisory
        ],
        "usage": snapshot_to_dict(report.usage_snapshot) if report.usage_snapshot else None,
        "logs": analysis_to_dict(report.log_analysis) if report.log_analysis else None,
    }


def _primary_line(report: StatusReport) -> str:
    snapshot = report.primary_snapshot if report.primary_runtime != "codex" else report.usage_snapshot
    if snapshot is None:
        return f"Primary runtime: {report.primary_runtime} (no telemetry read)"
    window = snapshot.most_constrained_window
    if window is None:
        return f"Primary runtime: {report.primary_runtime} (no windows reported)"
    resets = window.resets_at if isinstance(window.resets_at, str) else ""
    suffix = f", resets {resets[:16].replace('T', ' ')}" if resets else ""
    return f"Primary runtime: {report.primary_runtime} ({window.name} {window.used_percent:.0f}% used{suffix})"


def format_status_markdown(report: StatusReport) -> str:
    lines = [
        "# Hermes Bag Status",
        "",
        f"Mode: {report.mode.upper()}",
        f"Checkpoint now: {'yes' if report.should_checkpoint else 'no'}",
        f"Max parallel agents: {format_agent_caps(report.runtime_agent_caps) if report.runtime_agent_caps else format_agent_cap(report.max_parallel_agents)}",
        f"Broad research: {'yes' if report.allow_broad_research else 'no'}",
        f"Heavy runtime experiments: {'yes' if report.allow_heavy_runtime_experiments else 'no'}",
        _primary_line(report),
    ]
    if report.advisory:
        lines.append("Scarce runtimes: " + "; ".join(a.note for a in report.advisory))
    lines.extend([
        f"Reasons: {', '.join(report.reasons) if report.reasons else 'none'}",
        "",
        "## Recommendations",
        "",
    ])
    lines.extend(f"- {item}" for item in report.recommendations[:8])
    lines.extend([
        "",
        "## Recommended next commands",
        "",
        "```bash",
        "python -m hermes_bag.cli packet --format markdown",
        "python -m hermes_bag.cli usage --runtime anthropic --format markdown",
        "python -m hermes_bag.cli logs --format markdown",
        "python -m hermes_bag.cli metrics --format markdown",
        "python -m hermes_bag.cli checkpoint --active-task 'Current task' --next-step 'Exact next action'",
        "```",
        "",
    ])
    return "\n".join(lines)
