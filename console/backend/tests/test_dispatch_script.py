"""scripts/dispatch.py: the orchestrator's one call to run Claude Code, Codex and Antigravity (agy) jobs
end to end in hc (herdr-core) terminals: start / ls / wait / result / close.

Nothing here may reach the operator's live terminals or a real model. The end-to-end tests run the
script against a fake `hc` binary that executes a job's run.sh at once (so the fake claude / codex /
agy on PATH record exactly how they were called, with which stdin, in which folder); PATH holds only
the fakes plus bash, tee and cat, so a missing fake can never fall through to a real runtime. The
logic tests (wait, ls, result, close) use an in-process fake hc and job dirs written by hand.
"""

from __future__ import annotations

import importlib.util
import io
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "dispatch.py"
spec = importlib.util.spec_from_file_location("console_dispatch_script", SCRIPT)
assert spec is not None and spec.loader is not None, SCRIPT
dispatch = importlib.util.module_from_spec(spec)
spec.loader.exec_module(dispatch)

NOW = 1_795_000_000.0  # 2026-11-18T08:26:40Z, the logic tests' wall clock
HC_VERBS = {"run", "get", "wait", "read", "kill", "rm"}  # never keys, send, server, update

READ_ONLY_CLAUDE_TOOLS = {
    "Read", "Grep", "Glob", "LS",
    "Bash(git log:*)", "Bash(git status:*)", "Bash(git diff:*)", "Bash(git show:*)", "Bash(ls:*)", "Bash(wc:*)",
}


