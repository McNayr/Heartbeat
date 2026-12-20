import json
import unittest
from contextlib import redirect_stdout
from datetime import datetime, timezone
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory

from hermes_bag.cli import main
from hermes_bag.log_analyzer import LogAnalysis, analyze_log_paths
from hermes_bag.status import build_status_report, format_status_markdown, status_to_dict
from hermes_bag.usage_budget import UsageSnapshot, UsageWindow, usage_snapshot_from_rate_limits


class StatusTests(unittest.TestCase):
    def test_status_combines_usage_and_log_risk_into_startup_policy(self):
        usage = usage_snapshot_from_rate_limits(
            {
                "primary": {"used_percent": 92, "window_minutes": 300},
                "secondary": {"used_percent": 20, "window_minutes": 10080},
            },
            source="test-usage",
            observed_at="2026-06-06T03:00:00Z",
        )
        with TemporaryDirectory() as tmp:
            log = Path(tmp) / "agent.log"
            log.write_text(
                "2026-06-06 03:44:55,155 INFO [sid] run_agent: context compression started: session=sid messages=121 tokens=~143,332 model=gpt-5.5 focus=None\n"
                "2026-06-06 03:46:55,509 WARNING [sid] root: Failed to generate context summary: Codex auxiliary Responses stream exceeded 120.0s total timeout. Further summary attempts paused for 30 seconds.\n",
                encoding="utf-8",
            )
            logs = analyze_log_paths([log])

        report = build_status_report(usage_snapshot=usage, log_analysis=logs, primary_runtime="codex")

        self.assertEqual(report.mode, "safe_handoff")
        self.assertTrue(report.should_checkpoint)
        self.assertEqual(report.max_parallel_agents, 0)
        self.assertFalse(report.allow_broad_research)
        self.assertIn("usage:conserve", report.reasons)
        self.assertIn("logs:high", report.reasons)
        self.assertEqual(report.advisory, ())

    def test_scarce_codex_snapshot_never_sets_mode_when_anthropic_is_primary(self):
        codex = usage_snapshot_from_rate_limits(
            {
                "primary": {"used_percent": 92, "window_minutes": 300},
                "secondary": {"used_percent": 20, "window_minutes": 10080},
            },
            source="test-usage",
            observed_at="2026-06-06T03:00:00Z",
        )
        anthropic = UsageSnapshot(
            provider="anthropic",
            source="hermes usage",
            observed_at="2026-11-06T23:05:02+00:00",
            plan_type=None,
            windows=(UsageWindow(name="weekly", used_percent=22.0, remaining_percent=78.0, window_minutes=None, resets_at="2026-11-09T13:59:59+00:00"),),
            runtime="anthropic",
        )

        report = build_status_report(usage_snapshot=codex, log_analysis=analyze_log_paths([]), primary_snapshot=anthropic)

        self.assertEqual(report.mode, "normal")
        self.assertIsNone(report.max_parallel_agents)  # Claude is uncapped (operator decision 2026-11-09)
        self.assertIn("primary:anthropic", report.reasons)
        self.assertIn("usage:normal", report.reasons)
        self.assertEqual(len(report.advisory), 1)
        self.assertEqual(report.advisory[0].runtime, "codex")
        # stale 2026-06 telemetry must read as unknown/not eligible, not as a green light
        self.assertEqual(report.advisory[0].band, "unknown")
        self.assertFalse(report.advisory[0].eligible)
        markdown = format_status_markdown(report)
        self.assertIn("Primary runtime: anthropic (weekly 22% used", markdown)
        self.assertIn("Scarce runtimes: codex: unknown", markdown)
        data = status_to_dict(report)
        self.assertEqual(data["primary_runtime"], "anthropic")
        self.assertEqual(data["advisory"][0]["eligible"], False)

    def test_missing_anthropic_telemetry_is_assumed_normal_with_a_note(self):
        report = build_status_report(usage_snapshot=None, log_analysis=analyze_log_paths([]))

        self.assertEqual(report.mode, "normal")
        self.assertIn("usage:anthropic:assumed-normal", report.reasons)
        self.assertIn("codex:unknown", report.reasons)
        self.assertTrue(any("No anthropic telemetry" in item for item in report.recommendations))

    def test_scarce_advisory_is_omitted_when_not_read(self):
        report = build_status_report(usage_snapshot=None, log_analysis=analyze_log_paths([]), scarce_runtimes=())

        self.assertEqual(report.advisory, ())
        self.assertNotIn("codex:unknown", report.reasons)
        self.assertNotIn("Scarce runtimes:", format_status_markdown(report))

    def test_status_markdown_is_compact_and_actionable(self):
        usage = usage_snapshot_from_rate_limits(
            {
                "primary": {"used_percent": 10, "window_minutes": 300},
                "secondary": {"used_percent": 10, "window_minutes": 10080},
            },
            source="test-usage",
        )
        logs = analyze_log_paths([])

        markdown = format_status_markdown(build_status_report(usage_snapshot=usage, log_analysis=logs, primary_runtime="codex"))

        self.assertIn("# Hermes Bag Status", markdown)
        self.assertIn("Mode: NORMAL", markdown)
        self.assertIn("Max parallel agents: 3", markdown)
        self.assertIn("Recommended next commands", markdown)
        self.assertLess(len(markdown.encode("utf-8")), 2500)

    def test_status_dict_exposes_machine_readable_policy(self):
        report = build_status_report(usage_snapshot=None, log_analysis=analyze_log_paths([]), primary_runtime="codex")

        data = status_to_dict(report)

        self.assertEqual(data["mode"], "unknown")
        self.assertIn("should_checkpoint", data)
        self.assertIn("recommendations", data)


