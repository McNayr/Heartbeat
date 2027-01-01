#!/usr/bin/env python3
"""Tests for standing_checks.py. Each result type has its known-bad case."""
import contextlib
import io
import json
import os
import sys
import tempfile
import time
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from threading import Thread
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import standing_checks as sc  # noqa: E402


def command(code, **extra):
    return dict({"type": "command", "commands": [["bash", "-c", code]]}, **extra)


def check(probe, cid="t", **extra):
    return dict({"id": cid, "question": "q?", "severity": "high", "every": "1h", "probe": probe}, **extra)


class Temp(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)

    def result(self, probe, **extra):
        return sc.answer(check(probe, **extra))[0]


class Results(Temp):
    def test_command_pass_and_known_bad_fail(self):
        self.assertEqual(self.result(command("exit 0")), "pass")
        self.assertEqual(self.result(command("exit 1")), "fail")

    def test_one_bad_command_fails_the_row(self):
        probe = {"type": "command", "commands": [["true"], ["false"], ["true"]]}
        self.assertEqual(self.result(probe), "fail")

    def test_unrunnable_commands_are_unknown(self):
        self.assertEqual(self.result({"type": "command", "commands": [["/no/such/program"]]}), "unknown")
        self.assertEqual(self.result(command("/no/such/program")), "unknown")  # exit 127
        self.assertEqual(self.result(command("kill -9 $$")), "unknown")
        self.assertEqual(self.result(command("exit 2", unknown_exit=[2])), "unknown")
        self.assertEqual(self.result({"type": "command", "commands": []}), "unknown")

    def test_timeout_is_unknown_and_kills_children(self):
        start = time.monotonic()
        self.assertEqual(self.result(command("sleep 30; true"), timeout=1), "unknown")
        self.assertLess(time.monotonic() - start, 10)

    def test_bad_probe_is_unknown(self):
        self.assertEqual(self.result({"type": "nonsense"}), "unknown")
        self.assertEqual(self.result(None), "unknown")
        self.assertEqual(self.result({"type": "disk_free"}), "unknown")  # missing fields

    def test_disk(self):
        probe = {"type": "disk_free", "path": str(self.tmp), "min_percent": 0}
        self.assertEqual(self.result(probe), "pass")
        self.assertEqual(self.result(dict(probe, min_percent=100)), "fail")
        self.assertEqual(self.result(dict(probe, path=str(self.tmp / "gone"))), "unknown")

    def test_unit_running(self):
        probe = {"type": "unit_running", "unit": "x.service", "cgroup_root": str(self.tmp)}
        self.assertEqual(self.result(probe), "fail")  # no cgroup for it
        procs = self.tmp / "app.slice" / "x.service" / "cgroup.procs"
        procs.parent.mkdir(parents=True)
        procs.write_text("")
        self.assertEqual(self.result(probe), "fail")  # empty cgroup
        procs.write_text("123\n")
        self.assertEqual(self.result(probe), "pass")
        self.assertEqual(self.result(dict(probe, cgroup_root=str(self.tmp / "gone"))), "unknown")

    def test_timer_ran(self):
        stamp = self.tmp / "stamp"
        probe = {"type": "timer_ran", "timer": "x.timer", "stamp": str(stamp), "max_age": "26h"}
        self.assertEqual(self.result(probe), "unknown")
        stamp.touch()
        self.assertEqual(self.result(probe), "pass")
        old = time.time() - 27 * 3600
        os.utime(stamp, (old, old))
        self.assertEqual(self.result(probe), "fail")

    def test_backup_status(self):
        path = self.tmp / "status.json"
        probe = {"type": "backup_status", "path": str(path), "max_age": "26h"}

        def write(when, push_ok=True):
            stamp = time.strftime("%Y-%m-%d %H:%M", time.localtime(when))
            path.write_text(json.dumps({"last_build": {"time": stamp, "ok": True},
                                        "last_push": {"time": stamp, "ok": push_ok}}))

        self.assertEqual(self.result(probe), "unknown")  # no file
        write(time.time())
        self.assertEqual(self.result(probe), "pass")
        write(time.time(), push_ok=False)
        self.assertEqual(self.result(probe), "fail")
        write(time.time() - 27 * 3600)
        self.assertEqual(self.result(probe), "fail")
        path.write_text("{}")
        self.assertEqual(self.result(probe), "unknown")

    def test_http(self):
        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(200 if self.path == "/ok" else 500)
                self.end_headers()

            def log_message(self, *args):
                pass

        server = HTTPServer(("127.0.0.1", 0), Handler)
        Thread(target=server.serve_forever, daemon=True).start()
        url = f"http://127.0.0.1:{server.server_port}"
        try:
            self.assertEqual(self.result({"type": "http", "url": url + "/ok"}), "pass")
            self.assertEqual(self.result({"type": "http", "url": url + "/bad"}), "fail")
        finally:
            server.shutdown()
            server.server_close()
        self.assertEqual(self.result({"type": "http", "url": url + "/ok"}), "fail")  # nothing listening
        self.assertEqual(self.result({"type": "http", "url": "not a url"}), "unknown")


