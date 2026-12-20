"""Phase 3e: `handoff` — a paste-ready brief from the lane checkpoint, ledger and open TODO."""
from __future__ import annotations

from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest

from hermes_bag.checkpoint import Checkpoint, write_checkpoint
from hermes_bag.cli import main
from hermes_bag.failures import record_failure
from hermes_bag.handoff import HANDOFF_MAX_BYTES, build_handoff, latest_session_id, session_search_anchors


def make_lane(tmp: Path, *, huge: bool = False) -> Path:
    target = tmp / "hermes-bag"
    (target / "docs").mkdir(parents=True)
    (target / "docs" / "TODO.md").write_text("# TODO\n\n## Now\n\n- [ ] 3e handoff\n- [ ] 3f compact block\n", encoding="utf-8")
    pad = " " + ("y" * 400) if huge else ""
    write_checkpoint(
        target,
        Checkpoint(
            active_task="Improvement Plan 2026-11 — Phase 3e handoff" + pad,
            completed=[f"3a index --manifest shipped `hermes_bag/manifest.py`{pad}", "3j committed `f5587aa`"] + ([f"item {n}{pad}" for n in range(40)] if huge else []),
            modified_files=["$HEARTBEAT_HOME/hermes-bag/hermes_bag/manifest.py", "$HEARTBEAT_HOME/hermes-bag/docs/TODO.md"],
            verification=["python -m unittest discover -s tests -q -> Ran 112 tests, OK"],
            blockers=["commit needs operator approval"],
            next_files=["$HEARTBEAT_HOME/hermes-bag/docs/SESSION_SAVE.md"],
            next_step="Phase 3e handoff: build_handoff + CLI, TDD" + pad,
            created_at="2026-11-06T23:00:00Z",
        ),
        lane="hermes-bag",
    )
    record_failure(target, "compaction timed out at 360 s", lane="hermes-bag", when="2026-11-06T22:00:00Z")
    record_failure(target, "console only", lane="heartbeat-console", when="2026-11-06T22:30:00Z")
    return target


class HandoffTests(unittest.TestCase):
    def test_new_session_handoff_has_every_section_and_session_search_anchors(self):
        with TemporaryDirectory() as tmp:
            target = make_lane(Path(tmp))

            text = build_handoff(target, "hermes-bag", audience="new", session_id="local-abc123")

        for heading in ("# Handoff: lane `hermes-bag`", "## Goal", "## Done", "## Files", "## Next step", "## Verified", "## Do not", "## Recent failures", "## Open TODO", "## Recover context"):
            self.assertIn(heading, text)
        self.assertIn("Improvement Plan 2026-11 — Phase 3e handoff", text)
        self.assertIn("- 3j committed `f5587aa`", text)
        self.assertIn("Open first: `$HEARTBEAT_HOME/hermes-bag/docs/SESSION_SAVE.md`", text)
        self.assertIn("compaction timed out at 360 s", text)
        self.assertNotIn("console only", text)
        self.assertIn("- [ ] 3e handoff", text)
        self.assertIn("session_search(query='f5587aa', session_id='local-abc123')", text)
        self.assertIn("session_search(query='hermes_bag/manifest.py', session_id='local-abc123')", text)
        self.assertIn("do not retry anything under Recent failures blind", text)
        self.assertIn("commit needs operator approval", text)

    def test_subagent_and_codex_audiences_drop_hermes_specific_lines(self):
        with TemporaryDirectory() as tmp:
            target = make_lane(Path(tmp))

            subagent = build_handoff(target, "hermes-bag", audience="subagent", session_id="local-abc123")
            codex = build_handoff(target, "hermes-bag", audience="codex", session_id="local-abc123")

        self.assertIn("## Report back", subagent)
        self.assertIn("what you did, what you verified, what you could not verify", subagent)
        self.assertNotIn("session_search", subagent)
        self.assertNotIn("session_search", codex)
        self.assertNotIn("## Recover context", codex)
        self.assertIn("## Do not", codex)
        self.assertIn("Treat the files above as the source of truth", codex)

    def test_handoff_is_capped_even_for_bloated_checkpoints(self):
        with TemporaryDirectory() as tmp:
            target = make_lane(Path(tmp), huge=True)

            text = build_handoff(target, "hermes-bag", audience="new", session_id="s")

        self.assertEqual(HANDOFF_MAX_BYTES, 10000)
        self.assertLessEqual(len(text.encode("utf-8")), HANDOFF_MAX_BYTES)
        self.assertIn("(+", text)

    def test_anchors_prefer_commit_hashes_and_paths_and_are_deduplicated(self):
        text = "Done `f5587aa` and `1582951`; touched `hermes_bag/manifest.py` and `hermes_bag/manifest.py` again; Phase 3e; `README.md`"

        anchors = session_search_anchors(text, limit=3)

        self.assertEqual(anchors, ["f5587aa", "1582951", "hermes_bag/manifest.py"])

    def test_latest_session_id_picks_the_newest_local_session_in_the_repo(self):
        with TemporaryDirectory() as tmp:
            home = Path(tmp) / "hermes"
            home.mkdir()
            db = sqlite3.connect(home / "state.db")
            db.execute("CREATE TABLE sessions (id TEXT PRIMARY KEY, source TEXT NOT NULL, started_at REAL NOT NULL, cwd TEXT, git_repo_root TEXT, title TEXT)")
            db.executemany(
                "INSERT INTO sessions VALUES (?, ?, ?, ?, ?, ?)",
                [
                    ("local-old", "local", 100.0, "/repo/hermes-bag", None, None),
                    ("sub-new", "subagent", 300.0, "/repo/hermes-bag", None, "Subagent"),
                    ("local-other", "local", 250.0, "/repo/other", "/repo/other", None),
                    ("local-new", "local", 200.0, None, "/repo/hermes-bag", None),
                ],
            )
            db.commit()
            db.close()

            picked = latest_session_id(home, "/repo/hermes-bag")
            fallback = latest_session_id(home, "/repo/nowhere")
            missing = latest_session_id(Path(tmp) / "nohome", "/repo/hermes-bag")

        self.assertEqual(picked, "local-new")
        self.assertEqual(fallback, "local-other")
        self.assertIsNone(missing)

    def test_cli_handoff_prints_brief_and_fails_cleanly_without_a_lane(self):
        with TemporaryDirectory() as tmp:
            target = make_lane(Path(tmp))
            stdout = StringIO()
            with redirect_stdout(stdout):
                ok = main(["handoff", "--target", str(target), "--lane", "hermes-bag", "--for", "new", "--session-id", "local-x"])
                missing = main(["handoff", "--target", str(target), "--lane", "nope", "--session-id", "local-x"])

            self.assertEqual(ok, 0)
            self.assertIn("# Handoff: lane `hermes-bag`", stdout.getvalue())
            self.assertIn("session_id='local-x'", stdout.getvalue())
            self.assertEqual(missing, 1)
            self.assertIn("no checkpoint for lane `nope`", stdout.getvalue())


