#!/usr/bin/env python3
"""Look for Obsidian and what the vault brain needs, and say what to do next.

  python3 integrations/obsidian/check_obsidian.py                      # check
  python3 integrations/obsidian/check_obsidian.py --set-vault ~/Notes  # save the vault, then check
  python3 integrations/obsidian/check_obsidian.py --init               # add the starter notes, then check
  python3 integrations/obsidian/check_obsidian.py --vault ~/Other --json

Only --set-vault (writes vault_sync.json) and --init (adds missing starter
notes; it never overwrites one) change anything. It installs nothing and never
shows the Local REST API key. Exit 0 when no todo line is left, 1 while one is.
ready is true only when the vault brain has what it needs.

Inside WSL, Obsidian on Windows is found by asking whether its file exists
under /mnt/c, and a vault there is only checked for its path: this check never
opens a file inside a Windows folder, never runs a Windows program, and --init
refuses to write there (its plugins and notes are checked in Obsidian on Windows).
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import socket
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
STARTER = HERE / "starter"
ROOT = Path(os.environ.get("CHECK_OBSIDIAN_ROOT", "/"))   # tests point this at a fake system
WIN_DRIVE = Path(os.environ.get("CHECK_OBSIDIAN_WIN_DRIVE", "/mnt/c"))  # WSL's view of the Windows C: drive
REST_PORT = 27124                                         # Local REST API (HTTPS) default
DOWNLOAD = "https://obsidian.md/download"

CORE = (  # plugin id, name, what it does here
    ("daily-notes", "Daily notes", "the daily note agents log their day in"),
    ("templates", "Templates", "the daily-note template"),
    ("properties", "Properties", "task and question fields"),
    ("bases", "Bases", "the question and task lists on Home"),
)
NEEDED = (
    ("tasknotes", "TaskNotes", "shows the tasks agents file for you"),
    ("smart-connections", "Smart Connections", "related notes: vault_brain.py related"),
)
OPTIONAL = (
    ("homepage", "Homepage", "opens Home.md when Obsidian starts"),
    ("obsidian-local-rest-api", "Local REST API", "lets agents drive the open app"),
    ("dataview", "Dataview", "the open-TODO table on Home"),
    ("templater-obsidian", "Templater", "richer templates"),
    ("omnisearch", "Omnisearch", "better search inside Obsidian"),
)
STARTER_DIRS = ("Daily", "Hermes/Questions", "TaskNotes/Tasks")


def read_json(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def find_app() -> str:
    home = Path.home()
    found = shutil.which("obsidian")
    if found:
        return found
    for p in (ROOT / "var/lib/flatpak/app/md.obsidian.Obsidian",
              home / ".local/share/flatpak/app/md.obsidian.Obsidian",
              ROOT / "snap/bin/obsidian", ROOT / "Applications/Obsidian.app",
              home / "Applications/Obsidian.app"):
        if p.exists():
            return str(p)
    for d in (home / "Applications", home / "Downloads", home / ".local/bin", home):
        hits = sorted(d.glob("Obsidian*.AppImage")) if d.is_dir() else []
        if hits:
            return str(hits[-1])
    return ""


def on_windows(path: Path) -> bool:
    """True for a path on the Windows drive. Here this check only asks whether paths exist."""
    return WIN_DRIVE in Path(os.path.abspath(os.path.expanduser(str(path)))).parents


def find_windows_app() -> str:
    """WSL only: Obsidian's usual Windows install. Asks whether the file exists; runs nothing."""
    users = WIN_DRIVE / "Users"
    for rel in ("AppData/Local/Programs/Obsidian/Obsidian.exe", "AppData/Local/Obsidian/Obsidian.exe"):
        try:
            hits = sorted(users.glob("*/" + rel)) if users.is_dir() else []
        except OSError:
            hits = []
        if hits:
            return str(hits[-1])
    exe = WIN_DRIVE / "Program Files/Obsidian/Obsidian.exe"   # an install for all users
    try:
        if exe.is_file():
            return str(exe)
    except OSError:
        pass
    return ""


def install_tips() -> list[str]:
    if sys.platform == "darwin":
        return ["brew install --cask obsidian", f"or the app from {DOWNLOAD}"]
    ids: set[str] = set()
    try:
        for line in (ROOT / "etc/os-release").read_text(encoding="utf-8").splitlines():
            key, _, val = line.partition("=")
            if key in ("ID", "ID_LIKE"):
                ids.update(val.strip('"').split())
    except OSError:
        pass
    tips = []
    if "arch" in ids:
        tips.append("sudo pacman -S obsidian")
    if ids & {"debian", "ubuntu"}:
        tips.append(f"the .deb from {DOWNLOAD}, then sudo apt install ./obsidian_*.deb")
    if shutil.which("flatpak"):
        tips.append("flatpak install flathub md.obsidian.Obsidian")
    if shutil.which("snap"):
        tips.append("sudo snap install obsidian --classic")
    tips.append(f"or the AppImage from {DOWNLOAD}")
    return tips


