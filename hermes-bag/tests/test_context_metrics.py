import unittest
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory

from hermes_bag.context_metrics import analyze_context_costs, format_context_metrics_markdown


class ContextMetricsTests(unittest.TestCase):
    def test_analyzes_api_token_growth_and_tool_counts(self):
        sample = """2026-06-06 03:47:00,824 INFO [sid] run_agent: API call #390: model=gpt-5.5 provider=openai-codex in=14543 out=81 total=14624 latency=5.3s cache=3584/14543 (25%)
2026-06-06 03:47:12,620 INFO run_agent: tool search_files completed (0.85s, 6146 chars)
2026-06-06 03:47:12,845 INFO run_agent: tool read_file completed (1.08s, 2252 chars)
2026-06-06 03:48:00,824 INFO [sid] run_agent: API call #391: model=gpt-5.5 provider=openai-codex in=28189 out=166 total=28355 latency=6.2s cache=20992/28189 (74%)
2026-06-06 03:48:10,000 INFO run_agent: tool read_file completed (0.20s, 1000 chars)
"""
        with TemporaryDirectory() as tmp:
            log = Path(tmp) / "agent.log"
            log.write_text(sample, encoding="utf-8")

            metrics = analyze_context_costs([log])

        self.assertEqual(metrics.api_calls, 2)
        self.assertEqual(metrics.max_input_tokens, 28189)
        self.assertEqual(metrics.input_token_growth, 13646)
        self.assertEqual(metrics.tool_counts["read_file"], 2)
        self.assertEqual(metrics.tool_counts["search_files"], 1)
        self.assertEqual(metrics.total_tool_chars, 9398)

    def test_markdown_includes_success_metric_names(self):
        with TemporaryDirectory() as tmp:
            log = Path(tmp) / "agent.log"
            log.write_text("", encoding="utf-8")

            markdown = format_context_metrics_markdown(analyze_context_costs([log]))

        self.assertIn("# Context Cost Metrics", markdown)
        self.assertIn("Startup token reduction", markdown)
        self.assertIn("Repeated file-read reduction", markdown)
        self.assertIn("Compaction timeout recovery", markdown)

    def test_since_filters_metrics_to_current_window(self):
        sample = """2026-07-03 09:00:00,000 INFO [old] run_agent: API call #1: model=gpt-5.5 provider=openai-codex in=232917 out=10 total=232927 latency=10.0s
2026-07-10 10:00:00,000 INFO [new] run_agent: API call #1: model=gpt-5.5 provider=openai-codex in=36179 out=103 total=36282 latency=5.3s
2026-07-10 10:01:00,000 INFO run_agent: tool read_file completed (0.03s, 1200 chars)
"""
        with TemporaryDirectory() as tmp:
            log = Path(tmp) / "agent.log"
            log.write_text(sample, encoding="utf-8")

            metrics = analyze_context_costs([log], since=datetime(2026, 7, 10, 0, 0, 0))

        self.assertEqual(metrics.api_calls, 1)
        self.assertEqual(metrics.max_input_tokens, 36179)
        self.assertEqual(metrics.tool_counts["read_file"], 1)


STARTUP_SAMPLE = """2026-11-06 18:32:10,000 INFO [local-aaaa1111] agent.conversation_loop: API call #1: model=claude-fable-5-1 provider=anthropic in=17986 out=471 total=18457 latency=5.8s cache=10773/17986 (60%) write=7209 id=msg_01
2026-11-06 18:32:40,000 INFO [local-aaaa1111] agent.conversation_loop: API call #2: model=claude-fable-5-1 provider=anthropic in=20000 out=300 total=20300 latency=4.0s
2026-11-06 18:40:00,000 INFO [local-aaaa1111] agent.conversation_loop: API call #1: model=claude-fable-5-1 provider=anthropic in=25000 out=100 total=25100 latency=3.0s
2026-11-06 19:54:52,230 INFO [20261106_195443_e7faf0] agent.conversation_loop: API call #1: model=claude-fable-5-1 provider=anthropic in=117656 out=4766 total=122422 latency=65.2s
2026-11-06 19:55:00,000 INFO [20261106_195443_e7faf0] agent.tool_executor: tool terminal completed (0.16s, 362 chars)
"""


