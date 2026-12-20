"""Shared fixtures: a fake Heartbeat workspace + project homes materialised in tmp_path.

The on-disk fixtures under ``tests/fixtures`` use the ``{HOMES}`` placeholder for the
absolute path of the project homes, because briefs carry absolute ``**Root:**`` paths.
"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture(autouse=True)
def _no_live_herdr_core(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Keep tests hermetic: the hc (herdr-core) client defaults to the user's live socket."""
    monkeypatch.setenv("HC_SOCKET_PATH", str(tmp_path / "no-herdr-core.sock"))


def _materialise(src: Path, dst: Path, homes: Path) -> None:
    for path in src.rglob("*"):
        rel = path.relative_to(src)
        target = dst / rel
        if path.is_dir():
            target.mkdir(parents=True, exist_ok=True)
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        if path.suffix in {".md", ".json", ".jsonl", ".txt"}:
            target.write_text(path.read_text(encoding="utf-8").replace("{HOMES}", str(homes)), encoding="utf-8")
        else:
            shutil.copy2(path, target)


@pytest.fixture
def homes(tmp_path: Path) -> Path:
    """Copies of the fixture project homes; ``alpha`` becomes a real git repo."""
    dst = tmp_path / "homes"
    _materialise(FIXTURES / "homes", dst, dst)
    alpha = dst / "alpha"
    env = {
        "GIT_AUTHOR_NAME": "fixture",
        "GIT_AUTHOR_EMAIL": "fixture@example.invalid",
        "GIT_COMMITTER_NAME": "fixture",
        "GIT_COMMITTER_EMAIL": "fixture@example.invalid",
        "GIT_CONFIG_GLOBAL": "/dev/null",
        "GIT_CONFIG_NOSYSTEM": "1",
        "HOME": str(tmp_path),
        "PATH": "/usr/bin:/bin",
    }
    subprocess.run(["git", "init", "-q", "-b", "main"], cwd=alpha, check=True, env=env)
    subprocess.run(["git", "add", "-A"], cwd=alpha, check=True, env=env)
    subprocess.run(["git", "commit", "-q", "-m", "fixture: initial"], cwd=alpha, check=True, env=env)
    subprocess.run(["git", "commit", "-q", "--allow-empty", "-m", "fixture: second commit"], cwd=alpha, check=True, env=env)
    # Leave the alpha tree dirty so ``git.dirty`` has something to detect.
    (alpha / "SCRATCH.md").write_text("uncommitted\n", encoding="utf-8")
    return dst


@pytest.fixture
def workspace(tmp_path: Path, homes: Path) -> Path:
    """A fake Heartbeat workspace whose briefs point at ``homes``."""
    dst = tmp_path / "heartbeat_ws"
    _materialise(FIXTURES / "heartbeat_ws", dst, homes)
    return dst
