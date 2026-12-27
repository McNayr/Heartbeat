#!/usr/bin/env python3
"""Tests for office_name_check.sh, the startup line that asks for the business's name: run
`python3 scripts/office_name_check_test.py -v`.

Every case runs the helper against a scratch Heartbeat home: with and without company/org.json, with the
"not now" marker company.py `later` leaves, in the kit layout (console/ inside the home) and the private one.
"""
from __future__ import annotations

import os
import re
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
HELPER = HERE / "office_name_check.sh"
PREFLIGHT = HERE / "preflight.sh"
MARKER = ".name-later"  # company.py's LATER_MARKER


def line_for(script: Path) -> str:
    return (f'Office: no company yet. Ask the user once what their business is called, then run python3 "{script}" '
            f'init --name "<name>"; if they say not now, run python3 "{script}" later.')


class OfficeNameCheck(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory(prefix="office-name-check-")
        self.home = Path(self.tmp.name) / "kit"
        (self.home / "console" / "scripts").mkdir(parents=True)
        (self.home / "console" / "scripts" / "company.py").write_text("# stand-in\n", encoding="utf-8")
        self.env = {k: v for k, v in os.environ.items() if not k.startswith("HEARTBEAT_")}

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def run_check(self, *args: str, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
        return subprocess.run(["bash", str(HELPER), *args], capture_output=True, text=True, timeout=10,
                              env={**self.env, **(env or {})}, stdin=subprocess.DEVNULL)

    def test_no_company_prints_the_one_line_with_the_kits_company_script(self) -> None:
        done = self.run_check(str(self.home))
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(done.stdout, line_for(self.home / "console" / "scripts" / "company.py") + "\n")
        self.assertEqual(done.stderr, "")

    def test_a_company_folder_without_a_roster_still_asks(self) -> None:
        (self.home / "company").mkdir()
        (self.home / "company" / ".lock").write_text("", encoding="utf-8")
        self.assertIn("Office: no company yet.", self.run_check(str(self.home)).stdout)

    def test_a_company_is_silent_so_the_operators_startup_does_not_change(self) -> None:
        (self.home / "company").mkdir()
        (self.home / "company" / "org.json").write_text('{"seats": []}\n', encoding="utf-8")
        done = self.run_check(str(self.home))
        self.assertEqual((done.returncode, done.stdout, done.stderr), (0, "", ""))

    def test_not_now_is_silent(self) -> None:
        (self.home / "company").mkdir()
        (self.home / "company" / MARKER).write_text("not now\n", encoding="utf-8")
        done = self.run_check(str(self.home))
        self.assertEqual((done.returncode, done.stdout, done.stderr), (0, "", ""))

    def test_the_home_comes_from_the_argument_then_heartbeat_home(self) -> None:
        self.assertIn("Office: no company yet.", self.run_check(env={"HEARTBEAT_HOME": str(self.home)}).stdout)
        named = Path(self.tmp.name) / "named"
        (named / "company").mkdir(parents=True)
        (named / "company" / "org.json").write_text("{}\n", encoding="utf-8")
        self.assertEqual(self.run_check(str(named), env={"HEARTBEAT_HOME": str(self.home)}).stdout, "")  # the argument wins

    def test_heartbeat_company_dir_is_the_company_folder_company_py_uses(self) -> None:
        elsewhere = Path(self.tmp.name) / "elsewhere"
        elsewhere.mkdir()
        (elsewhere / "org.json").write_text("{}\n", encoding="utf-8")
        self.assertEqual(self.run_check(str(self.home), env={"HEARTBEAT_COMPANY_DIR": str(elsewhere)}).stdout, "")

    def test_heartbeat_workspace_names_the_company_folder_next_like_company_py(self) -> None:
        workspace = Path(self.tmp.name) / "workspace"
        (workspace / "company").mkdir(parents=True)
        (workspace / "company" / "org.json").write_text("{}\n", encoding="utf-8")
        self.assertEqual(self.run_check(str(self.home), env={"HEARTBEAT_WORKSPACE": str(workspace)}).stdout, "")
        empty = Path(self.tmp.name) / "empty-company"
        empty.mkdir()
        both = {"HEARTBEAT_WORKSPACE": str(workspace), "HEARTBEAT_COMPANY_DIR": str(empty)}
        self.assertIn("Office: no company yet.", self.run_check(str(self.home), env=both).stdout)  # the company folder wins

    def test_without_a_kit_console_it_names_the_console_checkout(self) -> None:
        private = Path(self.tmp.name) / "workspace"
        private.mkdir()
        console = Path(self.tmp.name) / "my console"
        done = self.run_check(str(private), env={"HEARTBEAT_CONSOLE_REPO": str(console)})
        self.assertEqual(done.stdout, line_for(console / "scripts" / "company.py") + "\n")

    def test_it_is_a_quick_file_check(self) -> None:
        started = time.monotonic()
        for _ in range(5):
            self.run_check(str(self.home))
        self.assertLess(time.monotonic() - started, 5.0)
        for line in HELPER.read_text(encoding="utf-8").splitlines():  # it runs nothing: file tests and printf only
            code = line.strip()
            if not code or code.startswith(("#", "printf")):
                continue
            self.assertNotRegex(code, r"\b(python3?|curl|git|hc|herdr-app|ls|find)\b", line)

    def test_preflight_prints_the_line_once_near_the_end_and_never_fails_on_it(self) -> None:
        text = PREFLIGHT.read_text(encoding="utf-8")
        calls = [line for line in re.findall(r"^.*office_name_check\.sh.*$", text, re.M) if not line.lstrip().startswith("#")]
        self.assertEqual(len(calls), 1, calls)
        self.assertIn('bash "$BASE/scripts/office_name_check.sh" "$BASE"', calls[0])  # a lost executable bit cannot silence it
        self.assertIn("|| true", calls[0])
        if "Questions: unavailable" in text:  # after Step 5; the kit's export drops Steps 4-5
            self.assertLess(text.index("Questions: unavailable"), text.index("office_name_check.sh"))
        self.assertLess(text.index("office_name_check.sh"), text.index("Preflight complete."))


if __name__ == "__main__":
    unittest.main()
