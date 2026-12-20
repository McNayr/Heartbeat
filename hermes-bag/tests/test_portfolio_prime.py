"""Startup-speed lane: portfolio `prime` (no --project) and `packet --compact`.

One call orients the whole Heartbeat portfolio: the top-ranked projects plus
every project with a recent lane checkpoint, one line each, then the other
lanes, the remaining project names, and the volatile `## Mode` tail.
"""
from __future__ import annotations

from contextlib import redirect_stdout
from datetime import datetime, timezone
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
import re
import unittest

from hermes_bag.checkpoint import Checkpoint, write_checkpoint
from hermes_bag.cli import main
from hermes_bag.context_packet import build_startup_packet, packet_to_compact_markdown, portfolio_lanes
from hermes_bag.prime import build_portfolio_prime

NOW = datetime(2026, 11, 9, 15, 0, tzinfo=timezone.utc)

PROJECTS_MD = """# Projects

Mission/state summaries: [MISSION_BOARD.md](./MISSION_BOARD.md).

## Priority Order

1. [Relay](./projects/relay.md)
2. [Watch Together](./projects/watch-together.md)
3. [Roku TVs](./projects/roku-tvs.md)
4. [Cove](./projects/cove.md)
5. [Heartbeat Console](./projects/hc.md)
6. [Side Gigs](./projects/side-gigs.md)
7. [Brave](./projects/brave.md)
8. [Hermes bag](./projects/hermes-bag.md)
9. [SRV07](./projects/SRV07.md)
10. [Cloudlab](./projects/cloudlab.md)

Active, not yet ranked (ask the operator where it belongs):

- [ScreenGUI](./projects/screen-gui.md)

Paused (excluded from resume suggestions unless asked):

- [RunDesk Tablet Access](./projects/rundesk.md)

## Registry

### Relay

- Resume from: [`projects/relay.md`](./projects/relay.md)
"""

# file -> (title, Current State body, Next Moves body)
BRIEFS = {
    "relay.md": ("Relay", "- 2026-11-09 07:54 EST: in use; backup taken.", "- After the restart: relay status shows healthy.\n- Share the machine later."),
    "watch-together.md": (
        "Watch Together",
        "- Created 2026-11-08. The handoff pack is under `docs/`, with decisions (sibling of Roku TVs, which owns the household TVs and the Chromecast; each household plays from its own account).",
        "- Phase 0 on Household A's TV once Wireless debugging is on (the laptop is already paired; a watcher connects automatically): a passive read of Netflix's media session.\n- Phase 3: Android TV app.",
    ),
    "roku-tvs.md": ("Roku TVs", "- 2026-11-09: saved before the restart.\n  - Power on is `Last used input`.", "- Reach the Roku from SRV07.\n- CEC end to end."),
    "cove.md": ("Cove", "Standup day; vault unchanged.", "Read the standup note,\nthen file decisions.\n\n- Operator errands this week."),
    "hc.md": ("Heartbeat Console Brief", "- Console v1 complete.", "- Start the orchestrator."),
    "side-gigs.md": (
        "Side Gigs",
        "- Last reviewed: `2026-11-04`\n- **2026-11-04 07:54 EST:** Discovery pass 1 complete; two candidates validate-now.\n  - Ledger has 28 rows.",
        "1. Blender smallest test, no spend.\n2. Get operator answers.",
    ),
    "brave.md": ("Brave", "- Win+F binding loaded.", "Verify Win+F and F11 in Brave."),
    "hermes-bag.md": ("Hermes bag Brief", "- Phase 3 done.", "1. Phase-4 gate."),
    "SRV07.md": ("SRV07", "- Omarchy update fixed.", "Sleep decisions first."),
    "cloudlab.md": ("Cloudlab", "- Cluster is operational.", "Keep the current pattern."),
    "screen-gui.md": ("ScreenGUI Brief", "Source cloned.", "- Run the live USB check."),
    "rundesk.md": ("RunDesk Tablet Access", "- Paused by the user.", "Project paused by the user."),
}

