"""Phase 3i: `prime` — one startup command replacing the four-step ritual."""
from __future__ import annotations

from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
import re
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_context_packet import make_workspace  # noqa: E402
from test_handoff import make_lane  # noqa: E402

from hermes_bag.cli import main  # noqa: E402
from hermes_bag.prime import PRIME_MAX_BYTES, build_prime  # noqa: E402


def make_both(tmp: Path) -> tuple[Path, Path]:
    workspace = make_workspace(tmp)  # -> tmp/Heartbeat with MISSION_BOARD, PROJECTS, projects/hermes-bag.md
    target = make_lane(tmp)
    return workspace, target


class PrimeTests(unittest.TestCase):
    def test_prime_composes_identity_task_open_first_then_the_volatile_tail_in_band_order(self):
        with TemporaryDirectory() as tmp:
            workspace, target = make_both(Path(tmp))

            text = build_prime(workspace, "Hermes bag", target=target, lane="hermes-bag", mode="CAUTION")

        self.assertTrue(text.startswith("# Prime: Hermes bag\n"))
        order = ["Workspace: `", "Lane: `hermes-bag`", "## Task", "## Next step", "## Open first", "## Mode", "- CAUTION — ", "## Recent failures", "## Recite"]
        positions = [text.index(marker) for marker in order]
        self.assertEqual(positions, sorted(positions), f"bands out of order: {order}")
        self.assertIn("Phase 3e handoff: build_handoff + CLI, TDD", text)  # next step from the checkpoint
        self.assertIn("projects/hermes-bag.md", text)  # open-first from the packet
        self.assertIn("compaction timed out at 360 s", text)  # lane failure
        self.assertNotIn("console only", text)  # other lane's failure filtered
        self.assertIn("Max parallel agents: unlimited (anthropic); codex 3, antigravity 3", text)

    def test_prefix_above_the_mode_marker_is_stable_across_modes(self):
        with TemporaryDirectory() as tmp:
            workspace, target = make_both(Path(tmp))
            caution = build_prime(workspace, "Hermes bag", target=target, lane="hermes-bag", mode="CAUTION")
            safe = build_prime(workspace, "Hermes bag", target=target, lane="hermes-bag", mode="SAFE_HANDOFF")

        self.assertNotEqual(caution, safe)
        self.assertEqual(caution.split("## Mode")[0], safe.split("## Mode")[0])
        head = "\n".join(caution.splitlines()[:4])
        for volatile in ("CAUTION", "tokens", "2026-"):
            self.assertNotIn(volatile, head)

    def test_missing_checkpoint_degrades_to_a_pointer_not_an_error(self):
        with TemporaryDirectory() as tmp:
            workspace, target = make_both(Path(tmp))

            text = build_prime(workspace, "Hermes bag", target=target, lane="nope", mode="NORMAL")

        self.assertIn("no checkpoint for lane `nope`", text)
        self.assertIn("checkpoint --target", text)
        self.assertIn("## Open first", text)

    def test_output_is_hard_capped_and_says_so(self):
        with TemporaryDirectory() as tmp:
            workspace = make_workspace(Path(tmp))
            target = make_lane(Path(tmp), huge=True)

            text = build_prime(workspace, "Hermes bag", target=target, lane="hermes-bag", mode="NORMAL", max_bytes=1500)
            full = build_prime(workspace, "Hermes bag", target=target, lane="hermes-bag", mode="NORMAL")

        self.assertEqual(PRIME_MAX_BYTES, 6000)
        self.assertLessEqual(len(text.encode("utf-8")), 1500)
        self.assertIn("truncated", text)
        self.assertIn("handoff --target", text)
        self.assertLessEqual(len(full.encode("utf-8")), PRIME_MAX_BYTES)

    def test_cap_trims_open_todo_items_and_brief_summary_before_cutting_blind(self):
        with TemporaryDirectory() as tmp:
            workspace = make_workspace(Path(tmp))
            target = make_lane(Path(tmp))
            todo = target / "docs" / "TODO.md"
            items = "".join(f"- [ ] open item {n} " + ("z" * 110) + "\n" for n in range(12))
            todo.write_text("# TODO\n\n## Now\n\n" + items, encoding="utf-8")
            from hermes_bag.checkpoint import Checkpoint, write_checkpoint

            write_checkpoint(  # Recite is rendered at checkpoint time, so re-write it after the TODO grew
                target,
                Checkpoint(active_task="task " + "t" * 200, next_step="next " + "n" * 300, completed=[], modified_files=[], verification=[], blockers=[], next_files=[], created_at="2026-11-07T00:00:00Z"),
                lane="hermes-bag",
            )
            full = build_prime(workspace, "Hermes bag", target=target, lane="hermes-bag", mode="NORMAL")
            capped = build_prime(workspace, "Hermes bag", target=target, lane="hermes-bag", mode="NORMAL", max_bytes=2600)

        self.assertGreater(len(full.encode("utf-8")), 2600)
        self.assertLessEqual(len(capped.encode("utf-8")), 2600)
        self.assertNotIn("truncated", capped, "smart trimming must avoid the blind cut")
        recite = capped.split("## Recite")[1]
        self.assertIn("- Task:", recite)
        self.assertIn("- Next:", recite)
        shown = int(re.search(r"- Open TODO \((\d+) shown of 12\)", recite).group(1))
        self.assertTrue(3 <= shown < 12, f"trim only as much as needed, got {shown}")
        self.assertIn("- Next:", capped.split("## Brief")[1].split("## Mode")[0])

    def test_second_tier_drops_the_brief_summary_before_any_blind_cut(self):
        from hermes_bag.prime import _fit

        text = (
            "# Prime: x\n\n## Brief: x (`b.md`)\n- Summary: " + "s" * 300 + "\n- Next: keep me\n\n## Recite\n- Task: t\n"
            "- Open TODO (3 shown of 3):\n  - a\n  - b\n  - c\n"
        )
        cap = len(text.encode("utf-8")) - 100

        fitted = _fit(text, cap, "/repo", "x")

        self.assertLessEqual(len(fitted.encode("utf-8")), cap)
        self.assertNotIn("- Summary:", fitted)
        self.assertIn("- Next: keep me", fitted)
        self.assertIn("- Open TODO (3 shown of 3)", fitted, "the minimum 3 TODO items survive")
        self.assertNotIn("truncated", fitted)

    def test_cli_prime_prints_and_exits_zero_with_an_explicit_mode(self):
        with TemporaryDirectory() as tmp:
            workspace, target = make_both(Path(tmp))
            stdout = StringIO()
            with redirect_stdout(stdout):
                code = main(["prime", "--workspace", str(workspace), "--project", "Hermes bag", "--target", str(target), "--lane", "hermes-bag", "--mode", "CONSERVE"])

            self.assertEqual(code, 0)
            self.assertIn("# Prime: Hermes bag", stdout.getvalue())
            self.assertIn("- CONSERVE — ", stdout.getvalue())

    def test_explicit_mode_agent_caps_follow_the_runtime_policy(self):
        # Operator decision 2026-11-09: Claude uncapped, Codex/Antigravity 3 each; conserve 1 and safe-handoff 0 for all.
        cases = [
            ("NORMAL", "anthropic", "- Max parallel agents: unlimited (anthropic); codex 3, antigravity 3; mode given explicitly"),
            ("CAUTION", "anthropic", "- Max parallel agents: unlimited (anthropic); codex 3, antigravity 3; mode given explicitly"),
            ("NORMAL", "codex", "- Max parallel agents: 3 (codex); anthropic unlimited, antigravity 3; mode given explicitly"),
            ("CONSERVE", "anthropic", "- Max parallel agents: 1 (anthropic); codex 1, antigravity 1; mode given explicitly"),
            ("SAFE_HANDOFF", "anthropic", "- Max parallel agents: 0 (anthropic); codex 0, antigravity 0; mode given explicitly"),
        ]
        with TemporaryDirectory() as tmp:
            workspace, target = make_both(Path(tmp))
            for mode, runtime, expected in cases:
                text = build_prime(workspace, "Hermes bag", target=target, lane="hermes-bag", mode=mode, primary_runtime=runtime)

                self.assertIn(expected, text, f"{mode}/{runtime}")

    def test_cli_prime_passes_the_primary_runtime_to_the_agent_caps(self):
        with TemporaryDirectory() as tmp:
            workspace, target = make_both(Path(tmp))
            stdout = StringIO()
            with redirect_stdout(stdout):
                code = main(["prime", "--workspace", str(workspace), "--project", "Hermes bag", "--target", str(target), "--lane", "hermes-bag", "--mode", "NORMAL", "--primary-runtime", "codex"])

            self.assertEqual(code, 0)
            self.assertIn("- Max parallel agents: 3 (codex); anthropic unlimited, antigravity 3", stdout.getvalue())


if __name__ == "__main__":
    unittest.main()
