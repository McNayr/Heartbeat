import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from hermes_bag.context_packet import build_startup_packet, packet_to_markdown
from hermes_bag.index import build_index, query_index


def make_workspace(root: Path) -> Path:
    workspace = root / "Heartbeat"
    projects = workspace / "projects"
    projects.mkdir(parents=True)
    (workspace / "MISSION_BOARD.md").write_text(
        "# Mission Board\n\n"
        "## Active\n\n"
        "- Hermes bag — Build faster context packets.\n"
        "- MNET — Stabilize production docs.\n",
        encoding="utf-8",
    )
    (workspace / "PROJECTS.md").write_text(
        "# Projects\n\n- [Hermes bag](projects/hermes-bag.md)\n",
        encoding="utf-8",
    )
    (workspace / "TOKEN_EFFICIENCY.md").write_text(
        "# Token Efficiency\n\nUse packet context policy.\n",
        encoding="utf-8",
    )
    (projects / "hermes-bag.md").write_text(
        "# Hermes bag Brief\n\n"
        "## Mission\n\nMake Hermes smarter and faster.\n\n"
        "## Current State\n\nStatus: active sandbox.\n\n"
        "## Resume From\n\n- `/tmp/hermes-bag/docs/TODO.md`\n\n"
        "## Next Moves\n\n1. Build context packet.\n2. Build local index.\n",
        encoding="utf-8",
    )
    return workspace


