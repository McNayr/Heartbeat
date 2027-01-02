"""check_obsidian.py, run as a user would: a throwaway HOME and a fake system root."""
import json
import os
import subprocess
import sys
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent / "check_obsidian.py"
CORE_ON = {k: True for k in ("daily-notes", "templates", "properties", "bases")}


def run(tmp_path, *args, win_drive=None):
    (tmp_path / "home").mkdir(exist_ok=True)
    (tmp_path / "root").mkdir(exist_ok=True)
    (tmp_path / "bin").mkdir(exist_ok=True)
    cfg = tmp_path / "vault_sync.json"
    if not cfg.exists():
        cfg.write_text(json.dumps({"vault": "", "projects_root": "~/Projects"}, indent=2) + "\n")
    # an invented Windows drive in the temporary folder; by default it does not exist, so no test sees the real /mnt/c
    env = {"HOME": str(tmp_path / "home"), "PATH": str(tmp_path / "bin"),
           "CHECK_OBSIDIAN_ROOT": str(tmp_path / "root"),
           "CHECK_OBSIDIAN_WIN_DRIVE": str(win_drive or tmp_path / "no-windows-drive")}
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


# --- Windows copies seen from WSL: an invented /mnt/c in the temporary folder ---

def make_windows_obsidian(win):
    exe = win / "Users" / "someone" / "AppData" / "Local" / "Programs" / "Obsidian" / "Obsidian.exe"
    exe.parent.mkdir(parents=True)
    exe.write_text("")
    return exe


def make_windows_vault(win):
    vault = win / "Users" / "someone" / "Notes"
    (vault / ".obsidian" / "plugins" / "tasknotes").mkdir(parents=True)
    (vault / ".obsidian" / "core-plugins.json").write_text(json.dumps(CORE_ON))
    (vault / ".obsidian" / "community-plugins.json").write_text(json.dumps(["tasknotes"]))
    return vault


def test_a_windows_copy_of_obsidian_is_recognised_from_wsl(tmp_path):
    win = tmp_path / "win"
    exe = make_windows_obsidian(win)
    r = run(tmp_path, "--json", win_drive=win)
    app = [c for c in json.loads(r.stdout)["checks"] if c["check"] == "Obsidian app"][0]
    assert app["state"] == "ok" and app["where"] == "windows"
    assert str(exe) in app["text"] and "second install" in app["text"]
    assert "obsidian.md/download" not in r.stdout  # no install advice for a copy that is already there


def test_an_obsidian_installed_for_all_users_is_recognised_from_wsl(tmp_path):
    win = tmp_path / "win"
    exe = win / "Program Files" / "Obsidian" / "Obsidian.exe"
    exe.parent.mkdir(parents=True)
    exe.write_text("")
    r = run(tmp_path, "--json", win_drive=win)
    app = [c for c in json.loads(r.stdout)["checks"] if c["check"] == "Obsidian app"][0]
    assert app["state"] == "ok" and app["where"] == "windows"
    assert str(exe) in app["text"]
    assert "obsidian.md/download" not in r.stdout  # no install advice for a copy that is already there


def test_a_vault_on_windows_is_only_checked_for_its_path(tmp_path):
    win = tmp_path / "win"
    make_windows_obsidian(win)  # Obsidian itself is installed on Windows, so the app is not a todo line
    vault = make_windows_vault(win)
    before = sorted(p.relative_to(vault).as_posix() for p in vault.rglob("*"))
    r = run(tmp_path, "--vault", str(vault), "--json", win_drive=win)
    d = json.loads(r.stdout)
    names = [c["check"] for c in d["checks"]]
    vault_row = [c for c in d["checks"] if c["check"] == "Vault"][0]
    assert vault_row["state"] == "windows" and vault_row["where"] == "windows"
    assert not {"Core plugins", "Community plugins", "Starter notes", "Daily notes"} & set(names)
    assert d["ready"] is False  # a Windows line is not ready: the plugins were not looked at from Ubuntu
    assert r.returncode == 0  # and it is not a todo line either
    assert sorted(p.relative_to(vault).as_posix() for p in vault.rglob("*")) == before  # nothing written or changed


def test_init_refuses_a_vault_on_windows_and_writes_nothing(tmp_path):
    win = tmp_path / "win"
    vault = make_windows_vault(win)
    r = run(tmp_path, "--vault", str(vault), "--init", win_drive=win)
    assert r.returncode == 2
    assert "Windows" in r.stderr
    assert not (vault / "Home.md").exists() and not (vault / "Templates").exists()


def test_a_linux_vault_is_still_checked_in_full_when_a_windows_copy_exists(tmp_path):
    win = tmp_path / "win"
    make_windows_obsidian(win)
    vault = make_vault(tmp_path, ("tasknotes", "smart-connections"), CORE_ON)
    r = run(tmp_path, "--vault", str(vault), "--json", win_drive=win)
    d = json.loads(r.stdout)
    assert d["ready"] is True and r.returncode == 0
    assert [c["state"] for c in d["checks"] if c["check"] == "Vault"] == ["ok"]
