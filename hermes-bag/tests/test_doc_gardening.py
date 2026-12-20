from __future__ import annotations

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from hermes_bag.doc_gardening import (
    Block,
    consolidate_doc,
    consolidation_to_dict,
    find_runs,
    format_consolidation_markdown,
    is_boilerplate,
    signature_score,
    split_blocks,
)


def boilerplate_paragraph(stamp: str, mode: str = "SAFE_HANDOFF") -> str:
    return (
        f"Latest AFK cron safe-handoff compact evidence refresh at `{stamp}`: `status` still reports "
        f"`{mode}` because usage is `normal` but logs are `critical`; checkpoint now is `yes`. Focused "
        f"Hermes bag project packet generation worked. Read-only `logs` stayed `Risk: CRITICAL`. "
        f"`python -m compileall -q hermes_bag tests` passed. No public Pulse mutation, live-service "
        f"mutation, or default-profile context-engine activation occurred."
    )


def boilerplate_subbullet(stamp: str) -> str:
    return (
        f"  - Partially completed (`{stamp}`): status remained `CAUTION` (`usage:normal`, `logs:watch`), "
        f"focused project packet/logs/metrics worked (`WATCH`; 530 API calls observed; 348 repeated "
        f"file/search calls), `compileall` exited 0. No public Pulse mutation or default-profile "
        f"context-engine activation occurred."
    )


SUBSTANTIVE_PARAGRAPH = (
    "Phase 8 usage-gate metric nuance complete at `2026-07-13T14:09:31-04:00`: metric overages are "
    "now warnings for a single local-delivery run. Verification passed (`Ran 46 tests`, `OK`)."
)
SUBSTANTIVE_SUBBULLET = (
    "  - Completed (`2026-07-13T14:27:52-04:00`): `origin` jobs can now pass the gate only when a "
    "same-window JSON health fixture supplies true `connected` and `delivery_ok` booleans."
)


def fixture_doc() -> str:
    return "\n".join(
        [
            "# Fixture Current State",
            "",
            "Last updated: 2026-07-13",
            "",
            "## Status",
            "",
            "Initialized as a sandbox project.",
            "",
            boilerplate_paragraph("2026-07-04T20:31:00-04:00"),
            "",
            boilerplate_paragraph("2026-07-04T21:56:01-04:00"),
            "",
            boilerplate_paragraph("2026-07-05T00:42:59-04:00"),
            "",
            SUBSTANTIVE_PARAGRAPH,
            "",
            "## Later",
            "",
            "- [ ] Keep AFK focused-lane refreshes local when the prompt scopes only Hermes bag.",
            boilerplate_subbullet("2026-06-24T03:41:27-04:00"),
            boilerplate_subbullet("2026-06-24T04:08:38-04:00"),
            SUBSTANTIVE_SUBBULLET,
            boilerplate_subbullet("2026-06-25T05:31:36-04:00"),
            "- [ ] Port proven agent-neutral pieces into Codex Pulse.",
            "",
            "```bash",
            "python -m hermes_bag.cli status --format markdown",
            "```",
            "",
        ]
    )


class SplitBlocksTests(unittest.TestCase):
    def test_blocks_cover_only_non_blank_lines_and_keep_kinds(self):
        lines = fixture_doc().split("\n")
        blocks = split_blocks(lines)
        kinds = [block.kind for block in blocks]
        self.assertEqual(kinds[0], "heading")
        self.assertIn("item", kinds)
        self.assertIn("paragraph", kinds)
        for block in blocks:
            self.assertTrue(all(line.strip() for line in block.lines))
            self.assertEqual(lines[block.start : block.end], block.lines)

    def test_signature_and_boilerplate_rules(self):
        self.assertGreaterEqual(signature_score(boilerplate_paragraph("2026-07-05T00:42:59-04:00")), 3)
        heading = Block(0, 1, ["## AFK cron status remained compileall 2026-07-05"], "heading")
        self.assertFalse(is_boilerplate(heading))
        no_timestamp = Block(0, 1, ["AFK cron status remained; compileall passed; No public Pulse"], "paragraph")
        self.assertFalse(is_boilerplate(no_timestamp))
        pointer = Block(
            0,
            1,
            ["- Archived 3 repetitive AFK/cron run entries (2026-07-04 .. 2026-07-05) to `archive/x.md` on 2026-11-06 via `python -m hermes_bag.cli consolidate`."],
            "item",
        )
        self.assertFalse(is_boilerplate(pointer))
        substantive = Block(0, 1, [SUBSTANTIVE_PARAGRAPH], "paragraph")
        self.assertFalse(is_boilerplate(substantive))
        phase_note = Block(
            0,
            1,
            ["Heartbeat optimization Phase 1 (`2026-07-13T16:36:30-04:00`): status reported `CAUTION`; packet generation worked; compileall passed; No public Pulse mutation."],
            "paragraph",
        )
        self.assertGreaterEqual(signature_score(phase_note.text), 3)
        self.assertFalse(is_boilerplate(phase_note), "phase notes without an AFK marker must stay in the live doc")