class ContextPacketTests(unittest.TestCase):
    def test_startup_packet_contains_active_project_and_file_pointers(self):
        with TemporaryDirectory() as tmp:
            workspace = make_workspace(Path(tmp))

            packet = build_startup_packet(workspace)

            self.assertEqual(packet["workspace"], str(workspace))
            self.assertTrue(any(project["name"] == "hermes-bag" for project in packet["projects"]))
            hermes = next(project for project in packet["projects"] if project["name"] == "hermes-bag")
            self.assertIn("Make Hermes smarter and faster", hermes["mission"])
            self.assertTrue(hermes["source_file"].endswith("projects/hermes-bag.md"))
            self.assertIn("MISSION_BOARD.md", packet["open_first"])

    def test_packet_skips_non_brief_files_and_follows_registry_order(self):
        with TemporaryDirectory() as tmp:
            workspace = make_workspace(Path(tmp))
            projects = workspace / "projects"
            (projects / "_backlog.md").write_text("# Unindexed Project Backlog\n", encoding="utf-8")
            (projects / "PROJECT_INDEX.md").write_text("# Project Index\n", encoding="utf-8")
            for i in range(14):
                (projects / f"proj-{i:02d}.md").write_text(f"# Proj {i} Brief\n", encoding="utf-8")
            (projects / "zeta.md").write_text("# Zeta Brief\n", encoding="utf-8")
            (workspace / "PROJECTS.md").write_text(
                "# Projects\n\n1. [Zeta](./projects/zeta.md)\n2. [Hermes bag](./projects/hermes-bag.md)\n",
                encoding="utf-8",
            )

            names = [p["name"] for p in build_startup_packet(workspace)["projects"]]

            self.assertNotIn("_backlog", names)
            self.assertNotIn("project_index", names)
            self.assertEqual(names[:2], ["zeta", "hermes-bag"])
            # 16 real briefs: none may be truncated away.
            self.assertEqual(len(names), 16)

    def test_packet_keeps_every_brief_past_thirty_projects(self):
        # The registry passed 30 briefs on 2026-11-19; a cap of 30 silently dropped the
        # last-ranked brief from the packet (the Heartbeat self-test and the Console's
        # portfolio both read this list).
        with TemporaryDirectory() as tmp:
            workspace = make_workspace(Path(tmp))
            projects = workspace / "projects"
            for i in range(44):
                (projects / f"proj-{i:02d}.md").write_text(f"# Proj {i} Brief\n", encoding="utf-8")

            names = [p["name"] for p in build_startup_packet(workspace)["projects"]]

            self.assertEqual(len(names), 45)
            self.assertIn("proj-43", names)

    def test_packet_reads_template_style_brief_headings(self):
        with TemporaryDirectory() as tmp:
            workspace = make_workspace(Path(tmp))
            (workspace / "projects" / "tmpl.md").write_text(
                "# Tmpl\n\n**Root:** `/x`\n**Mission:** Ship the template project.\n\n"
                "## Current State\n\n- builds pass\n\n"
                "## Best Resume Path\n\n1. `README.md`\n\n"
                "## Current Likely Next Moves\n\n- tag a release\n",
                encoding="utf-8",
            )

            tmpl = next(p for p in build_startup_packet(workspace)["projects"] if p["name"] == "tmpl")

            self.assertEqual(tmpl["mission"], "Ship the template project.")
            self.assertIn("builds pass", tmpl["current_state"])
            self.assertIn("README.md", tmpl["resume_from"])
            self.assertIn("tag a release", tmpl["next_moves"])

    def test_packet_markdown_clips_long_fields_but_json_keeps_them(self):
        with TemporaryDirectory() as tmp:
            workspace = make_workspace(Path(tmp))
            long_state = "word " * 400
            (workspace / "projects" / "long.md").write_text(
                f"# Long\n\n## Mission\n\nShort mission.\n\n## Current State\n\n{long_state}\n",
                encoding="utf-8",
            )

            packet = build_startup_packet(workspace)
            markdown = packet_to_markdown(packet)

            state_line = next(line for line in markdown.splitlines() if line.startswith("  - State:") and "word" in line)
            self.assertLess(len(state_line), 340)
            self.assertTrue(state_line.endswith("…"))
            long = next(p for p in packet["projects"] if p["name"] == "long")
            self.assertGreater(len(long["current_state"]), 400)

    def test_packet_markdown_is_compact_and_actionable(self):
        with TemporaryDirectory() as tmp:
            workspace = make_workspace(Path(tmp))

            markdown = packet_to_markdown(build_startup_packet(workspace))

            self.assertIn("# Hermes bag Context Packet", markdown)
            self.assertIn("hermes-bag", markdown)
            self.assertIn("Open first", markdown)
            self.assertLess(len(markdown.encode("utf-8")), 5000)

    def test_packet_prefers_current_summary_and_reports_read_ceiling(self):
        with TemporaryDirectory() as tmp:
            workspace = make_workspace(Path(tmp))
            brief = workspace / "projects" / "hermes-bag.md"
            brief.write_text(
                "# Hermes bag Brief\n\n"
                "## Mission\n\nMake Hermes smarter and faster.\n\n"
                "## Current Summary\n\n"
                "- State: compact summary wins.\n"
                "- Next: open the audit plan.\n\n"
                "## Current State\n\n"
                + "Old noisy history.\n" * 200,
                encoding="utf-8",
            )

            packet = build_startup_packet(workspace, project="Hermes bag", mode="CAUTION")
            hermes = packet["projects"][0]
            markdown = packet_to_markdown(packet)

            self.assertIn("compact summary wins", hermes["current_summary"])
            self.assertIn("compact summary wins", markdown)
            self.assertNotIn("Old noisy history", markdown)
            self.assertIn("- CAUTION — ", markdown.split("## Mode")[1])
            self.assertIn("Why these files", markdown)

    def test_index_query_finds_relevant_markdown_without_broad_reread(self):
        with TemporaryDirectory() as tmp:
            workspace = make_workspace(Path(tmp))

            index = build_index(workspace)
            results = query_index(index, "faster context")

            self.assertTrue(results)
            self.assertTrue(results[0]["path"].endswith("projects/hermes-bag.md"))
            self.assertGreater(results[0]["score"], 0)

    def test_index_query_can_filter_by_tier(self):
        with TemporaryDirectory() as tmp:
            workspace = make_workspace(Path(tmp))

            index = build_index(workspace)
            root_results = query_index(index, "packet", tier="root-policy")
            brief_results = query_index(index, "packet", tier="project-brief")

            self.assertTrue(root_results)
            self.assertTrue(all(row["tier"] == "root-policy" for row in root_results))
            self.assertTrue(brief_results)
            self.assertTrue(all(row["tier"] == "project-brief" for row in brief_results))