LONG_NEXT = "Ask the operator for the Phase-4 gate (M4 option A/B/C in docs/TODO.md, recommendation A) and the M1 redefinition in docs/SUCCESS_METRICS.md; no Phase-4 code before that. Separately, fix the heartbeat skill line about the band order."

# slug -> (Created stamp, Active Task, Next Step)
LANES = {
    "relay": ("2026-11-09T13:00:00Z", "Relay live and in use.", "After the restart: `scripts/relay.sh status` must show healthy."),
    "heartbeat-console": ("2026-11-08T12:55:28Z", "Console v1 complete.", "Start the orchestrator gateway."),
    "hermes-bag": ("2026-11-09T14:16:08Z", "Agent caps shipped.", LONG_NEXT),
    "srv07": ("2026-11-03T15:00:00Z", "Omarchy update fixed.", "Get the operator's sleep decisions, then apply them."),  # 6 days before NOW
    "cloudlab": ("2026-11-01T15:00:00Z", "Old Cloudlab work.", "Cloudlab old lane next."),  # 8 days before NOW
    "startup-speed": ("2026-11-09T13:50:04Z", "Heartbeat startup speed.", "On go: build the portfolio prime."),
    "default": ("2026-11-09T12:55:28Z", "Superseded 2026-11-09: this lane continues as heartbeat-console.", "Use prime --project 'Heartbeat Console'."),
    "old-orphan": ("2026-10-01T08:00:00Z", "Old work.", "Old orphan next."),
}


def make_portfolio(tmp: Path, *, lanes: dict[str, tuple[str, str, str]] | None = None) -> tuple[Path, Path]:
    workspace = tmp / "Heartbeat"
    (workspace / "projects").mkdir(parents=True)
    (workspace / "MISSION_BOARD.md").write_text("# Mission Board\n", encoding="utf-8")
    (workspace / "PROJECTS.md").write_text(PROJECTS_MD, encoding="utf-8")
    for filename, (title, state, nxt) in BRIEFS.items():
        (workspace / "projects" / filename).write_text(
            f"# {title}\n\n## Mission\n\nMission of {title}.\n\n## Current State\n\n{state}\n\n## Next Moves\n\n{nxt}\n",
            encoding="utf-8",
        )
    target = tmp / "hermes-bag"
    target.mkdir()
    for slug, (created, task, nxt) in (LANES if lanes is None else lanes).items():
        write_checkpoint(target, Checkpoint(active_task=task, next_step=nxt, created_at=created), lane=slug)
    return workspace, target


def run_cli(argv: list[str]) -> tuple[int, str]:
    stdout = StringIO()
    with redirect_stdout(stdout):
        code = main(argv)
    return code, stdout.getvalue()


def section_lines(text: str, heading: str) -> list[str]:
    """Lines of a `## heading` block, up to the next blank line."""
    return text.split(f"\n{heading}\n", 1)[1].split("\n\n", 1)[0].splitlines()


def heads(lines: list[str]) -> list[str]:
    """`N. Name` part of each Active line."""
    return [re.split(r" \[| — ", line)[0] for line in lines]