class Findings(Temp):
    def go(self, probe, now, **kw):
        return sc.run([check(probe)], self.tmp, now=now, **kw)

    def test_fail_opens_unknown_keeps_open_only_pass_closes(self):
        report = self.go(command("exit 1"), 1000)
        self.assertEqual([f["result"] for f in report["findings"]], ["fail"])
        report = self.go(command("exit 127"), 10000)
        finding = report["findings"][0]
        self.assertEqual((finding["result"], finding["opened"], finding["count"]), ("unknown", 1000, 2))
        report = self.go(command("exit 0"), 20000)
        self.assertEqual((report["findings"], report["resolved"]), ([], ["t"]))
        events = [json.loads(line)["event"] for line in (self.tmp / "findings.jsonl").read_text().splitlines()]
        self.assertEqual(events, ["open", "resolve"])

    def test_unknown_alone_opens_a_finding(self):
        self.assertEqual(self.go(command("exit 127"), 1000)["findings"][0]["result"], "unknown")

    def test_not_due_is_not_run_and_the_finding_stays(self):
        self.go(command("exit 1"), 1000)
        report = self.go(command("exit 0"), 1060)
        self.assertEqual((report["ran"], len(report["findings"])), ([], 1))
        self.assertEqual(len(self.go(command("exit 0"), 1060, ids=["t"])["ran"]), 1)

    def test_due_after_cadence_and_with_all(self):
        self.go(command("exit 0"), 1000)
        self.assertEqual(len(self.go(command("exit 0"), 1000 + 3600)["ran"]), 1)
        self.assertEqual(len(self.go(command("exit 0"), 1000 + 3601, run_all=True)["ran"]), 1)

    def test_removed_check_keeps_its_finding(self):
        self.go(command("exit 1"), 1000)
        report = sc.run([check(command("exit 0"), cid="other")], self.tmp, now=2000)
        self.assertEqual([f["id"] for f in report["findings"]], ["t"])

    def test_corrupt_state_is_an_error_not_a_clean_slate(self):
        (self.tmp / "state.json").write_text("{not json")
        with self.assertRaises(sc.EngineError):
            self.go(command("exit 0"), 1000)
        self.assertEqual((self.tmp / "state.json").read_text(), "{not json")


class Cli(Temp):
    def cli(self, probe, *args):
        config = self.tmp / "checks.json"
        config.write_text(json.dumps({"checks": [check(probe)]}))
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.dict(os.environ, {"XDG_STATE_HOME": str(self.tmp / "state")}), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = sc.main(["--config", str(config), "--all", *args])
        return code, out.getvalue(), err.getvalue()

    def test_exit_codes_and_json(self):
        self.assertEqual(self.cli(command("exit 0"))[0], 0)
        code, out, _ = self.cli(command("exit 1"), "--json")
        self.assertEqual((code, json.loads(out)["findings"][0]["result"]), (1, "fail"))
        self.assertTrue((self.tmp / "state/heartbeat/standing-checks/state.json").exists())

    def test_cron_is_silent_when_clear_and_speaks_when_not(self):
        self.assertEqual(self.cli(command("exit 0"), "--cron")[:2], (0, ""))
        code, out, _ = self.cli(command("exit 127"), "--cron")
        self.assertEqual(code, 0)
        self.assertIn("UNKNOWN", out)
        self.assertIn("closed by a pass", self.cli(command("exit 0"), "--cron")[1])

    def test_bad_config_exits_2(self):
        config = self.tmp / "bad.json"
        for text in ("{", '{"checks": []}', json.dumps({"checks": [check(None), check(None)]})):
            config.write_text(text)
            with contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(sc.main(["--config", str(config)]), 2, text)

    def test_shipped_checks_load_and_use_known_probes(self):
        checks = sc.load_checks(sc.CONFIG)
        self.assertTrue(5 <= len(checks) <= 8)
        self.assertLessEqual({c["probe"]["type"] for c in checks}, set(sc.PROBES))


if __name__ == "__main__":
    unittest.main()
