import json
import unittest
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory

from hermes_bag.usage_budget import (
    UsageBand,
    UsageSnapshot,
    UsageWindow,
    classify_usage,
    find_best_usage_snapshot,
    find_latest_codex_usage,
    format_usage_markdown,
    is_snapshot_stale,
    profile_for_runtime,
    snapshot_to_dict,
    usage_snapshot_from_rate_limits,
)


def claude_snapshot(weekly_used: float) -> UsageSnapshot:
    return UsageSnapshot(
        provider="anthropic",
        source="hermes usage",
        observed_at=None,
        plan_type=None,
        windows=(UsageWindow(name="weekly", used_percent=weekly_used, remaining_percent=100.0 - weekly_used),),
        runtime="anthropic",
    )


def write_codex_session(root: Path, used_primary: float, used_secondary: float, *, timestamp: str = "2026-06-05T12:00:00Z", reached=None) -> Path:
    session = root / "sessions" / "2026" / "06" / "05" / "rollout-test.jsonl"
    session.parent.mkdir(parents=True, exist_ok=True)
    session = session.with_name(f"rollout-{timestamp.replace(':', '').replace('-', '')}.jsonl")
    event = {
        "timestamp": timestamp,
        "type": "event_msg",
        "payload": {
            "type": "token_count",
            "info": {
                "total_token_usage": {"input_tokens": 1000, "output_tokens": 25, "total_tokens": 1025},
                "last_token_usage": {"input_tokens": 100, "output_tokens": 10, "total_tokens": 110},
                "model_context_window": 258400,
            },
            "rate_limits": {
                "limit_id": "codex",
                "primary": {"used_percent": used_primary, "window_minutes": 300, "resets_at": 1780470373},
                "secondary": {"used_percent": used_secondary, "window_minutes": 10080, "resets_at": 1780926418},
                "plan_type": "plus",
                "rate_limit_reached_type": reached,
            },
        },
    }
    session.write_text(json.dumps(event) + "\n", encoding="utf-8")
    return session