@pytest.fixture(autouse=True)
def _isolated(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """No hc, no runtime, no job dir, no Herdr window and no Console of the operator's is reachable from any test."""
    monkeypatch.setenv("HC_BIN", str(tmp_path / "no-hc-here"))
    monkeypatch.setenv("HERDR_APP_BIN", str(tmp_path / "no-herdr-app-here"))  # a staff job's tab: Herdr "down"
    monkeypatch.setenv("HEARTBEAT_CONSOLE_URL", "http://127.0.0.1:9")  # nothing listens on the discard port
    monkeypatch.setenv("HEARTBEAT_DISPATCH_DIR", str(tmp_path / "jobs"))
    monkeypatch.setenv("PATH", str(tmp_path / "no-bin-here"))
    monkeypatch.delenv("HC_TERMINAL_ID", raising=False)
    monkeypatch.delenv("FAKE_RUNTIME_FAIL", raising=False)


# --------------------------------------------------------------------------- fakes for the end-to-end tests

FAKE_HC = r'''
"""A stand-in for hc 0.1.19: terminals live in a JSON state file and every call is recorded.

`run` executes a program at once (unless the test holds it) and finishes its terminal with the
program's exit code, so a dispatch job's run.sh really runs the fake runtimes; a template start
stays live with the status the test set. Output shapes are the ones hc 0.1.19 prints.
"""
import json
import os
import subprocess
import sys

STATE = os.environ["FAKE_HC_STATE"]
with open(STATE, encoding="utf-8") as fh:
    state = json.load(fh)
args = sys.argv[1:]
state["calls"].append(args)


def save():
    with open(STATE, "w", encoding="utf-8") as fh:
        json.dump(state, fh)


def answer(payload):
    save()
    print(json.dumps(payload))
    sys.exit(0)


def fail(kind, message, code):
    save()
    print(json.dumps({"error": {"hint": "fake hc", "kind": kind, "message": message}}), file=sys.stderr)
    sys.exit(code)


def find(ref):
    live = [t for t in state["terminals"] if t["address"] == ref or (t["name"] == ref and t["state"] == "live")]
    named = [t for t in state["terminals"] if t["name"] == ref]
    if not (live or named):
        fail("not_found", 'no terminal "%s"' % ref, 3)
    return (live or named)[0]


def facts(t):
    return {k: v for k, v in t.items() if k not in ("stdout", "stderr")}


verb = args[0]
if verb == "run":
    opts, labels, flags, argv, i = {}, {}, [], [], 1
    while i < len(args):
        a = args[i]
        if a == "--":
            argv = args[i + 1:]
            break
        if a in ("--name", "--cwd", "--parent", "--timeout"):
            opts[a[2:]] = args[i + 1]
            i += 2
        elif a == "--label":
            key, _, value = args[i + 1].partition("=")
            labels[key] = value
            i += 2
        else:
            flags.append(a)
            i += 1
    if state.get("run_error"):
        fail(state["run_error"]["kind"], state["run_error"]["message"], 1)
    name = opts.get("name")
    if name and any(t["name"] == name and t["state"] == "live" for t in state["terminals"]):
        fail("name_taken", "a live terminal is already named %s" % name, 1)
    state["next"] += 1
    t = {
        "address": "t%d" % (900 + state["next"]), "name": name, "labels": labels, "argv": argv,
        "cwd": opts.get("cwd"), "state": "live", "status": None, "status_ms": None, "turn": 0,
        "exit_code": None, "signal": None, "reason": None, "parent": None if "--no-parent" in flags else "t3",
        "notify": "--no-notify" not in flags, "template": None, "first_message": None, "stdout": "", "stderr": "",
    }
    if argv and argv[0].startswith("heartbeat-"):
        t["template"] = argv[0]
        t.update(state["session"])
    elif argv and not state["hold"]:
        done = subprocess.run(argv, cwd=opts.get("cwd"), capture_output=True, text=True, stdin=subprocess.DEVNULL)
        t.update(state="finished", exit_code=done.returncode, reason="exited", stdout=done.stdout, stderr=done.stderr)
    state["terminals"].append(t)
    answer({"address": t["address"], "agent": argv[0] if argv else "bash", "cwd": t["cwd"], "name": name, "state": t["state"], "turn": t["turn"]})
elif verb == "get":
    answer(facts(find(args[1])))
elif verb == "wait":
    t = find(args[1])
    if t["state"] == "finished":
        answer({"children": [], "ended": True, "exit_code": t["exit_code"], "reason": "exit", "signal": t["signal"], "status": None, "terminal": t["address"], "turn": t["turn"]})
    word = (t["status"] or {}).get("state")
    ended = word in ("blocked", "error") or ("--output" not in args and word in ("done", "idle"))
    answer({"children": [], "ended": ended, "exit_code": None, "reason": "status" if ended else "timeout", "signal": None, "status": word, "terminal": t["address"], "turn": t["turn"]})
elif verb == "read":
    t = find(args[1])
    answer({"complete": True, "how": "history", "text": t["stdout"]})
elif verb == "kill":
    t = find(args[1])
    if t["state"] == "live":
        t.update(state="finished", exit_code=None, signal=1, reason="killed", status=None)
    answer(facts(t))
elif verb == "rm":
    t = find(args[1])
    if t["state"] == "live":
        fail("live", "%s is still running" % t["address"], 1)
    state["terminals"].remove(t)
    answer({"removed": t["address"]})
else:
    fail("invalid_params", "fake hc: unexpected " + verb, 2)
'''

FAKE_RUNTIME = r'''
"""A stand-in for claude / codex / agy: records how it was called and answers like the real one."""
import json
import os
import sys

name = os.path.basename(sys.argv[0])
args = sys.argv[1:]
stdin = None if sys.stdin is None or sys.stdin.isatty() else sys.stdin.read()
with open(os.environ["FAKE_RUNTIME_LOG"], "a", encoding="utf-8") as fh:
    fh.write(json.dumps({"name": name, "argv": args, "stdin": stdin, "cwd": os.getcwd()}) + "\n")
fail = os.environ.get("FAKE_RUNTIME_FAIL") == name
if name == "codex":
    if fail:  # what a logged-out Codex CLI 0.170 prints
        print("ERROR: Your access token could not be refreshed because your refresh token was revoked. Please log out and sign in again.", file=sys.stderr)
        sys.exit(1)
    with open(args[args.index("-o") + 1], "w", encoding="utf-8") as fh:
        fh.write("codex last message: 6\n")
    print("codex stdout")
    print("codex progress on stderr", file=sys.stderr)
    sys.exit(0)
if fail:
    print(name + ": something broke", file=sys.stderr)
    sys.exit(3)
print(name + " answer: 6")
print(name + " evidence line")
print(name + " note on stderr", file=sys.stderr)
'''


def _executable(path: Path, body: str) -> None:
    path.write_text(f"#!{sys.executable}\n{body}", encoding="utf-8")
    path.chmod(0o755)


def fake_terminal(address: str, name: str | None, **facts) -> dict:
    """A terminal in the fake hc binary's state (the keys hc get prints)."""
    term = {
        "address": address, "name": name, "labels": {}, "argv": ["bash"], "cwd": "/home/fakeuser", "state": "live",
        "status": None, "status_ms": None, "turn": 0, "exit_code": None, "signal": None, "reason": None,
        "parent": None, "notify": True, "template": None, "first_message": None, "stdout": "", "stderr": "",
    }
    term.update(facts)
    return term


class World:
    """A fake hc binary and fake runtimes on a PATH that holds nothing else but bash, tee and cat."""

    def __init__(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        self.bin = tmp_path / "bin"
        self.bin.mkdir()
        for tool in ("bash", "tee", "cat", "python3"):  # python3: the script's own `#!/usr/bin/env python3`
            (self.bin / tool).symlink_to(shutil.which(tool, path="/usr/bin:/bin") or f"/usr/bin/{tool}")
        _executable(self.bin / "hc", FAKE_HC)
        for runtime in ("claude", "codex", "agy"):
            _executable(self.bin / runtime, FAKE_RUNTIME)
        self.repo = tmp_path / "repo"
        self.repo.mkdir()
        self.repo = self.repo.resolve()
        self.root = tmp_path / "jobs"
        self.state_path = tmp_path / "fake-hc-state.json"
        self.log = tmp_path / "runtime-calls.jsonl"
        self.save({
            "calls": [], "terminals": [], "next": 0, "hold": False, "run_error": None,
            "session": {"status": {"app": "claude", "state": "idle"}, "turn": 0, "first_message": {"sent": True, "started": False, "turn": 0}},
        })
        monkeypatch.setenv("PATH", str(self.bin))
        monkeypatch.setenv("HC_BIN", str(self.bin / "hc"))
        monkeypatch.setenv("FAKE_HC_STATE", str(self.state_path))
        monkeypatch.setenv("FAKE_RUNTIME_LOG", str(self.log))

    def state(self) -> dict:
        return json.loads(self.state_path.read_text(encoding="utf-8"))

    def save(self, state: dict) -> None:
        self.state_path.write_text(json.dumps(state), encoding="utf-8")

    def update(self, **values) -> None:
        state = self.state()
        state.update(values)
        self.save(state)

    def add_terminal(self, term: dict) -> None:
        state = self.state()
        state["terminals"].append(term)
        self.save(state)

    def set_terminal(self, address: str, **facts) -> None:
        state = self.state()
        next(t for t in state["terminals"] if t["address"] == address).update(facts)
        self.save(state)

    def terminal(self, address: str) -> dict:
        return next(t for t in self.state()["terminals"] if t["address"] == address)

    def hc_calls(self, verb: str | None = None) -> list[list[str]]:
        return [c for c in self.state()["calls"] if verb is None or c[0] == verb]

    def runtime_calls(self) -> list[dict]:
        if not self.log.exists():
            return []
        return [json.loads(line) for line in self.log.read_text(encoding="utf-8").splitlines()]

    def main(self, *argv: str) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        code = dispatch.main(list(argv), out=out, err=err)
        return code, out.getvalue(), err.getvalue()

    def json(self, *argv: str) -> tuple[int, dict]:
        code, out, _err = self.main(*argv, "--json")
        return code, json.loads(out)

    def start(self, runtime: str, *args: str, cwd: Path | None = None) -> tuple[int, dict]:
        task = [] if ("--task" in args or "--task-file" in args) else ["--task", "How many files are directly in scripts/?"]
        return self.json("start", runtime, "--cwd", str(cwd or self.repo), *task, *args)


@pytest.fixture
def world(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    w = World(tmp_path, monkeypatch)
    yield w
    assert {c[0] for c in w.hc_calls()} <= HC_VERBS  # no keys, send, server or update, ever


def labels_of(run_argv: list[str]) -> dict[str, str]:
    return dict(run_argv[i + 1].split("=", 1) for i, a in enumerate(run_argv) if a == "--label")


def claude_argv(mode: str = "ask", model: str | None = None) -> list[str]:
    argv = ["-p", "--permission-mode", "acceptEdits" if mode == "edit" else "default", "--allowedTools", ",".join(dispatch.CLAUDE_READ_ONLY_TOOLS)]
    return argv + (["--model", model] if model else [])


def agy_mode(mode: str = "ask") -> list[str]:
    return ["--mode", dispatch.agy_mode(mode)]


# --------------------------------------------------------------------------- start: one-shot runs, end to end


def test_claude_ask_runs_claude_print_read_only_in_its_own_hc_terminal(world: World):
    code, result = world.start("claude")
    assert code == 0, result
    name, address = result["name"], result["address"]
    assert re.fullmatch(r"claude-repo-[0-9a-f]{4}", name)
    job = world.root / name
    assert result == {
        "ok": True, "name": name, "address": address, "runtime": "claude", "mode": "ask", "cwd": str(world.repo),
        "project": None, "lane": None, "model": None, "job_dir": str(job), "note": None, "error": None, "reason": None,
    }
    assert world.hc_calls("run") == [[
        "run", "--bg", "--json", "--name", name, "--cwd", str(world.repo),
        "--label", "by=orchestrator", "--label", "runtime=claude", "--label", "mode=ask",
        "--outlive-parent", "--no-parent", "--no-notify", "--", "bash", str(job / "run.sh"),
    ]]
    [call] = world.runtime_calls()
    assert call["name"] == "claude" and call["argv"] == claude_argv() and call["cwd"] == str(world.repo)
    prompt = (job / "task.md").read_text(encoding="utf-8")
    assert call["stdin"] == prompt  # claude -p reads the task on stdin
    assert prompt.startswith("How many files are directly in scripts/?\n\n---\n")
    assert "Answer first" in prompt and "read-only" in prompt
    assert (job / "report.md").read_text(encoding="utf-8") == "claude answer: 6\nclaude evidence line\n"
    assert (job / "stderr.log").read_text(encoding="utf-8") == "claude note on stderr\n"
    assert (job / "exit").read_text(encoding="utf-8") == "0\n"
    term = world.terminal(address)
    assert term["stdout"].splitlines()[-1] == "DISPATCH-EXIT 0"  # both streams also reach the screen
    assert "claude answer: 6" in term["stdout"] and "claude note on stderr" in term["stderr"]
    meta = json.loads((job / "meta.json").read_text(encoding="utf-8"))
    assert {k: meta[k] for k in ("name", "runtime", "mode", "cwd", "project", "lane", "model", "address", "closed_at")} == {
        "name": name, "runtime": "claude", "mode": "ask", "cwd": str(world.repo), "project": None, "lane": None,
        "model": None, "address": address, "closed_at": None,
    }
    assert re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{3}Z", meta["started_at"])


def test_the_read_only_sets_are_the_contracts():
    assert set(dispatch.CLAUDE_READ_ONLY_TOOLS) == READ_ONLY_CLAUDE_TOOLS
    # agy starts headless -p runs in Auto mode (1.5.11: a command outside any allow-list ran). 1.6.4's Default
    # mode ("agentMode": "") also denies read_file, so an ask run ended with no answer (2026-12-26); --mode plan
    # read the file and answered. Ask runs pass --mode plan, edit runs --mode accept-edits.
    assert dispatch.agy_mode("ask") == "plan" and dispatch.agy_mode("edit") == "accept-edits"
    assert not hasattr(dispatch, "agy_settings")


@pytest.mark.parametrize(
    ("runtime", "args", "binary", "expected"),
    [
        ("claude", ["--mode", "edit", "--model", "sonnet"], "claude", lambda w, job, p: claude_argv("edit", "sonnet")),
        ("claude-code", [], "claude", lambda w, job, p: claude_argv()),
        ("codex", [], "codex", lambda w, job, p: ["exec", "-s", "read-only", "-C", str(w.repo), "--skip-git-repo-check", "-o", str(job / "last.md"), "-"]),
        ("codex", ["--mode", "edit", "--model", "gpt-5.5"], "codex", lambda w, job, p: [
            "exec", "-s", "workspace-write", "-C", str(w.repo), "--skip-git-repo-check", "-o", str(job / "last.md"), "-m", "gpt-5.5", "-"]),
        ("agy", [], "agy", lambda w, job, p: ["-p", p, "--print-timeout", "0", *agy_mode()]),
        ("antigravity", ["--mode", "edit", "--model", "gemini-3-pro"], "agy", lambda w, job, p: [
            "-p", p, "--print-timeout", "0", *agy_mode("edit"), "--model", "gemini-3-pro"]),
        ("gemini", [], "agy", lambda w, job, p: ["-p", p, "--print-timeout", "0", *agy_mode()]),
    ],
    ids=["claude-edit-model", "claude-code-alias", "codex-ask", "codex-edit-model", "agy-ask", "antigravity-edit-model", "gemini-alias"],
)
def test_each_runtime_and_mode_runs_its_command_line(world: World, runtime, args, binary, expected):
    code, result = world.start(runtime, *args)
    assert code == 0, result
    job = world.root / result["name"]
    prompt = (job / "task.md").read_text(encoding="utf-8")
    [call] = world.runtime_calls()
    assert call["name"] == binary
    assert call["argv"] == expected(world, job, prompt.rstrip("\n"))
    assert call["cwd"] == str(world.repo)
    assert call["stdin"] == ("" if binary == "agy" else prompt)  # agy gets the task as -p's value, stdin is /dev/null
    mode = "edit" if "edit" in args else "ask"
    assert result["runtime"] == binary and result["mode"] == mode and result["name"].startswith(binary + "-")
    assert labels_of(world.hc_calls("run")[0]) == {"by": "orchestrator", "runtime": binary, "mode": mode}
    assert ("read-only" in prompt) == (mode == "ask") and (f"under {world.repo}" in prompt) == (mode == "edit")
    assert (job / "exit").read_text(encoding="utf-8") == "0\n"


def test_codex_reports_its_last_message_and_keeps_its_stdout(world: World):
    code, result = world.start("codex")
    name = result["name"]
    job = world.root / name
    assert (job / "last.md").read_text(encoding="utf-8") == "codex last message: 6\n"
    assert (job / "report.md").read_text(encoding="utf-8") == "codex stdout\n"
    code, shown = world.json("result", name)
    assert code == 0 and shown["report"] == "codex last message: 6" and shown["report_path"] == str(job / "last.md")
    assert shown["exit_code"] == 0 and shown["stderr_tail"] is None


def test_a_logged_out_codex_is_a_clean_failure_with_the_login_error_in_the_stderr_tail(world: World, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("FAKE_RUNTIME_FAIL", "codex")
    code, result = world.start("codex")
    assert code == 0, result  # the job started; it is the run that fails
    name = result["name"]
    code, waited = world.json("wait", name)
    assert code == 0 and waited["outcome"] == "done" and waited["exit_code"] == 1
    code, shown = world.json("result", name)
    assert code == 0 and shown["exit_code"] == 1 and shown["report"] == ""
    assert "Please log out and sign in again." in shown["stderr_tail"]
    code, out, _err = world.main("result", name)
    assert out.startswith(f"{name}: codex ask, done exit=1") and "Please log out and sign in again." in out
    code, out, _err = world.main("ls")
    assert "done exit=1" in out


TRICKY = "Count the files in 'scripts/'.\nIt's \"quoted\", `backticked` and $(touch {marker}) ${{HOME}} \\ & | ; > < * ?\n--json --name evil"


@pytest.mark.parametrize("runtime", ["claude", "codex", "agy"])
def test_a_task_with_quotes_newlines_and_command_substitution_reaches_the_runtime_verbatim(world: World, runtime, tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    odd_root = tmp_path / "job's dir $(x)"
    odd_cwd = tmp_path / "my repo; $(y) \"z\""
    odd_cwd.mkdir()
    monkeypatch.setenv("HEARTBEAT_DISPATCH_DIR", str(odd_root))
    marker = tmp_path / "pwned"
    task = TRICKY.format(marker=marker)
    code, result = world.start(runtime, "--task", task, cwd=odd_cwd)
    assert code == 0, result
    job = odd_root / result["name"]
    [call] = world.runtime_calls()
    received = call["argv"][1] if runtime == "agy" else call["stdin"]
    assert received.startswith(task + "\n\n---\n")
    assert call["cwd"] == str(odd_cwd.resolve())
    assert not marker.exists()
    assert (job / "exit").read_text(encoding="utf-8") == "0\n"
    assert subprocess.run(["/usr/bin/bash", "-n", str(job / "run.sh")]).returncode == 0


def test_a_task_file_is_read_and_copied_into_the_job(world: World, tmp_path: Path):
    source = tmp_path / "brief.md"
    source.write_text("Summarise docs/HERDR.md in five bullets.\n", encoding="utf-8")
    code, result = world.start("claude", "--task-file", str(source))
    assert code == 0, result
    [call] = world.runtime_calls()
    assert call["stdin"].startswith("Summarise docs/HERDR.md in five bullets.\n\n---\n")


# --------------------------------------------------------------------------- start: sessions


def test_session_mode_starts_the_template_and_asks_for_a_final_report_in_the_reply(world: World):
    code, result = world.start("agy", "--mode", "session", "--project", "heartbeat-console", "--lane", "review", "--task", "Review the auth module")
    assert code == 0, result
    name = result["name"]
    job = world.root / name
    assert re.fullmatch(r"agy-heartbeat-console-[0-9a-f]{4}", name)
    [run] = world.hc_calls("run")
    message = run[-1]
    assert run == [
        "run", "--bg", "--json", "--name", name, "--cwd", str(world.repo),
        "--label", "by=orchestrator", "--label", "runtime=agy", "--label", "mode=session",
        "--label", "project=heartbeat-console", "--label", "lane=review",
        "--outlive-parent", "--no-parent", "--no-notify", "--", "heartbeat-antigravity", message,
    ]
    assert message.startswith("Review the auth module\n\n---\n")
    assert "final report" in message and "what you could not verify" in message and "wait for instructions" in message
    # The job dir is outside the agent's workspace: asking it to write there would block on a permission prompt.
    assert "report.md" not in message and str(job) not in message
    assert (job / "task.md").read_text(encoding="utf-8") == message + "\n"
    assert not (job / "run.sh").exists() and world.runtime_calls() == []
    meta = json.loads((job / "meta.json").read_text(encoding="utf-8"))
    assert meta["mode"] == "session" and meta["template"] == "heartbeat-antigravity" and meta["first_turn"] == 0
    assert meta["project"] == "heartbeat-console" and meta["lane"] == "review"


@pytest.mark.parametrize(("runtime", "template"), [("claude", "heartbeat-claude-code"), ("codex", "heartbeat-codex"), ("worker-a", "heartbeat-worker-a"), ("worker-b", "heartbeat-worker-b")])
def test_each_runtime_has_its_session_template(world: World, runtime, template):
    args = [] if runtime.startswith("worker-") else ["--mode", "session"]
    code, result = world.start(runtime, *args)
    assert code == 0 and result["mode"] == "session"
    assert world.hc_calls("run")[0][-2] == template


def test_a_session_start_says_when_hc_could_not_deliver_the_task(world: World):
    # Measured: Claude Code in a folder it has not trusted opens on a trust dialog; hc will not type into it.
    world.update(session={
        "status": {"app": "claude-code", "state": "blocked", "kind": "permission", "msg": "trust this folder"}, "turn": 0,
        "first_message": {"sent": False, "reason": "t901 is blocked (permission); typing would answer its dialog"},
    })
    code, result = world.start("claude", "--mode", "session")
    assert code == 0 and "not delivered" in result["note"] and "trust this folder" in result["note"]
    code, out, _err = world.main("start", "claude", "--mode", "session", "--cwd", str(world.repo), "--task", "x")
    assert code == 0 and "not delivered" in out


def test_workers_run_in_session_mode_only(world: World):
    code, result = world.start("worker-b", "--mode", "ask")
    assert code == dispatch.EXIT_USAGE and "session" in result["error"]
    assert world.hc_calls() == []


def test_a_task_with_shell_signs_reaches_a_session_as_one_argument(world: World, tmp_path: Path):
    marker = tmp_path / "pwned"
    task = TRICKY.format(marker=marker)
    code, result = world.start("claude", "--mode", "session", "--task", task)
    assert code == 0, result
    run = world.hc_calls("run")[0]
    assert run[-3:-1] == ["--", "heartbeat-claude-code"] and run[-1].startswith(task + "\n\n---\n")
    assert not marker.exists()


def test_report_to_parent_lets_hc_notify_the_calling_terminal(world: World):
    world.start("claude", "--report-to-parent")
    world.start("claude")
    with_parent, without = world.hc_calls("run")
    assert "--outlive-parent" in with_parent and "--no-parent" not in with_parent and "--no-notify" not in with_parent
    assert "--outlive-parent" in without and "--no-parent" in without and "--no-notify" in without


# --------------------------------------------------------------------------- names


def test_default_names_are_runtime_project_or_folder_and_four_hex_within_hcs_limits(world: World, tmp_path: Path):
    odd = tmp_path / "My Repo.v2 (Copy) with a very long folder name indeed"
    odd.mkdir()
    code, result = world.start("codex", cwd=odd)
    assert code == 0 and re.fullmatch(r"codex-my-repo-v2-copy-with-[0-9a-f]{4}", result["name"])
    code, result = world.start("worker-a", "--project", "heartbeat-console")
    assert code == 0 and re.fullmatch(r"worker-a-heartbeat-console-[0-9a-f]{4}", result["name"])
    for name in (r["name"] for r in (world.json("ls")[1]["jobs"])):
        assert re.fullmatch(r"[a-z0-9_-]{1,32}", name)


def test_an_explicit_name_is_sanitised(world: World):
    code, result = world.start("claude", "--name", "Review Auth.v2")
    assert code == 0 and result["name"] == "review-auth-v2"
    assert world.hc_calls("run")[0][3:5] == ["--name", "review-auth-v2"]


def test_a_name_in_use_is_refused_before_anything_starts(world: World):
    assert world.start("claude", "--name", "probe-1")[0] == 0
    code, result = world.start("claude", "--name", "probe-1")  # its job dir is kept, even after close
    assert code == dispatch.EXIT_REFUSED == 5 and result["reason"] == "refused" and "probe-1" in result["error"]
    world.add_terminal(fake_terminal("t5", "probe-2", labels={"where": "heartbeat / 2"}))  # an operator terminal
    code, result = world.start("claude", "--name", "probe-2")
    assert code == 5 and "probe-2" in result["error"]
    assert len(world.hc_calls("run")) == 1 and not (world.root / "probe-2").exists()


# --------------------------------------------------------------------------- caps


@pytest.mark.parametrize(("runtime", "cap"), [("codex", 3), ("agy", 3), ("worker-a", 1), ("worker-b", 1)])
def test_paid_runtimes_and_workers_are_capped_and_the_refusal_names_the_holders(world: World, runtime, cap):
    world.update(hold=True)  # one-shots stay running
    held = [world.start(runtime)[1] for _ in range(cap)]
    assert all(r["ok"] for r in held)
    code, result = world.start(runtime)
    assert code == dispatch.EXIT_CAP == 4 and result["reason"] == "cap"
    assert sorted(result["holders"]) == sorted(r["name"] for r in held)
    assert all(r["name"] in result["error"] and r["address"] in result["error"] for r in held)
    assert len(world.hc_calls("run")) == cap
    # A finished job no longer holds a slot; neither does a closed one.
    world.set_terminal(held[0]["address"], state="finished", exit_code=0)
    code, newer = world.start(runtime)
    assert code == 0, newer
    assert world.start(runtime)[0] == 4
    assert world.json("close", newer["name"])[0] == 0
    assert world.start(runtime)[0] == 0


def test_claude_is_not_capped(world: World):
    world.update(hold=True)
    assert [world.start("claude")[0] for _ in range(5)] == [0] * 5


# --------------------------------------------------------------------------- start: failures


def test_a_runtime_missing_from_path_is_an_error_before_hc(world: World):
    (world.bin / "codex").unlink()
    code, result = world.start("codex")
    assert code == dispatch.EXIT_ERROR == 1 and "codex" in result["error"] and "PATH" in result["error"]
    assert world.hc_calls() == [] and not world.root.exists()


def test_hc_missing_is_an_error_and_leaves_no_job_behind(world: World, monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    monkeypatch.setenv("HC_BIN", str(tmp_path / "no-hc-here"))
    code, result = world.start("claude")
    assert code == 1 and result["reason"] == "hc_error" and "no-hc-here" in result["error"]
    assert not world.root.exists() or list(world.root.iterdir()) == []


def test_an_hc_run_failure_is_recorded_in_the_kept_job_dir(world: World):
    world.update(run_error={"kind": "spawn_failed", "message": "fork failed"})
    code, result = world.start("claude", "--name", "will-fail")
    assert code == 1 and result["reason"] == "hc_error" and "fork failed" in result["error"]
    meta = json.loads((world.root / "will-fail" / "meta.json").read_text(encoding="utf-8"))
    assert meta["address"] is None and meta["closed_at"] and "fork failed" in meta["error"]
    assert world.json("ls")[1]["jobs"] == []
    [job] = world.json("ls", "--all")[1]["jobs"]
    assert job["name"] == "will-fail" and job["state"] == "closed"


# --------------------------------------------------------------------------- close, end to end


def test_close_kills_and_removes_a_running_job_and_keeps_its_dir(world: World):
    world.update(hold=True)
    code, result = world.start("claude")
    name, address = result["name"], result["address"]
    code, closed = world.json("close", name)
    assert code == 0, closed
    assert closed["killed"] is True and closed["removed"] is True and closed["address"] == address
    assert [c for c in world.hc_calls() if c[0] in ("kill", "rm")] == [["kill", address, "--json"], ["rm", address, "--json"]]
    assert all(t["address"] != address for t in world.state()["terminals"])
    job = world.root / name
    assert sorted(p.name for p in job.iterdir()) == ["meta.json", "run.sh", "task.md"]
    assert json.loads((job / "meta.json").read_text(encoding="utf-8"))["closed_at"] == closed["closed_at"]
    assert world.json("ls")[1]["jobs"] == []
    [listed] = world.json("ls", "--all")[1]["jobs"]
    assert listed["name"] == name and listed["state"] == "closed"


def test_close_of_a_finished_one_shot_only_removes_its_terminal(world: World):
    code, result = world.start("claude")
    code, closed = world.json("close", result["name"])
    assert code == 0 and closed["killed"] is False and closed["removed"] is True
    assert world.hc_calls("kill") == []
    assert (world.root / result["name"] / "report.md").exists()


def test_close_refuses_a_terminal_that_is_not_a_dispatch_job(world: World):
    world.add_terminal(fake_terminal("t5", "operator-shell", labels={"where": "heartbeat / 2"}))
    code, closed = world.json("close", "operator-shell")
    assert code == dispatch.EXIT_REFUSED and closed["reason"] == "refused" and "operator-shell" in closed["error"]
    assert world.hc_calls() == []  # not even looked at


# --------------------------------------------------------------------------- the whole loop as a program


def test_the_script_runs_end_to_end_as_a_program(world: World):
    assert os.access(SCRIPT, os.X_OK)
    assert SCRIPT.read_text(encoding="utf-8").startswith("#!/usr/bin/env python3\n")

    def run(*argv: str) -> subprocess.CompletedProcess:
        return subprocess.run([str(SCRIPT), *argv], capture_output=True, text=True, timeout=60, env=dict(os.environ))

    started = run("start", "claude", "--cwd", str(world.repo), "--task", "How many files are directly in scripts/?", "--json")
    assert started.returncode == 0, started.stderr
    name = json.loads(started.stdout)["name"]
    waited = run("wait", name)
    assert waited.returncode == 0 and waited.stdout.startswith(f"{name}: done exit=0")
    shown = run("result", name)
    assert shown.returncode == 0 and "claude answer: 6" in shown.stdout
    listed = run("ls")
    assert listed.returncode == 0 and name in listed.stdout and "report ready" in listed.stdout
    closed = run("close", name)
    assert closed.returncode == 0 and closed.stdout.startswith(f"closed {name}")
    assert name in run("ls", "--all").stdout


# --------------------------------------------------------------------------- logic tests: an in-process hc


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0
        self.sleeps: list[float] = []

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds


class FakeHc:
    """In-process hc: terminals by address, every call recorded.

    `gets` and `waits` hold one step per `hc get` / `hc wait` call (a dict merged into the terminal, or a
    callable run on it) applied before answering; a wait step {"reason": "message"} is a message to the
    waiter. A wait that would time out moves the clock by its timeout."""

    def __init__(self, *terminals: dict, gets=(), waits=(), clock: Clock | None = None) -> None:
        self.terminals = {t["address"]: t for t in terminals}
        self.gets, self.waits = list(gets), list(waits)
        self.clock = clock
        self.calls: list[tuple] = []

    def _find(self, ref: str) -> dict:
        if ref not in self.terminals:
            raise dispatch.HcError("not_found", f'no terminal "{ref}"')
        return self.terminals[ref]

    @staticmethod
    def _apply(step, term: dict) -> None:
        if callable(step):
            step(term)
        else:
            term.update(step)

    def get(self, ref: str) -> dict:
        self.calls.append(("get", ref))
        term = self._find(ref)
        if self.gets:
            self._apply(self.gets.pop(0), term)
        return json.loads(json.dumps(term))

    def wait(self, ref: str, timeout: float, output: str | None = None) -> dict:
        self.calls.append(("wait", ref, timeout, output))
        term = self._find(ref)
        step = self.waits.pop(0) if self.waits else {}
        if isinstance(step, dict) and step.get("reason") == "message":
            return {"ended": False, "reason": "message", "from": "t5", "status": None, "terminal": ref, "turn": term["turn"]}
        self._apply(step, term)
        if term["state"] == "finished":
            return {"ended": True, "reason": "exit", "exit_code": term.get("exit_code"), "terminal": ref, "turn": term["turn"]}
        word = (term.get("status") or {}).get("state")
        if word in ("blocked", "error") or (output is None and word in ("done", "idle")):
            return {"ended": True, "reason": "status", "status": word, "terminal": ref, "turn": term["turn"]}
        if self.clock is not None:
            self.clock.now += timeout
        return {"ended": False, "reason": "timeout", "status": word, "terminal": ref, "turn": term["turn"]}

    def read(self, ref: str, lines: int) -> str:
        self.calls.append(("read", ref, lines))
        return self._find(ref).get("screen", "")

    def kill(self, ref: str) -> dict:
        self.calls.append(("kill", ref))
        term = self._find(ref)
        term.update(state="finished", signal=1, status=None)
        return dict(term)

    def rm(self, ref: str) -> dict:
        self.calls.append(("rm", ref))
        term = self._find(ref)
        if term["state"] == "live":
            raise dispatch.HcError("live", f"{ref} is still running")
        del self.terminals[ref]
        return {"removed": ref}

    def run(self, args: list[str]) -> dict:
        raise AssertionError(f"hc run was not expected here: {args}")


IDLE = {"app": "claude", "state": "idle"}
WORKING = {"app": "claude", "state": "working"}
DONE = {"app": "claude", "state": "done"}
BLOCKED = {"app": "antigravity", "state": "blocked", "kind": "permission", "msg": "Trust this folder?"}


def term(address: str, name: str, *, state: str = "live", status: dict | None = None, turn: int = 0,
         by: str | None = "orchestrator", exit_code: int | None = None, screen: str = "") -> dict:
    return {
        "address": address, "name": name, "labels": {"by": by, "runtime": "claude"} if by else {"where": "heartbeat / 2"},
        "state": state, "status": status, "status_ms": 1_795_000_000_000 if status else None, "turn": turn,
        "exit_code": exit_code, "signal": None, "screen": screen,
    }


def make_job(name: str, *, runtime: str = "claude", mode: str = "ask", address: str | None = "t901", age: float = 60,
             exit: int | None = None, report: str | None = None, last: str | None = None, stderr: str | None = None,
             closed: bool = False, first_turn: int = 0, first_message: dict | None = None,
             project: str | None = None, lane: str | None = None) -> Path:
    job = Path(os.environ["HEARTBEAT_DISPATCH_DIR"]) / name
    job.mkdir(parents=True)
    session = mode == "session"
    meta = {
        "name": name, "runtime": runtime, "mode": mode, "cwd": "/home/fakeuser/Projects/heartbeat-console",
        "project": project, "lane": lane, "model": None, "address": address,
        "started_at": dispatch.iso(NOW - age), "closed_at": dispatch.iso(NOW - 1) if closed else None,
        "template": f"heartbeat-{runtime}" if session else None, "report_to_parent": False,
        "first_turn": first_turn if session else None,
        "first_message": (first_message or {"sent": True, "started": True, "turn": first_turn}) if session else None,
        "error": None,
    }
    (job / "meta.json").write_text(json.dumps(meta), encoding="utf-8")
    (job / "task.md").write_text("the task\n", encoding="utf-8")
    for filename, text in (("report.md", report), ("last.md", last), ("stderr.log", stderr)):
        if text is not None:
            (job / filename).write_text(text, encoding="utf-8")
    if exit is not None:
        (job / "exit").write_text(f"{exit}\n", encoding="utf-8")
    return job


def run_main(argv: list[str], hc=None, clock: Clock | None = None) -> tuple[int, str, str]:
    out, err, clock = io.StringIO(), io.StringIO(), clock or Clock()
    code = dispatch.main(argv, hc=hc, sleep=clock.sleep, clock=clock, now=lambda: NOW, out=out, err=err)
    return code, out.getvalue(), err.getvalue()


def run_json(argv: list[str], hc=None, clock: Clock | None = None) -> tuple[int, dict]:
    code, out, _err = run_main([*argv, "--json"], hc, clock)
    return code, json.loads(out)


# --------------------------------------------------------------------------- ls


def _ls_world() -> FakeHc:
    make_job("claude-a-0001", address="t901", age=600, exit=0, report="6\n", project="heartbeat-console", lane="review")
    make_job("codex-b-0002", runtime="codex", address="t902", age=300)
    make_job("agy-c-0003", runtime="agy", address="t903", age=180)
    make_job("claude-d-0004", mode="session", address="t904", age=120, first_turn=0)
    make_job("claude-e-0005", address="t905", age=60)
    make_job("claude-f-0006", address="t906", age=30, exit=0, report="6\n", closed=True)
    make_job("claude-g-0007", mode="session", address="t907", age=20, first_turn=0)
    return FakeHc(
        term("t901", "claude-a-0001", state="finished", exit_code=0),
        term("t902", "codex-b-0002"),
        term("t903", "agy-c-0003", status=BLOCKED),
        term("t904", "claude-d-0004", status=DONE, turn=1),
        term("t907", "claude-g-0007", status=IDLE, turn=0),  # the task has not gone in yet
    )


def test_ls_lists_jobs_newest_first_with_state_age_project_and_report():
    hc = _ls_world()
    code, out, _err = run_main(["ls"], hc)
    assert code == 0
    header, *rows = out.splitlines()
    assert [r.split()[0] for r in rows] == ["claude-g-0007", "claude-e-0005", "claude-d-0004", "agy-c-0003", "codex-b-0002", "claude-a-0001"]
    row = {r.split()[0]: r for r in rows}
    assert "claude/ask" in row["claude-a-0001"] and "done exit=0" in row["claude-a-0001"] and "10m" in row["claude-a-0001"]
    assert "heartbeat-console/review" in row["claude-a-0001"] and "report ready" in row["claude-a-0001"]
    assert "codex/ask" in row["codex-b-0002"] and "running" in row["codex-b-0002"] and "5m" in row["codex-b-0002"]
    assert "blocked: permission Trust this folder?" in row["agy-c-0003"]
    assert "claude/session" in row["claude-d-0004"] and "idle" in row["claude-d-0004"] and "report ready" in row["claude-d-0004"]
    assert "gone" in row["claude-e-0005"]
    assert "running" in row["claude-g-0007"] and "report ready" not in row["claude-g-0007"]
    assert "claude-f-0006" not in out and "1 closed" in header
    assert ("get", "t901") not in hc.calls and ("get", "t906") not in hc.calls  # done or closed: no hc call needed


def test_ls_all_adds_closed_jobs():
    code, out, _err = run_main(["ls", "--all"], _ls_world())
    assert code == 0
    closed = next(r for r in out.splitlines() if r.startswith("claude-f-0006"))
    assert "closed exit=0" in closed


def test_ls_json_carries_the_facts_per_job():
    code, listed = run_json(["ls"], _ls_world())
    assert code == 0 and listed["ok"] is True and listed["hidden_closed"] == 1
    jobs = {j["name"]: j for j in listed["jobs"]}
    a = jobs["claude-a-0001"]
    assert (a["state"], a["state_text"], a["exit_code"], a["report_ready"], a["age_s"]) == ("done", "done exit=0", 0, True, 600)
    assert (a["project"], a["lane"], a["address"], a["runtime"], a["mode"]) == ("heartbeat-console", "review", "t901", "claude", "ask")
    assert jobs["agy-c-0003"]["state"] == "blocked" and jobs["agy-c-0003"]["blocked_on"] == {"kind": "permission", "msg": "Trust this folder?"}
    assert jobs["claude-d-0004"]["state"] == "idle" and jobs["claude-d-0004"]["report_ready"] is True
    assert jobs["claude-e-0005"]["state"] == "gone" and jobs["codex-b-0002"]["state"] == "running"


def test_ls_without_jobs_says_so():
    code, out, _err = run_main(["ls"], FakeHc())
    assert code == 0 and out.strip() == "No dispatch jobs."


# --------------------------------------------------------------------------- wait


def test_wait_is_done_at_once_when_the_exit_file_is_there():
    make_job("claude-a-0001", exit=0, report="6\n")
    hc = FakeHc()
    code, waited = run_json(["wait", "claude-a-0001"], hc)
    assert code == 0 and waited["outcome"] == "done" and waited["exit_code"] == 0 and waited["state_text"] == "done exit=0"
    assert hc.calls == []
    code, out, _err = run_main(["wait", "claude-a-0001"], hc)
    assert out.startswith("claude-a-0001: done exit=0")


def test_wait_on_a_running_one_shot_waits_for_its_exit_marker_and_says_still_running():
    make_job("codex-b-0002", runtime="codex", address="t902")
    clock = Clock()
    hc = FakeHc(term("t902", "codex-b-0002"), clock=clock)
    code, waited = run_json(["wait", "codex-b-0002", "--timeout", "30"], hc, clock)
    assert code == dispatch.EXIT_RUNNING == 2 and waited["outcome"] == "running" and waited["reason"] == "running"
    assert [c for c in hc.calls if c[0] == "wait"] == [("wait", "t902", 30.0, "DISPATCH-EXIT")]
    code, out, _err = run_main(["wait", "codex-b-0002", "--timeout", "30"], FakeHc(term("t902", "codex-b-0002"), clock=Clock()))
    assert code == 2 and "still running" in out


def test_wait_sees_a_one_shot_finish_while_hc_waits():
    job = make_job("codex-b-0002", runtime="codex", address="t902")

    def finish(t: dict) -> None:
        (job / "exit").write_text("0\n", encoding="utf-8")
        t.update(state="finished", exit_code=0)

    hc = FakeHc(term("t902", "codex-b-0002"), waits=[finish])
    code, waited = run_json(["wait", "codex-b-0002"], hc)
    assert code == 0 and waited["exit_code"] == 0 and [c[0] for c in hc.calls] == ["get", "wait"]


def test_a_one_shot_that_ended_without_writing_its_exit_code_is_gone():
    make_job("claude-e-0005", address="t905")
    hc = FakeHc(term("t905", "claude-e-0005", state="finished", exit_code=None))
    code, waited = run_json(["wait", "claude-e-0005"], hc)
    assert code == 1 and waited["outcome"] == "error" and waited["state"] == "gone"


def test_wait_reports_a_block_with_what_it_waits_on_after_a_short_confirmation():
    make_job("agy-c-0003", runtime="agy", address="t903")
    clock = Clock()
    hc = FakeHc(term("t903", "agy-c-0003", status=BLOCKED), clock=clock)
    code, waited = run_json(["wait", "agy-c-0003"], hc, clock)
    assert code == dispatch.EXIT_BLOCKED == 3 and waited["outcome"] == "blocked"
    assert waited["blocked_on"] == {"kind": "permission", "msg": "Trust this folder?"}
    assert sum(clock.sleeps) >= dispatch.BLOCKED_GRACE
    code, out, _err = run_main(["wait", "agy-c-0003"], hc)
    assert code == 3 and "blocked on permission: Trust this folder?" in out and "operator" in out and "t903" in out


def test_a_block_that_clears_within_the_confirmation_is_not_reported():
    make_job("agy-c-0003", runtime="agy", address="t903")
    clock = Clock()
    hc = FakeHc(term("t903", "agy-c-0003", status=BLOCKED), gets=[{}, {"status": WORKING}], clock=clock)
    code, waited = run_json(["wait", "agy-c-0003", "--timeout", "20"], hc, clock)
    assert code == 2 and waited["outcome"] == "running"


def test_a_session_is_done_when_its_turn_ends_after_the_task_went_in():
    make_job("claude-d-0004", mode="session", address="t904", first_turn=0)
    clock = Clock()
    # idle before the task starts (hc wait answers at once), then the turn ends
    hc = FakeHc(term("t904", "claude-d-0004", status=IDLE, turn=0), waits=[{}, {"status": DONE, "turn": 1}], clock=clock)
    code, waited = run_json(["wait", "claude-d-0004"], hc, clock)
    assert code == 0 and waited["outcome"] == "done" and waited["state"] == "idle"
    waits = [c for c in hc.calls if c[0] == "wait"]
    assert len(waits) == 2 and all(c[3] is None for c in waits)  # an agent: no --output
    assert clock.sleeps and max(clock.sleeps) <= dispatch.POLL_INTERVAL  # no busy loop while it had not started


def test_a_session_still_working_at_the_timeout_is_still_running():
    make_job("claude-d-0004", mode="session", address="t904")
    clock = Clock()
    hc = FakeHc(term("t904", "claude-d-0004", status=WORKING), clock=clock)
    code, waited = run_json(["wait", "claude-d-0004", "--timeout", "45"], hc, clock)
    assert code == 2 and [c for c in hc.calls if c[0] == "wait"] == [("wait", "t904", 45.0, None)]


def test_a_session_reporting_an_error_is_an_error():
    make_job("claude-d-0004", mode="session", address="t904")
    hc = FakeHc(term("t904", "claude-d-0004", status={"app": "claude", "state": "error", "msg": "API overloaded"}, turn=1))
    code, waited = run_json(["wait", "claude-d-0004"], hc)
    assert code == 1 and waited["outcome"] == "error" and "API overloaded" in waited["error"]


def test_a_session_whose_task_was_not_delivered_is_an_error():
    make_job("claude-d-0004", mode="session", address="t904", first_message={"sent": False, "reason": "no status within 60 s"})
    hc = FakeHc(term("t904", "claude-d-0004", status=IDLE))
    code, waited = run_json(["wait", "claude-d-0004"], hc)
    assert code == 1 and "not delivered" in waited["error"] and "no status within 60 s" in waited["error"]


def test_a_session_blocked_before_its_task_went_in_says_the_task_was_not_delivered():
    # Measured with Claude Code 2.1.327: a folder it has not trusted yet opens on a trust dialog, and hc
    # does not type the task into a dialog.
    reason = "t904 is blocked (permission); typing would answer its dialog; read its screen first (hc read t904), or --force"
    trust = {"app": "claude-code", "state": "blocked", "kind": "permission", "msg": "trust this folder"}
    make_job("claude-d-0004", mode="session", address="t904", first_message={"sent": False, "reason": reason})
    hc = FakeHc(term("t904", "claude-d-0004", status=trust))
    code, waited = run_json(["wait", "claude-d-0004"], hc)
    assert code == 3 and waited["blocked_on"] == {"kind": "permission", "msg": "trust this folder"}
    assert "not delivered" in waited["note"]
    code, out, _err = run_main(["wait", "claude-d-0004"], hc)
    assert "trust this folder" in out and "not delivered" in out and "start it again" in out


def test_a_session_whose_agent_exited_is_done():
    make_job("claude-d-0004", mode="session", address="t904")
    code, waited = run_json(["wait", "claude-d-0004"], FakeHc(term("t904", "claude-d-0004", state="finished", exit_code=0)))
    assert code == 0 and waited["state"] == "done" and waited["exit_code"] == 0


def test_wait_on_a_job_whose_terminal_is_gone_is_an_error():
    make_job("claude-e-0005", address="t905")
    code, waited = run_json(["wait", "claude-e-0005"], FakeHc())
    assert code == 1 and waited["state"] == "gone" and "gone" in waited["error"]


def test_wait_on_an_unknown_job_is_an_error_without_hc():
    hc = FakeHc()
    code, waited = run_json(["wait", "no-such-job"], hc)
    assert code == 1 and "no-such-job" in waited["error"] and hc.calls == []


def test_a_message_to_the_waiter_ends_the_wait_early():
    make_job("codex-b-0002", runtime="codex", address="t902")
    hc = FakeHc(term("t902", "codex-b-0002"), waits=[{"reason": "message"}])
    code, waited = run_json(["wait", "codex-b-0002"], hc)
    assert code == 2 and "message" in waited["note"]


def test_wait_with_timeout_zero_only_checks():
    make_job("codex-b-0002", runtime="codex", address="t902")
    hc = FakeHc(term("t902", "codex-b-0002"))
    code, _waited = run_json(["wait", "codex-b-0002", "--timeout", "0"], hc)
    assert code == 2 and [c[0] for c in hc.calls] == ["get"]


def test_an_hc_failure_while_waiting_is_an_error():
    make_job("codex-b-0002", runtime="codex", address="t902")

    class Down(FakeHc):
        def get(self, ref):
            raise dispatch.HcError("unavailable", "cannot reach the herdr-core socket")

    code, waited = run_json(["wait", "codex-b-0002"], Down())
    assert code == 1 and waited["reason"] == "hc_error" and "herdr-core socket" in waited["error"]


# --------------------------------------------------------------------------- result


def test_result_shows_a_long_report_as_head_and_tail_with_the_exit_code():
    report = "".join(f"line {i}\n" for i in range(1, 11))
    make_job("claude-a-0001", exit=0, report=report)
    code, shown = run_json(["result", "claude-a-0001", "--lines", "4"], FakeHc())
    assert code == 0 and shown["exit_code"] == 0 and shown["truncated"] is True and shown["report_lines"] == 10
    lines = shown["report"].splitlines()
    assert lines[:2] == ["line 1", "line 2"] and lines[-2:] == ["line 9", "line 10"] and "6 lines omitted" in lines[2]
    assert len(lines) == 5 and shown["stderr_tail"] is None and shown["state"] == "done"
    code, shown = run_json(["result", "claude-a-0001"], FakeHc())
    assert shown["truncated"] is False and shown["report"] == report.rstrip("\n")
    code, out, _err = run_main(["result", "claude-a-0001", "--lines", "4"], FakeHc())
    assert out.startswith("claude-a-0001: claude ask, done exit=0\n") and "line 10" in out and "line 5" not in out


def test_result_adds_the_stderr_tail_when_the_exit_code_is_not_zero():
    make_job("claude-a-0001", exit=3, report="partial answer\n", stderr="".join(f"err {i}\n" for i in range(1, 31)))
    code, shown = run_json(["result", "claude-a-0001"], FakeHc())
    assert code == 0 and shown["exit_code"] == 3 and shown["report"] == "partial answer"
    tail = shown["stderr_tail"].splitlines()
    assert len(tail) == dispatch.STDERR_TAIL and tail[-1] == "err 30" and "err 10" not in tail
    code, out, _err = run_main(["result", "claude-a-0001"], FakeHc())
    assert "done exit=3" in out and "err 30" in out and "stderr" in out


AGY_DENIED = (
    'jetski: no output produced — a tool required the "command" permission that headless mode cannot prompt for, '
    "so it was auto-denied. Add an allow-rule under permissions.allow in settings.json (e.g. command(<target>)).\n"
)


def test_an_empty_report_brings_the_stderr_tail_even_on_exit_zero():
    # agy 1.5.11 -p ends the whole run at the first denied tool: nothing on stdout, exit 0, the reason on stderr.
    make_job("agy-c-0003", runtime="agy", exit=0, report="", stderr=AGY_DENIED)
    code, shown = run_json(["result", "agy-c-0003"], FakeHc())
    assert code == 0 and shown["report"] == "" and "auto-denied" in shown["stderr_tail"]
    code, waited = run_json(["wait", "agy-c-0003"], FakeHc())
    assert code == 0 and waited["report_ready"] is False
    code, out, _err = run_main(["wait", "agy-c-0003"], FakeHc())
    assert out.startswith("agy-c-0003: done exit=0") and "empty report" in out


def test_agy_one_shot_prompts_say_file_tools_only_because_any_command_ends_the_run(world: World):
    world.start("agy")
    world.start("claude")
    world.start("agy", "--mode", "edit")
    agy_prompt, claude_prompt, agy_edit_prompt = (
        call["argv"][1] if call["name"] == "agy" else call["stdin"] for call in world.runtime_calls()
    )
    for prompt in (agy_prompt, agy_edit_prompt):
        assert "file tools" in prompt and "shell command" in prompt and "ends the run" in prompt
        assert "git log" not in prompt  # no command is allowed, so none is offered
    assert "ends the run" not in claude_prompt
    # A session can ask the operator, so its message carries no such warning.
    code, result = world.start("agy", "--mode", "session")
    assert code == 0 and "ends the run" not in world.hc_calls("run")[-1][-1]


def test_result_prefers_codexs_last_message():
    job = make_job("codex-b-0002", runtime="codex", exit=0, report="stdout\n", last="the last message\n")
    code, shown = run_json(["result", "codex-b-0002"], FakeHc())
    assert code == 0 and shown["report"] == "the last message" and shown["report_path"] == str(job / "last.md")


def test_result_of_a_running_one_shot_shows_the_output_so_far():
    make_job("claude-a-0001", address="t901", report="partial\n")
    code, shown = run_json(["result", "claude-a-0001"], FakeHc(term("t901", "claude-a-0001")))
    assert code == 0 and shown["state"] == "running" and shown["exit_code"] is None and shown["report"] == "partial"


def test_a_session_result_is_the_reply_on_screen_plus_report_md_when_there_is_one():
    job = make_job("claude-d-0004", mode="session", address="t904")
    screen = "● Done.\nFinal report: did X, verified Y\n\n"
    hc = FakeHc(term("t904", "claude-d-0004", status=DONE, turn=1, screen=screen))
    code, shown = run_json(["result", "claude-d-0004", "--lines", "50"], hc)
    assert code == 0 and shown["state"] == "idle" and shown["report"] is None
    assert shown["screen"] == "● Done.\nFinal report: did X, verified Y" and ("read", "t904", 50) in hc.calls
    (job / "report.md").write_text("a written report\n", encoding="utf-8")
    code, shown = run_json(["result", "claude-d-0004"], hc)
    assert shown["report"] == "a written report" and shown["screen"].startswith("● Done.")
    code, out, _err = run_main(["result", "claude-d-0004"], hc)
    assert "a written report" in out and "Final report: did X" in out and "hc read t904" in out


def test_a_session_whose_terminal_is_gone_shows_its_report_md_or_says_there_is_nothing():
    job = make_job("claude-d-0004", mode="session", address="t904")
    code, shown = run_json(["result", "claude-d-0004"], FakeHc())
    assert code == 1 and "gone" in shown["error"]
    (job / "report.md").write_text("kept\n", encoding="utf-8")
    code, shown = run_json(["result", "claude-d-0004"], FakeHc())
    assert code == 0 and shown["report"] == "kept" and shown["screen"] is None


def test_result_of_an_unknown_job_is_an_error():
    code, shown = run_json(["result", "nope"], FakeHc())
    assert code == 1 and "nope" in shown["error"]


# --------------------------------------------------------------------------- close


def test_close_refuses_a_terminal_whose_labels_or_name_are_not_this_jobs():
    for other in (term("t901", "claude-a-0001", by=None), term("t901", "someone-else")):  # e.g. the address was reused
        job = make_job("claude-a-0001", address="t901")
        hc = FakeHc(other)
        code, closed = run_json(["close", "claude-a-0001"], hc)
        assert code == dispatch.EXIT_REFUSED and closed["reason"] == "refused" and "by=orchestrator" in closed["error"]
        assert [c[0] for c in hc.calls] == ["get"]
        assert json.loads((job / "meta.json").read_text(encoding="utf-8"))["closed_at"] is None
        for path in job.iterdir():
            path.unlink()
        job.rmdir()


def test_close_of_a_job_whose_terminal_is_gone_still_closes_and_twice_is_harmless():
    job = make_job("claude-a-0001", address="t901")
    hc = FakeHc()
    code, closed = run_json(["close", "claude-a-0001"], hc)
    assert code == 0 and closed["killed"] is False and closed["removed"] is False and "gone" in closed["note"]
    assert json.loads((job / "meta.json").read_text(encoding="utf-8"))["closed_at"] == dispatch.iso(NOW)
    code, closed = run_json(["close", "claude-a-0001"], hc)
    assert code == 0 and "already closed" in closed["note"] and hc.calls == [("get", "t901")]


def test_close_of_an_unknown_job_is_refused_without_hc():
    hc = FakeHc(term("t901", "t901-shell", by=None))
    code, closed = run_json(["close", "nope"], hc)
    assert code == 5 and "nope" in closed["error"] and hc.calls == []


def test_close_without_json_says_what_happened():
    make_job("claude-a-0001", address="t901")
    hc = FakeHc(term("t901", "claude-a-0001"))
    code, out, _err = run_main(["close", "claude-a-0001"], hc)
    assert code == 0 and out.startswith("closed claude-a-0001 (t901): killed and removed; job dir kept: ")
    assert [c[0] for c in hc.calls] == ["get", "kill", "rm"]


# --------------------------------------------------------------------------- usage


@pytest.mark.parametrize(
    "argv",
    [
        ["start", "cursor", "--cwd", ".", "--task", "x"],
        ["start", "claude", "--task", "x"],
        ["start", "claude", "--cwd", "/nonexistent/dir", "--task", "x"],
        ["start", "claude", "--cwd", "."],
        ["start", "claude", "--cwd", ".", "--task", "x", "--task-file", "f.md"],
        ["start", "claude", "--cwd", ".", "--task", "   "],
        ["start", "claude", "--cwd", ".", "--task-file", "/nonexistent/task.md"],
        ["start", "claude", "--cwd", ".", "--task", "x", "--mode", "yolo"],
        ["start", "worker-a", "--cwd", ".", "--task", "x", "--mode", "edit"],
        ["start", "claude", "--cwd", ".", "--task", "x", "--mode", "session", "--model", "opus"],
        ["start", "claude", "--cwd", ".", "--task", "x", "--project", "not a slug"],
        ["start", "claude", "--cwd", ".", "--task", "x", "--lane", "a/b"],
        ["start", "claude", "--cwd", ".", "--task", "x", "--name", "!!!"],
        ["start", "agy", "--cwd", ".", "--task", "x" * 200_000],
        ["wait", "../etc"],
        ["wait", "x", "--timeout", "-1"],
        ["result", "x", "--lines", "-3"],
        ["close"],
        ["frobnicate"],
        [],
    ],
    ids=[
        "unknown-runtime", "no-cwd", "missing-cwd", "no-task", "task-and-file", "blank-task", "missing-task-file",
        "bad-mode", "worker-edit", "session-model", "bad-project", "bad-lane", "bad-name", "agy-task-too-long",
        "path-name", "negative-timeout", "negative-lines", "close-no-name", "unknown-command", "nothing",
    ],
)
def test_bad_arguments_exit_64_without_calling_hc(argv):
    hc = FakeHc()
    code, result = run_json(argv, hc)
    assert code == dispatch.EXIT_USAGE == 64
    assert result["ok"] is False and result["reason"] == "usage" and result["error"]
    assert hc.calls == []


def test_without_json_a_usage_error_goes_to_stderr():
    code, out, err = run_main(["start", "cursor", "--cwd", ".", "--task", "x"], FakeHc())
    assert code == 64 and out == "" and "cursor" in err and "claude" in err


# --------------------------------------------------------------------------- the hc client


class FakeRun:
    """Stands in for subprocess.run; answers (returncode, stdout, stderr) or raises, in order."""

    def __init__(self, *answers) -> None:
        self.answers = list(answers)
        self.calls: list[tuple[list[str], dict]] = []

    def __call__(self, argv, **kwargs):
        assert not {"keys", "send", "server", "update", "--force"} & set(argv)
        self.calls.append((argv, kwargs))
        answer = self.answers.pop(0)
        if isinstance(answer, BaseException):
            raise answer
        code, stdout, stderr = answer
        return subprocess.CompletedProcess(argv, code, stdout, stderr)


def test_the_hc_client_argv_matches_hc_0_1_19():
    run_ = FakeRun(
        (0, '{"address":"t901","agent":"bash","cwd":"/x","name":"n","state":"live","turn":0}\n', ""),
        (0, json.dumps(term("t901", "n")), ""),
        (0, '{"children":[],"ended":false,"exit_code":null,"reason":"timeout","signal":null,"status":null,"terminal":"t901","turn":0}', ""),
        (0, '{"complete":true,"how":"history","text":"hello\\nDISPATCH-EXIT 0"}', ""),
        (0, json.dumps(term("t901", "n", state="finished")), ""),
        (0, '{"removed":"t901"}', ""),
    )
    hc = dispatch.Hc(binary="/opt/hc/bin/hc", run=run_)
    assert hc.run(["--bg", "--json", "--name", "n", "--", "true"])["address"] == "t901"
    assert hc.get("t901")["name"] == "n"
    assert hc.wait("t901", 29.2, "DISPATCH-EXIT")["reason"] == "timeout"
    assert hc.read("t901", 200) == "hello\nDISPATCH-EXIT 0"
    assert hc.kill("t901")["state"] == "finished"
    assert hc.rm("t901") == {"removed": "t901"}
    assert [argv for argv, _ in run_.calls] == [
        ["/opt/hc/bin/hc", "run", "--bg", "--json", "--name", "n", "--", "true"],
        ["/opt/hc/bin/hc", "get", "t901", "--json"],
        ["/opt/hc/bin/hc", "wait", "t901", "--output", "DISPATCH-EXIT", "--timeout", "30", "--json"],
        ["/opt/hc/bin/hc", "read", "t901", "--lines", "200", "--json"],
        ["/opt/hc/bin/hc", "kill", "t901", "--json"],
        ["/opt/hc/bin/hc", "rm", "t901", "--json"],
    ]
    for argv, kwargs in run_.calls:
        assert kwargs["stdin"] is subprocess.DEVNULL and kwargs["capture_output"] is True and kwargs["timeout"] > 0
    assert run_.calls[2][1]["timeout"] > 30  # the subprocess outlives hc's own wait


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
        hc = dispatch.Hc(binary="/opt/hc/bin/hc", run=FakeRun(answer))
        with pytest.raises(dispatch.HcError) as exc:
            hc.get("t99")
        assert exc.value.kind == kind and text in exc.value.message


def test_a_wait_answer_is_kept_even_when_hc_exits_non_zero():
    blocked = '{"children":[],"ended":true,"exit_code":null,"reason":"status","signal":null,"status":"blocked","terminal":"t901","turn":2}'
    hc = dispatch.Hc(binary="/opt/hc/bin/hc", run=FakeRun((9, blocked, "")))
    assert hc.wait("t901", 10)["status"] == "blocked"


def test_hc_bin_names_the_hc_binary(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("HC_BIN", "/opt/hc/bin/hc")
    assert dispatch.resolve_hc() == "/opt/hc/bin/hc" and dispatch.Hc().binary == "/opt/hc/bin/hc"


def test_the_job_dir_defaults_under_hermes_cache(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.delenv("HEARTBEAT_DISPATCH_DIR")
    assert dispatch.jobs_root() == Path.home() / ".hermes" / "cache" / "dispatch"


# --------------------------------------------------------------------------- staff jobs (--as): the company's people

STAFF_CATALOG = {"frontend-developer": "sonnet", "code-reviewer": "inherit", "devops-incident-responder": "sonnet"}


def _staff_seat(seat: str, title: str, slug: str, name: str, agent: str, *, kind: str = "catalog", status: str = "active",
                reports_to: str | None = None) -> dict:
    return {"id": seat, "title": title, "tier": "employee", "room": "tech", "reports_to": reports_to,
            "holder": {"slug": slug, "name": name, "kind": kind, "agent": agent,
                       "model": STAFF_CATALOG.get(agent), "hired_at": "2026-12-26", "status": status}}


@pytest.fixture
def staff(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A scratch company (Test Industries) and agent catalog: never the operator's."""
    cdir, cat = tmp_path / "company", tmp_path / "catalog"
    cdir.mkdir()
    cat.mkdir()
    for agent, model in STAFF_CATALOG.items():
        (cat / f"{agent}.md").write_text(
            f"---\nname: {agent}\ndescription: \"Use for {agent} work.\"\ntools: Read\nmodel: {model}\n---\n\nYou are a senior {agent}.\n",
            encoding="utf-8")
    org = {
        "schema": 1, "company": {"name": "Test Industries", "ceo": "You"}, "rules": {"judge_after": 10, "done_hours": 12},
        "rooms": [{"id": "tech", "name": "Technology", "kind": "department", "head_seat": "software-lead", "projects": []}],
        "seats": [
            _staff_seat("software-lead", "Software Lead", "owen-mercer", "Owen Mercer", "code-reviewer"),
            _staff_seat("frontend-developer", "Frontend Developer", "kai-nakamura", "Kai Nakamura", "frontend-developer", reports_to="software-lead"),
            _staff_seat("incident-responder", "Incident Responder", "leo-fischer", "Leo Fischer", "devops-incident-responder", status="paused"),
            _staff_seat("chief-of-staff", "Chief of Staff", "avery-fenwick", "Avery Fenwick", "orchestrator", kind="profile"),
            {"id": "penetration-tester", "title": "Penetration Tester", "tier": "employee", "room": "tech", "reports_to": None, "holder": None},
        ],
        "alumni": [{"slug": "marcus-lee", "name": "Marcus Lee", "seat": "penetration-tester", "reason": "test"}],
    }
    (cdir / "org.json").write_text(json.dumps(org), encoding="utf-8")
    monkeypatch.setenv("HEARTBEAT_COMPANY_DIR", str(cdir))
    monkeypatch.setenv("HEARTBEAT_AGENT_CATALOG", str(cat))
    return cdir


def test_a_staff_job_puts_the_persona_before_the_task_and_records_who(world: World, staff: Path):
    code, result = world.start("claude", "--as", "kai-nakamura", "--project", "console")
    assert code == 0, result
    assert result["employee"] == "kai-nakamura"
    job = world.root / result["name"]
    prompt = (job / "task.md").read_text(encoding="utf-8")
    assert prompt.startswith("You are Kai Nakamura, Frontend Developer at Test Industries, in the Technology department.")
    assert "You report to Owen Mercer, Software Lead." in prompt and "You are a senior frontend-developer." in prompt
    assert "\n\n---\n\nYour job:\n\nHow many files are directly in scripts/?\n\n---\n" in prompt
    meta = json.loads((job / "meta.json").read_text(encoding="utf-8"))
    assert meta["employee"] == "kai-nakamura" and meta["task"] == "How many files are directly in scripts/?"
    [call] = world.runtime_calls()
    assert call["argv"] == claude_argv(model="sonnet")  # the persona's model, since none was given
    assert call["stdin"] == prompt


def test_an_explicit_model_beats_the_personas_and_inherit_passes_none(world: World, staff: Path):
    assert world.start("claude", "--as", "kai-nakamura", "--model", "opus")[0] == 0
    assert world.runtime_calls()[-1]["argv"] == claude_argv(model="opus")
    assert world.start("claude", "--as", "owen-mercer")[0] == 0
    assert world.runtime_calls()[-1]["argv"] == claude_argv()
    assert world.start("codex", "--as", "kai-nakamura")[0] == 0  # a Claude model name means nothing to codex
    assert "-m" not in world.runtime_calls()[-1]["argv"]


@pytest.mark.parametrize("who, code, words", [
    ("leo-fischer", dispatch.EXIT_REFUSED, "paused"),
    ("marcus-lee", dispatch.EXIT_REFUSED, "left the company"),
    ("nobody", dispatch.EXIT_USAGE, "nobody on staff"),
    ("avery-fenwick", dispatch.EXIT_REFUSED, "orchestrator"),
    ("Bad Name!", dispatch.EXIT_USAGE, "staff name"),
])
def test_staff_jobs_are_refused_for_paused_departed_unknown_or_orchestrator_staff(world: World, staff: Path, who, code, words):
    got, result = world.start("claude", "--as", who)
    assert got == code and words in result["error"], result
    assert world.hc_calls("run") == []
    assert not world.root.exists() or list(world.root.iterdir()) == []


def test_without_a_company_a_staff_job_is_an_error_and_plain_jobs_still_run(world: World, tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("HEARTBEAT_COMPANY_DIR", str(tmp_path / "no-company"))
    code, result = world.start("claude", "--as", "kai-nakamura")
    assert code == dispatch.EXIT_ERROR and "no company" in result["error"]
    code, result = world.start("claude")
    assert code == 0 and "employee" not in result
    meta = json.loads((world.root / result["name"] / "meta.json").read_text(encoding="utf-8"))
    assert meta["employee"] is None and meta["task"] == "How many files are directly in scripts/?"


def test_wait_and_ls_remember_that_a_job_was_blocked():
    make_job("agy-c-0003", runtime="agy", address="t903")
    make_job("agy-c-0004", runtime="agy", address="t904")
    clock = Clock()
    hc = FakeHc(term("t903", "agy-c-0003", status=BLOCKED), term("t904", "agy-c-0004", status=BLOCKED), clock=clock)
    run_json(["wait", "agy-c-0003"], hc, clock)
    root = Path(os.environ["HEARTBEAT_DISPATCH_DIR"])
    assert json.loads((root / "agy-c-0003" / "meta.json").read_text(encoding="utf-8"))["blocked_seen"] is True
    assert "blocked_seen" not in json.loads((root / "agy-c-0004" / "meta.json").read_text(encoding="utf-8"))
    run_json(["ls"], hc, clock)
    assert json.loads((root / "agy-c-0004" / "meta.json").read_text(encoding="utf-8"))["blocked_seen"] is True



# --------------------------------------------------------------------------- staff jobs open as Herdr tabs


class FakeHerdr:
    """In-process herdr-app: `ls` answers the listing (or fails while the window is down); `do` records the command
    and answers it. A space.new it answers is listed from then on, the way the real window lists a new space."""

    def __init__(self, *spaces: dict, down: bool = False, answers: dict | None = None, fail: str | None = None) -> None:
        self.listing = {"spaces": [dict(s, tabs=list(s.get("tabs", []))) for s in spaces]}
        self.down, self.answers, self.fail = down, dict(answers or {}), fail
        self.calls: list[list[str]] = []
        self.binary = "herdr-app"

    def ls(self) -> dict:
        self.calls.append(["ls"])
        if self.down:
            raise RuntimeError("herdr-app ls exited 1: herdr-app: no window is running")
        return json.loads(json.dumps(self.listing))

    def do(self, command: list[str], need_answer: bool = True) -> dict:
        self.calls.append(["do", *command])
        if self.fail:
            raise RuntimeError(self.fail)
        answer = dict(self.answers[command[0]])
        if command[0] == "space.new":
            self.listing["spaces"].append({"id": answer["space"], "name": command[command.index("--name") + 1], "tabs": []})
        return answer


class FakeLanesConsole:
    """The Console's GET /api/lanes/<key> for dispatch.py: canned lane rows; any other key is not a lane."""

    def __init__(self, rows: dict | None = None) -> None:
        self.rows = rows or {}
        self.calls: list[str] = []

    def lane(self, key: str, fresh: bool = False) -> dict:
        self.calls.append(key)
        if key not in self.rows:
            raise LookupError(f"no lane matches {key!r}")
        return self.rows[key]


class TabHc(FakeHc):
    """FakeHc that also starts background terminals (`run`) and labels terminals (`label`)."""

    def __init__(self, *terminals: dict, label_error: Exception | None = None) -> None:
        super().__init__(*terminals)
        self.runs: list[list[str]] = []
        self.labels: list[tuple[str, dict]] = []
        self.label_error = label_error

    def run(self, args: list[str]) -> dict:
        self.runs.append(args)
        address = f"t{960 + len(self.runs)}"
        self.terminals[address] = term(address, args[args.index("--name") + 1], status=IDLE)
        return {"address": address, "turn": 0}

    def label(self, terminal: str, labels: dict) -> dict:
        self.calls.append(("label", terminal))
        if self.label_error is not None:
            raise self.label_error
        self.labels.append((terminal, dict(labels)))
        return {"terminal": terminal, "labels": labels}


TAB_TASK = "Fix the price list on the front page of the booking site"
TAB_NAME = "Robin · Fix the price list on the front…"  # "<first name> · <short job>", 40 characters at most


@pytest.fixture
def acme(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A scratch company (Acme Repairs) with one mechanic, Robin Vale, a scratch catalog, and a `claude` on PATH."""
    cdir, cat, bin_dir, repo = tmp_path / "company", tmp_path / "catalog", tmp_path / "tab-bin", tmp_path / "shop"
    for d in (cdir, cat, bin_dir, repo):
        d.mkdir()
    (cat / "mechanic.md").write_text("---\nname: mechanic\ndescription: \"Fixes bikes.\"\nmodel: sonnet\n---\n\nYou fix bikes.\n", encoding="utf-8")
    org = {
        "schema": 1, "company": {"name": "Acme Repairs", "ceo": "You"}, "rules": {"judge_after": 10, "done_hours": 12},
        "rooms": [{"id": "workshop", "name": "Workshop", "kind": "department", "head_seat": None, "projects": ["bike-shop"]}],
        "seats": [
            _staff_seat("mechanic", "Mechanic", "robin-vale", "Robin Vale", "mechanic"),
            _staff_seat("chief-of-staff", "Chief of Staff", "avery-fenwick", "Avery Fenwick", "orchestrator", kind="profile"),
        ],
        "alumni": [],
    }
    (cdir / "org.json").write_text(json.dumps(org), encoding="utf-8")
    _executable(bin_dir / "claude", "print('claude')\n")
    monkeypatch.setenv("HEARTBEAT_COMPANY_DIR", str(cdir))
    monkeypatch.setenv("HEARTBEAT_AGENT_CATALOG", str(cat))
    monkeypatch.setenv("PATH", str(bin_dir))
    return repo.resolve()


def start_staff(repo: Path, hc: TabHc, herdr: FakeHerdr, console: FakeLanesConsole, *args: str, task: str = TAB_TASK) -> tuple[int, dict]:
    out, err = io.StringIO(), io.StringIO()
    argv = ["start", "claude", "--cwd", str(repo), "--task", task, *args, "--json"]
    code = dispatch.main(argv, hc=hc, herdr=lambda: herdr, console=lambda: console, sleep=lambda _s: None, now=lambda: NOW, out=out, err=err)
    return code, json.loads(out.getvalue())


def argv_json(job: Path) -> str:
    return json.dumps(["bash", str(job / "run.sh")], separators=(",", ":"))


def test_a_staff_job_opens_as_a_tab_in_its_projects_herdr_space_without_taking_focus(acme: Path):
    herdr = FakeHerdr({"id": "sp-shop", "name": "Bike Shop"}, answers={"tab.new": {"space": "sp-shop", "tab": "tb-new", "terminal": "t950"}})
    console = FakeLanesConsole({"bike-shop": {"lane": "bike-shop", "project": "bike-shop", "space": {"id": "sp-shop", "name": "Bike Shop", "match": "exact"}}})
    hc = TabHc()
    code, result = start_staff(acme, hc, herdr, console, "--as", "robin-vale", "--project", "bike-shop")
    assert code == 0, result
    name = result["name"]
    job = Path(os.environ["HEARTBEAT_DISPATCH_DIR"]) / name
    assert len(TAB_NAME) <= 40
    assert herdr.calls == [["ls"], ["do", "tab.new", "--space", "sp-shop", "--name", TAB_NAME, "--folder", str(acme), "--argv", argv_json(job), "--focus", "false"]]
    assert console.calls == ["bike-shop"]
    assert hc.runs == []  # no background terminal: the tab's terminal is the job's
    assert hc.labels == [("t950", {"by": "orchestrator", "runtime": "claude", "mode": "ask", "project": "bike-shop", "job": name})]
    meta = json.loads((job / "meta.json").read_text(encoding="utf-8"))
    assert meta["address"] == "t950" and meta["employee"] == "robin-vale"
    tab = {"space_id": "sp-shop", "space_name": "Bike Shop", "tab_id": "tb-new", "name": TAB_NAME, "placement": "project_space"}
    assert meta["tab"] == tab
    assert result["address"] == "t950" and result["placement"] == "project_space" and result["tab"] == tab


def test_a_staff_job_with_no_project_space_opens_in_the_office_space_made_once_and_reused(acme: Path):
    herdr = FakeHerdr({"id": "sp-misc", "name": "Scratch"}, answers={
        "space.new": {"space": "sp-office", "tab": "tb-1", "terminal": "t951"},
        "tab.new": {"space": "sp-office", "tab": "tb-2", "terminal": "t952"},
    })
    console = FakeLanesConsole({"front-desk": {"lane": "front-desk", "project": "front-desk", "space": None}})
    hc = TabHc()
    code, first = start_staff(acme, hc, herdr, console, "--as", "robin-vale")  # no project at all
    assert code == 0, first
    code, second = start_staff(acme, hc, herdr, console, "--as", "robin-vale", "--project", "front-desk")  # a project without a space
    assert code == 0, second
    code, third = start_staff(acme, hc, herdr, console, "--as", "robin-vale", "--project", "not-a-lane")  # unknown to the Console
    assert code == 0, third
    dos = [c for c in herdr.calls if c[0] == "do"]
    assert [c[1] for c in dos] == ["space.new", "tab.new", "tab.new"]
    made = dos[0]
    assert made[made.index("--name") + 1] == "Office" and made[made.index("--tab") + 1] == TAB_NAME and made[-2:] == ["--focus", "false"]
    assert all(c[c.index("--space") + 1] == "sp-office" and c[-2:] == ["--focus", "false"] for c in dos[1:])
    assert console.calls == ["front-desk", "not-a-lane"]
    assert [r["placement"] for r in (first, second, third)] == ["office_space"] * 3
    assert first["tab"]["space_id"] == "sp-office" and first["tab"]["space_name"] == "Office"
    assert hc.runs == [] and [t for t, _labels in hc.labels] == ["t951", "t952", "t952"]


def test_a_staff_job_runs_as_todays_background_terminal_when_the_herdr_window_is_down(acme: Path):
    herdr, console, hc = FakeHerdr(down=True), FakeLanesConsole(), TabHc()
    code, result = start_staff(acme, hc, herdr, console, "--as", "robin-vale", "--project", "bike-shop")
    assert code == 0, result
    assert herdr.calls == [["ls"]] and console.calls == []
    [run] = hc.runs
    assert run[:4] == ["--bg", "--json", "--name", result["name"]] and labels_of(run) == {"by": "orchestrator", "runtime": "claude", "mode": "ask", "project": "bike-shop"}
    assert result["placement"] == "background" and result["tab"] is None and result["address"] == "t961"
    assert "Herdr window is not running" in result["note"]
    meta = json.loads((Path(os.environ["HEARTBEAT_DISPATCH_DIR"]) / result["name"] / "meta.json").read_text(encoding="utf-8"))
    assert meta["address"] == "t961" and meta.get("tab") is None


def test_a_tab_herdr_refuses_falls_back_to_the_background_terminal(acme: Path):
    herdr = FakeHerdr({"id": "sp-shop", "name": "Bike Shop"}, fail="herdr-app do tab.new failed: no such space")
    console = FakeLanesConsole({"bike-shop": {"lane": "bike-shop", "project": "bike-shop", "space": {"id": "sp-shop", "name": "Bike Shop"}}})
    hc = TabHc()
    code, result = start_staff(acme, hc, herdr, console, "--as", "robin-vale", "--project", "bike-shop")
    assert code == 0, result
    assert len(hc.runs) == 1 and result["placement"] == "background" and "no such space" in result["note"]


def test_plain_jobs_session_jobs_and_report_to_parent_jobs_keep_their_background_terminal(acme: Path):
    herdr, console, hc = FakeHerdr({"id": "sp-shop", "name": "Bike Shop"}), FakeLanesConsole(), TabHc()
    code, plain = start_staff(acme, hc, herdr, console, "--project", "bike-shop")
    assert code == 0, plain
    assert "placement" not in plain and "tab" not in plain  # a plain job's answer is the same as before
    code, parent = start_staff(acme, hc, herdr, console, "--as", "robin-vale", "--report-to-parent")
    assert code == 0, parent
    assert parent["placement"] == "background"
    assert herdr.calls == [] and len(hc.runs) == 2


def test_a_tab_whose_terminal_cannot_be_labelled_is_closed_and_the_start_fails(acme: Path):
    herdr = FakeHerdr({"id": "sp-office", "name": "Office"}, answers={"tab.new": {"space": "sp-office", "tab": "tb-9", "terminal": "t953"}})
    hc = TabHc(term("t953", None, status=WORKING, by=None), label_error=dispatch.HcError("error", "labels are read-only"))
    code, result = start_staff(acme, hc, herdr, FakeLanesConsole(), "--as", "robin-vale")
    assert code == dispatch.EXIT_ERROR and "labels are read-only" in result["error"]
    assert ("kill", "t953") in hc.calls and hc.runs == []
    meta = json.loads((Path(os.environ["HEARTBEAT_DISPATCH_DIR"]) / result["name"] / "meta.json").read_text(encoding="utf-8"))
    assert meta["closed_at"] and "labels are read-only" in meta["error"]


def test_the_tab_name_is_the_first_name_and_a_short_job_of_at_most_40_characters():
    assert dispatch.tab_name("Robin Vale", TAB_TASK) == TAB_NAME
    assert dispatch.tab_name("Robin Vale", "Oil the chain") == "Robin · Oil the chain"
    assert dispatch.tab_name("Robin", "  Tabs\tand   spaces  ") == "Robin · Tabs and spaces"
    assert len(dispatch.tab_name("Maximiliana-Bartholomew Vale", "x" * 100)) == 40


def test_close_knows_a_tab_terminal_by_its_job_label_and_refuses_another_jobs():
    make_job("robin-tab-0001", address="t950")
    tab_terminal = {**term("t950", None, status=WORKING), "labels": {"by": "orchestrator", "job": "robin-tab-0001", "herdr.space": "sp-office"}}
    hc = FakeHc(tab_terminal)
    code, result = run_json(["close", "robin-tab-0001"], hc)
    assert code == 0 and result["killed"] is True and result["removed"] is True
    make_job("robin-tab-0002", address="t951")
    other = {**term("t951", None, status=WORKING), "labels": {"by": "orchestrator", "job": "somebody-else"}}
    code, result = run_json(["close", "robin-tab-0002"], FakeHc(other))
    assert code == dispatch.EXIT_REFUSED
