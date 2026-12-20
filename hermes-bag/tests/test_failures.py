"""Phase 3d: failure ledger — `checkpoint --failed` writes to a capped docs/FAILURES.md; the packet surfaces it."""
from __future__ import annotations

from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from hermes_bag.cli import main
from hermes_bag.failures import FAILURES_CAP, FAILURES_REL, record_failure, recent_failures


class FailureLedgerTests(unittest.TestCase):
    def test_record_failure_prepends_dated_entries_newest_first(self):
        with TemporaryDirectory() as tmp:
            target = Path(tmp)

            first = record_failure(target, "compaction timed out at 360 s", lane="hermes-bag", when="2026-11-06T20:00:00Z")
            record_failure(target, "pytest missing in venv", lane="hermes-bag", when="2026-11-06T21:00:00Z")
            text = first.read_text(encoding="utf-8")
            entries = recent_failures(target)

        self.assertEqual(first, target / FAILURES_REL)
        self.assertTrue(text.startswith("# Failures Ledger"))
        self.assertEqual([entry["message"] for entry in entries], ["pytest missing in venv", "compaction timed out at 360 s"])
        self.assertEqual(entries[0]["when"], "2026-11-06T21:00:00Z")
        self.assertEqual(entries[0]["lane"], "hermes-bag")
        self.assertEqual(entries[0]["count"], 1)

    def test_identical_failures_roll_into_a_counter_instead_of_repeating(self):
        with TemporaryDirectory() as tmp:
            target = Path(tmp)
            record_failure(target, "compaction timed out", lane="hermes-bag", when="2026-11-06T20:00:00Z")
            record_failure(target, "other thing", lane="cove", when="2026-11-06T20:30:00Z")

            record_failure(target, "compaction timed out", lane="hermes-bag", when="2026-11-06T21:00:00Z")
            entries = recent_failures(target)
            text = (target / FAILURES_REL).read_text(encoding="utf-8")

        self.assertEqual(len(entries), 2)
        self.assertEqual(entries[0]["message"], "compaction timed out")
        self.assertEqual(entries[0]["count"], 2)
        self.assertEqual(entries[0]["when"], "2026-11-06T21:00:00Z")
        self.assertEqual(entries[0]["first"], "2026-11-06T20:00:00Z")
        self.assertEqual(text.count("compaction timed out"), 1)
        self.assertIn("(x2, first `2026-11-06T20:00:00Z`)", text)

    def test_ledger_keeps_only_the_newest_cap_entries(self):
        with TemporaryDirectory() as tmp:
            target = Path(tmp)
            for n in range(FAILURES_CAP + 7):
                record_failure(target, f"failure {n}", when=f"2026-11-06T{n // 60:02d}:{n % 60:02d}:00Z")

            entries = recent_failures(target, limit=None)

        self.assertEqual(FAILURES_CAP, 50)
        self.assertEqual(len(entries), FAILURES_CAP)
        self.assertEqual(entries[0]["message"], f"failure {FAILURES_CAP + 6}")
        self.assertEqual(entries[-1]["message"], "failure 7")

    def test_recent_failures_filters_by_lane_and_limits(self):
        with TemporaryDirectory() as tmp:
            target = Path(tmp)
            for n in range(8):
                record_failure(target, f"bag {n}", lane="hermes-bag", when=f"2026-11-06T10:0{n}:00Z")
            record_failure(target, "console thing", lane="heartbeat-console", when="2026-11-06T11:00:00Z")
            record_failure(target, "untagged thing", when="2026-11-06T12:00:00Z")

            bag = recent_failures(target, lane="hermes-bag", limit=5)
            missing = recent_failures(Path(tmp) / "nowhere")

        self.assertEqual([entry["message"] for entry in bag], ["untagged thing", "bag 7", "bag 6", "bag 5", "bag 4"])
        self.assertEqual(missing, [])

    def test_cli_checkpoint_failed_records_without_writing_a_checkpoint(self):
        with TemporaryDirectory() as tmp:
            stdout = StringIO()
            with redirect_stdout(stdout):
                exit_code = main(["checkpoint", "--target", tmp, "--lane", "hermes-bag", "--failed", "unittest discover hung"])

            self.assertEqual(exit_code, 0)
            self.assertTrue((Path(tmp) / FAILURES_REL).exists())
            self.assertFalse((Path(tmp) / "checkpoints").exists())
            self.assertFalse((Path(tmp) / "SESSION_CONTEXT_CHECKPOINT.md").exists())
            self.assertIn(str(Path(tmp).resolve() / FAILURES_REL), stdout.getvalue())
            self.assertEqual(recent_failures(Path(tmp))[0]["lane"], "hermes-bag")


if __name__ == "__main__":
    unittest.main()