class ConsolidateTests(unittest.TestCase):
    def _write_fixture(self, root: Path) -> Path:
        doc = root / "CURRENT_STATE.md"
        doc.write_text(fixture_doc(), encoding="utf-8")
        return doc

    def test_dry_run_reports_runs_without_writing(self):
        with TemporaryDirectory() as tmp:
            doc = self._write_fixture(Path(tmp))
            before = doc.read_text(encoding="utf-8")
            report = consolidate_doc(doc, today="2026-11-06")
            self.assertFalse(report.applied)
            self.assertEqual(doc.read_text(encoding="utf-8"), before)
            self.assertFalse(report.archive.exists())
            # three paragraphs, then two sub-bullets, then one sub-bullet after the substantive one
            self.assertEqual([len(run.blocks) for run in report.runs], [3, 2, 1])
            self.assertEqual(report.archived_blocks, 6)
            self.assertEqual(report.runs[0].first_timestamp, "2026-07-04T20:31:00")
            self.assertEqual(report.runs[0].last_timestamp, "2026-07-05T00:42:59")
            markdown = format_consolidation_markdown([report])
            self.assertIn("DRY RUN", markdown)
            self.assertIn("--apply", markdown)
            data = consolidation_to_dict(report)
            self.assertEqual(data["archived_blocks"], 6)
            self.assertEqual(len(data["runs"]), 3)

    def test_apply_moves_blocks_verbatim_and_is_idempotent(self):
        with TemporaryDirectory() as tmp:
            doc = self._write_fixture(Path(tmp))
            original_lines = doc.read_text(encoding="utf-8").split("\n")
            report = consolidate_doc(doc, today="2026-11-06", apply=True)
            self.assertTrue(report.applied)
            new_text = doc.read_text(encoding="utf-8")
            archive_text = report.archive.read_text(encoding="utf-8")

            # every archived block is in the archive verbatim and gone from the source
            for run in report.runs:
                for block in run.blocks:
                    self.assertIn(block.text, archive_text)
                    self.assertNotIn(block.text, new_text)
            # substantive content survives verbatim
            self.assertIn(SUBSTANTIVE_PARAGRAPH, new_text)
            self.assertIn(SUBSTANTIVE_SUBBULLET, new_text)
            self.assertIn("```bash\npython -m hermes_bag.cli status --format markdown\n```", new_text)
            # pointer lines: paragraph pointer, nested-bullet pointers with the sub-bullet indent
            self.assertIn("Archived 3 repetitive AFK/cron run entries (2026-07-04T20:31:00 .. 2026-07-05T00:42:59) to `archive/CURRENT_STATE_consolidated_2026-11-06.md` on 2026-11-06", new_text)
            self.assertIn("  - Archived 2 repetitive AFK/cron run entries (2026-06-24T03:41:27 .. 2026-06-24T04:08:38)", new_text)
            self.assertIn("  - Archived 1 repetitive AFK/cron run entries (2026-06-25T05:31:36 .. 2026-06-25T05:31:36)", new_text)
            self.assertLess(len(new_text), len("\n".join(original_lines)) // 2)
            self.assertIn("## Run 1: 3 entries", archive_text)
            self.assertIn("## Run 3: 1 entries", archive_text)

            # second pass finds nothing and changes nothing
            again = consolidate_doc(doc, today="2026-11-06", apply=True)
            self.assertEqual(again.runs, [])
            self.assertFalse(again.applied)
            self.assertEqual(doc.read_text(encoding="utf-8"), new_text)
            self.assertEqual(report.archive.read_text(encoding="utf-8"), archive_text)

    def test_find_runs_breaks_on_substantive_blocks(self):
        blocks = split_blocks(fixture_doc().split("\n"))
        runs = find_runs(blocks)
        self.assertEqual(len(runs), 3)
        self.assertTrue(all(block.kind == "paragraph" for block in runs[0].blocks))
        self.assertTrue(all(block.kind == "item" for block in runs[1].blocks))


if __name__ == "__main__":
    unittest.main()
