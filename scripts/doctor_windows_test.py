#!/usr/bin/env python3
"""doctor.sh on WSL: programs that live on the Windows side (reached through /mnt/c) are named as such, and never run.

  python3 scripts/doctor_windows_test.py -v

Everything is invented and kept in a temporary folder: a fake Windows drive with fake Hermes, Herdr and Obsidian
files, and a fake `uname` that says WSL 2. Each fake program writes a marker file if it is ever run, so a test
fails if doctor runs a Windows program.
"""
import os
import re
import shutil
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path

KIT = Path(__file__).resolve().parent.parent          # the kit folder that doctor.sh checks
DOCTOR = KIT / "scripts" / "doctor.sh"
# The tools doctor needs, and nothing else: a system copy of Obsidian, Hermes, Herdr or an agent (say in /usr/bin)
# must never be found by accident, so the test PATH is built from these links, not from the machine's PATH.
SYSTEM_TOOLS = ("bash", "sh", "env", "python3", "git", "rg", "curl", "sed", "grep", "cut", "tr", "wc", "sort",
                "head", "tail", "cat", "dirname", "basename", "readlink", "stat", "mkdir", "touch", "ln", "printf")


def tool_links(links: Path) -> None:
    links.mkdir(parents=True, exist_ok=True)
    for name in SYSTEM_TOOLS:
        found = shutil.which(name)
        if found:
            (links / name).symlink_to(os.path.realpath(found))


