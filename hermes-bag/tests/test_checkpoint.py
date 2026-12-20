import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory

from hermes_bag.checkpoint import (
    Checkpoint,
    DEFAULT_LANES_DIR,
    list_lanes,
    render_checkpoint,
    slugify_lane,
    write_checkpoint,
)
from hermes_bag.cli import main


class CheckpointTests(unittest.TestCase):
    def test_render_checkpoint_is_compact_and_contains_required_sections(self):
        checkpoint = Checkpoint(
            active_task="Build durable checkpoint writer",
            completed=["Mapped context engine contract", "Activated packet CLI"],
            modified_files=["hermes_bag/checkpoint.py", "docs/ACTIVATION.md"],
            verification=["python -m unittest tests/test_context_packet.py -v"],
            blockers=["custom context.engine not activated yet"],
            next_files=["$HEARTBEAT_HOME/hermes-bag/docs/TODO.md"],
            next_step="Implement compression log analyzer",
        )

        markdown = render_checkpoint(checkpoint)

        self.assertIn("# Session Context Checkpoint", markdown)
        self.assertIn("## Active Task", markdown)
        self.assertIn("Build durable checkpoint writer", markdown)
        self.assertIn("## Modified Files", markdown)
        self.assertIn("## Next Files To Open", markdown)
        self.assertLess(len(markdown.encode("utf-8")), 3000)

    def test_write_checkpoint_defaults_to_target_file_and_overwrites(self):
        with TemporaryDirectory() as tmp:
            target = Path(tmp)
            checkpoint = Checkpoint(
                active_task="First task",
                completed=["one"],
                modified_files=[],
                verification=[],
                blockers=[],
                next_files=[],
                next_step="Next",
            )

            out = write_checkpoint(target, checkpoint)
            first = out.read_text(encoding="utf-8")
            second_checkpoint = Checkpoint(active_task="Second task", next_step="Continue")
            out2 = write_checkpoint(target, second_checkpoint)
            second = out2.read_text(encoding="utf-8")

            self.assertEqual(out, target / "SESSION_CONTEXT_CHECKPOINT.md")
            self.assertEqual(out2, out)
            self.assertIn("First task", first)
            self.assertNotIn("First task", second)
            self.assertIn("Second task", second)

    def test_checkpoint_can_be_created_from_cli_json_shape(self):
        data = {
            "active_task": "CLI task",
            "completed": ["packet"],
            "modified_files": ["file.py"],
            "verification": ["tests pass"],
            "blockers": [],
            "next_files": ["TODO.md"],
            "next_step": "ship it",
        }

        checkpoint = Checkpoint.from_mapping(data)
        markdown = render_checkpoint(checkpoint)

        self.assertIn("CLI task", markdown)
        self.assertIn("packet", markdown)
        self.assertIn("ship it", markdown)