class PortfolioPrimeTests(unittest.TestCase):
    def test_active_holds_the_top_six_plus_projects_with_a_lane_from_the_last_seven_days_in_priority_order(self):
        with TemporaryDirectory() as tmp:
            workspace, target = make_portfolio(Path(tmp))

            text = build_portfolio_prime(workspace, target=target, mode="NORMAL", now=NOW)

        # 8. Hermes bag and 9. SRV07 (lane 6 days old) ride in on their lanes; 10. Cloudlab's lane is 8 days old.
        self.assertEqual(
            heads(section_lines(text, "## Active")),
            ["1. Relay", "2. Watch Together", "3. Roku TVs", "4. Cove", "5. Heartbeat Console", "6. Side Gigs", "8. Hermes bag", "9. SRV07"],
        )

    def test_also_registered_names_every_other_project_in_projects_md_order_paused_included(self):
        with TemporaryDirectory() as tmp:
            workspace, target = make_portfolio(Path(tmp))

            text = build_portfolio_prime(workspace, target=target, mode="NORMAL", now=NOW)

        self.assertIn("\n\nAlso registered (4): Brave, Cloudlab, ScreenGUI, RunDesk Tablet Access\n", text)
        self.assertLess(text.index("## Active"), text.index("Also registered"))
        self.assertLess(text.index("Also registered"), text.index("## Mode"))

    def test_without_a_target_there_are_no_lanes_so_only_the_top_ranked_projects_are_active(self):
        with TemporaryDirectory() as tmp:
            workspace, _target = make_portfolio(Path(tmp))

            text = build_portfolio_prime(workspace, mode="NORMAL", now=NOW)

        self.assertNotIn("Target: `", text)
        self.assertEqual(heads(section_lines(text, "## Active")), ["1. Relay", "2. Watch Together", "3. Roku TVs", "4. Cove", "5. Heartbeat Console", "6. Side Gigs"])
        self.assertIn("Also registered (6): Brave, Hermes bag, SRV07, Cloudlab, ScreenGUI, RunDesk Tablet Access\n", text)

    def test_a_project_with_a_lane_shows_the_lane_slug_utc_stamp_and_next_step(self):
        with TemporaryDirectory() as tmp:
            workspace, target = make_portfolio(Path(tmp))

            active = section_lines(build_portfolio_prime(workspace, target=target, mode="NORMAL", now=NOW), "## Active")

        self.assertIn("1. Relay [lane relay, 11-09 13:00Z] — next: After the restart: `scripts/relay.sh status` must show healthy.", active)
        # brief file hc.md: matched by the display-name slug
        self.assertIn("5. Heartbeat Console [lane heartbeat-console, 11-08 12:55Z] — next: Start the orchestrator gateway.", active)
        # brief file SRV07.md: matched by the lowercased filename stem
        self.assertIn("9. SRV07 [lane srv07, 11-03 15:00Z] — next: Get the operator's sleep decisions, then apply them.", active)

    def test_a_long_lane_next_step_is_clipped_to_200_chars_at_a_word_boundary(self):
        with TemporaryDirectory() as tmp:
            workspace, target = make_portfolio(Path(tmp))

            active = section_lines(build_portfolio_prime(workspace, target=target, mode="NORMAL", now=NOW), "## Active")

        line = next(line for line in active if line.startswith("8. Hermes bag [lane hermes-bag, 11-09 14:16Z] — next: "))
        shown = line.split(" — next: ", 1)[1]
        self.assertGreater(len(LONG_NEXT), 200)
        self.assertLessEqual(len(shown), 200)
        self.assertTrue(shown.endswith(" …"), shown)
        kept = shown[:-2]
        self.assertTrue(LONG_NEXT.startswith(kept), shown)
        self.assertEqual(LONG_NEXT[len(kept)], " ", "cut at a word boundary")
        self.assertGreater(len(kept), 150, "clip only what is over the limit")

    def test_a_project_without_a_lane_shows_its_cleaned_state_and_first_next_move(self):
        with TemporaryDirectory() as tmp:
            workspace, target = make_portfolio(Path(tmp))

            active = section_lines(build_portfolio_prime(workspace, target=target, mode="NORMAL", now=NOW), "## Active")

        # `Last reviewed:` dropped; list, bold and leading-date markers stripped; first numbered move only
        self.assertIn("6. Side Gigs — Discovery pass 1 complete; two candidates validate-now. Ledger has 28 rows. → next: Blender smallest test, no spend.", active)
        # wrapped first paragraph joined; the list after the blank line is a later move
        self.assertIn("4. Cove — Standup day; vault unchanged. → next: Read the standup note, then file decisions.", active)
        self.assertIn("3. Roku TVs — saved before the restart. Power on is `Last used input`. → next: Reach the Roku from SRV07.", active)

    def test_long_state_and_next_move_are_each_clipped_to_140_chars(self):
        with TemporaryDirectory() as tmp:
            workspace, target = make_portfolio(Path(tmp))

            active = section_lines(build_portfolio_prime(workspace, target=target, mode="NORMAL", now=NOW), "## Active")

        line = next(line for line in active if line.startswith("2. Watch Together — "))
        state, move = line[len("2. Watch Together — "):].split(" → next: ")
        self.assertTrue(state.startswith("Created 2026-11-08. The handoff pack is under `docs/`, with decisions"), state)
        self.assertTrue(move.startswith("Phase 0 on Household A's TV once Wireless debugging is on"), move)
        for part in (state, move):
            self.assertLessEqual(len(part), 140, part)
            self.assertTrue(part.endswith(" …"), part)
        self.assertNotIn("Phase 3", move, "only the first next move")

    def test_other_lanes_lists_unmatched_lanes_newest_first_and_skips_superseded_ones(self):
        with TemporaryDirectory() as tmp:
            workspace, target = make_portfolio(Path(tmp))

            text = build_portfolio_prime(workspace, target=target, mode="NORMAL", now=NOW)

        self.assertEqual(
            section_lines(text, "## Other lanes"),
            ["- `startup-speed` (11-09 13:50Z) — next: On go: build the portfolio prime.", "- `old-orphan` (10-01 08:00Z) — next: Old orphan next."],
        )
        self.assertNotIn("`default`", text, "a lane whose task starts with Superseded is skipped")
        order = [text.index(marker) for marker in ("## Active", "## Other lanes", "Also registered", "## Mode")]
        self.assertEqual(order, sorted(order))

    def test_other_lanes_section_is_omitted_when_every_lane_matches_a_project(self):
        with TemporaryDirectory() as tmp:
            workspace, target = make_portfolio(Path(tmp), lanes={"relay": LANES["relay"], "default": LANES["default"]})

            text = build_portfolio_prime(workspace, target=target, mode="NORMAL", now=NOW)

        self.assertNotIn("## Other lanes", text)
        self.assertIn("1. Relay [lane relay, 11-09 13:00Z]", text)

    def test_an_other_lane_next_step_is_clipped_to_160_chars(self):
        with TemporaryDirectory() as tmp:
            workspace, target = make_portfolio(Path(tmp), lanes={"startup-speed": ("2026-11-09T13:50:04Z", "Startup speed.", LONG_NEXT)})

            line = section_lines(build_portfolio_prime(workspace, target=target, mode="NORMAL", now=NOW), "## Other lanes")[0]

        shown = line.split("- `startup-speed` (11-09 13:50Z) — next: ", 1)[1]
        self.assertLessEqual(len(shown), 160, shown)
        self.assertTrue(shown.endswith(" …"), shown)
        self.assertTrue(LONG_NEXT.startswith(shown[:-2]), shown)
        self.assertGreater(len(shown), 140, "the other-lane limit is 160, not the 140 of brief fields")

    def test_clipped_fields_stay_within_their_limit_when_a_word_ends_exactly_at_it(self):
        words = lambda n: "word " * n  # noqa: E731 — a space lands at every index 5k+4: 139, 159 and 199 included
        with TemporaryDirectory() as tmp:
            workspace, target = make_portfolio(
                Path(tmp),
                lanes={"relay": ("2026-11-09T13:00:00Z", "Relay.", words(45)), "startup-speed": ("2026-11-09T13:50:04Z", "Speed.", words(40))},
            )
            (workspace / "projects" / "brave.md").write_text(f"# Brave\n\n## Current State\n\n{words(30)}\n\n## Next Moves\n\n- {words(30)}\n", encoding="utf-8")

            text = build_portfolio_prime(workspace, target=target, mode="NORMAL", top=7, now=NOW)

        relay_next = next(line for line in section_lines(text, "## Active") if line.startswith("1. Relay")).split(" — next: ")[1]
        brave_state, brave_move = next(line for line in section_lines(text, "## Active") if line.startswith("7. Brave — ")).split(" — ", 1)[1].split(" → next: ")
        other_next = section_lines(text, "## Other lanes")[0].split(" — next: ")[1]
        for shown, limit in ((relay_next, 200), (brave_state, 140), (brave_move, 140), (other_next, 160)):
            self.assertTrue(shown.endswith(" …"), shown)
            self.assertLessEqual(len(shown), limit, shown)

    def test_a_top_beyond_the_numbered_list_never_activates_unranked_or_paused_projects(self):
        with TemporaryDirectory() as tmp:
            workspace, target = make_portfolio(Path(tmp), lanes={})

            text = build_portfolio_prime(workspace, target=target, mode="NORMAL", top=20, now=NOW)

        self.assertEqual(len(section_lines(text, "## Active")), 10)
        self.assertIn("\n\nAlso registered (2): ScreenGUI, RunDesk Tablet Access\n", text)

    def test_an_unranked_project_with_a_recent_lane_is_active_numbered_after_the_ranked_list(self):
        with TemporaryDirectory() as tmp:
            workspace, target = make_portfolio(Path(tmp), lanes={"screen-gui": ("2026-11-09T10:00:00Z", "USB check.", "Run the live USB check.")})

            text = build_portfolio_prime(workspace, target=target, mode="NORMAL", now=NOW)

        self.assertEqual(section_lines(text, "## Active")[-1], "11. ScreenGUI [lane screen-gui, 11-09 10:00Z] — next: Run the live USB check.")
        self.assertIn("Also registered (5): Brave, Hermes bag, SRV07, Cloudlab, RunDesk Tablet Access\n", text)

    def test_the_prefix_above_mode_is_identical_across_modes(self):
        with TemporaryDirectory() as tmp:
            workspace, target = make_portfolio(Path(tmp))

            caution = build_portfolio_prime(workspace, target=target, mode="CAUTION", now=NOW)
            safe = build_portfolio_prime(workspace, target=target, mode="SAFE_HANDOFF", now=NOW)

        self.assertNotEqual(caution, safe)
        self.assertEqual(caution.split("## Mode")[0], safe.split("## Mode")[0])
        for volatile in ("CAUTION", "SAFE_HANDOFF", "Max parallel", "tokens"):
            self.assertNotIn(volatile, caution.split("## Mode")[0])
        self.assertIn("\n## Mode\n- SAFE_HANDOFF — status + checkpoint + focused packet + one targeted window only\n", safe)
        self.assertIn("- Max parallel agents: 0 (anthropic); codex 0, antigravity 0; mode given explicitly", safe)

    def test_over_the_cap_the_least_important_lines_go_first_and_a_note_says_so(self):
        with TemporaryDirectory() as tmp:
            workspace, target = make_portfolio(Path(tmp))
            full = build_portfolio_prime(workspace, target=target, mode="NORMAL", now=NOW)
            cap = len(full.encode("utf-8")) - 200

            capped = build_portfolio_prime(workspace, target=target, mode="NORMAL", now=NOW, max_bytes=cap)

        self.assertNotIn("trimmed", full)
        self.assertLessEqual(len(capped.encode("utf-8")), cap)
        self.assertIn("trimmed", capped)
        self.assertIn("packet --compact", capped)
        self.assertNotIn("Also registered", capped, "names-only line goes first")
        self.assertIn("1. Relay [lane relay, 11-09 13:00Z]", capped, "highest priority stays")
        self.assertIn("\n## Mode\n- NORMAL — packet-first; expand only the selected lane\n- Max parallel agents: ", capped, "the mode tail stays whole")
        self.assertGreater(len(capped.encode("utf-8")), cap - 300, "trim only as much as needed")

    def test_the_cap_holds_even_when_trimming_lines_is_not_enough(self):
        with TemporaryDirectory() as tmp:
            workspace, target = make_portfolio(Path(tmp))

            capped = build_portfolio_prime(workspace, target=target, mode="NORMAL", now=NOW, max_bytes=500)

        self.assertLessEqual(len(capped.encode("utf-8")), 500)
        self.assertTrue(capped.startswith("# Prime: Heartbeat portfolio\n"))
        self.assertIn("trimmed", capped)