def known_vaults() -> list[str]:
    home, out = Path.home(), []
    for d in (home / ".config/obsidian", home / ".var/app/md.obsidian.Obsidian/config/obsidian",
              home / "snap/obsidian/current/.config/obsidian",
              home / "Library/Application Support/obsidian"):
        vaults = read_json(d / "obsidian.json", {})
        vaults = vaults.get("vaults") if isinstance(vaults, dict) else None
        for v in (vaults or {}).values():
            path = v.get("path") if isinstance(v, dict) else None
            if path and path not in out:
                out.append(path)
    return out


def save_vault(config: Path, vault: Path) -> None:
    text = config.read_text(encoding="utf-8")
    data = json.loads(text)
    data["vault"] = str(vault)
    lines = text.splitlines()
    indent = (len(lines[1]) - len(lines[1].lstrip())) if len(lines) > 1 else 2
    config.write_text(json.dumps(data, indent=indent or 2, ensure_ascii=False) + "\n", encoding="utf-8")


def starter_missing(vault: Path) -> list[str]:
    gone = [d + "/" for d in STARTER_DIRS if not (vault / d).is_dir()]
    return gone + [str(p.relative_to(STARTER)) for p in sorted(STARTER.rglob("*"))
                   if p.is_file() and not (vault / p.relative_to(STARTER)).exists()]


def add_starter(vault: Path) -> list[str]:
    added = []
    for d in STARTER_DIRS:
        if not (vault / d).is_dir():
            (vault / d).mkdir(parents=True)
            added.append(d + "/")
    for src in sorted(STARTER.rglob("*")):
        dest = vault / src.relative_to(STARTER)
        if src.is_file() and not dest.exists():
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, dest)
            added.append(str(src.relative_to(STARTER)))
    return added


def rest_api_answers() -> bool:
    try:
        with socket.create_connection(("127.0.0.1", REST_PORT), timeout=0.5):
            return True
    except OSError:
        return False