def claude(weekly_used: float = 22.0) -> UsageSnapshot:
    return UsageSnapshot(
        provider="anthropic",
        source="hermes usage",
        observed_at=None,
        plan_type=None,
        windows=(UsageWindow(name="weekly", used_percent=weekly_used, remaining_percent=100.0 - weekly_used),),
        runtime="anthropic",
    )


def fresh_codex(five_hour_used: float):
    observed = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    return usage_snapshot_from_rate_limits({"primary": {"used_percent": five_hour_used, "window_minutes": 300}}, source="test", observed_at=observed)


class AgentCapTests(unittest.TestCase):
    """Operator decision 2026-11-09: unlimited Claude agents; Codex and Antigravity capped at 3 each."""

    def test_claude_primary_is_uncapped_and_scarce_runtimes_are_capped_at_three(self):
        report = build_status_report(usage_snapshot=None, log_analysis=analyze_log_paths([]), primary_snapshot=claude(), scarce_runtimes=())

        self.assertIsNone(report.max_parallel_agents)
        self.assertIn("Max parallel agents: unlimited (anthropic); codex 3, antigravity 3\n", format_status_markdown(report))
        data = status_to_dict(report)
        self.assertIsNone(data["max_parallel_agents"])
        self.assertEqual(data["runtime_agent_caps"], {"anthropic": None, "codex": 3, "antigravity": 3})

    def test_log_risk_rails_cap_every_runtime(self):
        cases = [
            (LogAnalysis(timeout_failures=1), "conserve", 1),  # logs:high
            (LogAnalysis(rate_limit_failures=1), "safe_handoff", 0),  # logs:critical
        ]
        for logs, mode, cap in cases:
            report = build_status_report(usage_snapshot=None, log_analysis=logs, primary_snapshot=claude(), scarce_runtimes=())

            self.assertEqual((report.mode, report.max_parallel_agents), (mode, cap))
            self.assertEqual(status_to_dict(report)["runtime_agent_caps"], {"anthropic": cap, "codex": cap, "antigravity": cap})

    def test_codex_primary_is_capped_at_three_and_lists_claude_as_uncapped(self):
        report = build_status_report(usage_snapshot=fresh_codex(10.0), log_analysis=analyze_log_paths([]), primary_runtime="codex")

        self.assertEqual(report.max_parallel_agents, 3)
        self.assertIn("Max parallel agents: 3 (codex); anthropic unlimited, antigravity 3\n", format_status_markdown(report))

    def test_eligible_scarce_advisory_allows_up_to_its_band_cap(self):
        cases = [(10.0, 3), (80.0, 2)]  # codex normal, codex caution (5h window)
        for used, cap in cases:
            report = build_status_report(usage_snapshot=fresh_codex(used), log_analysis=analyze_log_paths([]), primary_snapshot=claude())

            advice = report.advisory[0]
            self.assertTrue(advice.eligible, advice.note)
            self.assertEqual(advice.max_parallel_agents, cap)
            self.assertIn(f"eligible for up to {cap} parallel agents", advice.note)
            self.assertNotIn("never fan-out", advice.note)
            self.assertEqual(dict(report.runtime_agent_caps)["codex"], cap)

    def test_ineligible_scarce_advisory_allows_no_agents(self):
        report = build_status_report(usage_snapshot=None, log_analysis=analyze_log_paths([]), primary_snapshot=claude())

        self.assertFalse(report.advisory[0].eligible)
        self.assertEqual(report.advisory[0].max_parallel_agents, 0)
        self.assertEqual(dict(report.runtime_agent_caps), {"anthropic": None, "codex": 0, "antigravity": 3})

    def test_status_cli_json_reports_per_runtime_caps(self):
        out = StringIO()
        with redirect_stdout(out):
            code = main(["status", "--skip-usage", "--skip-logs", "--format", "json"])

        data = json.loads(out.getvalue())
        self.assertEqual(code, 0)
        self.assertIsNone(data["max_parallel_agents"])
        self.assertEqual(data["runtime_agent_caps"], {"anthropic": None, "codex": 3, "antigravity": 3})


if __name__ == "__main__":
    unittest.main()