class UsageBudgetTests(unittest.TestCase):
    def test_snapshot_converts_codex_rate_limits_to_remaining_windows(self):
        snapshot = usage_snapshot_from_rate_limits(
            {
                "limit_id": "codex",
                "primary": {"used_percent": 26.0, "window_minutes": 300, "resets_at": 1780470373},
                "secondary": {"used_percent": 41.0, "window_minutes": 10080, "resets_at": 1780926418},
                "plan_type": "plus",
                "rate_limit_reached_type": None,
            },
            source="sample.jsonl",
            observed_at="2026-06-05T12:00:00Z",
        )

        self.assertEqual(snapshot.provider, "codex")
        self.assertEqual(snapshot.plan_type, "plus")
        self.assertEqual(snapshot.windows[0].name, "5h")
        self.assertEqual(snapshot.windows[0].remaining_percent, 74.0)
        self.assertEqual(snapshot.windows[1].name, "weekly")
        self.assertEqual(snapshot.windows[1].remaining_percent, 59.0)
        self.assertEqual(classify_usage(snapshot).band, UsageBand.NORMAL)

    def test_classification_uses_most_constrained_window(self):
        cases = [
            (75, 60, UsageBand.CAUTION),
            (91, 60, UsageBand.CONSERVE),
            (96, 60, UsageBand.CRITICAL),
            (20, 96, UsageBand.CRITICAL),
            (100, 60, UsageBand.EXHAUSTED),
        ]
        for primary_used, secondary_used, expected in cases:
            snapshot = usage_snapshot_from_rate_limits(
                {
                    "primary": {"used_percent": primary_used, "window_minutes": 300},
                    "secondary": {"used_percent": secondary_used, "window_minutes": 10080},
                },
                source="test",
            )
            self.assertEqual(classify_usage(snapshot).band, expected)

    def test_latest_codex_usage_reads_newest_token_count_event(self):
        with TemporaryDirectory() as tmp:
            codex_home = Path(tmp)
            write_codex_session(codex_home, 95.5, 42.0, timestamp="2026-06-05T12:00:00Z")
            write_codex_session(codex_home, 10.0, 10.0, timestamp="2026-06-05T11:00:00Z")

            snapshot = find_latest_codex_usage(codex_home)

            self.assertIsNotNone(snapshot)
            self.assertAlmostEqual(snapshot.most_constrained_remaining, 4.5)
            decision = classify_usage(snapshot)
            self.assertEqual(decision.band, UsageBand.CRITICAL)
            self.assertEqual(decision.max_parallel_agents, 0)
            self.assertTrue(decision.should_checkpoint)

    def test_window_less_codex_events_are_skipped_and_never_read_as_normal(self):
        # `limit_id: "premium"` token_count events carry null primary/secondary windows;
        # before 2026-11-06 the newest one won and classified as NORMAL (false green light).
        with TemporaryDirectory() as tmp:
            codex_home = Path(tmp)
            write_codex_session(codex_home, 95.5, 42.0, timestamp="2026-06-05T12:00:00Z")
            premium = write_codex_session(codex_home, 0.0, 0.0, timestamp="2026-06-05T13:00:00Z")
            event = json.loads(premium.read_text(encoding="utf-8"))
            event["payload"]["rate_limits"] = {"limit_id": "premium", "primary": None, "secondary": None, "plan_type": "plus", "rate_limit_reached_type": None}
            premium.write_text(json.dumps(event) + "\n", encoding="utf-8")

            snapshot = find_latest_codex_usage(codex_home)

            self.assertIsNotNone(snapshot)
            self.assertEqual(snapshot.observed_at, "2026-06-05T12:00:00Z")
            self.assertEqual(classify_usage(snapshot).band, UsageBand.CRITICAL)

        bare = usage_snapshot_from_rate_limits({"limit_id": "premium", "primary": None, "secondary": None}, source="bare")
        decision = classify_usage(bare)
        self.assertEqual(decision.band, UsageBand.UNKNOWN)
        self.assertEqual(decision.max_parallel_agents, 1)
        self.assertFalse(decision.allow_broad_research)

    def test_runtime_profiles_map_the_same_usage_to_different_bands(self):
        rate_limits = {"primary": {"used_percent": 80.0, "window_minutes": 300}, "secondary": {"used_percent": 30.0, "window_minutes": 10080}}
        codex = usage_snapshot_from_rate_limits(rate_limits, source="codex")
        self.assertEqual(classify_usage(codex).band, UsageBand.CAUTION)
        self.assertEqual(classify_usage(codex, profile_for_runtime("anthropic")).band, UsageBand.NORMAL)
        self.assertEqual(profile_for_runtime("unknown-runtime").name, "codex")

    def test_claude_fan_out_is_uncapped_in_healthy_bands_but_keeps_the_floor_rails(self):
        # Operator decision 2026-11-09: unlimited Claude agents (None = no Hermes bag cap).
        # The floor bands (<= 5% / <= 2% / 0% of the week left) still cap fan-out.
        cases = [
            (22.0, UsageBand.NORMAL, None),
            (90.0, UsageBand.CAUTION, None),
            (96.0, UsageBand.CONSERVE, 1),
            (99.0, UsageBand.CRITICAL, 0),
            (100.0, UsageBand.EXHAUSTED, 0),
        ]
        for weekly_used, band, cap in cases:
            decision = classify_usage(claude_snapshot(weekly_used))
            self.assertEqual((decision.band, decision.max_parallel_agents), (band, cap), f"{weekly_used}% used")
        caution_advice = classify_usage(claude_snapshot(90.0)).advice
        self.assertFalse(any("cap parallel agents" in item for item in caution_advice), caution_advice)

    def test_codex_and_antigravity_fan_out_is_capped_at_three(self):
        # Pins the operator's 2026-11-09 limit for the scarce ($20) runtimes: 3 when healthy, 2 in caution.
        normal = usage_snapshot_from_rate_limits({"primary": {"used_percent": 10.0, "window_minutes": 300}}, source="scarce")
        caution = usage_snapshot_from_rate_limits({"primary": {"used_percent": 80.0, "window_minutes": 300}}, source="scarce")
        for runtime in ("codex", "antigravity"):
            self.assertEqual(classify_usage(normal, profile_for_runtime(runtime)).max_parallel_agents, 3, runtime)
            self.assertEqual(classify_usage(caution, profile_for_runtime(runtime)).max_parallel_agents, 2, runtime)

    def test_usage_report_renders_an_uncapped_runtime_as_unlimited(self):
        snapshot = claude_snapshot(22.0)

        self.assertIn("- Max parallel agents: unlimited\n", format_usage_markdown(snapshot))
        self.assertIsNone(snapshot_to_dict(snapshot)["decision"]["max_parallel_agents"])

    def test_markdown_report_includes_dynamic_operating_policy(self):
        snapshot = usage_snapshot_from_rate_limits(
            {
                "primary": {"used_percent": 91, "window_minutes": 300, "resets_at": 1780470373},
                "secondary": {"used_percent": 41, "window_minutes": 10080, "resets_at": 1780926418},
            },
            source="test",
            observed_at="2026-06-05T12:00:00Z",
        )

        markdown = format_usage_markdown(snapshot)

        self.assertIn("CONSERVE", markdown)
        self.assertIn("5h", markdown)
        self.assertIn("9.0% remaining", markdown)
        self.assertIn("Max parallel agents: 1", markdown)
        self.assertIn("checkpoint", markdown.lower())

    def test_stale_snapshot_warns_when_local_telemetry_is_old(self):
        snapshot = usage_snapshot_from_rate_limits(
            {
                "primary": {"used_percent": 20, "window_minutes": 300, "resets_at": 1780470373},
                "secondary": {"used_percent": 40, "window_minutes": 10080, "resets_at": 1780926418},
            },
            source="test",
            observed_at="2026-06-03T04:11:36Z",
        )

        self.assertTrue(is_snapshot_stale(snapshot, now=datetime(2026, 6, 5, tzinfo=timezone.utc)))


if __name__ == "__main__":
    unittest.main()