class PortfolioPrimeCliTests(unittest.TestCase):
    def test_cli_prime_without_project_prints_the_portfolio_header_then_the_mode_tail(self):
        with TemporaryDirectory() as tmp:
            workspace, target = make_portfolio(Path(tmp))

            code, text = run_cli(["prime", "--workspace", str(workspace), "--target", str(target), "--mode", "NORMAL"])

        self.assertEqual(code, 0)
        self.assertTrue(text.startswith(f"# Prime: Heartbeat portfolio\n\nWorkspace: `{workspace}`\nTarget: `{target}`\n"), text[:300])
        self.assertIn("\n## Mode\n- NORMAL — packet-first; expand only the selected lane\n", text)
        self.assertIn("- Max parallel agents: unlimited (anthropic); codex 3, antigravity 3; mode given explicitly", text)

    def test_cli_top_flag_sets_how_many_ranked_projects_are_active(self):
        with TemporaryDirectory() as tmp:
            workspace, target = make_portfolio(Path(tmp), lanes={})  # no lanes: membership is rank only, whatever the clock

            code, text = run_cli(["prime", "--workspace", str(workspace), "--target", str(target), "--mode", "NORMAL", "--top", "2"])

        self.assertEqual(code, 0)
        self.assertEqual(heads(section_lines(text, "## Active")), ["1. Relay", "2. Watch Together"])
        self.assertIn("Also registered (10): Roku TVs, Cove, Heartbeat Console, Side Gigs, Brave, Hermes bag, SRV07, Cloudlab, ScreenGUI, RunDesk Tablet Access\n", text)

    def test_cli_checkpoints_flag_overrides_the_target_lane_dir(self):
        with TemporaryDirectory() as tmp:
            workspace, target = make_portfolio(Path(tmp), lanes={"startup-speed": LANES["startup-speed"]})
            elsewhere = Path(tmp) / "elsewhere"
            elsewhere.mkdir()

            code, text = run_cli(["prime", "--workspace", str(workspace), "--target", str(elsewhere), "--checkpoints", str(target / "checkpoints"), "--mode", "NORMAL"])

        self.assertEqual(code, 0)
        self.assertIn("\n## Other lanes\n- `startup-speed` (11-09 13:50Z) — next: On go: build the portfolio prime.\n", text)

    def test_cli_without_mode_reads_status_for_the_mode_lines(self):
        with TemporaryDirectory() as tmp:
            workspace, target = make_portfolio(Path(tmp), lanes={})

            code, text = run_cli(["prime", "--workspace", str(workspace), "--target", str(target), "--skip-usage", "--skip-logs"])

        self.assertEqual(code, 0)
        tail = text.split("\n## Mode\n", 1)[1]
        self.assertIn("; checkpoint now: ", tail)
        self.assertNotIn("mode given explicitly", tail)

    def test_cli_max_bytes_caps_the_portfolio_prime(self):
        with TemporaryDirectory() as tmp:
            workspace, target = make_portfolio(Path(tmp))

            code, text = run_cli(["prime", "--workspace", str(workspace), "--target", str(target), "--mode", "NORMAL", "--max-bytes", "900"])

        self.assertEqual(code, 0)
        self.assertLessEqual(len(text.encode("utf-8")), 900)
        self.assertIn("trimmed", text)