def check(vault_arg: str, config: Path) -> list[dict]:
    rows: list[dict] = []

    def row(name: str, state: str, text: str, where: str = "") -> None:
        rows.append({"check": name, "state": state, "text": text, **({"where": where} if where else {})})

    app = find_app() or find_windows_app()
    where = "windows" if app and on_windows(Path(app)) else ""
    if not app:
        row("Obsidian app", "todo", "not found. Install it (ask the user first): " + " | ".join(install_tips()))
    elif where:
        row("Obsidian app", "ok", f"{app}: a copy on Windows. It works there on its own; Heartbeat does not use it yet, "
            "and nothing needs a second install", where=where)
    else:
        row("Obsidian app", "ok", app)
    raw = vault_arg or str(read_json(config, {}).get("vault") or "")
    vault = Path(raw).expanduser() if raw else None
    if vault is None:
        known = known_vaults()
        row("Vault", "todo", "none set. In Obsidian, create a vault or open a folder of notes as one, "
            "then run: check_obsidian.py --set-vault <folder>"
            + (f". Obsidian already knows: {', '.join(known)}" if known else ""))
    elif not vault.is_dir():
        row("Vault", "todo", f"{vault} does not exist; pick another with --set-vault <folder>")
        vault = None
    elif not (vault / ".obsidian").is_dir():
        row("Vault", "todo", f"{vault} has not been opened in Obsidian yet: open it as a vault, then check again")
        vault = None
    elif on_windows(vault):
        row("Vault", "windows", f"{vault} is on Windows. This check can see the folder, but it does not open the "
            "vault's plugins or notes from Ubuntu. Check those in Obsidian on Windows. Nothing needs a second install.",
            where="windows")
        return rows
    else:
        row("Vault", "ok", str(vault))
    if vault is None:
        return rows

    obs = vault / ".obsidian"
    core = read_json(obs / "core-plugins.json", {})
    if isinstance(core, list):
        core = {k: True for k in core}
    off = [name for pid, name, _ in CORE if not (isinstance(core, dict) and core.get(pid))]
    row("Core plugins", "todo" if off else "ok",
        "turn on in Settings > Core plugins: " + ", ".join(off) if off else ", ".join(n for _, n, _ in CORE))
    installed = {p.parent.name for p in (obs / "plugins").glob("*/manifest.json")}
    enabled = read_json(obs / "community-plugins.json", [])
    enabled = set(enabled) if isinstance(enabled, list) else set()

    def gaps(group):
        missing = [f"{n} ({why})" for pid, n, why in group if pid not in installed]
        return missing, [n for pid, n, _ in group if pid in installed and pid not in enabled]

    missing, disabled = gaps(NEEDED)
    parts = []
    if missing:
        parts.append("the user installs in Settings > Community plugins (turn them on first) > Browse: "
                     + "; ".join(missing))
    if disabled:
        parts.append("turn on in Settings > Community plugins: " + ", ".join(disabled))
    row("Community plugins", "todo" if parts else "ok", " / ".join(parts) or ", ".join(n for _, n, _ in NEEDED))
    missing, disabled = gaps(OPTIONAL)
    extra = missing + [f"{n} (installed, off)" for n in disabled]
    row("Optional plugins", "tip" if extra else "ok", "worth adding: " + "; ".join(extra) if extra else "all there")
    absent = starter_missing(vault)
    row("Starter notes", "tip" if absent else "ok",
        "missing " + ", ".join(absent) + ": add them with --init (it never overwrites a note)" if absent else "in place")
    daily = read_json(obs / "daily-notes.json", {})
    if not (isinstance(daily, dict) and daily.get("template")):
        row("Daily notes", "tip", "Settings > Daily notes: folder Daily, date format YYYY-MM-DD, "
            "template Templates/Daily note")
    if "obsidian-local-rest-api" in installed:
        up = rest_api_answers()
        row("Local REST API", "ok" if up else "tip",
            (f"answers on 127.0.0.1:{REST_PORT}" if up else "not answering: start Obsidian")
            + "; its key stays in the plugin's settings and is never shown")
    return rows


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Look for Obsidian and what the vault brain needs.")
    ap.add_argument("--vault", help="check this folder instead of the vault in vault_sync.json")
    ap.add_argument("--set-vault", metavar="FOLDER", help="save FOLDER as the vault in vault_sync.json, then check")
    ap.add_argument("--init", action="store_true", help="add the missing starter notes to the vault, then check")
    ap.add_argument("--json", action="store_true", help="print the result as JSON")
    ap.add_argument("--config", default=str(HERE / "vault_sync.json"), help=argparse.SUPPRESS)
    args = ap.parse_args(argv)
    config, notes, vault_arg = Path(args.config), [], args.vault or ""
    if args.set_vault:
        target = Path(args.set_vault).expanduser().resolve()
        if not target.is_dir():
            print(f"check_obsidian: {target} is not a folder", file=sys.stderr)
            return 2
        save_vault(config, target)
        notes.append(f"saved the vault {target} in {config}")
        vault_arg = str(target)
    if args.init:
        raw = vault_arg or str(read_json(config, {}).get("vault") or "")
        if not raw or not (Path(raw).expanduser() / ".obsidian").is_dir():
            print("check_obsidian: --init needs a vault opened in Obsidian: --set-vault <folder> first",
                  file=sys.stderr)
            return 2
        if on_windows(Path(raw).expanduser()):
            print("check_obsidian: --init would write notes into a folder on Windows, which this check does not "
                  "do from Ubuntu. Add the starter notes in Obsidian on Windows, or use a vault on Linux.",
                  file=sys.stderr)
            return 2
        added = add_starter(Path(raw).expanduser())
        notes.append("added " + (", ".join(added) if added else "nothing: the starter notes are all there"))
    rows = check(vault_arg, config)
    left = sum(r["state"] == "todo" for r in rows)
    ready = left == 0 and not any(r["state"] == "windows" for r in rows)
    if args.json:
        print(json.dumps({"ready": ready, "notes": notes, "checks": rows}, indent=2, ensure_ascii=False))
        return 0 if left == 0 else 1
    for n in notes:
        print(n)
    width = max(len(r["check"]) for r in rows)
    for r in rows:
        print(f"{r['check']:<{width}}  {r['state']:<7}  {r['text']}")
    if ready:
        print("\nready: the vault brain has what it needs. Next: python3 scripts/vault_brain.py status")
    elif left == 0:
        print("\nnothing left to do from Ubuntu: the Vault line is checked in Obsidian on Windows.")
    else:
        print(f"\n{left} todo line(s) left: work through them, then run this check again.")
    return 0 if left == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
