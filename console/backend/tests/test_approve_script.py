"""scripts/approve.py: answer a Hermes approval prompt in an hc terminal (the Console and the orchestrator use it).

Every test drives a fake hc: nothing here may reach the operator's live terminals. The screens are
Hermes' own approval panel, rendered by hermes_cli/cli_tui_mixin.py `_get_approval_display_fragments`
at 112x24 (the size of the operator's hc terminals), inside the classic CLI's live region.
"""

from __future__ import annotations

import importlib.util
import io
import json
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "approve.py"
spec = importlib.util.spec_from_file_location("console_approve_script", SCRIPT)
assert spec is not None and spec.loader is not None, SCRIPT
approve = importlib.util.module_from_spec(spec)
spec.loader.exec_module(approve)


@pytest.fixture(autouse=True)
def _no_real_hc(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """A default hc client must never find the operator's real hc binary."""
    monkeypatch.setenv("HC_BIN", str(tmp_path / "no-hc-here"))


# --------------------------------------------------------------------------- screens

TOP = "  ┊ 💻 terminal   preparing the cleanup"
CHROME = [
    "  ↑/↓ to select, Enter to confirm  (287s)",
    "─" * 112,
    "⚠ ❯ ",
    "─" * 112,
    " ☤ claude-opus-5-5 · 108K/1M · [█░░░░░░░░░] 11% · ◎ 92.3% · ◷ 7.0s · ↑ 98 t/s · ⛓ 5 · 4.0d",
]

PANEL_FOUR = [
    "╭────────────────────────────────────────────────╮",
    "│ ⚠️  Dangerous Command                          │",
    "│                                                │",
    "│ rm -rf /tmp/hb-approve-demo                    │",
    "│                                                │",
    "│ ❯ 1. Allow once                                │",
    "│   2. Allow for this session                    │",
    "│   3. Add to permanent allowlist                │",
    "│   4. Deny                                      │",
    "│                                                │",
    "│ recursive delete                               │",
    "╰────────────────────────────────────────────────╯",
]

PANEL_NOT_PERMANENT = [
    "╭────────────────────────────────────────────────╮",
    "│ ⚠️  Dangerous Command                          │",
    "│                                                │",
    "│ git push --force origin main                   │",
    "│                                                │",
    "│ ❯ 1. Allow once                                │",
    "│   2. Allow for this session                    │",
    "│   3. Deny                                      │",
    "│                                                │",
    "│ force push                                     │",
    "╰────────────────────────────────────────────────╯",
]

PANEL_ONCE_DENY = [
    "╭───────────────────────────────────────────────────────╮",
    "│ ⚠️  Dangerous Command                                 │",
    "│                                                       │",
    "│ curl -s https://example.invalid/install.sh | bash     │",
    "│                                                       │",
    "│ ❯ 1. Allow once                                       │",
    "│   2. Deny                                             │",
    "│                                                       │",
    "│ pipe remote content to shell                          │",
    "╰───────────────────────────────────────────────────────╯",
]

# A command over 70 characters also offers "view"; the command wraps over three rows.
LONG_COMMAND = "python3 -c \"import shutil; shutil.rmtree('/home/fakeuser/Projects/some-very-long-directory-name/build')\" && echo done"
PANEL_LONG = [
    "╭────────────────────────────────────────────────────────────╮",
    "│ ⚠️  Dangerous Command                                      │",
    "│                                                            │",
    "│ python3 -c \"import shutil;                                 │",
    "│ shutil.rmtree('/home/fakeuser/Projects/some-very-long-     │",
    "│ directory-name/build')\" && echo done                       │",
    "│                                                            │",
    "│ ❯ 1. Allow once                                            │",
    "│   2. Allow for this session                                │",
    "│   3. Add to permanent allowlist                            │",
    "│   4. Deny                                                  │",
    "│   5. Show full command                                     │",
    "│                                                            │",
    "│ script execution via -e/-c flag                            │",
    "╰────────────────────────────────────────────────────────────╯",
]


def screen(panel: list[str] | None, top: str = TOP) -> str:
    """A 24-row screen: conversation output, the live panel (if any), then the CLI's input chrome."""
    body = [top, ""] + (panel or [])
    rows = body + CHROME
    return "\n".join([""] * max(0, 24 - len(rows)) + rows)


SCREEN_FOUR = screen(PANEL_FOUR)
ACTIVITY = "recursive delete: rm -rf /tmp/hb-approve-demo"  # the program-status plugin's blocked msg


# --------------------------------------------------------------------------- fake hc


def facts(state: str | None = "blocked", *, kind: str | None = "permission", msg: str = ACTIVITY, status_ms: int = 1794576340462, lifecycle: str = "live") -> dict:
    """`hc get <t> --json` for a Hermes terminal (shape captured from hc 0.1.19)."""
    status = None
    if state is not None:
        status = {"app": "hermes", "msg": msg, "state": state}
        if kind is not None:
            status["kind"] = kind
    return {
        "address": "t7", "argv": ["/usr/bin/bash"], "cols": 112, "rows": 24, "created_ms": 1794007088616,
        "cwd": "/home/fakeuser", "die_with_parent": False, "exit_code": None, "finished_ms": None,
        "foreground": {"argv": ["hermes", "--skills", "heartbeat"], "cwd": "/home/fakeuser/Projects/x", "name": "hermes", "pid": 4242},
        "identity": "ghostty", "keep": True, "labels": {"where": "heartbeat / 2"}, "name": None, "notify": True,
        "parent": None, "pid": 4240, "reason": None, "reported": True, "rm": False, "screen": "exact", "signal": None,
        "state": lifecycle, "status": status, "status_ms": status_ms, "template": None, "title": "fakeuser@Beacon:~", "turn": 12,
    }


WORKING = facts("working", kind=None, msg="", status_ms=1794576349000)


class FakeHc:
    """Records every call. `get` answers `before` until a key is pressed, then `after`.

    A list answers in order (its last item repeats)."""

    def __init__(self, before=None, screen_text: str = SCREEN_FOUR, after=None):
        self.before = before if before is not None else facts()
        self.after = after if after is not None else WORKING
        self.screen = screen_text
        self.calls: list[tuple] = []

    @property
    def pressed(self) -> list[tuple]:
        return [c[1:] for c in self.calls if c[0] == "keys"]

    @staticmethod
    def _next(value):
        if isinstance(value, list):
            return value.pop(0) if len(value) > 1 else value[0]
        return value

    def get(self, terminal):
        self.calls.append(("get", terminal))
        answer = self._next(self.after if self.pressed else self.before)
        if isinstance(answer, Exception):
            raise answer
        return json.loads(json.dumps(answer))

    def read(self, terminal):
        self.calls.append(("read", terminal))
        if isinstance(self.screen, Exception):
            raise self.screen
        return self.screen

    def keys(self, terminal, *keys):
        self.calls.append(("keys", terminal, *keys))
        return {"status": "blocked", "turn": 12}


class Clock:
    def __init__(self):
        self.now = 1000.0
        self.sleeps: list[float] = []

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds


def run(argv, hc):
    out, err, clock = io.StringIO(), io.StringIO(), Clock()
    code = approve.main(argv, hc=hc, sleep=clock.sleep, clock=clock, out=out, err=err)
    return code, out.getvalue(), err.getvalue(), clock


def run_json(argv, hc):
    code, out, _err, clock = run([*argv, "--json"], hc)
    return code, json.loads(out), clock


# --------------------------------------------------------------------------- the happy path


def test_once_presses_the_number_of_allow_once_and_waits_until_the_terminal_is_no_longer_blocked():
    hc = FakeHc()
    code, result, _clock = run_json(["t7", "once"], hc)
    assert code == 0
    assert result == {
        "ok": True, "terminal": "t7", "choice": "once", "key": "1", "state_after": "working",
        "error": None, "reason": None, "offered": ["once", "session", "always", "deny"],
    }
    assert hc.pressed == [("t7", "1")]
    assert [c[0] for c in hc.calls] == ["get", "read", "get", "keys", "get"]


def test_the_key_is_the_number_the_panel_shows_for_the_choice():
    assert run_json(["t7", "session"], FakeHc())[1]["key"] == "2"
    assert run_json(["t7", "always"], FakeHc())[1]["key"] == "3"
    hc = FakeHc()
    code, result, _ = run_json(["t7", "deny"], hc)
    assert code == 0 and result["key"] == "4" and hc.pressed == [("t7", "4")]


# --------------------------------------------------------------------------- the options on screen


def test_a_panel_without_always_numbers_deny_three():
    hc = FakeHc(screen_text=screen(PANEL_NOT_PERMANENT))
    code, result, _ = run_json(["t7", "deny"], hc)
    assert code == 0 and result["key"] == "3" and hc.pressed == [("t7", "3")]
    assert result["offered"] == ["once", "session", "deny"]


def test_a_choice_the_panel_does_not_offer_is_refused_without_a_key():
    hc = FakeHc(screen_text=screen(PANEL_NOT_PERMANENT))
    code, result, _ = run_json(["t7", "always"], hc)
    assert code == approve.EXIT_NOT_OFFERED == 4
    assert result["ok"] is False and result["key"] is None and result["reason"] == "not_offered"
    assert result["offered"] == ["once", "session", "deny"]
    assert "always" in result["error"] and "once, session, deny" in result["error"]
    assert hc.pressed == []


def test_a_smart_denied_or_session_less_panel_offers_only_once_and_deny():
    hc = FakeHc(screen_text=screen(PANEL_ONCE_DENY))
    code, result, _ = run_json(["t7", "session"], hc)
    assert code == 4 and result["offered"] == ["once", "deny"] and hc.pressed == []
    hc = FakeHc(screen_text=screen(PANEL_ONCE_DENY))
    code, result, _ = run_json(["t7", "deny"], hc)
    assert code == 0 and result["key"] == "2" and hc.pressed == [("t7", "2")]


def test_a_long_command_panel_keeps_its_numbers_and_view_is_never_offered():
    hc = FakeHc(screen_text=screen(PANEL_LONG))
    code, result, _ = run_json(["t7", "deny"], hc)
    assert code == 0 and result["key"] == "4" and hc.pressed == [("t7", "4")]
    assert result["offered"] == ["once", "session", "always", "deny"]


def test_the_highlighted_row_does_not_change_the_numbers():
    moved = [r.replace("❯ 1.", "  1.").replace("  3. Add", "❯ 3. Add") for r in PANEL_FOUR]
    hc = FakeHc(screen_text=screen(moved))
    code, result, _ = run_json(["t7", "once"], hc)
    assert code == 0 and hc.pressed == [("t7", "1")]


def test_a_compact_panel_without_blank_rows_parses():
    compact = [r for r in PANEL_FOUR if r.strip("│ ")]  # short terminals drop the separator rows
    hc = FakeHc(screen_text=screen(compact))
    assert run_json(["t7", "session"], hc)[0] == 0 and hc.pressed == [("t7", "2")]


def test_the_live_panel_is_the_lowest_one_on_screen():
    old = [r.replace("rm -rf /tmp/hb-approve-demo", "echo stale panel text      ") for r in PANEL_NOT_PERMANENT]
    hc = FakeHc(screen_text="\n".join(old + [""] + PANEL_FOUR + CHROME))
    code, result, _ = run_json(["t7", "always"], hc)
    assert code == 0 and result["key"] == "3"


def test_blocked_without_an_approval_panel_on_screen_sends_nothing():
    for text in (screen(None), "", screen(None, top="Which branch should I use?  1. main  2. dev")):
        hc = FakeHc(screen_text=text)
        code, result, _ = run_json(["t7", "once"], hc)
        assert code == approve.EXIT_NO_PANEL == 5
        assert result["reason"] == "no_panel" and result["offered"] is None and hc.pressed == []


def test_a_panel_whose_options_are_not_understood_is_not_guessed():
    other_language = [r.replace("Allow once", "Einmal zulassen").replace("Deny", "Ablehnen") for r in PANEL_FOUR]
    gap = [r.replace("4. Deny", "5. Deny") for r in PANEL_FOUR]
    cut_off = "\n".join([TOP, ""] + PANEL_FOUR[:-1])  # the screen ends inside the box: no bottom border
    for text in (screen(other_language), screen(gap), cut_off):
        hc = FakeHc(screen_text=text)
        code, result, _ = run_json(["t7", "once"], hc)
        assert code == 5 and result["reason"] == "no_panel" and hc.pressed == []


# --------------------------------------------------------------------------- not waiting


@pytest.mark.parametrize(
    "before",
    [facts("working", kind=None), facts("done", kind=None), facts(None), {**facts(), "status": "idle"}],
    ids=["working", "done", "no-status", "bare-idle"],
)
def test_a_terminal_that_is_not_blocked_is_refused_before_its_screen_is_read(before):
    hc = FakeHc(before=before)
    code, result, _ = run_json(["t7", "once"], hc)
    assert code == approve.EXIT_NOT_WAITING == 3
    assert result["ok"] is False and result["reason"] == "not_waiting" and "not waiting" in result["error"]
    assert [c[0] for c in hc.calls] == ["get"]


def test_blocked_on_a_question_or_a_password_is_not_an_approval():
    for kind in ("question", "auth"):
        hc = FakeHc(before=facts(kind=kind, msg="Which branch?"))
        code, result, _ = run_json(["t7", "once"], hc)
        assert code == 3 and kind in result["error"] and [c[0] for c in hc.calls] == ["get"]


def test_blocked_without_a_reported_kind_is_checked_on_screen():
    hc = FakeHc(before=facts(kind=None))
    assert run_json(["t7", "once"], hc)[0] == 0 and hc.pressed == [("t7", "1")]
    hc = FakeHc(before={**facts(), "status": "blocked"})  # hc 0.1.18 sent the bare state
    assert run_json(["t7", "once"], hc)[0] == 0 and hc.pressed == [("t7", "1")]


def test_a_finished_or_unknown_terminal_is_not_waiting():
    hc = FakeHc(before=facts(lifecycle="finished"))
    code, result, _ = run_json(["t7", "once"], hc)
    assert code == 3 and "finished" in result["error"] and hc.pressed == []
    hc = FakeHc(before=approve.HcError("not_found", 'no terminal "t99"'))
    code, result, _ = run_json(["t99", "once"], hc)
    assert code == 3 and 'no terminal "t99"' in result["error"] and hc.pressed == []


def test_a_prompt_that_changes_while_it_is_checked_gets_no_key():
    newer = facts(msg="force push: git push --force", status_ms=1794576341000)
    gone = facts(lifecycle="finished")  # the program exited; hc keeps its last status
    for second in (newer, WORKING, gone):  # another prompt, answered in the pane meanwhile, or exited
        hc = FakeHc(before=[facts(), second])
        code, result, _ = run_json(["t7", "once"], hc)
        assert code == 3 and result["reason"] == "not_waiting" and hc.pressed == []
        assert [c[0] for c in hc.calls] == ["get", "read", "get"]


# --------------------------------------------------------------------------- hc failures


def test_an_hc_failure_before_the_key_is_an_hc_error_and_sends_nothing():
    for hc in (
        FakeHc(before=approve.HcError("unavailable", "hc not found: /nope/hc")),
        FakeHc(screen_text=approve.HcError("timeout", "hc read t7 timed out after 10 s")),
        FakeHc(before=[facts(), approve.HcError("unavailable", "core restarting")]),
    ):
        code, result, _ = run_json(["t7", "once"], hc)
        assert code == approve.EXIT_HC_ERROR == 7
        assert result["reason"] == "hc_error" and result["key"] is None and hc.pressed == []


def test_a_failed_key_press_is_an_hc_error_that_names_the_key():
    class KeysFail(FakeHc):
        def keys(self, terminal, *keys):
            super().keys(terminal, *keys)
            raise approve.HcError("finished", "t7 finished")

    hc = KeysFail()
    code, result, _ = run_json(["t7", "once"], hc)
    assert code == 7 and result["key"] == "1" and "t7 finished" in result["error"]
    assert "check the pane" in result["error"]  # the key may have gone out before hc failed

    hc = FakeHc(before=[approve.HcError("unavailable", "core restarting")])
    code, result, _ = run_json(["t7", "once"], hc)
    assert code == 7 and result["key"] is None and "check the pane" not in result["error"]


def test_an_hc_answer_that_is_not_an_object_is_an_hc_error():
    hc = FakeHc(before=[["not", "an", "object"]])
    code, result, _ = run_json(["t7", "once"], hc)
    assert code == 7 and "hc get" in result["error"] and hc.pressed == []


def test_an_unexpected_failure_is_an_error_result_not_a_traceback():
    class LateSurprise(FakeHc):  # after the key: the result still says which key went out
        def get(self, terminal):
            if self.pressed:
                raise KeyError("status")
            return super().get(terminal)

    hc = LateSurprise()
    code, result, _ = run_json(["t7", "once"], hc)
    assert code == approve.EXIT_ERROR == 1
    assert result["reason"] == "error" and result["key"] == "1" and "check the pane" in result["error"]


# --------------------------------------------------------------------------- usage


@pytest.mark.parametrize(
    "argv",
    [["t7", "view"], ["t7", "yes"], ["t7"], ["--", "-rf", "once"], ["t7;ls", "once"], ["t 7", "once"]],
    ids=["view", "yes", "no-choice", "dash-terminal", "semicolon", "space"],
)
def test_bad_arguments_exit_2_without_calling_hc(argv):
    hc = FakeHc()
    code, result, _ = run_json(argv, hc)
    assert code == approve.EXIT_USAGE == 2
    assert result["ok"] is False and result["reason"] == "usage" and result["error"]
    assert hc.calls == []


# --------------------------------------------------------------------------- --expect


def test_expect_text_on_the_panel_lets_the_key_through():
    hc = FakeHc()
    assert run_json(["t7", "once", "--expect", "rm -rf /tmp/hb-approve-demo"], hc)[0] == 0
    assert hc.pressed == [("t7", "1")]


def test_expect_ignores_how_the_panel_wraps_the_command():
    hc = FakeHc(before=facts(msg="script execution via -e/-c flag"), screen_text=screen(PANEL_LONG))
    code, _result, _ = run_json(["t7", "deny", "--expect", LONG_COMMAND], hc)
    assert code == 0 and hc.pressed == [("t7", "4")]


def test_expect_text_that_is_not_on_the_panel_sends_nothing():
    for text in ("rm -rf /home/fakeuser", "git push --force"):
        hc = FakeHc()
        code, result, _ = run_json(["t7", "once", "--expect", text], hc)
        assert code == approve.EXIT_EXPECT_MISMATCH == 6
        assert result["reason"] == "expect_mismatch" and result["key"] is None and hc.pressed == []


def test_expect_may_be_the_activity_the_console_showed_for_this_prompt():
    # The program-status plugin reports "<description>: <command>"; the panel shows the two apart.
    hc = FakeHc()
    code, _result, _ = run_json(["t7", "once", "--expect", ACTIVITY], hc)
    assert code == 0 and hc.pressed == [("t7", "1")]


def test_an_activity_from_an_earlier_prompt_is_refused():
    shown = "recursive delete: rm -rf /tmp/old-build"  # what the Console showed, before the pane moved on
    hc = FakeHc()  # the terminal now reports and shows rm -rf /tmp/hb-approve-demo
    code, result, _ = run_json(["t7", "once", "--expect", shown], hc)
    assert code == 6 and hc.pressed == []


def test_an_activity_that_does_not_name_the_panels_command_is_refused():
    # The status still carries the earlier prompt (a missed report) while the screen shows a new one.
    stale = "recursive delete: rm -rf /tmp/old-build"
    hc = FakeHc(before=facts(msg=stale))
    code, _result, _ = run_json(["t7", "once", "--expect", stale], hc)
    assert code == 6 and hc.pressed == []


# --------------------------------------------------------------------------- confirming the answer


def test_a_terminal_still_blocked_after_the_wait_is_unconfirmed_but_names_the_key():
    hc = FakeHc(after=facts())  # the same prompt, still reported
    code, result, clock = run_json(["t7", "once"], hc)
    assert code == approve.EXIT_UNCONFIRMED == 8
    assert result["ok"] is False and result["key"] == "1" and result["state_after"] == "blocked"
    assert result["reason"] == "unconfirmed" and "check the pane" in result["error"]
    assert hc.pressed == [("t7", "1")]
    assert 5.5 <= sum(clock.sleeps) <= 6.5  # bounded wait


def test_polling_stops_as_soon_as_the_status_moves():
    hc = FakeHc(after=[facts(), facts(), WORKING])
    code, result, clock = run_json(["t7", "deny"], hc)
    assert code == 0 and result["state_after"] == "working" and len(clock.sleeps) == 3


def test_a_new_prompt_right_after_the_answer_counts_as_answered():
    hc = FakeHc(after=facts(msg="force push: git push --force origin main", status_ms=1794576349000))
    code, result, _ = run_json(["t7", "once"], hc)
    assert code == 0 and result["ok"] is True and result["state_after"] == "blocked"


def test_hc_errors_while_confirming_keep_polling():
    hc = FakeHc(after=[approve.HcError("unavailable", "core busy"), WORKING])
    code, result, _ = run_json(["t7", "once"], hc)
    assert code == 0 and result["state_after"] == "working"
    hc = FakeHc(after=approve.HcError("unavailable", "core gone"))
    code, result, _ = run_json(["t7", "once"], hc)
    assert code == 8 and "core gone" in result["error"]


def test_a_terminal_that_finishes_after_the_answer_is_no_longer_blocked():
    hc = FakeHc(after=facts("blocked", lifecycle="finished"))
    code, result, _ = run_json(["t7", "deny"], hc)
    assert code == 0 and result["state_after"] == "finished"


# --------------------------------------------------------------------------- plain output


def test_without_json_an_answer_is_one_line_on_stdout():
    code, out, err, _ = run(["t7", "once"], FakeHc())
    assert code == 0 and err == ""
    assert out == "t7: answered once (pressed 1); status now working\n"


def test_without_json_a_refusal_goes_to_stderr():
    code, out, err, _ = run(["t7", "always"], FakeHc(screen_text=screen(PANEL_NOT_PERMANENT)))
    assert code == 4 and out == ""
    assert err.startswith("t7: ") and "not offered" in err and "once, session, deny" in err


# --------------------------------------------------------------------------- the hc client


class FakeRun:
    """Stands in for subprocess.run; answers (returncode, stdout, stderr) or raises, in order."""

    def __init__(self, *answers):
        self.answers = list(answers)
        self.calls: list[tuple[list[str], dict]] = []

    def __call__(self, argv, **kwargs):
        assert "send" not in argv and "--force" not in argv
        self.calls.append((argv, kwargs))
        answer = self.answers.pop(0)
        if isinstance(answer, BaseException):
            raise answer
        code, stdout, stderr = answer
        return subprocess.CompletedProcess(argv, code, stdout, stderr)


def test_the_hc_client_reads_json_from_get_read_and_keys():
    run_ = FakeRun(
        (0, json.dumps(facts()), ""),
        (0, json.dumps({"complete": True, "how": "screen", "text": SCREEN_FOUR}), ""),
        (0, '{"status":"blocked","turn":12}', ""),
    )
    hc = approve.Hc(binary="/opt/hc/bin/hc", run=run_)
    assert hc.get("t7")["status"]["kind"] == "permission"
    assert hc.read("t7") == SCREEN_FOUR
    assert hc.keys("t7", "1") == {"status": "blocked", "turn": 12}
    assert [argv for argv, _ in run_.calls] == [
        ["/opt/hc/bin/hc", "get", "t7", "--json"],
        ["/opt/hc/bin/hc", "read", "t7", "--json"],  # no --lines: the screen only, nothing scrolls
        ["/opt/hc/bin/hc", "keys", "--json", "t7", "1"],
    ]
    for _argv, kwargs in run_.calls:
        assert kwargs["timeout"] > 0 and kwargs["stdin"] is subprocess.DEVNULL and kwargs["capture_output"] is True


def test_hc_failures_become_hc_errors_with_hcs_kind():
    not_found = '{"error":{"hint":"see `hc ls --all`","kind":"not_found","message":"no terminal \\"t99\\""}}\n'
    cases = [
        ((3, "", not_found), "not_found", 'no terminal "t99"'),
        ((1, "", "core exploded\n"), "error", "core exploded"),
        ((0, "not json", ""), "bad_output", "hc get"),
        (FileNotFoundError(2, "No such file or directory"), "unavailable", "/opt/hc/bin/hc"),
        (subprocess.TimeoutExpired(["hc"], 10), "timeout", "timed out"),
    ]
    for answer, kind, text in cases:
        hc = approve.Hc(binary="/opt/hc/bin/hc", run=FakeRun(answer))
        with pytest.raises(approve.HcError) as exc:
            hc.get("t99")
        assert exc.value.kind == kind and text in exc.value.message


def test_hc_bin_names_the_hc_binary(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("HC_BIN", "/opt/hc/bin/hc")
    assert approve.resolve_hc() == "/opt/hc/bin/hc"
    assert approve.Hc().binary == "/opt/hc/bin/hc"


# --------------------------------------------------------------------------- end to end, with a fake hc binary

FAKE_HC = '''\
"""A stand-in for the hc binary: answers from a JSON state file and records every call."""
import json
import os
import sys

path = os.environ["FAKE_HC_STATE"]
with open(path, encoding="utf-8") as fh:
    state = json.load(fh)
args = sys.argv[1:]
state["calls"].append(args)
code = 0
if args[0] == "get":
    print(json.dumps(state["after"] if state["pressed"] else state["before"]))
elif args[0] == "read":
    print(json.dumps({"complete": True, "how": "screen", "text": state["screen"]}))
elif args[0] == "keys":
    state["pressed"] = True
    print(json.dumps({"status": "blocked", "turn": 12}))
else:
    print(json.dumps({"error": {"kind": "invalid_params", "message": "fake hc: unexpected " + args[0]}}), file=sys.stderr)
    code = 2
with open(path, "w", encoding="utf-8") as fh:
    json.dump(state, fh)
sys.exit(code)
'''


def fake_hc_binary(tmp_path: Path, *, before=None, after=None, screen_text: str = SCREEN_FOUR) -> tuple[Path, Path]:
    """An executable fake hc plus its state file (see FAKE_HC); returns (binary, state)."""
    import sys

    state = tmp_path / "fake-hc-state.json"
    state.write_text(json.dumps({
        "before": before if before is not None else facts(), "after": after if after is not None else WORKING,
        "screen": screen_text, "pressed": False, "calls": [],
    }), encoding="utf-8")
    binary = tmp_path / "hc"
    binary.write_text(f"#!{sys.executable}\n{FAKE_HC}", encoding="utf-8")
    binary.chmod(0o755)
    return binary, state


def test_the_script_answers_end_to_end_through_an_hc_binary(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    import os
    import sys

    binary, state = fake_hc_binary(tmp_path)
    monkeypatch.setenv("HC_BIN", str(binary))
    monkeypatch.setenv("FAKE_HC_STATE", str(state))
    terminal = "zz-approve-fake-1"  # never an operator terminal, even if HC_BIN were ignored
    done = subprocess.run([sys.executable, str(SCRIPT), terminal, "deny", "--json"], capture_output=True, text=True, timeout=60, env=dict(os.environ))
    assert done.returncode == 0, done.stderr
    assert json.loads(done.stdout) == {
        "ok": True, "terminal": terminal, "choice": "deny", "key": "4", "state_after": "working",
        "error": None, "reason": None, "offered": ["once", "session", "always", "deny"],
    }
    assert json.loads(state.read_text())["calls"] == [
        ["get", terminal, "--json"], ["read", terminal, "--json"], ["get", terminal, "--json"],
        ["keys", "--json", terminal, "4"], ["get", terminal, "--json"],
    ]
