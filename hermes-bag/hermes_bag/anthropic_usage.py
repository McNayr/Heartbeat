"""Primary-runtime (Anthropic Claude) usage via the Hermes CLI.

Hermes bag never handles provider tokens itself: it shells out to
``hermes usage --provider anthropic --json`` (which reads Hermes' own OAuth
state) and maps the reported windows into the shared ``UsageSnapshot`` model
so ``status`` can derive the global mode from the primary runtime.

Per the 2026-11-06 operator decision Claude is treated as abundant: this
telemetry is informational and only throttles near the floor
(``ANTHROPIC_PROFILE``). Missing telemetry degrades to ``normal`` with an
explicit note, never to a throttle.
"""

from __future__ import annotations

import json
import subprocess
from typing import Any

from .usage_budget import UsageSnapshot, UsageWindow, _to_float

WINDOW_LABELS = {
    "current session": "5h",
    "current week": "weekly",
    "opus week": "opus_week",
    "sonnet week": "sonnet_week",
}
DEFAULT_TIMEOUT_SECONDS = 20


def _window_name(label: str | None) -> str:
    text = (label or "").strip().lower()
    if text in WINDOW_LABELS:
        return WINDOW_LABELS[text]
    for key, name in WINDOW_LABELS.items():
        if key in text:
            return name
    return text.replace(" ", "_") or "window"


def usage_snapshot_from_hermes_usage(payload: dict[str, Any], *, source: str = "hermes usage") -> UsageSnapshot | None:
    """Map a ``hermes usage --json`` payload to a snapshot; None when unavailable."""
    if not isinstance(payload, dict) or payload.get("unavailable_reason"):
        return None
    windows: list[UsageWindow] = []
    for raw in payload.get("windows") or []:
        if not isinstance(raw, dict) or raw.get("used_percent") is None:
            continue
        used = _to_float(raw.get("used_percent"))
        windows.append(
            UsageWindow(
                name=_window_name(raw.get("label")),
                used_percent=used,
                remaining_percent=max(0.0, min(100.0, 100.0 - used)),
                window_minutes=None,
                resets_at=raw.get("resets_at"),
            )
        )
    provider = str(payload.get("provider") or "anthropic")
    return UsageSnapshot(
        provider=provider,
        source=f"{source} ({payload.get('source') or 'unknown'})",
        observed_at=payload.get("fetched_at"),
        plan_type=payload.get("plan"),
        windows=tuple(windows),
        runtime="anthropic" if provider == "anthropic" else provider,
    )


def fetch_hermes_provider_usage(
    provider: str = "anthropic",
    *,
    hermes_bin: str = "hermes",
    timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS,
) -> UsageSnapshot | None:
    """Run ``hermes usage --provider <provider> --json``; None on any failure."""
    try:
        result = subprocess.run(
            [hermes_bin, "usage", "--provider", provider, "--json"],
            capture_output=True,
            text=True,
            timeout=timeout_seconds,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if result.returncode != 0 or not result.stdout.strip():
        return None
    try:
        payload = json.loads(result.stdout)
    except json.JSONDecodeError:
        return None
    return usage_snapshot_from_hermes_usage(payload, source=f"{hermes_bin} usage --provider {provider}")
