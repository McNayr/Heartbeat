"""Runtime settings (environment-driven; every path is read-only for this service, except ``chat_runs_dir``,
``usage_cache_file``, ``vault_write_state`` and, once switched on, ``vault_write_root``)."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Mapping

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_WORKSPACE = Path(os.environ.get("HEARTBEAT_HOME") or REPO_ROOT.parent)  # the kit root holds console/
DEFAULT_HERMES_BAG = DEFAULT_WORKSPACE / "hermes-bag"
LOOPBACK_NAMES = ("127.0.0.1", "localhost", "[::1]")  # the names the Console answers to (guard.py), on each allowed port


def _path(env: Mapping[str, str], key: str, default: Path) -> Path:
    value = env.get(key)
    return Path(value).expanduser() if value else default


def _float(env: Mapping[str, str], key: str, default: float) -> float:
    try:
        return float(env.get(key, default))
    except (TypeError, ValueError):
        return default


def _list(env: Mapping[str, str], key: str) -> tuple[str, ...] | None:
    """A comma- or space-separated list, lowercase, without trailing slashes; None when unset or empty."""
    items = tuple(part.lower().rstrip("/") for part in (env.get(key) or "").replace(",", " ").split())
    return items or None


def _ports(env: Mapping[str, str], key: str) -> tuple[int, ...]:
    """A comma- or space-separated list of ports; none when unset or empty."""
    ports = []
    for part in (env.get(key) or "").replace(",", " ").split():
        try:
            port = int(part)
        except ValueError:
            continue
        if 0 < port < 65536:
            ports.append(port)
    return tuple(ports)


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
    # Host and Origin checks (guard.py): the Host values the Console answers and the origins that may change things.
    # None: LOOPBACK_NAMES on `port` and on each of `dev_ports` (origins: http:// plus each of those hosts).
    # dev_ports: none, unless a Console for development names them. `npm run dev` (5173) and `vite preview` (4173) proxy
    # /api with changeOrigin false (frontend/vite.config.ts), so their requests keep the dev server's Host and Origin.
    # The live Console must not trust them: any program can listen there, and its pages would count as the Console's.
    dev_ports: tuple[int, ...] = ()
    allowed_hosts: tuple[str, ...] | None = None
    allowed_origins: tuple[str, ...] | None = None
    # Chat runs saved across restarts (chat_store.py); None: kept in memory only (tests; `from_env` sets the real one)
    chat_runs_dir: Path | None = None
    # What the usage report counted per transcript, kept across restarts; None: in memory only (as chat_runs_dir)
    usage_cache_file: Path | None = None
    # Task status changes (vault_write.py). Off unless this names the configured vault's folder. The state folder holds
    # the lock that vault_brain's task-set must share, and the undo records, so no environment variable moves it.
    vault_write_root: Path | None = None
    vault_write_state: Path = field(default_factory=lambda: Path.home() / ".local" / "state" / "heartbeat-vault-write")
    # The operator's private goals file (goals.py, read-only; the operator writes it). None: no file is read
    # (tests; `from_env` sets the real place, outside every repository and the Heartbeat workspace).
    goals_file: Path | None = None

    def __post_init__(self) -> None:
        if self.company_dir is None:
            self.company_dir = self.heartbeat_workspace / "company"

    def host_allowlist(self) -> tuple[str, ...]:
        """Every Host value the Console answers: `allowed_hosts`, else 127.0.0.1, localhost and [::1] on its own port
        and on each of `dev_ports`."""
        if self.allowed_hosts:
            return tuple(self.allowed_hosts)
        ports = dict.fromkeys((self.port, *self.dev_ports))  # in order, once each
        return tuple(f"{name}:{port}" for port in ports for name in LOOPBACK_NAMES)

    def origin_allowlist(self) -> tuple[str, ...]:
        """Every origin whose pages may change things: `allowed_origins`, else http:// plus each allowed host."""
        if self.allowed_origins:
            return tuple(self.allowed_origins)
        return tuple(f"http://{host}" for host in self.host_allowlist())

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> "Settings":
        env = os.environ if env is None else env
        home = Path(env.get("HOME") or Path.home()) if "HOME" in env else Path.home()
        socket = env.get("HERDR_SOCKET_PATH")
        herdr_app = env.get("HERDR_APP_BIN")
        runs_key = "HEARTBEAT_CONSOLE_CHAT_RUNS_DIR"
        runs_dir = _path(env, runs_key, home / ".config" / "heartbeat-console" / "chat-runs")
        vault_write = env.get("HEARTBEAT_CONSOLE_VAULT_WRITE")
        usage_key = "HEARTBEAT_CONSOLE_USAGE_CACHE"
        usage_file = _path(env, usage_key, home / ".cache" / "heartbeat-console" / "usage-parse.jsonl")
        goals_key = "HEARTBEAT_CONSOLE_GOALS_FILE"
        goals_file = _path(env, goals_key, home / ".config" / "heartbeat-console" / "goals.md")
        return cls(
            vault_write_root=Path(vault_write).expanduser() if vault_write else None,
            vault_write_state=home / ".local" / "state" / "heartbeat-vault-write",
            usage_cache_file=None if usage_key in env and not env[usage_key] else usage_file,  # set but empty: off
            goals_file=None if goals_key in env and not env[goals_key] else goals_file,  # set but empty: off
            chat_runs_dir=None if runs_key in env and not env[runs_key] else runs_dir,  # set but empty: off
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
            dev_ports=_ports(env, "HEARTBEAT_CONSOLE_DEV_PORTS"),
            allowed_hosts=_list(env, "HEARTBEAT_CONSOLE_ALLOWED_HOSTS"),
            allowed_origins=_list(env, "HEARTBEAT_CONSOLE_ALLOWED_ORIGINS"),
        )