class CompactBlockTests(unittest.TestCase):
    """Phase 3f: a generated compaction contract — what any summarizer must preserve for this lane."""

    def test_markdown_block_names_the_invariants_and_the_regeneration_command(self):
        from hermes_bag.handoff import COMPACT_MARKDOWN_MAX_BYTES, build_compact_block

        with TemporaryDirectory() as tmp:
            target = make_lane(Path(tmp), huge=True)

            block = build_compact_block(target, "hermes-bag", fmt="markdown")

        self.assertTrue(block.startswith("## Compaction contract (lane `hermes-bag`)"))
        for needle in (
            "Always preserve verbatim",
            "active task:",
            "exact next step:",
            "modified files:",
            "`$HEARTBEAT_HOME/hermes-bag/hermes_bag/manifest.py`",
            "last verification:",
            "Ran 112 tests, OK",
            "blockers:",
            "commit needs operator approval",
            "checkpoint: `",
            "checkpoints/hermes-bag.md`",
            "handoff --target",
            "--lane hermes-bag --for new",
            "Drop first:",
        ):
            self.assertIn(needle, block)
        self.assertEqual(COMPACT_MARKDOWN_MAX_BYTES, 1500)
        self.assertLessEqual(len(block.encode("utf-8")), COMPACT_MARKDOWN_MAX_BYTES)

    def test_focus_format_is_one_paragraph_under_the_cap(self):
        from hermes_bag.handoff import COMPACT_FOCUS_MAX_BYTES, build_compact_block

        with TemporaryDirectory() as tmp:
            target = make_lane(Path(tmp), huge=True)

            focus = build_compact_block(target, "hermes-bag", fmt="focus")

        self.assertEqual(COMPACT_FOCUS_MAX_BYTES, 700)
        self.assertNotIn("\n", focus.strip())
        self.assertLessEqual(len(focus.encode("utf-8")), COMPACT_FOCUS_MAX_BYTES)
        self.assertIn("lane hermes-bag", focus)
        self.assertIn("checkpoints/hermes-bag.md", focus)
        self.assertIn("preserve", focus)
        self.assertIn("handoff --target", focus)

    def test_cli_compact_block_prints_and_fails_cleanly(self):
        with TemporaryDirectory() as tmp:
            target = make_lane(Path(tmp))
            stdout = StringIO()
            with redirect_stdout(stdout):
                ok = main(["compact-block", "--target", str(target), "--lane", "hermes-bag", "--format", "focus"])
                missing = main(["compact-block", "--target", str(target), "--lane", "nope"])

            self.assertEqual(ok, 0)
            self.assertIn("lane hermes-bag", stdout.getvalue())
            self.assertEqual(missing, 1)
            self.assertIn("no checkpoint for lane `nope`", stdout.getvalue())


if __name__ == "__main__":
    unittest.main()
