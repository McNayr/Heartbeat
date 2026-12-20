"""check_obsidian.py, run as a user would: a throwaway HOME and a fake system root."""
import json
import os
import subprocess
import sys
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent / "check_obsidian.py"
CORE_ON = {k: True for k in ("daily-notes", "templates", "properties", "bases")}


def run(tmp_path, *args):
    (tmp_path / "home").mkdir(exist_ok=True)
    (tmp_path / "root").mkdir(exist_ok=True)
    (tmp_path / "bin").mkdir(exist_ok=True)
    cfg = tmp_path / "vault_sync.json"
    if not cfg.exists():
        cfg.write_text(json.dumps({"vault": "", "projects_root": "~/Projects"}, indent=2) + "\n")
    env = {"HOME": str(tmp_path / "home"), "PATH": str(tmp_path / "bin"),
           "CHECK_OBSIDIAN_ROOT": str(tmp_path / "root")}
    return subprocess.run([sys.executable, str(SCRIPT), "--config", str(cfg), *args],
                          capture_output=True, text=True, env=env)


def make_vault(tmp_path, plugins=(), core=None):
    vault = tmp_path / "home" / "Notes"
    (vault / ".obsidian" / "plugins").mkdir(parents=True)
    for pid in plugins:
        (vault / ".obsidian" / "plugins" / pid).mkdir()
        (vault / ".obsidian" / "plugins" / pid / "manifest.json").write_text(json.dumps({"id": pid}))
    (vault / ".obsidian" / "community-plugins.json").write_text(json.dumps(list(plugins)))
    (vault / ".obsidian" / "core-plugins.json").write_text(json.dumps(core or {}))
    return vault


def test_nothing_installed_says_how_to_start(tmp_path):
    r = run(tmp_path)
    assert r.returncode == 1
    assert "Obsidian app" in r.stdout and "obsidian.md/download" in r.stdout
    assert "--set-vault" in r.stdout


def test_set_vault_then_ready(tmp_path):
    vault = make_vault(tmp_path, ("tasknotes", "smart-connections"), CORE_ON)
    (tmp_path / "home" / "Applications").mkdir(parents=True)
    (tmp_path / "home" / "Applications" / "Obsidian-1.9.0.AppImage").write_text("")
    r = run(tmp_path, "--set-vault", str(vault))
    assert json.loads((tmp_path / "vault_sync.json").read_text())["vault"] == str(vault)
    assert r.returncode == 0, r.stdout
    assert "ready" in r.stdout


def test_missing_plugins_are_named(tmp_path):
    vault = make_vault(tmp_path, ("homepage",), {"daily-notes": True})
    r = run(tmp_path, "--vault", str(vault))
    assert r.returncode == 1
    for name in ("TaskNotes", "Smart Connections", "Bases", "Properties"):
        assert name in r.stdout


def test_init_adds_starter_and_never_overwrites(tmp_path):
    vault = make_vault(tmp_path)
    (vault / "Home.md").write_text("mine\n")
    r = run(tmp_path, "--vault", str(vault), "--init")
    assert "added" in r.stdout
    assert (vault / "Home.md").read_text() == "mine\n"
    assert (vault / "Templates" / "Daily note.md").is_file()
    assert (vault / "Hermes" / "Questions").is_dir() and (vault / "TaskNotes" / "Tasks").is_dir()


def test_never_prints_the_rest_api_key(tmp_path):
    vault = make_vault(tmp_path, ("obsidian-local-rest-api",))
    key = "k" * 40
    (vault / ".obsidian" / "plugins" / "obsidian-local-rest-api" / "data.json").write_text(json.dumps({"apiKey": key}))
    r = run(tmp_path, "--vault", str(vault), "--json")
    assert key not in r.stdout + r.stderr
    assert any(c["check"] == "Local REST API" for c in json.loads(r.stdout)["checks"])
