"""Tests for the program-status Hermes plugin (OSC 7501 Program Status reports).

Run from the repo root with:
    python3 -m unittest discover -s integrations/hermes/plugins/program-status/tests -v
"""
from __future__ import annotations

import base64
import importlib.util
import sys
import types
import unittest
from pathlib import Path
from unittest import mock

PLUGIN_DIR = Path(__file__).resolve().parent.parent


def _load_plugin():
    spec = importlib.util.spec_from_file_location("program_status_plugin", PLUGIN_DIR / "__init__.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _msg_of(report: bytes) -> str | None:
    """The decoded ``msg`` of one OSC 7501 report (None when it carries none)."""
    for pair in report[len(b"\x1b]7501;"):-len(b"\x1b\\")].split(b":"):
        if pair.startswith(b"msg="):
            return base64.b64decode(pair[len(b"msg="):]).decode("utf-8")
    return None


def _mask_secret(text: str) -> str:
    return text.replace("sk-live-123456", "***")


class EncodeReportTests(unittest.TestCase):
    def setUp(self):
        self.plugin = _load_plugin()

    def test_working_report_is_state_and_app_pairs_between_osc_and_st(self):
        self.assertEqual(
            self.plugin.encode_report("working", app="hermes"),
            b"\x1b]7501;state=working:app=hermes\x1b\\",
        )

    def test_msg_is_base64_of_one_line_without_control_characters(self):
        report = self.plugin.encode_report("done", app="hermes", msg="Tests pass\n\t3 files\x07 changed")
        # "Tests pass 3 files changed" -> newline/tab collapsed to one space, BEL dropped
        self.assertEqual(report, b"\x1b]7501;state=done:app=hermes:msg=VGVzdHMgcGFzcyAzIGZpbGVzIGNoYW5nZWQ=\x1b\\")

    def test_kind_is_sent_only_with_blocked(self):
        self.assertIn(b":kind=permission:", self.plugin.encode_report("blocked", kind="permission"))
        self.assertNotIn(b"kind=", self.plugin.encode_report("working", kind="permission"))

    def test_unknown_state_or_kind_raises(self):
        with self.assertRaises(ValueError):
            self.plugin.encode_report("busy")
        with self.assertRaises(ValueError):
            self.plugin.encode_report("blocked", kind="approval")

    def test_long_msg_is_truncated_to_max_chars_before_encoding(self):
        report = self.plugin.encode_report("working", app=None, msg="x" * 500, max_msg_chars=8)
        self.assertEqual(report, b"\x1b]7501;state=working:msg=eHh4eHh4eHg=\x1b\\")



class ResolveTtyTests(unittest.TestCase):
    def setUp(self):
        self.plugin = _load_plugin()
        import tempfile
        self.tmp = Path(tempfile.mkdtemp(prefix="hermes-verify-program-status-"))
        self.addCleanup(lambda: __import__("shutil").rmtree(self.tmp, ignore_errors=True))

    def test_client_env_program_status_tty_wins_when_it_exists(self):
        tty = self.tmp / "pts7"
        tty.write_bytes(b"")
        got = self.plugin.resolve_tty("sess-1", client_env={"PROGRAM_STATUS_TTY": str(tty)},
                                      hermes_home=self.tmp, hc_tty=lambda _tid: "/never/called")
        self.assertEqual(got, str(tty))

    def test_breadcrumb_maps_session_back_to_its_tty_device(self):
        crumbs = self.tmp / "terminal-sessions"
        crumbs.mkdir()
        (crumbs / "tty-dev-pts-3").write_text('{"session_id": "other", "cwd": "/x", "ts": 1}')
        (crumbs / "tty-dev-pts-12").write_text('{"session_id": "sess-1", "cwd": "/x", "ts": 1}')
        got = self.plugin.resolve_tty("sess-1", client_env={}, hermes_home=self.tmp,
                                      exists=lambda p: p == "/dev/pts/12")
        self.assertEqual(got, "/dev/pts/12")

    def test_hc_terminal_id_is_used_only_as_last_resort(self):
        seen = []

        def fake_hc_tty(terminal_id):
            seen.append(terminal_id)
            return "/dev/pts/40"

        got = self.plugin.resolve_tty("sess-1", client_env={"HC_TERMINAL_ID": "t9"}, hermes_home=self.tmp,
                                      hc_tty=fake_hc_tty, exists=lambda p: p == "/dev/pts/40")
        self.assertEqual(got, "/dev/pts/40")
        self.assertEqual(seen, ["t9"])

    def test_nothing_known_gives_none_without_calling_hc(self):
        got = self.plugin.resolve_tty("sess-1", client_env={}, hermes_home=self.tmp,
                                      hc_tty=lambda _tid: self.fail("hc must not be called"))
        self.assertIsNone(got)


class ReporterTests(unittest.TestCase):
    def setUp(self):
        self.plugin = _load_plugin()
        self.writes = []
        self.reporter = self.plugin.Reporter(
            resolve=lambda session_id: "/dev/pts/5" if session_id == "s1" else None,
            write=lambda path, data: self.writes.append((path, data)),
        )

    def test_report_writes_encoded_record_to_the_sessions_tty(self):
        self.reporter.report("s1", "working", msg="Fix the bug")
        self.assertEqual(self.writes, [("/dev/pts/5", self.plugin.encode_report("working", msg="Fix the bug"))])

    def test_identical_consecutive_reports_are_sent_once(self):
        self.reporter.report("s1", "working", msg="Fix the bug")
        self.reporter.report("s1", "working", msg="Fix the bug")
        self.reporter.report("s1", "done")
        self.assertEqual([d for _p, d in self.writes],
                         [self.plugin.encode_report("working", msg="Fix the bug"), self.plugin.encode_report("done")])

    def test_sessions_without_a_tty_are_silent(self):
        self.reporter.report("unknown", "working")
        self.assertEqual(self.writes, [])

    def test_state_of_a_session_is_remembered_until_forgotten(self):
        self.reporter.report("s1", "done")
        self.assertEqual(self.reporter.state("s1"), "done")
        self.reporter.forget("s1")
        self.assertIsNone(self.reporter.state("s1"))


class HookMappingTests(unittest.TestCase):
    """Hermes hook payloads -> OSC 7501 states (the keys are the ones hooks.md documents)."""

    def setUp(self):
        self.plugin = _load_plugin()
        self.sent = []
        reporter = self.plugin.Reporter(resolve=lambda _sid: "/dev/pts/5",
                                        write=lambda _p, data: self.sent.append(data))
        self.hooks = self.plugin.build_hooks(reporter, redact=lambda text: text)  # Hermes' redaction: see ApprovalHookTests
        self.reporter = reporter

    def states(self):
        return [d.split(b";")[1].split(b":")[0].split(b"=")[1].decode() for d in self.sent]

    def test_turn_start_reports_working_with_the_prompt_as_message(self):
        self.assertIsNone(self.hooks["pre_llm_call"](session_id="s1", user_message="Fix the bug\nplease", platform="cli"))
        self.assertEqual(self.sent, [self.plugin.encode_report("working", msg="Fix the bug please")])

    def test_completed_turn_reports_done_failed_error_interrupted_idle(self):
        self.hooks["on_session_end"](session_id="s1", completed=True, failed=False, interrupted=False, platform="cli")
        self.hooks["pre_llm_call"](session_id="s1", user_message="again", platform="cli")
        self.hooks["on_session_end"](session_id="s1", completed=False, failed=True, interrupted=False, platform="cli")
        self.hooks["pre_llm_call"](session_id="s1", user_message="once more", platform="cli")
        self.hooks["on_session_end"](session_id="s1", completed=False, failed=False, interrupted=True, platform="cli")
        self.assertEqual(self.states(), ["done", "working", "error", "working", "idle"])

    def test_reply_text_becomes_the_done_message_and_session_end_keeps_it(self):
        self.hooks["post_llm_call"](session_id="s1", assistant_response="OK\nmore", platform="cli")
        self.hooks["on_session_end"](session_id="s1", completed=True, failed=False, interrupted=False, platform="cli")
        self.assertEqual(self.sent, [self.plugin.encode_report("done", msg="OK more")])

    def test_human_input_request_blocks_with_the_matching_kind(self):
        self.hooks["on_human_input_request"](session_id="s1", kind="approval", prompt="Run rm -rf build?", platform="cli")
        self.hooks["on_human_input_resolved"](session_id="s1", kind="approval", prompt="x", outcome="answered", platform="cli")
        self.hooks["on_human_input_request"](session_id="s1", kind="clarify", prompt="Which branch?", platform="cli")
        self.hooks["on_human_input_resolved"](session_id="s1", kind="clarify", prompt="x", outcome="answered", platform="cli")
        self.hooks["on_human_input_request"](session_id="s1", kind="sudo", prompt="[sudo] password", platform="cli")
        self.assertEqual(self.sent[0], self.plugin.encode_report("blocked", kind="permission", msg="Run rm -rf build?"))
        self.assertEqual(self.sent[2], self.plugin.encode_report("blocked", kind="question", msg="Which branch?"))
        self.assertEqual(self.sent[4], self.plugin.encode_report("blocked", kind="auth", msg="[sudo] password"))
        self.assertEqual(self.states(), ["blocked", "working", "blocked", "working", "blocked"])

    def test_interrupt_reports_idle_by_session_key(self):
        self.hooks["pre_llm_call"](session_id="s1", user_message="go", platform="cli")
        self.hooks["agent_loop_stopped"](session_key="s1", platform="cli", reason="user_interrupt")
        self.assertEqual(self.states(), ["working", "idle"])

    def test_session_end_without_outcome_flags_sends_nothing(self):
        self.hooks["on_session_end"](session_id="s1", platform="cli", reason="cli_exit")
        self.assertEqual(self.sent, [])

    def test_reset_and_finalize_forget_the_session(self):
        self.hooks["pre_llm_call"](session_id="s1", user_message="go", platform="cli")
        self.hooks["on_session_finalize"](session_id="s1", platform="cli")
        self.assertIsNone(self.reporter.state("s1"))

    def test_register_registers_every_hook_in_the_mapping(self):
        registered = {}

        class Ctx:
            def register_hook(self, name, callback):
                registered[name] = callback

        self.plugin.register(Ctx())
        self.assertEqual(set(registered), set(self.plugin.build_hooks(self.reporter)))


class BackgroundSubagentTests(unittest.TestCase):
    """A turn that ends while its subagents still run keeps the pane `working` until the last one stops."""

    def setUp(self):
        self.plugin = _load_plugin()
        self.sent = []
        self.reporter = self.plugin.Reporter(resolve=lambda _sid: "/dev/pts/5",
                                             write=lambda _p, data: self.sent.append(data))
        self.hooks = self.plugin.build_hooks(self.reporter, redact=lambda text: text)

    def start(self, child, parent="s1"):
        self.hooks["subagent_start"](parent_session_id=parent, parent_turn_id="turn-1", parent_subagent_id=None,
                                     child_session_id=child, child_subagent_id="sa-" + child,
                                     child_role="leaf", child_goal="read a slice")

    def stop(self, child, parent="s1"):
        self.hooks["subagent_stop"](parent_session_id=parent, parent_turn_id="turn-1", child_session_id=child,
                                    child_role="leaf", child_summary="done", child_status="completed",
                                    tool_call_history=[], duration_ms=1000)

    def test_turn_end_with_live_subagents_stays_working_and_says_how_many(self):
        self.hooks["pre_llm_call"](session_id="s1", user_message="compare", platform="cli")
        self.start("c1")
        self.start("c2")
        self.hooks["post_llm_call"](session_id="s1", assistant_response="Five readers are out.", platform="cli")
        self.hooks["on_session_end"](session_id="s1", completed=True, failed=False, interrupted=False, platform="cli")
        self.assertEqual(self.reporter.state("s1"), "working")
        self.assertEqual(_msg_of(self.sent[-1]), "2 subagents running in the background")

    def test_last_subagent_stopping_reports_done_with_the_turns_reply(self):
        self.hooks["pre_llm_call"](session_id="s1", user_message="compare", platform="cli")
        self.start("c1")
        self.start("c2")
        self.hooks["post_llm_call"](session_id="s1", assistant_response="Readers are out.", platform="cli")
        self.stop("c1")
        self.assertEqual(_msg_of(self.sent[-1]), "1 subagent running in the background")
        self.stop("c2")
        self.assertEqual(self.sent[-1], self.plugin.encode_report("done", msg="Readers are out."))

    def test_subagents_finishing_inside_the_turn_leave_it_working(self):
        self.hooks["pre_llm_call"](session_id="s1", user_message="compare", platform="cli")
        self.start("c1")
        self.stop("c1")
        self.assertEqual(self.reporter.state("s1"), "working")
        self.hooks["post_llm_call"](session_id="s1", assistant_response="All in.", platform="cli")
        self.assertEqual(self.sent[-1], self.plugin.encode_report("done", msg="All in."))

    def test_a_new_turn_while_subagents_run_then_ends_working_again(self):
        self.start("c1")
        self.hooks["post_llm_call"](session_id="s1", assistant_response="out", platform="cli")
        self.hooks["pre_llm_call"](session_id="s1", user_message="ok, tell me when ready", platform="cli")
        self.hooks["post_llm_call"](session_id="s1", assistant_response="Will do.", platform="cli")
        self.assertEqual(self.reporter.state("s1"), "working")
        self.stop("c1")
        self.assertEqual(self.sent[-1], self.plugin.encode_report("done", msg="Will do."))

    def test_subagents_of_other_sessions_do_not_count(self):
        self.start("c9", parent="s2")
        self.hooks["post_llm_call"](session_id="s1", assistant_response="done here", platform="cli")
        self.assertEqual(self.reporter.state("s1"), "done")

    def test_interrupt_and_forget_drop_the_subagents(self):
        self.start("c1")
        self.hooks["agent_loop_stopped"](session_key="s1", platform="cli", reason="user_interrupt")
        self.hooks["post_llm_call"](session_id="s1", assistant_response="stopped", platform="cli")
        self.assertEqual(self.reporter.state("s1"), "done")
        self.start("c2")
        self.hooks["on_session_finalize"](session_id="s1", platform="cli")
        self.stop("c2")  # a late stop for a forgotten session sends nothing
        self.assertIsNone(self.reporter.state("s1"))

    def test_a_stop_without_a_start_is_ignored(self):
        self.hooks["post_llm_call"](session_id="s1", assistant_response="done", platform="cli")
        before = list(self.sent)
        self.stop("never-started")
        self.assertEqual(self.sent, before)


class ApprovalMessageTests(unittest.TestCase):
    """The blocked msg of an approval: "<description>: <command>", the command redacted, or no command."""

    def setUp(self):
        self.plugin = _load_plugin()

    def test_description_then_the_redacted_command(self):
        msg = self.plugin.approval_message("recursive delete", "rm -rf build --token sk-live-123456", redact=_mask_secret)
        self.assertEqual(msg, "recursive delete: rm -rf build --token ***")

    def test_a_failing_redaction_never_lets_the_command_through(self):
        def broken(_text):
            raise RuntimeError("redaction broke")

        for redact in (broken, lambda _t: "", lambda _t: None):
            msg = self.plugin.approval_message("recursive delete", "rm -rf build --token sk-live-123456", redact=redact)
            self.assertEqual(msg, "recursive delete")

    def test_missing_description_or_command(self):
        self.assertEqual(self.plugin.approval_message("", "ls -la", redact=str), "Approval needed: ls -la")
        self.assertEqual(self.plugin.approval_message("recursive delete", "  ", redact=str), "recursive delete")
        self.assertEqual(self.plugin.approval_message(None, None, redact=str), "Approval needed")

    def test_the_default_redaction_is_hermes_forced_approval_redaction(self):
        calls = []
        fake = types.ModuleType("agent.redact")

        def redact_approval_display(text, *, force=False, prose=False):
            calls.append((text, force))
            return _mask_secret(str(text))

        fake.redact_approval_display = redact_approval_display
        with mock.patch.dict(sys.modules, {"agent": types.ModuleType("agent"), "agent.redact": fake}):
            msg = self.plugin.approval_message("recursive delete", "rm -rf build --token sk-live-123456")
        self.assertEqual(msg, "recursive delete: rm -rf build --token ***")
        self.assertIn(("rm -rf build --token sk-live-123456", True), calls)

    def test_without_hermes_redaction_the_command_is_left_out(self):
        with mock.patch.dict(sys.modules, {"agent": None, "agent.redact": None}):
            msg = self.plugin.approval_message("recursive delete", "rm -rf build --token sk-live-123456")
        self.assertEqual(msg, "recursive delete")


class ApprovalHookTests(unittest.TestCase):
    """pre_approval_request -> blocked/permission with "<description>: <command>" (<= 200 chars)."""

    def setUp(self):
        self.plugin = _load_plugin()
        self.sent = []
        reporter = self.plugin.Reporter(resolve=lambda _sid: "/dev/pts/5", write=lambda _p, data: self.sent.append(data))
        self.hooks = self.plugin.build_hooks(reporter, redact=_mask_secret)

    def approval(self, command="rm -rf build --token sk-live-123456", description="recursive delete", **extra):
        payload = dict(command=command, description=description, pattern_key="rm_rf", pattern_keys=["rm_rf"],
                       session_key="s1", surface="cli", turn_id="turn-1", tool_call_id="call-1")
        payload.update(extra)
        self.hooks["pre_approval_request"](**payload)

    def test_an_approval_blocks_with_the_description_and_the_redacted_command(self):
        self.approval()
        self.assertEqual(len(self.sent), 1)
        self.assertIn(b":kind=permission:", self.sent[0])
        self.assertEqual(_msg_of(self.sent[0]), "recursive delete: rm -rf build --token ***")
        self.assertNotIn(b"sk-live", b"".join(self.sent))
        self.assertNotIn(base64.b64encode(b"sk-live-123456"), b"".join(self.sent))

    def test_the_approval_message_is_one_line_cut_to_200_characters(self):
        self.approval(command="python3 -c 'import os\nprint(1)'\t" + "x" * 400)
        msg = _msg_of(self.sent[0])
        self.assertEqual(len(msg), 200)
        self.assertTrue(msg.startswith("recursive delete: python3 -c 'import os print(1)' xxx"))

    def test_the_cli_approval_prompt_does_not_replace_the_approval_message(self):
        # Classic CLI order: pre_approval_request, then on_human_input_request(kind=approval) for the same prompt.
        self.approval()
        self.hooks["on_human_input_request"](session_id="s1", kind="approval", prompt="rm -rf build --token ***", platform="cli")
        self.assertEqual([_msg_of(d) for d in self.sent], ["recursive delete: rm -rf build --token ***"])
        self.hooks["on_human_input_resolved"](session_id="s1", kind="approval", prompt="x", outcome="answered", platform="cli")
        self.hooks["post_approval_response"](session_key="s1", choice="once", surface="cli")
        self.assertIn(b"state=working", self.sent[-1])

    def test_the_gateway_order_ends_on_the_approval_message(self):
        # Gateway order: on_human_input_request(kind=approval) first, then pre_approval_request.
        self.hooks["on_human_input_request"](session_id="s1", kind="approval", prompt="rm -rf build --token ***", platform="tui")
        self.approval(surface="gateway")
        self.assertEqual(_msg_of(self.sent[-1]), "recursive delete: rm -rf build --token ***")

    def test_a_later_approval_prompt_without_an_approval_hook_still_reports(self):
        self.approval()
        self.hooks["post_approval_response"](session_key="s1", choice="deny", surface="cli")
        self.hooks["on_human_input_request"](session_id="s1", kind="approval", prompt="git push --force", platform="cli")
        self.assertEqual(_msg_of(self.sent[-1]), "git push --force")
        self.assertIn(b":kind=permission:", self.sent[-1])

    def test_other_sessions_keep_their_own_prompts(self):
        self.approval()
        self.hooks["on_human_input_request"](session_id="s2", kind="approval", prompt="git push --force", platform="cli")
        self.assertEqual(_msg_of(self.sent[-1]), "git push --force")

    def test_a_stale_approval_does_not_hide_the_next_prompt(self):
        self.approval()  # never answered through post_approval_response (interrupted); the turn moved on
        self.hooks["pre_llm_call"](session_id="s1", user_message="next", platform="cli")
        self.hooks["on_human_input_request"](session_id="s1", kind="approval", prompt="git push --force", platform="cli")
        self.assertEqual(_msg_of(self.sent[-1]), "git push --force")

    def test_an_approval_prompt_alone_is_redacted_too(self):
        self.hooks["on_human_input_request"](session_id="s1", kind="approval", prompt="curl -H 'X-Key: sk-live-123456'", platform="cli")
        self.assertEqual(_msg_of(self.sent[-1]), "curl -H 'X-Key: ***'")
        self.hooks["on_human_input_request"](session_id="s1", kind="clarify", prompt="Which branch?", platform="cli")
        self.assertEqual(_msg_of(self.sent[-1]), "Which branch?")

    def test_an_approval_prompt_whose_redaction_fails_is_not_sent(self):
        def broken(_text):
            raise RuntimeError("redaction broke")

        sent = []
        reporter = self.plugin.Reporter(resolve=lambda _sid: "/dev/pts/5", write=lambda _p, data: sent.append(data))
        hooks = self.plugin.build_hooks(reporter, redact=broken)
        hooks["on_human_input_request"](session_id="s1", kind="approval", prompt="curl -H 'X-Key: sk-live-123456'", platform="cli")
        self.assertEqual(_msg_of(sent[-1]), "Approval needed")
        self.assertIn(b":kind=permission:", sent[-1])
        hooks["pre_approval_request"](command="curl -H 'X-Key: sk-live-123456'", description="network call", session_key="s2", surface="cli")
        self.assertEqual(_msg_of(sent[-1]), "network call")
        self.assertNotIn(base64.b64encode(b"sk-live-123456"), b"".join(sent))


if __name__ == "__main__":
    unittest.main()
