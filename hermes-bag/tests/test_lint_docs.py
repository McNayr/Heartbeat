"""Phase 3g: `lint-docs` — fail on runs of near-identical blocks (the anti-rut rule, M5)."""
from __future__ import annotations

from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from hermes_bag.cli import main
from hermes_bag.lint_docs import DEFAULT_RUT_THRESHOLD, find_ruts, format_lint_markdown, lint_workspace, normalize_block

RUT_DOC = """# Chronology

## Runs

- 2026-11-01T02:00:00-05:00 AFK cron run #12: status CAUTION, logs watch, compileall OK, suite OK, no safe work found, no mutation, replied [SILENT]
- 2026-11-02T02:00:00-05:00 AFK cron run #13: status CAUTION, logs watch, compileall OK, suite OK, no safe work found, no mutation, replied [SILENT]
- 2026-11-03T02:00:00-05:00 AFK cron run #14: status CAUTION, logs watch, compileall OK, suite OK, no safe work found, no mutation, replied [SILENT]
- 2026-11-04T02:00:00-05:00 AFK cron run #15: status CAUTION, logs watch, compileall OK, suite OK, no safe work found, no mutation, replied [SILENT]
- 2026-11-05T09:00:00-05:00 Phase 2d shipped: legacy quarantine, 80 tests

## Notes

- Archived 12 repetitive AFK/cron run entries (2026-10-01 to 2026-10-12) to archive/x.md via consolidate
- Archived 9 repetitive AFK/cron run entries (2026-10-13 to 2026-10-21) to archive/y.md via consolidate
- Archived 7 repetitive AFK/cron run entries (2026-10-22 to 2026-10-28) to archive/z.md via consolidate
- AFK safe-prep verification: status CAUTION, logs watch, compileall OK, suite OK, no mutation, same evidence block again
- AFK safe-prep verification: status CAUTION, logs watch, compileall OK, suite OK, no mutation, same evidence block again

## Thresholds

- 25% threshold: 2026-11-06 22:17:09 EST
- 50% threshold: 2026-11-07 01:40:00 EST
- 75% threshold: 2026-11-07 09:12:00 EST

1. priority
1. priority
1. priority
"""


class NormalizeAndFindRutsTests(unittest.TestCase):
    def test_normalize_strips_timestamps_numbers_hashes_markers_and_case(self):
        a = normalize_block("- 2026-11-01T02:00:00-05:00 AFK cron run #12: commit `f5587aa`, 80 tests")
        b = normalize_block("  * 2026-11-02 AFK CRON run #13: commit `1582951`, 84 tests")

        self.assertEqual(a, b)
        self.assertNotIn("2026", a)

    def test_find_ruts_reports_runs_at_or_over_threshold_with_one_based_lines(self):
        ruts = find_ruts(RUT_DOC.splitlines())

        self.assertEqual(DEFAULT_RUT_THRESHOLD, 3)
        self.assertEqual(len(ruts), 1)
        rut = ruts[0]
        self.assertEqual(rut["line"], 5)
        self.assertEqual(rut["count"], 4)
        self.assertTrue(rut["sample"].startswith("- 2026-11-01T02:00:00-05:00 AFK cron run #12"))
        self.assertGreater(rut["chars"], 200)

    def test_pointer_lines_from_consolidate_and_short_repeats_are_not_ruts(self):
        ruts = find_ruts(RUT_DOC.splitlines())
        twice = find_ruts(RUT_DOC.splitlines(), threshold=2)

        self.assertFalse(any("Archived" in rut["sample"] for rut in ruts))
        self.assertFalse(any("Archived" in rut["sample"] for rut in twice))
        self.assertTrue(any(rut["sample"].startswith("- AFK safe-prep verification") and rut["count"] == 2 for rut in twice))

    def test_short_placeholder_lists_are_normal_markdown_not_ruts(self):
        from hermes_bag.lint_docs import MIN_BLOCK_CHARS

        ruts = find_ruts(RUT_DOC.splitlines())

        self.assertEqual(MIN_BLOCK_CHARS, 80)
        self.assertFalse(any("threshold" in rut["sample"] for rut in ruts), "a 3-line list of short same-shaped bullets is a list, not a rut")
        self.assertFalse(any("priority" in rut["sample"] for rut in ruts), "template placeholders repeat by design")
        self.assertEqual([rut["count"] for rut in ruts], [4])


class LintWorkspaceTests(unittest.TestCase):
    def _workspace(self, tmp: Path) -> Path:
        (tmp / "docs" / "archive").mkdir(parents=True)
        (tmp / "tmp").mkdir()
        (tmp / "docs" / "CHRONOLOGY.md").write_text(RUT_DOC, encoding="utf-8")
        (tmp / "docs" / "CLEAN.md").write_text("# Clean\n\n- one\n- two\n- three\n", encoding="utf-8")
        (tmp / "docs" / "archive" / "old.md").write_text(RUT_DOC, encoding="utf-8")
        (tmp / "docs" / "AFK_LOG_ARCHIVE_2026_07.md").write_text(RUT_DOC, encoding="utf-8")
        (tmp / "tmp" / "scratch.md").write_text(RUT_DOC, encoding="utf-8")
        return tmp

    def test_lint_workspace_skips_archives_and_scratch_and_counts_ruts(self):
        with TemporaryDirectory() as tmp:
            workspace = self._workspace(Path(tmp))

            report = lint_workspace(workspace)

        self.assertEqual([entry["relative_path"] for entry in report["files"]], ["docs/CHRONOLOGY.md"])
        self.assertEqual(report["total_ruts"], 1)
        self.assertEqual(report["scanned_files"], 2, "archive-named files are verbatim history, not live docs")
        self.assertEqual(report["threshold"], 3)

    def test_markdown_names_file_line_count_and_fix_hint_and_verdict(self):
        with TemporaryDirectory() as tmp:
            workspace = self._workspace(Path(tmp))
            report = lint_workspace(workspace)
            markdown = format_lint_markdown(report)
            (workspace / "docs" / "CHRONOLOGY.md").write_text("# ok\n\n- fine\n", encoding="utf-8")
            clean = format_lint_markdown(lint_workspace(workspace))

        self.assertIn("`docs/CHRONOLOGY.md:5` — 4 near-identical blocks", markdown)
        self.assertIn("roll them into one counter line", markdown)
        self.assertIn("Result: FAIL (1 rut in 2 files)", markdown)
        self.assertIn("Result: PASS (0 ruts in 2 files)", clean)

    def test_cli_exit_code_follows_the_verdict(self):
        with TemporaryDirectory() as tmp:
            workspace = self._workspace(Path(tmp))
            stdout = StringIO()
            with redirect_stdout(stdout):
                failing = main(["lint-docs", "--workspace", str(workspace)])
                lenient = main(["lint-docs", "--workspace", str(workspace), "--threshold", "5"])

            self.assertEqual(failing, 1)
            self.assertEqual(lenient, 0)
            self.assertIn("Result: FAIL", stdout.getvalue())
            self.assertIn("Result: PASS", stdout.getvalue())


if __name__ == "__main__":
    unittest.main()
