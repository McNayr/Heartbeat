"""Source registry: builds the six read-only sources from ``Settings``."""

from __future__ import annotations

from dataclasses import dataclass
from functools import partial

from ..config import Settings
from .antigravity import AntigravitySource
from .claude_code import ClaudeCodeSource
from .codex import CodexSource
from .heartbeat import HeartbeatSource, load_packet_via_hermes_bag
from .herdr import HerdrClient, HerdrSource
from .hermes import HermesSource

SOURCE_NAMES = ("heartbeat", "herdr", "hermes", "claude_code", "codex", "antigravity")


@dataclass
class Sources:
    heartbeat: HeartbeatSource
    herdr: HerdrSource
    hermes: HermesSource
    claude_code: ClaudeCodeSource
    codex: CodexSource
    antigravity: AntigravitySource

    def availability(self) -> dict[str, bool]:
        return {name: _safe_available(getattr(self, name)) for name in SOURCE_NAMES}


def _safe_available(source) -> bool:
    try:
        return bool(source.available())
    except Exception:  # noqa: BLE001
        return False


def build_sources(settings: Settings) -> Sources:
    packet_loader = partial(load_packet_via_hermes_bag, hermes_bag_dir=settings.hermes_bag_dir, mode=settings.mode)
    return Sources(
        heartbeat=HeartbeatSource(settings.heartbeat_workspace, packet_loader=packet_loader, mode=settings.mode),
        herdr=HerdrSource(client=HerdrClient(socket_path=settings.herdr_socket)),
        hermes=HermesSource(settings.hermes_home),
        claude_code=ClaudeCodeSource(settings.claude_home),
        codex=CodexSource(settings.codex_home),
        antigravity=AntigravitySource(settings.antigravity_home),
    )