class LaneCheckpointTests(unittest.TestCase):
    """Phase 3j: concurrent lanes keep separate handoffs; the shared file becomes an index."""

    def test_slugify_lane_normalizes_names_and_rejects_empty(self):
        self.assertEqual(slugify_lane("Heartbeat Console"), "heartbeat-console")
        self.assertEqual(slugify_lane("  hermes_bag / phase 3 "), "hermes-bag-phase-3")
        with self.assertRaises(ValueError):
            slugify_lane("!!!")

    def test_lane_checkpoints_never_overwrite_each_other_and_index_is_newest_first(self):
        with TemporaryDirectory() as tmp:
            target = Path(tmp)
            first = Checkpoint(active_task="Hermes bag Phase 3j", next_step="Write the index", created_at="2026-11-06T23:00:00Z")
            second = Checkpoint(active_task="Cove paperwork intake", next_step="Run intake.py", created_at="2026-11-06T23:30:00Z")

            first_out = write_checkpoint(target, first, lane="hermes-bag")
            second_out = write_checkpoint(target, second, lane="Cove")
            index = (target / "SESSION_CONTEXT_CHECKPOINT.md").read_text(encoding="utf-8")
            lanes = list_lanes(target)

            self.assertEqual(first_out, target / DEFAULT_LANES_DIR / "hermes-bag.md")
            self.assertEqual(second_out, target / DEFAULT_LANES_DIR / "cove.md")
            self.assertIn("Hermes bag Phase 3j", first_out.read_text(encoding="utf-8"))
            self.assertIn("Lane: `hermes-bag`", first_out.read_text(encoding="utf-8"))
            self.assertEqual([lane.lane for lane in lanes], ["cove", "hermes-bag"])
            self.assertLess(index.index("cove"), index.index("hermes-bag"))
            self.assertIn("Cove paperwork intake", index)
            self.assertIn("Write the index", index)
            self.assertIn("checkpoints/hermes-bag.md", index)
            self.assertNotIn("## Modified Files", index)
            self.assertNotIn("Created: `", index.splitlines()[0])

    def test_lane_less_write_goes_to_default_lane_once_lanes_exist(self):
        with TemporaryDirectory() as tmp:
            target = Path(tmp)
            write_checkpoint(target, Checkpoint(active_task="Named lane", next_step="keep", created_at="2026-11-06T23:00:00Z"), lane="hermes-bag")

            out = write_checkpoint(target, Checkpoint(active_task="Legacy caller", next_step="whatever", created_at="2026-11-06T23:30:00Z"))
            index = (target / "SESSION_CONTEXT_CHECKPOINT.md").read_text(encoding="utf-8")

            self.assertEqual(out, target / DEFAULT_LANES_DIR / "default.md")
            self.assertIn("Named lane", (target / DEFAULT_LANES_DIR / "hermes-bag.md").read_text(encoding="utf-8"))
            self.assertIn("`default`", index)
            self.assertIn("`hermes-bag`", index)
            self.assertNotIn("## Modified Files", index)

    def test_cli_lane_flag_prints_lane_file_and_index(self):
        with TemporaryDirectory() as tmp:
            out = StringIO()
            with redirect_stdout(out):
                exit_code = main([
                    "checkpoint", "--target", tmp, "--lane", "Hermes bag",
                    "--active-task", "CLI lane task", "--next-step", "CLI next",
                ])

            text = out.getvalue()
            self.assertEqual(exit_code, 0)
            self.assertIn(str(Path(tmp).resolve() / DEFAULT_LANES_DIR / "hermes-bag.md"), text)
            self.assertIn("SESSION_CONTEXT_CHECKPOINT.md", text)
            self.assertIn("CLI lane task", (Path(tmp) / DEFAULT_LANES_DIR / "hermes-bag.md").read_text(encoding="utf-8"))


TODO_FIXTURE = (
    "# TODO\n\nLast updated: now\n\n## Now: plan\n\n"
    "- [x] done thing\n"
    + "".join(f"- [ ] open item {n} " + ("x" * 300) + "\n" for n in range(1, 13))
    + "  - [ ] nested open item\n"
    "\n## Done\n\n- [ ] not in the Now section\n"
)


class ReciteTests(unittest.TestCase):
    """Phase 3c: a `## Recite` block (task, next step, <= 10 open TODO lines) is the LAST thing in a lane checkpoint."""

    def test_lane_checkpoint_ends_with_a_recite_block_built_from_the_targets_open_todo(self):
        from hermes_bag.checkpoint import RECITE_MAX_TODO, open_todo_lines

        with TemporaryDirectory() as tmp:
            target = Path(tmp)
            (target / "docs").mkdir()
            (target / "docs" / "TODO.md").write_text(TODO_FIXTURE, encoding="utf-8")

            todo = open_todo_lines(target)
            out = write_checkpoint(target, Checkpoint(active_task="Ship recite", next_step="Echo it in the packet"), lane="hermes-bag")
            text = out.read_text(encoding="utf-8")

        self.assertEqual(RECITE_MAX_TODO, 10)
        self.assertEqual(len(todo), 10)
        self.assertTrue(todo[0].startswith("open item 1 "))
        self.assertLess(max(len(line) for line in todo), 160)
        headings = [line for line in text.splitlines() if line.startswith("## ")]
        self.assertEqual(headings[-1], "## Recite")
        recite = text.split("## Recite", 1)[1]
        self.assertIn("- Task: Ship recite", recite)
        self.assertIn("- Next: Echo it in the packet", recite)
        self.assertIn("- Open TODO (10 shown of 13):", recite)
        self.assertEqual(recite.count("  - open item"), 10)
        self.assertNotIn("done thing", recite)
        self.assertNotIn("not in the Now section", recite)

    def test_recite_without_a_todo_file_still_states_task_and_next(self):
        with TemporaryDirectory() as tmp:
            out = write_checkpoint(Path(tmp), Checkpoint(active_task="Solo", next_step="Go"), lane="solo")
            recite = out.read_text(encoding="utf-8").split("## Recite", 1)[1]

        self.assertIn("- Task: Solo", recite)
        self.assertIn("- Next: Go", recite)
        self.assertNotIn("Open TODO", recite)


if __name__ == "__main__":
    unittest.main()