class PacketCompactTests(unittest.TestCase):
    """`packet --compact`: the portfolio packet with the portfolio prime's project lines instead of per-project blocks."""

    def test_cli_compact_packet_has_one_line_per_active_project_and_the_rest_by_name(self):
        with TemporaryDirectory() as tmp:
            workspace, target = make_portfolio(Path(tmp))

            code, text = run_cli(["packet", "--workspace", str(workspace), "--checkpoints", str(target / "checkpoints"), "--compact"])

        self.assertEqual(code, 0)
        self.assertTrue(text.startswith(f"# Hermes bag Context Packet\n\nWorkspace: `{workspace}`\n\n## Open first\n"), text[:200])
        # Relay is top-ranked (active whatever the clock) and carries its lane line
        self.assertIn("\n## Active\n1. Relay [lane relay, 11-09 13:00Z] — next: After the restart: `scripts/relay.sh status` must show healthy.\n", text)
        self.assertRegex(text, r"\n\nAlso registered \(\d+\): Brave, ")
        self.assertNotIn("## Resume candidates", text)
        self.assertNotIn("  - Mission:", text)
        self.assertNotIn("## Other lanes", text, "sections 2 and 4 only")
        self.assertLess(text.index("Also registered"), text.index("## Operating notes"))
        self.assertLess(text.index("## Operating notes"), text.index("## Mode"))

    def test_compact_packet_lines_match_the_portfolio_prime(self):
        with TemporaryDirectory() as tmp:
            workspace, target = make_portfolio(Path(tmp))
            packet = build_startup_packet(workspace)

            compact = packet_to_compact_markdown(packet, portfolio_lanes(target / "checkpoints"), now=NOW)
            prime = build_portfolio_prime(workspace, target=target, mode="NORMAL", now=NOW)

        self.assertEqual(section_lines(compact, "## Active"), section_lines(prime, "## Active"))
        self.assertIn("6. Side Gigs — Discovery pass 1 complete; two candidates validate-now. Ledger has 28 rows. → next: Blender smallest test, no spend.", section_lines(compact, "## Active"))
        self.assertIn("\n\nAlso registered (4): Brave, Cloudlab, ScreenGUI, RunDesk Tablet Access\n", compact)

    def test_compact_packet_without_lanes_uses_each_brief_state_and_next(self):
        with TemporaryDirectory() as tmp:
            workspace, _target = make_portfolio(Path(tmp))

            code, text = run_cli(["packet", "--workspace", str(workspace), "--checkpoints", str(Path(tmp) / "no-lanes-here"), "--compact"])

        self.assertEqual(code, 0)
        self.assertIn("\n## Active\n1. Relay — in use; backup taken. → next: After the restart: relay status shows healthy.\n", text)
        self.assertIn("\n\nAlso registered (6): Brave, Hermes bag, SRV07, Cloudlab, ScreenGUI, RunDesk Tablet Access\n", text)

    def test_compact_is_ignored_for_json_and_for_focused_packets(self):
        with TemporaryDirectory() as tmp:
            workspace, target = make_portfolio(Path(tmp))
            base = ["packet", "--workspace", str(workspace), "--checkpoints", str(target / "checkpoints")]

            outputs = {
                name: (run_cli(base + extra)[1], run_cli(base + extra + ["--compact"])[1])
                for name, extra in {
                    "json": ["--format", "json"],
                    "json budget": ["--format", "json", "--budget"],
                    "focused": ["--project", "Relay"],
                    "focused json": ["--project", "Relay", "--format", "json"],
                }.items()
            }

        for name, (plain, compact) in outputs.items():
            self.assertEqual(plain, compact, name)
        self.assertIn("## Resume candidates", outputs["focused"][1])

    def test_compact_packet_prefix_is_stable_across_modes(self):
        with TemporaryDirectory() as tmp:
            workspace, target = make_portfolio(Path(tmp))
            lanes = portfolio_lanes(target / "checkpoints")

            caution = packet_to_compact_markdown(build_startup_packet(workspace, mode="CAUTION", budget=True), lanes, now=NOW)
            safe = packet_to_compact_markdown(build_startup_packet(workspace, mode="SAFE_HANDOFF", budget=True), lanes, now=NOW)

        self.assertNotEqual(caution, safe)
        self.assertEqual(caution.split("## Mode")[0], safe.split("## Mode")[0])

    def test_compact_budget_counts_the_compact_body_not_the_full_one(self):
        with TemporaryDirectory() as tmp:
            workspace, target = make_portfolio(Path(tmp))
            lanes = portfolio_lanes(target / "checkpoints")
            packet = build_startup_packet(workspace, budget=True)

            compact = packet_to_compact_markdown(packet, lanes, now=NOW)
            body = packet_to_compact_markdown(build_startup_packet(workspace), lanes, now=NOW)  # same packet, no budget section

        expected = -(-len(body.encode("utf-8")) // 4)
        self.assertIn(f"\n- packet body: {expected} tokens\n", compact)
        self.assertLess(expected, packet["budget"]["packet_tokens"], "the compact body is smaller than the full one")
        files = sum(row["tokens"] for row in packet["budget"]["files"])
        self.assertIn(f"within budget — {expected + files} est. tokens of 15000 for NORMAL", compact)


if __name__ == "__main__":
    unittest.main()