class PacketBudgetTests(unittest.TestCase):
    """Phase 3b: `packet --budget` estimates the startup read cost against the mode budget (M1/M3)."""

    def test_budget_estimates_open_first_tokens_from_bytes(self):
        with TemporaryDirectory() as tmp:
            workspace = make_workspace(Path(tmp))

            packet = build_startup_packet(workspace, budget=True)

            budget = packet["budget"]
            mission_board = next(row for row in budget["files"] if row["path"] == "MISSION_BOARD.md")
            expected_bytes = (workspace / "MISSION_BOARD.md").stat().st_size
            self.assertEqual(mission_board["bytes"], expected_bytes)
            self.assertEqual(mission_board["tokens"], -(-expected_bytes // 4))
            self.assertEqual(budget["mode"], "NORMAL")
            self.assertEqual(budget["limit"], 15000)
            self.assertGreater(budget["packet_tokens"], 0)
            self.assertEqual(
                budget["total_tokens"],
                budget["packet_tokens"] + sum(row["tokens"] for row in budget["files"]),
            )
            self.assertFalse(budget["over_budget"])

    def test_markdown_budget_section_warns_when_over_the_mode_limit(self):
        with TemporaryDirectory() as tmp:
            workspace = make_workspace(Path(tmp))
            (workspace / "MISSION_BOARD.md").write_text("# Mission Board\n\n" + ("- a long registry line\n" * 1000), encoding="utf-8")

            packet = build_startup_packet(workspace, mode="SAFE_HANDOFF", budget=True)
            markdown = packet_to_markdown(packet)

            self.assertTrue(packet["budget"]["over_budget"])
            self.assertEqual(packet["budget"]["limit"], 4000)
            self.assertIn("## Budget", markdown)
            self.assertIn("WARNING: over budget", markdown)
            self.assertIn("`MISSION_BOARD.md`", markdown.split("## Budget", 1)[1])

    def test_markdown_budget_section_reports_ok_when_within_limit(self):
        with TemporaryDirectory() as tmp:
            workspace = make_workspace(Path(tmp))

            markdown = packet_to_markdown(build_startup_packet(workspace, budget=True))

            self.assertIn("## Budget", markdown)
            self.assertIn("within budget", markdown)
            self.assertNotIn("WARNING", markdown)

    def test_cli_packet_budget_flag_emits_the_budget_section(self):
        from contextlib import redirect_stdout
        from io import StringIO

        from hermes_bag.cli import main

        with TemporaryDirectory() as tmp:
            workspace = make_workspace(Path(tmp))
            stdout = StringIO()
            with redirect_stdout(stdout):
                exit_code = main(["packet", "--workspace", str(workspace), "--budget", "--mode", "CONSERVE"])

            self.assertEqual(exit_code, 0)
            self.assertIn("## Budget", stdout.getvalue())
            self.assertIn("of 8000 for CONSERVE", stdout.getvalue())


class PacketReciteTests(unittest.TestCase):
    """Phase 3c: a focused packet ends with the selected lane's `## Recite` block and flags stale pointers."""

    def _lane_fixture(self, tmp: Path) -> tuple[Path, Path, Path]:
        from hermes_bag.checkpoint import Checkpoint, write_checkpoint

        target = tmp / "hermes-bag"
        (target / "docs").mkdir(parents=True)
        doc = target / "docs" / "TODO.md"
        doc.write_text("# TODO\n\n## Now\n\n- [ ] first open item\n", encoding="utf-8")
        lane_file = write_checkpoint(
            target,
            Checkpoint(active_task="Recite task", next_step="Recite next", next_files=[str(doc)], created_at="2026-11-06T23:00:00Z"),
            lane="hermes-bag",
        )
        return target, doc, lane_file

    def test_focused_packet_echoes_the_lane_recite_last_and_flags_newer_pointed_files(self):
        import os

        with TemporaryDirectory() as tmp:
            workspace = make_workspace(Path(tmp))
            target, doc, lane_file = self._lane_fixture(Path(tmp))
            os.utime(lane_file, (1_700_000_000, 1_700_000_000))
            os.utime(doc, (1_700_000_100, 1_700_000_100))

            packet = build_startup_packet(workspace, project="hermes-bag", checkpoints=target / "checkpoints")
            markdown = packet_to_markdown(packet)

            recite = packet["recite"]
            self.assertEqual(recite["lane"], "hermes-bag")
            self.assertEqual(recite["path"], str(lane_file))
            self.assertIn("- Task: Recite task", recite["text"])
            self.assertIn("first open item", recite["text"])
            self.assertEqual(recite["stale"], [str(doc)])
            headings = [line for line in markdown.splitlines() if line.startswith("## ")]
            self.assertEqual(headings[-1], "## Recite (lane `hermes-bag`)")
            tail = markdown.split("## Recite (lane `hermes-bag`)", 1)[1]
            self.assertIn(f"STALE: `{doc}` changed after this checkpoint", tail)
            self.assertIn("- Next: Recite next", tail)
            self.assertNotIn("## Recite\n", tail)

    def test_fresh_lane_has_no_stale_warning_and_portfolio_packets_have_no_recite(self):
        import os

        with TemporaryDirectory() as tmp:
            workspace = make_workspace(Path(tmp))
            target, doc, lane_file = self._lane_fixture(Path(tmp))
            os.utime(doc, (1_700_000_000, 1_700_000_000))
            os.utime(lane_file, (1_700_000_100, 1_700_000_100))

            focused = packet_to_markdown(build_startup_packet(workspace, project="hermes-bag", checkpoints=target / "checkpoints"))
            portfolio = build_startup_packet(workspace, checkpoints=target / "checkpoints")

            self.assertIn("## Recite (lane `hermes-bag`)", focused)
            self.assertNotIn("STALE:", focused)
            self.assertIsNone(portfolio["recite"])
            self.assertNotIn("## Recite", packet_to_markdown(portfolio))

    def test_focused_packet_without_a_lane_file_has_no_recite(self):
        with TemporaryDirectory() as tmp:
            workspace = make_workspace(Path(tmp))

            packet = build_startup_packet(workspace, project="hermes-bag", checkpoints=Path(tmp) / "nowhere")

            self.assertIsNone(packet["recite"])

    def test_cli_packet_checkpoints_and_lane_flags_select_the_recited_lane(self):
        from contextlib import redirect_stdout
        from io import StringIO

        from hermes_bag.cli import main

        with TemporaryDirectory() as tmp:
            workspace = make_workspace(Path(tmp))
            target, _doc, _lane_file = self._lane_fixture(Path(tmp))
            stdout = StringIO()
            with redirect_stdout(stdout):
                exit_code = main([
                    "packet", "--workspace", str(workspace), "--project", "hermes-bag",
                    "--checkpoints", str(target / "checkpoints"), "--lane", "Hermes bag",
                ])

            self.assertEqual(exit_code, 0)
            self.assertIn("## Recite (lane `hermes-bag`)", stdout.getvalue())
            self.assertIn("- Task: Recite task", stdout.getvalue())

    def test_focused_packet_lists_recent_lane_failures_just_before_recite(self):
        from hermes_bag.failures import record_failure

        with TemporaryDirectory() as tmp:
            workspace = make_workspace(Path(tmp))
            target, _doc, _lane_file = self._lane_fixture(Path(tmp))
            record_failure(target, "compaction timed out at 360 s", lane="hermes-bag", when="2026-11-06T20:00:00Z")
            record_failure(target, "console only", lane="heartbeat-console", when="2026-11-06T20:10:00Z")
            record_failure(target, "compaction timed out at 360 s", lane="hermes-bag", when="2026-11-06T21:00:00Z")

            packet = build_startup_packet(workspace, project="hermes-bag", checkpoints=target / "checkpoints")
            markdown = packet_to_markdown(packet)

            self.assertEqual([entry["message"] for entry in packet["failures"]], ["compaction timed out at 360 s"])
            self.assertEqual(packet["failures"][0]["count"], 2)
            headings = [line for line in markdown.splitlines() if line.startswith("## ")]
            self.assertEqual(headings[-2:], ["## Recent failures (lane `hermes-bag`)", "## Recite (lane `hermes-bag`)"])
            self.assertIn("- `2026-11-06T21:00:00Z` compaction timed out at 360 s (x2) — do not retry blind", markdown)
            self.assertNotIn("console only", markdown)

    def test_packets_without_a_ledger_have_no_failures_section(self):
        with TemporaryDirectory() as tmp:
            workspace = make_workspace(Path(tmp))
            target, _doc, _lane_file = self._lane_fixture(Path(tmp))

            focused = build_startup_packet(workspace, project="hermes-bag", checkpoints=target / "checkpoints")

            self.assertEqual(focused["failures"], [])
            self.assertNotIn("## Recent failures", packet_to_markdown(focused))


if __name__ == "__main__":
    unittest.main()


class StablePrefixTests(unittest.TestCase):
    """Phase 3h: volatile fields (mode, budget, failures, recite) render last so a prompt cache can reuse the prefix."""

    @staticmethod
    def _common_prefix(a: str, b: str) -> int:
        return next((i for i, (x, y) in enumerate(zip(a, b)) if x != y), min(len(a), len(b)))

    def test_mode_and_budget_changes_leave_the_prefix_byte_identical_up_to_the_mode_section(self):
        from hermes_bag.context_packet import VOLATILE_MARKER

        with TemporaryDirectory() as tmp:
            workspace = make_workspace(Path(tmp))
            caution = packet_to_markdown(build_startup_packet(workspace, project="Hermes bag", mode="CAUTION", budget=True))
            safe = packet_to_markdown(build_startup_packet(workspace, project="Hermes bag", mode="SAFE_HANDOFF", budget=True))

        self.assertEqual(VOLATILE_MARKER, "## Mode")
        self.assertNotEqual(caution, safe)
        self.assertEqual(caution.split(VOLATILE_MARKER)[0], safe.split(VOLATILE_MARKER)[0])
        self.assertGreater(caution.index(VOLATILE_MARKER), caution.index("## Operating notes"))
        self.assertLess(caution.index(VOLATILE_MARKER), caution.index("## Budget"))
        self.assertIn("- CAUTION — ", caution.split(VOLATILE_MARKER)[1])
        self.assertIn("- SAFE_HANDOFF — ", safe.split(VOLATILE_MARKER)[1])
        self.assertGreaterEqual(self._common_prefix(caution, safe), caution.index(VOLATILE_MARKER), "first difference must lie after the marker")

    def test_header_lines_carry_no_mode_timestamp_or_token_count(self):
        # The header names the workspace (resolved: a symlinked TMPDIR spells it differently),
        # and a "20" in its random temp name is not a leaked timestamp, so mask every spelling.
        # The pinned `ws20-` prefix turns a broken mask into a failure on every run instead of
        # the old 1-in-200 flake.
        with TemporaryDirectory(prefix="ws20-") as tmp:
            workspace = make_workspace(Path(tmp))
            markdown = packet_to_markdown(build_startup_packet(workspace, mode="CONSERVE", budget=True))
            spellings = sorted({str(workspace), str(workspace.resolve())}, key=len, reverse=True)

        head = "\n".join(markdown.splitlines()[:5])
        for spelling in spellings:
            head = head.replace(spelling, "<workspace>")
        self.assertEqual(markdown.splitlines()[0], "# Hermes bag Context Packet")
        for volatile in ("CONSERVE", "NORMAL", "CAUTION", "SAFE_HANDOFF", "tokens", "Read ceiling", "20"):
            self.assertNotIn(volatile, head, f"{volatile!r} leaked into the stable header")