def fake_program(path: Path, marker: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f'#!/bin/sh\ntouch "{marker}"\n', encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


def fake_uname(bin_dir: Path, release: str) -> None:
    bin_dir.mkdir(parents=True, exist_ok=True)
    shim = bin_dir / "uname"
    shim.write_text(f"#!/bin/sh\ncase \"$1\" in -r) echo '{release}';; -s) echo Linux;; *) echo Linux;; esac\n",
                    encoding="utf-8")
    shim.chmod(0o755)


class DoctorOnWsl(unittest.TestCase):
    WSL = "5.15.0-1-microsoft-standard-WSL2"

    def doctor(self, release: str, ubuntu_hermes: bool = False, ubuntu=(), windows=(), home_dirs=()):
        tmp = Path(tempfile.mkdtemp(prefix="doctor-wsl-"))   # made fresh; the test does not delete anything it did not make
        win, bin_dir, links, marker = tmp / "win", tmp / "bin", tmp / "links", tmp / "ran.txt"
        fake_uname(bin_dir, release)
        tool_links(links)
        for d in home_dirs:    # folders that must exist in the fake HOME, such as an agent's skills folder
            (tmp / "home" / d).mkdir(parents=True, exist_ok=True)
        fake_program(win / "tools" / "hermes.exe", marker)
        fake_program(win / "tools" / "hc.exe", marker)
        fake_program(win / "Users" / "someone" / "AppData" / "Local" / "Programs" / "Obsidian" / "Obsidian.exe", marker)
        for name in windows:   # extra Windows-side programs, such as claude
            fake_program(win / "tools" / name, marker)
        if ubuntu_hermes:
            fake_program(bin_dir / "hermes", marker)
        for name in ubuntu:    # extra Ubuntu-side programs, such as codex
            fake_program(bin_dir / name, marker)
        env = {"HOME": str(tmp / "home"), "XDG_STATE_HOME": str(tmp / "state"), "LANG": "C",
               "PATH": f"{bin_dir}:{links}:{win / 'tools'}",
               "DOCTOR_WIN_DRIVE": str(win), "CHECK_OBSIDIAN_WIN_DRIVE": str(win),
               "CHECK_OBSIDIAN_ROOT": str(tmp / "root")}   # no system /snap, /var/lib/flatpak or /Applications here
        out = subprocess.run(["bash", str(DOCTOR)], env=env, capture_output=True, text=True, timeout=300)
        lines = {}
        for text in out.stdout.splitlines():
            parts = text.split(None, 2)
            if len(parts) >= 2 and parts[0] in ("ok", "todo", "skip", "fail"):
                lines.setdefault(parts[1], (parts[0], text))
        return lines, marker.exists(), out

    def test_windows_hermes_herdr_and_obsidian_are_named_and_skipped(self) -> None:
        lines, ran, out = self.doctor(self.WSL)
        self.assertFalse(ran, "doctor ran a Windows program")
        state, text = lines["hermes"]
        self.assertEqual(state, "skip")
        self.assertIn("Windows", text)
        self.assertIn("nothing needs a second install", text)
        self.assertIn("hermes.exe", text)
        state, text = lines["herdr"]
        self.assertEqual(state, "skip")
        self.assertIn("Windows", text)
        state, text = lines["vault-brain"]
        self.assertEqual(state, "skip")
        self.assertIn("Windows", text)

    def test_an_ubuntu_hermes_is_not_called_a_windows_copy(self) -> None:
        lines, ran, _ = self.doctor(self.WSL, ubuntu_hermes=True)
        self.assertFalse(ran, "doctor ran a Windows program, or the Ubuntu fake")
        self.assertNotIn("Windows", lines["hermes"][1])

    def test_a_windows_agent_does_not_hide_an_ubuntu_agent(self) -> None:
        lines, ran, _ = self.doctor(self.WSL, ubuntu=("codex",), windows=("claude",))
        self.assertFalse(ran, "doctor ran a Windows program")
        state, text = lines["agents"]
        self.assertEqual(state, "ok")
        self.assertIn("codex", text)
        self.assertNotIn("install", text)

    def test_a_windows_only_agent_is_todo_until_it_is_installed_in_ubuntu(self) -> None:
        lines, ran, _ = self.doctor(self.WSL, windows=("claude",))
        self.assertFalse(ran, "doctor ran a Windows program")
        state, text = lines["agents"]
        self.assertEqual(state, "todo")
        self.assertIn("Ubuntu", text)

    def test_a_windows_hermes_is_not_listed_as_an_agent_to_install(self) -> None:
        # an extensionless hermes on the Windows side (such as an npm shim), which `command -v hermes` finds; no Ubuntu agent
        lines, ran, _ = self.doctor(self.WSL, windows=("hermes",))
        self.assertFalse(ran, "doctor ran a Windows program")
        state, text = lines["agents"]
        self.assertEqual(state, "todo")
        self.assertNotIn("Windows copy", text)
        self.assertNotIn("hermes", text)

    def test_a_windows_hermes_alone_sends_the_user_to_install_codex_or_claude_code_in_ubuntu(self) -> None:
        # the default fake has a Windows hermes.exe and no agent at all
        lines, ran, _ = self.doctor(self.WSL)
        self.assertFalse(ran, "doctor ran a Windows program")
        state, text = lines["agents"]
        self.assertEqual(state, "todo")
        self.assertNotIn("Hermes", text)
        self.assertIn("Codex or Claude Code inside Ubuntu", text)

    def test_a_windows_claude_is_not_counted_for_skill_links(self) -> None:
        lines, ran, _ = self.doctor(self.WSL, windows=("claude",))
        self.assertFalse(ran, "doctor ran a Windows program")
        state, text = lines["skill-links"]
        self.assertEqual(state, "todo")
        self.assertNotIn("not linked for", text)
        self.assertIn("Ubuntu", text)

    def test_a_windows_claude_with_an_ubuntu_gemini_does_not_send_the_user_to_install_claude_code_or_codex(self) -> None:
        # Gemini works in Ubuntu, so the Windows claude must not turn skill-links into an install step; the link check runs.
        # Gemini's skills folder exists, so the exported --check (which skips missing folders) reports it as drift, as it would on a real install.
        lines, ran, _ = self.doctor(self.WSL, ubuntu=("gemini",), windows=("claude",), home_dirs=(".agents/skills",))
        self.assertFalse(ran, "doctor ran a Windows program")
        state, text = lines["skill-links"]
        self.assertEqual(state, "todo")
        self.assertNotIn("Claude Code or Codex", text)
        self.assertNotIn("inside Ubuntu", text)
        self.assertIn("install_runtime_links", text)

    def test_a_windows_codex_is_not_counted_for_agent_catalogs(self) -> None:
        lines, ran, _ = self.doctor(self.WSL, windows=("codex",))
        self.assertFalse(ran, "doctor ran a Windows program")
        state, text = lines["agent-catalogs"]
        self.assertEqual(state, "skip")
        self.assertIn("for Claude Code or Codex", text)

    def test_outside_wsl_nothing_is_called_a_windows_copy(self) -> None:
        lines, ran, _ = self.doctor("6.8.0-31-generic")
        self.assertFalse(ran)
        self.assertNotIn("Windows", lines["hermes"][1])
        self.assertIn("not installed", lines["hermes"][1])


if __name__ == "__main__":
    unittest.main()
