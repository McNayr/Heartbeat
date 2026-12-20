import unittest
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory

from hermes_bag.log_analyzer import analyze_log_paths, format_log_analysis_markdown


class LogAnalyzerTests(unittest.TestCase):
    def test_analyzes_compression_timeout_attempt_from_hermes_agent_log(self):
        sample = """2026-06-06 03:44:55,155 INFO [20260605_203832_3716db] run_agent: Preflight compression: ~143,332 tokens >= 136,000 threshold (model gpt-5.5, ctx 272,000)
2026-06-06 03:44:55,155 INFO [20260605_203832_3716db] run_agent: context compression started: session=20260605_203832_3716db messages=121 tokens=~143,332 model=gpt-5.5 focus=None
2026-06-06 03:46:55,208 INFO [20260605_203832_3716db] agent.auxiliary_client: Auxiliary compression: connection error on auto (Codex auxiliary Responses stream exceeded 120.0s total timeout), trying fallback
2026-06-06 03:46:55,508 WARNING [20260605_203832_3716db] agent.auxiliary_client: Auxiliary compression: connection error on auto and no fallback available (tried: openrouter, nous, local/custom, api-key)
2026-06-06 03:46:55,509 WARNING [20260605_203832_3716db] root: Failed to generate context summary: Codex auxiliary Responses stream exceeded 120.0s total timeout. Further summary attempts paused for 30 seconds.
2026-06-06 03:46:55,542 INFO [20260605_203832_3716db] run_agent: context compression done: session=20260606_034655_52013b messages=121->8 tokens=~19,467
"""
        with TemporaryDirectory() as tmp:
            log = Path(tmp) / "agent.log"
            log.write_text(sample, encoding="utf-8")

            analysis = analyze_log_paths([log])

        self.assertEqual(analysis.total_attempts, 1)
        self.assertEqual(analysis.timeout_failures, 1)
        self.assertEqual(analysis.fallback_unavailable_failures, 1)
        self.assertEqual(analysis.latest_attempt.input_tokens, 143332)
        self.assertEqual(analysis.latest_attempt.output_tokens, 19467)
        self.assertAlmostEqual(analysis.latest_attempt.duration_seconds, 120.387, places=2)
        self.assertEqual(analysis.risk_level, "high")
        self.assertIn("write a checkpoint before broad research", analysis.recommendations[0].lower())

    def test_markdown_report_summarizes_risk_and_latest_failure(self):
        sample = """2026-06-05 08:18:08,357 WARNING [sid] root: Failed to generate context summary: Error code: 429 - {'error': {'type': 'usage_limit_reached', 'message': 'The usage limit has been reached'}}. Further summary attempts paused for 60 seconds.
2026-06-05 08:18:16,734 ERROR [sid] root: API call failed after 3 retries. HTTP 429: The usage limit has been reached | provider=openai-codex model=gpt-5.5 msgs=9 tokens=~7,697
"""
        with TemporaryDirectory() as tmp:
            log = Path(tmp) / "errors.log"
            log.write_text(sample, encoding="utf-8")

            markdown = format_log_analysis_markdown(analyze_log_paths([log]))

        self.assertIn("# Hermes Log Analysis", markdown)
        self.assertIn("Risk: CRITICAL", markdown)
        self.assertIn("Rate-limit failures: 2", markdown)
        self.assertIn("usage-budget", markdown.lower())

    def test_later_clean_compression_clears_historical_failure_risk(self):
        sample = """2026-06-05 08:18:16,734 ERROR [old] root: API call failed after 3 retries. HTTP 429: The usage limit has been reached | provider=openai-codex model=gpt-5.5 msgs=9 tokens=~7,697
2026-06-12 00:44:55,155 INFO [new] run_agent: context compression started: session=new messages=93 tokens=~136,564 model=gpt-5.5 focus=None
2026-06-12 00:45:12,155 INFO [new] run_agent: context compression done: session=new messages=93->8 tokens=~19,467
"""
        with TemporaryDirectory() as tmp:
            log = Path(tmp) / "agent.log"
            log.write_text(sample, encoding="utf-8")

            analysis = analyze_log_paths([log])

        self.assertEqual(analysis.rate_limit_failures, 1)
        self.assertEqual(analysis.latest_attempt.session_id, "new")
        self.assertEqual(analysis.risk_level, "watch")

    def test_since_filters_old_rate_limit_failures(self):
        sample = """2026-07-03 12:33:16,734 ERROR [old] root: API call failed after 3 retries. HTTP 429: The usage limit has been reached | provider=openai-codex model=gpt-5.5 msgs=9 tokens=~228,274
2026-07-10 09:33:15,457 ERROR [new] agent.conversation_loop: API call failed after 3 retries. Connection error. | provider=openai-codex model=gpt-5.5 msgs=2 tokens=~22,251
"""
        with TemporaryDirectory() as tmp:
            log = Path(tmp) / "agent.log"
            log.write_text(sample, encoding="utf-8")

            analysis = analyze_log_paths([log], since=datetime(2026, 7, 10, 0, 0, 0))

        self.assertEqual(analysis.rate_limit_failures, 0)
        self.assertEqual(analysis.risk_level, "unknown")


if __name__ == "__main__":
    unittest.main()
