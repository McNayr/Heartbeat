"""Runtime settings (environment-driven; every path is read-only for this service)."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Mapping

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_WORKSPACE = Path(os.environ.get("HEARTBEAT_HOME") or REPO_ROOT.parent)  # the kit root holds console/
DEFAULT_HERMES_BAG = DEFAULT_WORKSPACE / "hermes-bag"


def _path(env: Mapping[str, str], key: str, default: Path) -> Path:
    value = env.get(key)
    return Path(value).expanduser() if value else default


def _float(env: Mapping[str, str], key: str, default: float) -> float:
    try:
        return float(env.get(key, default))
    except (TypeError, ValueError):
        return default


@dataclass
class Settings:
    heartbeat_workspace: Path = DEFAULT_WORKSPACE
    hermes_bag_dir: Path = DEFAULT_HERMES_BAG
    hermes_home: Path = field(default_factory=lambda: Path.home() / ".hermes")
    claude_home: Path = field(default_factory=lambda: Path.home() / ".claude")
    codex_home: Path = field(default_factory=lambda: Path.home() / ".codex")
    antigravity_home: Path = field(default_factory=lambda: Path.home() / ".gemini" / "antigravity-cli")
    herdr_socket: Path | None = None  # None -> resolve per Herdr docs (env / default session)
    frontend_dist: Path = REPO_ROOT / "frontend" / "dist"
    mode: str = "NORMAL"
    cache_ttl: float = 5.0
    poll_interval: float = 5.0
    herdr_events: bool = True  # run the Herdr subscription thread that feeds SSE
    host: str = "127.0.0.1"
    port: int = 8787
    # Lanes (GET /api/lanes): the operator's lane -> space pins (only scripts/lanes.py writes them), the
    # orchestrator's dispatch jobs (scripts/dispatch.py's store) and the Herdr desktop app binary.
    lanes_file: Path = field(default_factory=lambda: Path.home() / ".config" / "heartbeat-console" / "lanes.json")
    dispatch_dir: Path = field(default_factory=lambda: Path.home() / ".hermes" / "cache" / "dispatch")
    company_dir: Path | None = None  # None -> <heartbeat_workspace>/company (the Office view; scripts/company.py writes it)
    herdr_app_bin: Path | None = None  # None -> herdr-app on $PATH, else ~/.local/bin/herdr-app (scripts/lanes.py's rule)

    def __post_init__(self) -> None:
        if self.company_dir is None:
            self.company_dir = self.heartbeat_workspace / "company"

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> "Settings":
        env = os.environ if env is None else env
        home = Path(env.get("HOME") or Path.home()) if "HOME" in env else Path.home()
        socket = env.get("HERDR_SOCKET_PATH")
        herdr_app = env.get("HERDR_APP_BIN")
        return cls(
            heartbeat_workspace=_path(env, "HEARTBEAT_WORKSPACE", DEFAULT_WORKSPACE),
            hermes_bag_dir=_path(env, "HERMES_BAG_DIR", DEFAULT_HERMES_BAG),
            hermes_home=_path(env, "HERMES_HOME", home / ".hermes"),
            claude_home=_path(env, "CLAUDE_HOME", home / ".claude"),
            codex_home=_path(env, "CODEX_HOME", home / ".codex"),
            antigravity_home=_path(env, "HEARTBEAT_CONSOLE_AGY_DIR", home / ".gemini" / "antigravity-cli"),
            herdr_socket=Path(socket).expanduser() if socket else None,
            frontend_dist=_path(env, "HEARTBEAT_CONSOLE_FRONTEND_DIST", REPO_ROOT / "frontend" / "dist"),
            mode=(env.get("HEARTBEAT_CONSOLE_MODE") or "NORMAL").upper(),
            cache_ttl=_float(env, "HEARTBEAT_CONSOLE_CACHE_TTL", 5.0),
            poll_interval=_float(env, "HEARTBEAT_CONSOLE_POLL_INTERVAL", 5.0),
            herdr_events=(env.get("HEARTBEAT_CONSOLE_HERDR_EVENTS", "1") not in {"0", "false", "no"}),
            host=env.get("HEARTBEAT_CONSOLE_HOST", "127.0.0.1"),
            port=int(_float(env, "HEARTBEAT_CONSOLE_PORT", 8787)),
            lanes_file=_path(env, "HEARTBEAT_CONSOLE_LANES_FILE", home / ".config" / "heartbeat-console" / "lanes.json"),
            dispatch_dir=_path(env, "HEARTBEAT_DISPATCH_DIR", home / ".hermes" / "cache" / "dispatch"),
            company_dir=Path(env["HEARTBEAT_CONSOLE_COMPANY_DIR"]).expanduser() if env.get("HEARTBEAT_CONSOLE_COMPANY_DIR") else None,
            herdr_app_bin=Path(herdr_app).expanduser() if herdr_app else None,
        )