class StartupMetricsTests(unittest.TestCase):
    """Phase 3b: `metrics --startup` logs M1 (first-turn input tokens) and M3 (peak context) per session."""

    def test_startup_rows_take_the_first_call_per_session_and_count_turns(self):
        from hermes_bag.context_metrics import startup_metrics

        with TemporaryDirectory() as tmp:
            log = Path(tmp) / "agent.log"
            log.write_text(STARTUP_SAMPLE, encoding="utf-8")

            report = startup_metrics([log])

        rows = report["sessions"]
        self.assertEqual([row["session"] for row in rows], ["local-aaaa1111", "20261106_195443_e7faf0"])
        first = rows[0]
        self.assertEqual(first["started"], "2026-11-06 18:32:10")
        self.assertEqual(first["first_input_tokens"], 17986)
        self.assertEqual(first["max_input_tokens"], 25000)
        self.assertEqual(first["turns"], 2)
        self.assertEqual(first["api_calls"], 3)
        self.assertEqual(first["model"], "claude-fable-5-1")
        self.assertEqual(rows[1]["first_input_tokens"], 117656)
        self.assertEqual(rows[1]["turns"], 1)
        summary = report["summary"]
        self.assertEqual(summary["sessions"], 2)
        self.assertEqual(summary["median_first_input_tokens"], 67821)
        self.assertEqual(summary["min_first_input_tokens"], 17986)
        self.assertEqual(summary["max_first_input_tokens"], 117656)

    def test_startup_markdown_has_one_row_per_session_and_the_m1_target(self):
        from hermes_bag.context_metrics import format_startup_markdown, startup_metrics

        with TemporaryDirectory() as tmp:
            log = Path(tmp) / "agent.log"
            log.write_text(STARTUP_SAMPLE, encoding="utf-8")

            markdown = format_startup_markdown(startup_metrics([log]))

        self.assertIn("# Startup Context Metrics", markdown)
        self.assertIn("| 2026-11-06 18:32:10 | local-aaaa1111 | 17986 | 25000 | 2 |", markdown)
        self.assertIn("median first-turn input: 67821 tokens", markdown)
        self.assertIn("M1 target", markdown)

    def test_cli_metrics_startup_flag_prints_the_startup_report(self):
        from contextlib import redirect_stderr, redirect_stdout
        from io import StringIO

        from hermes_bag.cli import main

        with TemporaryDirectory() as tmp:
            log = Path(tmp) / "agent.log"
            log.write_text(STARTUP_SAMPLE, encoding="utf-8")
            stdout = StringIO()
            with redirect_stdout(stdout), redirect_stderr(StringIO()):  # hermetic: no real state.db
                exit_code = main(["metrics", "--startup", "--log", str(log), "--since-hours", "0", "--state-db", str(Path(tmp) / "none.db")])

        self.assertEqual(exit_code, 0)
        self.assertIn("# Startup Context Metrics", stdout.getvalue())
        self.assertIn("| local-aaaa1111 | 17986 |", stdout.getvalue())

    def test_sessions_whose_start_predates_the_log_window_are_partial_and_excluded_from_m1(self):
        from hermes_bag.context_metrics import format_startup_markdown, startup_metrics

        sample = STARTUP_SAMPLE + (
            "2026-11-06 19:56:00,000 INFO [local-cut0ff] agent.conversation_loop: API call #7: model=claude-fable-5-1 provider=anthropic in=286204 out=10 total=286214 latency=9.0s\n"
            "2026-11-06 19:57:00,000 INFO [local-cut0ff] agent.conversation_loop: API call #8: model=claude-fable-5-1 provider=anthropic in=290000 out=10 total=290010 latency=9.0s\n"
        )
        with TemporaryDirectory() as tmp:
            log = Path(tmp) / "agent.log"
            log.write_text(sample, encoding="utf-8")

            report = startup_metrics([log])
            markdown = format_startup_markdown(report)

        cut = next(row for row in report["sessions"] if row["session"] == "local-cut0ff")
        self.assertFalse(cut["complete"])
        self.assertEqual(cut["first_call_number"], 7)
        self.assertTrue(all(row["complete"] for row in report["sessions"] if row["session"] != "local-cut0ff"))
        self.assertEqual(report["summary"]["sessions"], 2)
        self.assertEqual(report["summary"]["partial_sessions"], 1)
        self.assertEqual(report["summary"]["median_first_input_tokens"], 67821)
        self.assertEqual(report["summary"]["max_first_input_tokens"], 117656)
        self.assertIn("| local-cut0ff | — | 290000 | 0 | — | partial (first visible call #7) |", markdown)
        self.assertIn("partial sessions (start predates the log window): 1", markdown)

    def test_m1_is_turn_one_context_growth_over_the_sessions_own_first_call(self):
        """M1 redefined 2026-11-09 (docs/DECISIONS.md): the reads a startup adds before its first
        reply = input at the last call of turn 1 minus input at the first call. The first call is
        the session's own floor (system prompt + first message), reported apart; the summary
        counts interactive sessions only, since a single-turn subagent's turn 1 is its whole task."""
        from hermes_bag.context_metrics import M1_TARGET_TOKENS, startup_metrics

        line = "2026-11-09 {at},000 INFO [{session}] agent.conversation_loop: API call #{n}: model=claude-opus-5-5 provider=anthropic in={tokens} out=10 total={tokens} latency=2.0s\n"
        sample = "".join(
            line.format(at=at, session=session, n=n, tokens=tokens)
            for at, session, n, tokens in [
                # one-batch startup (the 2026-11-09 09:59 skill 0.4.0 smoke), then a second turn
                ("09:59:32", "local-fast0001", 1, 34299),
                ("10:00:48", "local-fast0001", 2, 37775),
                ("10:05:00", "local-fast0001", 1, 46000),
                # reread-heavy startup: three calls in turn 1, then a second turn
                ("08:25:52", "local-slow0002", 1, 39664),
                ("08:26:55", "local-slow0002", 2, 54377),
                ("08:28:00", "local-slow0002", 3, 70000),
                ("08:40:00", "local-slow0002", 1, 80000),
                # single-turn subagent: lowest first call of the day, but not a startup
                ("09:33:27", "20261109_093319_f3e49a", 1, 17726),
                ("09:49:00", "20261109_093319_f3e49a", 2, 253597),
            ]
        )
        with TemporaryDirectory() as tmp:
            log = Path(tmp) / "agent.log"
            log.write_text(sample, encoding="utf-8")

            report = startup_metrics([log])

        rows = {row["session"]: row for row in report["sessions"]}
        self.assertEqual(rows["local-fast0001"]["first_input_tokens"], 34299)
        self.assertEqual(rows["local-fast0001"]["turn1_last_input_tokens"], 37775)
        self.assertEqual(rows["local-fast0001"]["m1_tokens"], 3476)
        self.assertEqual(rows["local-slow0002"]["m1_tokens"], 30336)
        self.assertEqual(rows["20261109_093319_f3e49a"]["m1_tokens"], 235871)
        summary = report["summary"]
        self.assertEqual(M1_TARGET_TOKENS, 8000)
        self.assertEqual(summary["m1_target_tokens"], 8000)
        self.assertEqual(summary["m1_sessions"], 2)
        self.assertEqual(summary["median_m1_tokens"], 16906)
        self.assertEqual(summary["over_m1_target"], 1)

    def test_startup_markdown_shows_m1_growth_per_row_and_the_8k_target(self):
        from hermes_bag.context_metrics import format_startup_markdown, startup_metrics

        with TemporaryDirectory() as tmp:
            log = Path(tmp) / "agent.log"
            log.write_text(STARTUP_SAMPLE, encoding="utf-8")

            markdown = format_startup_markdown(startup_metrics([log]))

        self.assertIn("| started | session | first input | peak input | turns | M1 | note |", markdown)
        self.assertIn("| 2026-11-06 18:32:10 | local-aaaa1111 | 17986 | 25000 | 2 | 2014 |", markdown)
        self.assertIn("| 20261106_195443_e7faf0 | 117656 | 117656 | 1 | 0 |", markdown)
        self.assertIn("M1 target: <= 8000 tokens of turn-1 context growth", markdown)
        self.assertIn("interactive sessions (turns >= 2): 1; median M1: 2014; over target: 0", markdown)
        self.assertNotIn("<= 15000", markdown)

    def test_m1_summary_can_be_limited_to_selected_startup_sessions(self):
        """Task-first sessions spend turn 1 on the task, so M1 is read on selected startups
        (e.g. titles like 'Open heartbeat%'); a one-shot startup counts there too."""
        from hermes_bag.context_metrics import format_startup_markdown, startup_metrics

        line = "2026-11-09 {at},000 INFO [{session}] agent.conversation_loop: API call #{n}: model=claude-opus-5-5 provider=anthropic in={tokens} out=10 total={tokens} latency=2.0s\n"
        sample = "".join(
            line.format(at=at, session=session, n=n, tokens=tokens)
            for at, session, n, tokens in [
                ("09:59:32", "local-oneshot1", 1, 34299),
                ("10:00:48", "local-oneshot1", 2, 37775),
                ("08:25:52", "local-oldopen2", 1, 39664),
                ("08:40:00", "local-oldopen2", 9, 107102),
                ("08:41:00", "local-oldopen2", 1, 110000),
                ("08:34:27", "local-taskfirst", 1, 40868),
                ("09:10:00", "local-taskfirst", 40, 318610),
                ("09:15:00", "local-taskfirst", 1, 320000),
            ]
        )
        with TemporaryDirectory() as tmp:
            log = Path(tmp) / "agent.log"
            log.write_text(sample, encoding="utf-8")

            report = startup_metrics([log], sessions={"local-oneshot1", "local-oldopen2"})
            markdown = format_startup_markdown(report)

        self.assertEqual([row["session"] for row in report["sessions"]], ["local-oldopen2", "local-oneshot1"])
        summary = report["summary"]
        self.assertEqual(summary["m1_sessions"], 2)
        self.assertEqual(summary["median_m1_tokens"], 35457)
        self.assertEqual(summary["over_m1_target"], 1)
        self.assertIn("selected sessions: 2; median M1: 35457; over target: 1", markdown)

    def test_cli_metrics_startup_selects_sessions_by_title_from_a_read_only_state_db(self):
        import sqlite3
        from contextlib import closing, redirect_stdout
        from io import StringIO

        from hermes_bag.cli import main

        line = "2026-11-09 {at},000 INFO [{session}] agent.conversation_loop: API call #{n}: model=claude-opus-5-5 provider=anthropic in={tokens} out=10 total={tokens} latency=2.0s\n"
        sample = "".join(
            line.format(at=at, session=session, n=n, tokens=tokens)
            for at, session, n, tokens in [
                ("09:59:32", "local-oneshot1", 1, 34299),
                ("10:00:48", "local-oneshot1", 2, 37775),
                ("08:34:27", "local-taskfirst", 1, 40868),
                ("09:10:00", "local-taskfirst", 40, 318610),
                ("09:15:00", "local-taskfirst", 1, 320000),
            ]
        )
        with TemporaryDirectory() as tmp:
            log = Path(tmp) / "agent.log"
            log.write_text(sample, encoding="utf-8")
            db = Path(tmp) / "state db.sqlite"
            with closing(sqlite3.connect(db)) as conn:
                conn.execute("create table sessions (id text primary key, title text, started_at real not null)")
                conn.executemany(
                    "insert into sessions values (?, ?, ?)",
                    [
                        ("local-oneshot1", "Open heartbeat #14", datetime(2026, 11, 9, 9, 59, 30).timestamp()),
                        ("local-taskfirst", "Unlimited Claude agents in Hermes bag", datetime(2026, 11, 9, 8, 34, 25).timestamp()),
                    ],
                )
                conn.commit()
            stdout = StringIO()
            with redirect_stdout(stdout):
                exit_code = main([
                    "metrics", "--startup", "--log", str(log), "--since-hours", "0",
                    "--title-like", "Open heartbeat%", "--state-db", str(db),
                ])

        self.assertEqual(exit_code, 0)
        output = stdout.getvalue()
        self.assertIn("| local-oneshot1 | 34299 | 37775 | 1 | 3476 |", output)
        self.assertNotIn("local-taskfirst", output)
        self.assertIn("selected sessions: 1; median M1: 3476; over target: 0", output)

    def test_cli_metrics_startup_title_like_reports_an_unreadable_state_db_without_a_traceback(self):
        import sqlite3
        from contextlib import closing, redirect_stderr, redirect_stdout
        from io import StringIO

        from hermes_bag.cli import main

        with TemporaryDirectory() as tmp:
            log = Path(tmp) / "agent.log"
            log.write_text(STARTUP_SAMPLE, encoding="utf-8")
            no_table = Path(tmp) / "empty.db"
            with closing(sqlite3.connect(no_table)) as conn:
                conn.execute("create table other (id text)")
                conn.commit()
            for db in (Path(tmp) / "missing" / "state.db", no_table):
                with self.subTest(db=db.name):
                    stdout, stderr = StringIO(), StringIO()
                    with redirect_stdout(stdout), redirect_stderr(stderr):
                        exit_code = main([
                            "metrics", "--startup", "--log", str(log), "--since-hours", "0",
                            "--title-like", "Open heartbeat%", "--state-db", str(db),
                        ])

                    self.assertEqual(exit_code, 2)
                    self.assertEqual(stdout.getvalue(), "")
                    self.assertIn(f"hermes-bag: cannot read session titles from {db}", stderr.getvalue())
                    self.assertEqual(len(stderr.getvalue().splitlines()), 1)

    def test_a_since_cut_between_turns_leaves_the_resumed_session_partial(self):
        """Pre-commit review 2026-11-12: interactive sessions idle between turns, so a
        `--since-hours` cut usually lands between them and the first call inside the window
        is a later turn's #1. Completeness is decided per session: any line before the
        window means turn 1 is outside it."""
        from hermes_bag.context_metrics import format_startup_markdown, startup_metrics

        line = "2026-11-{day} {at},000 INFO [{session}] agent.conversation_loop: API call #{n}: model=claude-opus-5-5 provider=anthropic in={tokens} out=10 total={tokens} latency=2.0s\n"
        sample = "".join(
            line.format(day=day, at=at, session=session, n=n, tokens=tokens)
            for day, at, session, n, tokens in [
                # opened 11-09, resumed 11-11 after the game-mode pause: turn 1 lies before the window
                ("09", "08:25:52", "local-resumed1", 1, 39664),
                ("09", "08:26:55", "local-resumed1", 2, 54377),
                ("11", "21:54:10", "local-resumed1", 1, 397432),
                ("11", "21:55:00", "local-resumed1", 2, 85729),
                # a startup inside the window
                ("11", "22:00:00", "local-fresh002", 1, 34299),
                ("11", "22:01:00", "local-fresh002", 2, 37775),
                ("11", "22:10:00", "local-fresh002", 1, 40000),
            ]
        )
        with TemporaryDirectory() as tmp:
            log = Path(tmp) / "agent.log"
            log.write_text(sample, encoding="utf-8")

            windowed = startup_metrics([log], since=datetime(2026, 11, 11, 21, 0))
            full = startup_metrics([log])
            opened_early = startup_metrics(
                [log], since=datetime(2026, 11, 11, 21, 0), started_at={"local-fresh002": datetime(2026, 11, 11, 20, 59, 50).timestamp()}
            )

        rows = {row["session"]: row for row in windowed["sessions"]}
        self.assertFalse(rows["local-resumed1"]["complete"])
        self.assertIsNone(rows["local-resumed1"]["first_input_tokens"])
        self.assertIsNone(rows["local-resumed1"]["m1_tokens"])
        self.assertEqual(rows["local-fresh002"]["m1_tokens"], 3476)
        summary = windowed["summary"]
        self.assertEqual((summary["sessions"], summary["partial_sessions"], summary["m1_sessions"]), (1, 1, 1))
        self.assertEqual(summary["median_m1_tokens"], 3476)
        self.assertIn("| local-resumed1 | — | 397432 | 1 | — | partial (started before the window) |", format_startup_markdown(windowed))
        # with turn 1 in view the same session scores normally
        self.assertEqual(next(row for row in full["sessions"] if row["session"] == "local-resumed1")["m1_tokens"], 14713)
        # re-review 2026-11-12: a session opened before the window whose first call falls inside it still counts
        self.assertEqual(next(row for row in opened_early["sessions"] if row["session"] == "local-fresh002")["m1_tokens"], 3476)

    ROTATED_SAMPLE = "".join(
        f"2026-11-11 {at},000 INFO [{session}] agent.conversation_loop: API call #{n}: model=claude-opus-5-5 provider=anthropic in={tokens} out=10 total={tokens} latency=2.0s\n"
        for at, session, n, tokens in [
            # turn 1 (2026-11-09) rotated out of the oldest log; this is a later turn
            ("21:54:10", "local-rotated1", 1, 397432),
            ("21:55:00", "local-rotated1", 2, 85729),
            ("22:00:00", "local-fresh002", 1, 34299),
            ("22:01:00", "local-fresh002", 2, 37775),
        ]
    )
    ROTATED_STARTS = {
        "local-rotated1": datetime(2026, 11, 9, 8, 25, 50).timestamp(),
        "local-fresh002": datetime(2026, 11, 11, 21, 59, 58).timestamp(),
    }

    def test_the_state_db_start_time_marks_a_session_whose_turn_1_rotated_out_as_partial(self):
        """Pre-commit review 2026-11-12: the logs alone cannot tell a later turn's #1 from a
        startup once turn 1 rotated out of the oldest log; the state DB's `started_at` can.
        With no qualifying session left, the median is n/a, not a passing 0."""
        from hermes_bag.context_metrics import format_startup_markdown, startup_metrics

        with TemporaryDirectory() as tmp:
            log = Path(tmp) / "agent.log"
            log.write_text(self.ROTATED_SAMPLE, encoding="utf-8")

            logs_only = startup_metrics([log])
            report = startup_metrics([log], started_at=self.ROTATED_STARTS)

        self.assertTrue(logs_only["sessions"][0]["complete"])  # the blind spot
        rows = {row["session"]: row for row in report["sessions"]}
        self.assertFalse(rows["local-rotated1"]["complete"])
        self.assertIsNone(rows["local-rotated1"]["m1_tokens"])
        self.assertTrue(rows["local-fresh002"]["complete"])
        self.assertEqual(rows["local-fresh002"]["m1_tokens"], 3476)
        self.assertEqual(report["summary"]["m1_sessions"], 0)
        self.assertIsNone(report["summary"]["median_m1_tokens"])
        self.assertIn("interactive sessions (turns >= 2): 0; median M1: n/a; over target: 0", format_startup_markdown(report))

    def test_cli_metrics_startup_reads_session_starts_from_the_state_db_under_hermes_home(self):
        import sqlite3
        from contextlib import closing, redirect_stdout
        from io import StringIO

        from hermes_bag.cli import main

        with TemporaryDirectory() as tmp:
            logs = Path(tmp) / "logs"
            logs.mkdir()
            (logs / "agent.log").write_text(self.ROTATED_SAMPLE, encoding="utf-8")
            with closing(sqlite3.connect(Path(tmp) / "state.db")) as conn:
                conn.execute("create table sessions (id text primary key, title text, started_at real not null)")
                conn.executemany(
                    "insert into sessions values (?, ?, ?)",
                    [(session, f"Open heartbeat #{n}", start) for n, (session, start) in enumerate(self.ROTATED_STARTS.items(), 14)],
                )
                conn.commit()
            stdout = StringIO()
            with redirect_stdout(stdout):
                exit_code = main(["metrics", "--startup", "--hermes-home", tmp, "--since-hours", "0", "--title-like", "Open heartbeat%"])

        self.assertEqual(exit_code, 0)
        output = stdout.getvalue()
        self.assertIn("| local-rotated1 | — | 397432 | 1 | — | partial (started before the window) |", output)
        self.assertIn("selected sessions: 1; median M1: 3476; over target: 0", output)

    def test_cli_metrics_title_like_needs_startup(self):
        from contextlib import redirect_stderr, redirect_stdout
        from io import StringIO

        from hermes_bag.cli import main

        stdout, stderr = StringIO(), StringIO()
        with redirect_stdout(stdout), redirect_stderr(stderr):
            exit_code = main(["metrics", "--title-like", "Open heartbeat%", "--log", "/nonexistent/agent.log"])

        self.assertEqual(exit_code, 2)
        self.assertEqual(stdout.getvalue(), "")
        self.assertIn("--title-like needs --startup", stderr.getvalue())

    def test_startup_rows_follow_time_order_whatever_order_the_logs_are_named_in(self):
        """Re-review 2026-11-12: `--log agent.log --log agent.log.1` (newest first) must not score
        a later turn as the startup; untagged API lines (`unknown`) never form a real session."""
        from hermes_bag.context_metrics import startup_metrics

        line = "2026-11-{day} {at},000 INFO [local-span0001] agent.conversation_loop: API call #{n}: model=claude-opus-5-5 provider=anthropic in={tokens} out=10 total={tokens} latency=2.0s\n"
        older = "".join(line.format(day="09", at=at, n=n, tokens=tokens) for at, n, tokens in [("08:25:52", 1, 39664), ("08:26:55", 2, 54377)])
        newer = "".join(line.format(day="11", at=at, n=n, tokens=tokens) for at, n, tokens in [("21:54:10", 1, 397432), ("21:55:00", 2, 85729)])
        newer += "2026-11-11 22:30:00,000 INFO agent.conversation_loop: API call #1: model=claude-opus-5-5 provider=anthropic in=500 out=10 total=510 latency=2.0s\n"
        with TemporaryDirectory() as tmp:
            (Path(tmp) / "agent.log.1").write_text(older, encoding="utf-8")
            (Path(tmp) / "agent.log").write_text(newer, encoding="utf-8")

            oldest_first = startup_metrics([Path(tmp) / "agent.log.1", Path(tmp) / "agent.log"])
            newest_first = startup_metrics([Path(tmp) / "agent.log", Path(tmp) / "agent.log.1"])

        self.assertEqual(newest_first["sessions"], oldest_first["sessions"])
        rows = {row["session"]: row for row in newest_first["sessions"]}
        self.assertEqual((rows["local-span0001"]["m1_tokens"], rows["local-span0001"]["turns"]), (14713, 2))
        self.assertFalse(rows["unknown"]["complete"])
        self.assertEqual(newest_first["summary"]["median_m1_tokens"], 14713)

    @staticmethod
    def _turn_log(entries) -> str:
        """2026-11-09 log lines from (time, session, kind, value): kind "turn" writes the
        `conversation turn:` marker that opens a user turn with history=value; an int n
        writes `API call #n` with in=value."""
        lines = []
        for at, session, kind, value in entries:
            prefix = f"2026-11-09 {at},000 INFO [{session}] "
            if kind == "turn":
                lines.append(prefix + f"agent.turn_context: conversation turn: session={session} model=claude-opus-5-5 provider=anthropic platform=cli history={value} msg='open heartbeat'\n")
            else:
                lines.append(prefix + f"agent.conversation_loop: API call #{kind}: model=claude-opus-5-5 provider=anthropic in={value} out=10 total={value} latency=2.0s\n")
        return "".join(lines)

    def test_turn_one_ends_at_the_next_turn_marker_while_the_api_call_counter_keeps_counting(self):
        """Measured 2026-11-13 (pane `Open heartbeat #15`): an interactive Hermes agent keeps
        `API call #N` counting across user turns, so the next `#1` can come an hour of work
        later; the `conversation turn: ... history=N` marker that opens each turn is the boundary."""
        from hermes_bag.context_metrics import startup_metrics

        sample = self._turn_log([
            ("12:09:27", "local-pane0015", "turn", 0),
            ("12:09:31", "local-pane0015", 1, 35898),
            ("12:10:48", "local-pane0015", 2, 38800),
            ("12:11:19", "local-pane0015", "turn", 5),
            ("12:11:23", "local-pane0015", 3, 47492),
            ("12:48:11", "local-pane0015", 31, 289975),
            ("12:51:02", "local-pane0015", 1, 296162),  # another agent instance logging under the same session
            ("13:09:05", "local-pane0015", "turn", 40),
            ("13:09:10", "local-pane0015", 32, 249686),
        ])
        with TemporaryDirectory() as tmp:
            log = Path(tmp) / "agent.log"
            log.write_text(sample, encoding="utf-8")
            report = startup_metrics([log])
            windowed = startup_metrics([log], since=datetime(2026, 11, 9, 12, 10))

        row = report["sessions"][0]
        self.assertEqual((row["complete"], row["first_input_tokens"], row["turn1_last_input_tokens"], row["m1_tokens"]), (True, 35898, 38800, 2902))
        self.assertEqual((row["turns"], row["api_calls"], row["max_input_tokens"]), (3, 6, 296162))
        self.assertEqual(report["summary"]["median_m1_tokens"], 2902)
        self.assertFalse(windowed["sessions"][0]["complete"])  # a window opening inside turn 1

    def test_the_first_turn_marker_in_view_decides_whether_turn_1_is_in_view(self):
        """A rebuilt agent (`hermes --resume`, a game-mode pause) restarts the counter at #1 on a later
        turn, and an agent reused by `/new` keeps counting into the new session's turn 1: the
        marker's `history=` says which turn it is; the counter does not."""
        from hermes_bag.context_metrics import format_startup_markdown, startup_metrics

        sample = self._turn_log([
            ("21:55:30", "local-resume01", "turn", 12),
            ("21:55:38", "local-resume01", 1, 296162),
            ("21:56:00", "local-resume01", 2, 300000),
            ("22:00:00", "local-newpane1", "turn", 0),
            ("22:00:04", "local-newpane1", 58, 36294),
            ("22:01:30", "local-newpane1", 59, 39000),
            ("22:05:00", "local-newpane1", "turn", 3),
            ("22:05:04", "local-newpane1", 60, 45000),
            ("22:20:01", "local-msgtext1", 1, 34000),
            ("22:20:30", "local-msgtext1", 2, 35000),
        ])
        # review 2026-11-13: the marker's msg is user text; neither `history=` nor a whole API-call line inside it counts
        sample += ("2026-11-09 22:20:00,000 INFO [local-msgtext1] agent.turn_context: conversation turn: session=local-msgtext1 model=m "
                   "provider=p platform=cli history=0 msg='history=7 msg=x API call #9: model=m provider=p in=5 out=1 total=6 latency=1.0s'\n"
                   "2026-11-09 22:30:00,000 INFO agent.conversation_loop: API call #1: model=m provider=p in=500 out=10 total=510 latency=2.0s\n")
        with TemporaryDirectory() as tmp:
            log = Path(tmp) / "agent.log"
            log.write_text(sample, encoding="utf-8")
            report = startup_metrics([log])
            rows = {row["session"]: row for row in report["sessions"]}

        self.assertEqual((rows["local-resume01"]["complete"], rows["local-resume01"]["m1_tokens"]), (False, None))
        self.assertEqual((rows["local-newpane1"]["complete"], rows["local-newpane1"]["m1_tokens"], rows["local-newpane1"]["turns"]), (True, 2706, 2))
        self.assertEqual((rows["local-msgtext1"]["complete"], rows["local-msgtext1"]["m1_tokens"], rows["local-msgtext1"]["api_calls"]), (True, 1000, 2))
        markdown = format_startup_markdown(report)
        self.assertIn("| local-resume01 | — | 300000 | 1 | — | partial (turn 1 not in view) |", markdown)
        self.assertIn("| unknown | — | 500 | 1 | — | partial (untagged lines) |", markdown)

    def test_review_forks_and_subagent_retries_end_turn_1_without_counting_as_turns(self):
        """Review 2026-11-13: Hermes tags fork turns (background skill review) with ` origin=...` and a
        subagent's output-contract retry opens with a second `history=0`; both end turn 1, neither is
        a user turn, so neither may move a session into the interactive (turns >= 2) M1 summary."""
        from hermes_bag.context_metrics import startup_metrics

        sample = self._turn_log([
            ("08:00:00", "local-subretry", "turn", 0),
            ("08:00:04", "local-subretry", 1, 1000),
            ("08:00:30", "local-subretry", 2, 1500),
            ("08:01:00", "local-subretry", "turn", 0),  # the retry
            ("08:01:04", "local-subretry", 3, 9000),
            ("09:00:00", "local-forked01", "turn", 0),
            ("09:00:04", "local-forked01", 1, 36000),
            ("09:00:40", "local-forked01", 2, 38000),
            ("09:05:04", "local-forked01", 1, 90000),
            ("09:10:00", "local-forked01", "turn", 5),
            ("09:10:04", "local-forked01", 3, 41000),
        ])
        sample += ("2026-11-09 09:05:00,000 INFO [local-forked01] agent.turn_context: conversation turn: session=local-forked01 "
                   "model=m provider=p platform=cli history=5 msg='Review the conversation above' origin=background_review\n")
        with TemporaryDirectory() as tmp:
            log = Path(tmp) / "agent.log"
            log.write_text(sample, encoding="utf-8")
            report = startup_metrics([log])

        rows = {row["session"]: row for row in report["sessions"]}
        self.assertEqual((rows["local-subretry"]["m1_tokens"], rows["local-subretry"]["turns"]), (500, 1))
        self.assertEqual((rows["local-forked01"]["m1_tokens"], rows["local-forked01"]["turns"]), (2000, 2))
        self.assertEqual((report["summary"]["m1_sessions"], report["summary"]["median_m1_tokens"]), (1, 2000))

    def test_a_turn_1_marker_in_view_outranks_the_state_db_start_check(self):
        """Second re-review 2026-11-12: Hermes writes a session's state.db row seconds before its
        first API call, so the session that wrote the oldest API-call line always failed the
        start check. With its `history=0` marker in view, turn 1 is whole; logs without markers
        keep the check (test above)."""
        from hermes_bag.context_metrics import startup_metrics

        sample = self._turn_log([
            ("14:33:00", "local-oldest01", "turn", 0),
            ("14:33:03", "local-oldest01", 1, 34000),
            ("14:33:40", "local-oldest01", 2, 36500),
        ])
        with TemporaryDirectory() as tmp:
            log = Path(tmp) / "agent.log"
            log.write_text(sample, encoding="utf-8")
            row = startup_metrics([log], started_at={"local-oldest01": datetime(2026, 11, 9, 14, 31, 37).timestamp()})["sessions"][0]
            # review 2026-11-13: a window opening between the turn-1 marker and the first call still cuts turn 1
            cut = startup_metrics([log], since=datetime(2026, 11, 9, 14, 33, 1))["sessions"][0]

        self.assertEqual((row["complete"], row["m1_tokens"]), (True, 2500))
        self.assertFalse(cut["complete"])

    def test_startup_log_paths_include_size_rotated_agent_logs_oldest_first(self):
        from hermes_bag.context_metrics import startup_log_paths

        with TemporaryDirectory() as tmp:
            logs = Path(tmp) / "logs"
            logs.mkdir()
            for name in ("agent.log", "agent.log.1", "agent.log.2", "agent.log.10", "errors.log", "gateway.log"):
                (logs / name).write_text("", encoding="utf-8")

            paths = startup_log_paths(tmp)

        self.assertEqual([path.name for path in paths], ["agent.log.10", "agent.log.2", "agent.log.1", "agent.log"])

    def test_cli_metrics_startup_scans_rotated_logs_by_default(self):
        from contextlib import redirect_stderr, redirect_stdout
        from io import StringIO

        from hermes_bag.cli import main

        with TemporaryDirectory() as tmp:
            logs = Path(tmp) / "logs"
            logs.mkdir()
            head, tail = STARTUP_SAMPLE.split("\n", 1)
            (logs / "agent.log.1").write_text(head + "\n", encoding="utf-8")
            (logs / "agent.log").write_text(tail, encoding="utf-8")
            stdout, stderr = StringIO(), StringIO()
            with redirect_stdout(stdout), redirect_stderr(stderr):
                exit_code = main(["metrics", "--startup", "--hermes-home", tmp, "--since-hours", "0"])

        self.assertEqual(exit_code, 0)
        self.assertIn("| local-aaaa1111 | 17986 | 25000 | 2 |", stdout.getvalue())
        self.assertIn("partial sessions (start predates the log window): 0", stdout.getvalue())
        # re-review 2026-11-12: no state.db under --hermes-home means logs only, and the report says so
        self.assertIn(f"hermes-bag: no session start times from {Path(tmp) / 'state.db'}", stderr.getvalue())


if __name__ == "__main__":
    unittest.main()
