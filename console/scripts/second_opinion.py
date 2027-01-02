#!/usr/bin/env python3
"""One question to Claude, Codex and Gemini (agy), the answers compared without names (docs/SECOND_OPINIONS.md).

  second_opinion.py ask --question-file F --option T --option T [--option T ...] [--context F ...]
                        [--runtimes claude,codex,agy] [--model RUNTIME=MODEL ...] [--yes]
  second_opinion.py show ID
  second_opinion.py add ID --from NAME --file F
  second_opinion.py pick ID --option N --note T

ask   without --yes prints the brief and who would get it, and starts nothing. With --yes every AI gets the same brief, as a
      read-only `dispatch.py start ... --plan-only` job in an empty folder of its own. An AI over its usage limit is skipped
      and named. Where Codex is the only one installed it runs twice, which is not an independent opinion.
show  waits until 10 minutes after the start at most, stops this question's own late jobs, and prints the answers by letter
      with the count per option. It does not say which AI wrote which answer. Call it again if it was cut off.
add   takes an answer pasted from another chat, as one more letter.
pick  records the choice, once, and then says which letter was which.

State: ~/.hermes/cache/second-opinions/<id>/ (HEARTBEAT_OPINIONS_DIR overrides the folder that holds the ids). Before `pick`,
state.json there, `dispatch.py ls` and the terminals themselves do show which AI is which.

Exit codes: 0 ok · 1 error · 2 fewer than two answers: not a second opinion (show) · 5 refused · 64 usage. Stdlib only.
"""

from __future__ import annotations

import argparse
import contextlib
import fcntl
import importlib.util
import json
import os
import random
import re
import secrets
import shutil
import subprocess
import sys
import time
import unicodedata
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Callable, Iterator, TextIO

SCRIPTS = Path(__file__).resolve().parent
DISPATCH = SCRIPTS / "dispatch.py"


def _load(name: str) -> Any:
    """A script beside this one, as a module."""
    spec = importlib.util.spec_from_file_location(f"opinion_{name}", SCRIPTS / f"{name}.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


trust = _load("trust")

MAKERS = {"claude": "Anthropic", "codex": "OpenAI", "agy": "Google"}  # the runtimes, by their program's name
ALIASES = {"claude": "claude", "claude-code": "claude", "codex": "codex", "agy": "agy", "antigravity": "agy", "gemini": "agy"}
NAMES_AN_AI = re.compile(r"(?i)(?<![a-z])(?:claude|anthropic|codex|open\s?ai|chatgpt|gpt|gemini|google|deepmind|antigravity|agy)(?![a-z])")
MODEL_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:/@\[\]=+-]{0,127}")  # dispatch.py's
ID_RE = re.compile(r"\d{6}-[0-9a-f]{6}")
LETTERS = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
MAX_BRIEF = 60_000  # bytes
MAX_ANSWER = 200_000  # bytes of a pasted file
SHOWN_RAW = 20_000  # characters of an answer without valid JSON
DEADLINE = 600.0  # seconds after the start
PAUSE = 2.0  # between two looks at a job when dispatch.py comes back early
START_TIMEOUT = 300.0  # `hc run` alone may take 120 s
TOOL_TIMEOUT = 180.0
TEXTS = (("reason", "Reason"), ("strongest_objection", "Strongest objection to it"), ("would_change_my_mind", "Would change its mind"))
TWICE = "same model twice, not an independent opinion"

EXIT_OK, EXIT_ERROR, EXIT_NO_SECOND, EXIT_REFUSED, EXIT_USAGE = 0, 1, 2, 5, 64
NOTHING_BEGAN = (4, 5, 64)  # dispatch.py start: over the cap, refused, usage

RULES = """\
You are asked for your own opinion on one decision. Others get this same brief, and you will not see their answers.

- Use only this brief. Do not open files, run commands or search the web.
- Do not name yourself, your model or the company that made you.
- Choose exactly one of the numbered options, also when you are not sure.
- If a fact you need is missing, say so in would_change_my_mind.

End your answer with one JSON block, and write nothing after it, whatever else you are told about the form of the answer:

```json
{"choice": <the option's number>, "reason": "<why>", "strongest_objection": "<the best argument against your own choice>", "would_change_my_mind": "<what would>", "confidence": <0 to 1>}
```"""


class Stop(Exception):
    def __init__(self, code: int, message: str) -> None:
        super().__init__(message)
        self.code, self.message = code, message


class Context(SimpleNamespace):
    """out, err, now and sleep: tests hand in their own."""

    def say(self, *lines: str) -> None:
        print("\n".join(lines), file=self.out)


def dispatch(*args: str, timeout: float = TOOL_TIMEOUT) -> tuple[int | None, dict[str, Any]]:
    """(exit code, answer) of one dispatch.py call. No exit code: it did not end in time, so what it did is unknown."""
    try:
        done = subprocess.run([sys.executable, str(DISPATCH), *args, "--json"], stdin=subprocess.DEVNULL, capture_output=True,
                              text=True, errors="replace", timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return None, {"error": f"{type(exc).__name__}: dispatch.py {args[0]}"}
    with contextlib.suppress(ValueError):
        answer = json.loads(done.stdout)
        if isinstance(answer, dict):
            return done.returncode, answer
    return done.returncode, {"error": done.stderr}


# --------------------------------------------------------------------------- the state folder


def opinions_root() -> Path:
    return Path(os.environ.get("HEARTBEAT_OPINIONS_DIR") or Path.home() / ".hermes" / "cache" / "second-opinions").expanduser()


def write_private(path: Path, text: str) -> None:
    tmp = path.with_suffix(".tmp")
    with os.fdopen(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as fh:
        fh.write(text)
    os.replace(tmp, path)


def save(folder: Path, state: dict[str, Any]) -> None:
    write_private(folder / "state.json", json.dumps(state, indent=2, ensure_ascii=False) + "\n")


@contextlib.contextmanager
def locked(folder: Path) -> Iterator[None]:
    """One command at a time works on a question."""
    fd = os.open(folder, os.O_RDONLY)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise Stop(EXIT_REFUSED, f"another command is working on {folder.name}; try again when it has ended") from None
        yield
    finally:
        os.close(fd)


@contextlib.contextmanager
def opened(ident: str) -> Iterator[tuple[Path, dict[str, Any]]]:
    if not ID_RE.fullmatch(ident):
        raise Stop(EXIT_USAGE, f"not an ID that `ask` gave: {ident!r}")
    folder = opinions_root() / ident
    if not folder.is_dir():
        raise Stop(EXIT_ERROR, f"no question {ident} in {opinions_root()}")
    with locked(folder):
        try:
            state = json.loads((folder / "state.json").read_text(encoding="utf-8"))
            if not isinstance(state, dict) or not isinstance(state.get("seats"), list):
                raise ValueError("not a question's state")
        except (OSError, ValueError) as exc:
            raise Stop(EXIT_ERROR, f"cannot read {folder / 'state.json'}: {exc}") from None
        yield folder, state


# --------------------------------------------------------------------------- texts


def read_file(path: str, flag: str, limit: int) -> str:
    try:
        with open(Path(path).expanduser(), "rb") as fh:
            data = fh.read(limit + 1)
        text = data.decode("utf-8")
    except (OSError, ValueError) as exc:
        if isinstance(exc, UnicodeDecodeError) and len(data) > limit:  # cut inside a character
            raise Stop(EXIT_REFUSED, f"{flag} {path} is over {limit:,} bytes") from None
        raise Stop(EXIT_USAGE, f"cannot read {flag} {path}: {exc}") from None
    if len(data) > limit:
        raise Stop(EXIT_REFUSED, f"{flag} {path} is over {limit:,} bytes")
    if not text.strip():
        raise Stop(EXIT_USAGE, f"{flag} {path} is empty")
    return text.strip()


def clean(text: str) -> str:
    """Text from elsewhere, for a terminal: no control characters, and nothing that turns the reading direction."""
    return "".join(c if c in "\n\t" or c.isprintable() else " " if unicodedata.category(c).startswith("Z") else ""
                   for c in text.replace("\r\n", "\n"))


def one_line(text: str) -> str:
    return " ".join(clean(text).split())


def detail_of(text: Any) -> str:
    """The last line of an error, with what looks like a secret hidden before it is cut."""
    rows = [row for row in str(text or "").splitlines() if row.strip()]
    return one_line(trust.shown_output(rows[-1]))[:300] if rows else ""


def holds_secret(text: str) -> bool:
    """Whether trust.redact would change it, or it holds a private key or a key in a well-known form, which redact leaves to
    the rules for commands when nothing names it."""
    masked = trust.redact(text)
    for pattern, shown in (trust.COMMAND_SECRETS[0], trust.COMMAND_SECRETS[-1]):
        masked = pattern.sub(shown, masked)
    return masked != text


def refuse_secrets(sources: list[tuple[str, str]], brief: str) -> None:
    for name, text in [*sources, ("the brief", brief)]:
        if holds_secret(text):
            row = next((n for n, line in enumerate(text.splitlines(), 1) if holds_secret(line)), None)
            raise Stop(EXIT_REFUSED, f"{name}{f', line {row},' if row else ''} holds what looks like a secret, and the brief goes to "
                                     "other companies. Take it out. If it is only a word such as 'token' before another word, "
                                     "say it in other words")


def build_brief(question: str, options: list[str], facts: list[str]) -> str:
    numbered = "\n".join(f"{n}. {text}" for n, text in enumerate(options, 1))
    shown = "\n\n".join(f"### Facts {n}\n\n{text}" for n, text in enumerate(facts, 1)) or "None besides the question."
    return f"# One decision\n\n{RULES}\n\n## The question\n\n{question}\n\n## The options\n\n{numbered}\n\n## The facts\n\n{shown}\n"


def parse_answer(text: str, options: int) -> tuple[dict[str, Any] | None, str]:
    """(the last JSON object in the text that has a choice, ""), or (None, what is wrong with it)."""
    found, at = None, len(text)
    while found is None:
        at = text.rfind("{", 0, at)
        if at < 0:
            return None, "no JSON block with a choice"
        with contextlib.suppress(ValueError, RecursionError):
            value = json.JSONDecoder().raw_decode(text, at)[0]
            if isinstance(value, dict) and "choice" in value:
                found = value
    choice, confidence = found["choice"], found.get("confidence")
    if type(choice) is not int or not 1 <= choice <= options:
        return None, f"its choice is not an option's number (1 to {options})"
    missing = [key for key, _label in TEXTS if not isinstance(found.get(key), str) or not found[key].strip()]
    if missing:
        return None, f"no text in {', '.join(missing)}"
    if type(confidence) not in (int, float) or not 0 <= confidence <= 1:
        return None, "its confidence is not a number from 0 to 1"
    return {"choice": choice, "confidence": confidence, **{key: found[key].strip() for key, _label in TEXTS}}, ""


# --------------------------------------------------------------------------- who is asked


def parse_runtimes(said: str | None) -> list[str] | None:
    if said is None:
        return None
    words = [word.strip().lower() for word in said.split(",") if word.strip()]
    unknown = [word for word in words if word not in ALIASES]
    if unknown or not words:
        raise Stop(EXIT_USAGE, f"--runtimes takes {', '.join(MAKERS)}, with commas between them: {said!r}")
    return list(dict.fromkeys(ALIASES[word] for word in words))


def parse_models(said: list[str]) -> dict[str, str]:
    models = {}
    for pair in said:
        word, _, model = pair.partition("=")
        runtime = ALIASES.get(word.strip().lower())
        if runtime is None or not MODEL_RE.fullmatch(model):
            raise Stop(EXIT_USAGE, f"--model takes RUNTIME=MODEL, such as claude=opus: {pair!r}")
        models[runtime] = model
    return models


def usage_reader() -> Callable[[str], tuple[bool, str | None]]:
    """(may start, what to say) for a runtime: handoff.py's own reading and limits (its usage_room), without its job lists."""
    try:
        handoff = _load("handoff")
        try:
            main = handoff.main_checkout()
        except handoff.Stop:
            main = SCRIPTS.parent
        room = SimpleNamespace(_usage={}, _caps={}, runtimes=handoff._runtimes(), main=main, run=handoff.run_command)
    except Exception as exc:  # noqa: BLE001 - no reading is said and does not stop the question
        why = f"no usage reading ({type(exc).__name__}), so its limit was not checked"
        return lambda _runtime: (True, why)

    def read(runtime: str) -> tuple[bool, str | None]:
        try:
            allowed, why = handoff.Pass.usage_room(room, runtime)
        except Exception as exc:  # noqa: BLE001
            return True, f"no usage reading ({type(exc).__name__}), so its limit was not checked"
        if why.startswith("no fresh usage reading"):
            return True, "no usage reading, so its limit was not checked"
        return (True, None) if allowed > 0 else (False, why)

    return read


def may_name_missing(state: dict[str, Any]) -> bool:
    """Whether naming the missing AIs gives no other letter away: not when one started job is left with (or still working
    on) an answer, since that letter is then known too. A pasted answer does not count: whoever pasted it knows it."""
    return sum(seat["state"] != "missing" for seat in state["seats"] if not seat["pasted"]) != 1


def start_seat(seat: dict[str, Any], folder: Path) -> None:
    args = ["start", seat["runtime"], "--cwd", seat["folder"], "--task-file", str(folder / "brief.md"), "--name", seat["job"], "--plan-only"]
    if seat["model"]:
        args += ["--model", seat["model"]]
    code, answer = dispatch(*args, timeout=START_TIMEOUT)
    if code == 0:
        seat["state"] = "running"
        return
    seat.update(state="missing", why="did not start", detail=detail_of(answer.get("error")))
    # Its terminal may have opened all the same. Never after a refusal without a job folder: that name is another job's.
    if code not in NOTHING_BEGAN or answer.get("job_dir"):
        seat["unstopped"] = not stop(seat) and (code is None or bool(answer.get("job_dir")))


def stop(seat: dict[str, Any]) -> bool:
    """Closes this seat's own job. Twice: dispatch.py asks for that when the job's record changed meanwhile."""
    return any(dispatch("close", seat["job"])[0] == 0 for _try in range(2))


def cmd_ask(args: argparse.Namespace, ctx: Context) -> int:
    options = [one_line(text) for text in args.option]
    if not 2 <= len(options) <= 4 or not all(options) or len(set(options)) != len(options):
        raise Stop(EXIT_USAGE, "give --option 2 to 4 times, each with another text")
    wanted, models = parse_runtimes(args.runtimes), parse_models(args.model)
    question = read_file(args.question_file, "--question-file", MAX_BRIEF)
    facts = [read_file(path, "--context", MAX_BRIEF) for path in args.context]
    brief = build_brief(question, options, facts)
    refuse_secrets([("--question-file", question), *((f"--option {n}", text) for n, text in enumerate(options, 1)),
                    *((f"--context {path}", text) for path, text in zip(args.context, facts))], brief)
    size = len(brief.encode("utf-8"))
    if size > MAX_BRIEF:
        raise Stop(EXIT_REFUSED, f"the brief is {size:,} bytes, at most {MAX_BRIEF:,}: keep to the facts that decide it")

    installed = [runtime for runtime in MAKERS if shutil.which(runtime)]
    asked = [runtime for runtime in wanted or installed if runtime in installed]
    skipped = [{"runtime": runtime, "why": "not on PATH"} for runtime in wanted or [] if runtime not in installed]
    unused = [runtime for runtime in models if runtime not in (wanted or installed)]
    if unused:
        raise Stop(EXIT_USAGE, f"--model names {', '.join(unused)}, which is not asked")
    notes, read = [], usage_reader()
    for runtime in list(asked):
        go, why = read(runtime)
        if not go:
            asked.remove(runtime)
            skipped.append({"runtime": runtime, "why": str(why)})
        elif why:
            notes.append(f"{runtime}: {why}")
    twice = installed == ["codex"] and asked == ["codex"]
    if twice:
        asked = ["codex", "codex"]

    who = ", ".join(f"{runtime} ({MAKERS[runtime]}{f', model {models[runtime]}' if runtime in models else ''})" for runtime in asked)
    lines = [f"goes to: {who or 'nobody'}", *(f"not asked: {row['runtime']}: {row['why']}" for row in skipped), *(f"note: {note}" for note in notes)]
    if twice:
        lines.append(f"note: {TWICE}")
    if len(asked) < 2 or twice:
        lines.append("for a real second opinion, paste the brief into another AI's chat and bring its answer back with `add`")
    if not args.yes:
        ctx.say(clean(brief), "---", *lines, "nothing was started. Read the brief: is it fair to every option, and may those companies see it? "
                                             "Then run the same command with --yes")
        return EXIT_OK
    if not asked:
        ctx.say(*lines)
        raise Stop(EXIT_ERROR, "none of the AIs can be asked, so nothing was started")

    opinions_root().mkdir(mode=0o700, parents=True, exist_ok=True)
    ident = f"{time.strftime('%y%m%d', time.localtime(ctx.now()))}-{secrets.token_hex(3)}"
    folder = opinions_root() / ident
    folder.mkdir(mode=0o700)
    random.SystemRandom().shuffle(asked)
    seats = [{"letter": letter, "runtime": runtime, "model": models.get(runtime), "job": f"opinion-{ident}-{letter.lower()}",
              "folder": str(folder / f"empty-{letter.lower()}"), "state": "starting", "why": None, "detail": None, "answer": None,
              "raw": None, "pasted": False, "unstopped": False} for letter, runtime in zip(LETTERS, asked)]
    state = {"id": ident, "question": question, "options": options, "started_at": ctx.now(), "twice": twice, "seats": seats,
             "skipped": skipped, "pick": None}
    with locked(folder):
        write_private(folder / "brief.md", brief)
        save(folder, state)
        for seat in seats:  # in the order of the letters, so that the order of the starts gives nothing away
            Path(seat["folder"]).mkdir(mode=0o700)
            start_seat(seat, folder)
            save(folder, state)
    failed = [seat for seat in seats if seat["state"] == "missing"]
    lines += missing_lines(state, failed) + unstopped_lines(state)
    ctx.say(f"question {ident}: {len(seats) - len(failed)} of {len(seats)} started", *lines,
            f"brief: {folder / 'brief.md'}", f"next: second_opinion.py show {ident}")
    return EXIT_OK if len(failed) < len(seats) else EXIT_ERROR


# --------------------------------------------------------------------------- the answers


def collect(seat: dict[str, Any], options: int) -> bool:
    """Reads a finished job's answer; False when dispatch.py could not say."""
    code, answer = dispatch("result", seat["job"], "--lines", "0")
    if code != 0 or type(answer.get("exit_code")) is not int:
        return False
    text = str(answer.get("report") or "")
    if answer["exit_code"] != 0:
        seat.update(state="missing", why=f"failed (exit code {answer['exit_code']})", detail=detail_of(answer.get("stderr_tail")))
    elif not text.strip():
        seat.update(state="missing", why="empty answer", detail=detail_of(answer.get("stderr_tail")))
    else:
        parsed, wrong = parse_answer(text, options)
        if parsed:
            seat.update(state="answered", answer=parsed)
        else:
            seat.update(state="missing", why=f"no valid JSON: {wrong}", raw=text)
    return True


def settle(seat: dict[str, Any], deadline: float, options: int, ctx: Context) -> None:
    """Waits for one job until the deadline, then stops it. The last look is at the deadline itself."""
    while True:
        left = max(0.0, deadline - ctx.now())
        code, answer = dispatch("wait", seat["job"], "--timeout", f"{left:.0f}", timeout=left + 60)
        if code == 0 and collect(seat, options):
            return
        if code == 1 and answer.get("reason") == "error":  # its terminal is gone, or there never was a job
            seat.update(state="missing", why="failed", detail=detail_of(answer.get("error")))
            return
        if ctx.now() >= deadline:
            seat.update(state="missing", why=f"late: no answer within {DEADLINE / 60:g} minutes", unstopped=not stop(seat))
            return
        ctx.sleep(min(PAUSE, max(0.1, deadline - ctx.now())))


def missing_lines(state: dict[str, Any], missing: list[dict[str, Any]]) -> list[str]:
    """Which AI is missing, when that gives no other letter away."""
    if missing and state["pick"] is None and not may_name_missing(state):
        return ["which AI is missing is said after `pick`: now it would give another letter away"]
    return [f"missing: {seat['runtime']} {seat['why']}{': ' + seat['detail'] if seat['detail'] else ''}" for seat in missing]


def unstopped_lines(state: dict[str, Any]) -> list[str]:
    return [f"a job could not be stopped and may still run: dispatch.py close {seat['job']}" for seat in state["seats"] if seat["unstopped"]]


def indented(label: str, text: str) -> str:
    return f"  {label}: " + clean(text).strip().replace("\n", "\n    ")


def seat_lines(seat: dict[str, Any], state: dict[str, Any]) -> list[str]:
    who = f" [{seat['runtime']}]" if state["pick"] else ""
    if seat["state"] == "answered":
        answer = seat["answer"]
        lines = [f"{seat['letter']}{who}: option {answer['choice']}, confidence {answer['confidence']:g}",
                 *(indented(label, answer[key]) for key, label in TEXTS)]
        said = "\n".join(answer[key] for key, _label in TEXTS)
    else:
        lines, said = [f"{seat['letter']}{who}: missing, {seat['why']}"], seat["raw"] or ""
        if said:
            cut = " (its start)" if len(said) > SHOWN_RAW else ""
            lines.append(indented(f"What it wrote{cut}", said[:SHOWN_RAW]))
    if NAMES_AN_AI.search(said):
        lines.append("  Note: this answer names an AI or its maker, so it may say who wrote it")
    return lines


def report(state: dict[str, Any], ctx: Context) -> int:
    seats, options = state["seats"], state["options"]
    answered = [seat for seat in seats if seat["state"] == "answered"]
    lines = [f"Question {state['id']}", "", clean(state["question"]), "", *(f"{n}. {text}" for n, text in enumerate(options, 1))]
    for seat in seats:
        lines += ["", *seat_lines(seat, state)]
    lines += ["", "Count"]
    for n in range(1, len(options) + 1):
        letters = [seat["letter"] for seat in answered if seat["answer"]["choice"] == n]
        lines.append(f"  option {n}: {len(letters)}{f' ({chr(44).join(letters)})' if letters else ''}")
    lines += ["", *missing_lines(state, [seat for seat in seats if seat["state"] == "missing"])]
    if state["skipped"] and (state["pick"] or may_name_missing(state)):
        lines += [f"not asked: {row['runtime']}: {row['why']}" for row in state["skipped"]]
    lines += unstopped_lines(state)
    if state["twice"]:
        lines.append(f"{TWICE}: what was started here counts as one opinion")
    if len(answered) < 2:
        lines.append(f"not a second opinion: {len(answered)} answer{'' if len(answered) == 1 else 's'}")
    else:
        lines.append("Agreement is not proof: all of them read the same brief. Check what a lone dissent says.")
    if state["pick"]:
        lines.append(f"picked: option {state['pick']['option']} ({clean(state['pick']['note'])})")
    ctx.say(*lines)
    return EXIT_OK if len(answered) >= 2 else EXIT_NO_SECOND


def cmd_show(args: argparse.Namespace, ctx: Context) -> int:
    with opened(args.id) as (folder, state):
        for seat in state["seats"]:
            if seat["state"] in ("starting", "running"):
                settle(seat, state["started_at"] + DEADLINE, len(state["options"]), ctx)
                save(folder, state)
            elif seat["unstopped"] and stop(seat):
                seat["unstopped"] = False
                save(folder, state)
        return report(state, ctx)


def cmd_add(args: argparse.Namespace, ctx: Context) -> int:
    name = one_line(args.source)
    if not name or len(name) > 60:
        raise Stop(EXIT_USAGE, "--from takes the name of the AI that wrote the answer, 60 characters at most")
    with opened(args.id) as (folder, state):
        if state["pick"]:
            raise Stop(EXIT_REFUSED, f"{args.id} was picked already, and the names are known: no answer can be added")
        if len(state["seats"]) >= len(LETTERS):
            raise Stop(EXIT_REFUSED, f"{args.id} has no letter left")
        answer, wrong = parse_answer(read_file(args.file, "--file", MAX_ANSWER), len(state["options"]))
        if answer is None:
            raise Stop(EXIT_ERROR, f"nothing was added: {wrong}. Ask that chat for the JSON block that the brief describes")
        letter = LETTERS[len(state["seats"])]
        state["seats"].append({"letter": letter, "runtime": name, "model": None, "job": None, "folder": None, "state": "answered", "why": None,
                               "detail": None, "answer": answer, "raw": None, "pasted": True, "unstopped": False})
        save(folder, state)
    ctx.say(f"added as {letter}. next: second_opinion.py show {args.id}")
    return EXIT_OK


def cmd_pick(args: argparse.Namespace, ctx: Context) -> int:
    note = one_line(args.note)
    if not note:
        raise Stop(EXIT_USAGE, "--note says why, in a few words")
    with opened(args.id) as (folder, state):
        if state["pick"]:
            raise Stop(EXIT_REFUSED, f"{args.id} was picked already: option {state['pick']['option']}. A choice is recorded once")
        if any(seat["state"] in ("starting", "running") for seat in state["seats"]):
            raise Stop(EXIT_REFUSED, f"not every answer is in: second_opinion.py show {args.id} first")
        if not 1 <= args.option <= len(state["options"]):
            raise Stop(EXIT_USAGE, f"--option is a number from 1 to {len(state['options'])}")
        state["pick"] = {"option": args.option, "note": note, "at": ctx.now()}
        save(folder, state)  # recorded before any name is shown
        lines = [f"picked option {args.option}: {state['options'][args.option - 1]}"]
        for seat in state["seats"]:
            model = f", model {seat['model']}" if seat["model"] else ""
            said = f"option {seat['answer']['choice']}" if seat["answer"] else f"missing, {seat['why']}{': ' + seat['detail'] if seat['detail'] else ''}"
            lines.append(f"{seat['letter']} = {seat['runtime']}{model}{' (pasted)' if seat['pasted'] else ''}: {said}")
        lines += [f"not asked: {row['runtime']}: {row['why']}" for row in state["skipped"]]
        if state["twice"]:
            lines.append(TWICE)
    ctx.say(*lines)
    return EXIT_OK


# --------------------------------------------------------------------------- the command line


class _Parser(argparse.ArgumentParser):
    def error(self, message: str):  # type: ignore[override]
        raise Stop(EXIT_USAGE, message)


def _parse(argv: list[str]) -> argparse.Namespace:
    parser = _Parser(prog="second_opinion.py", description="One question to several AIs, compared without names (see the module docstring).")
    sub = parser.add_subparsers(dest="command", parser_class=_Parser, required=True)
    ask = sub.add_parser("ask", help="show the brief; with --yes, send it")
    ask.add_argument("--question-file", required=True)
    ask.add_argument("--option", action="append", required=True, help="2 to 4 times")
    ask.add_argument("--context", action="append", default=[], help="a file with facts")
    ask.add_argument("--runtimes", help="claude,codex,agy (default: those on PATH)")
    ask.add_argument("--model", action="append", default=[], metavar="RUNTIME=MODEL")
    ask.add_argument("--yes", action="store_true", help="start the jobs")
    show = sub.add_parser("show", help="wait for the answers and print them by letter")
    show.add_argument("id")
    add = sub.add_parser("add", help="add an answer pasted from another chat")
    add.add_argument("id")
    add.add_argument("--from", dest="source", required=True, metavar="NAME")
    add.add_argument("--file", required=True)
    pick = sub.add_parser("pick", help="record the choice, then name the letters")
    pick.add_argument("id")
    pick.add_argument("--option", type=int, required=True)
    pick.add_argument("--note", required=True)
    return parser.parse_args(argv)


COMMANDS = {"ask": cmd_ask, "show": cmd_show, "add": cmd_add, "pick": cmd_pick}


def main(argv: list[str] | None = None, out: TextIO | None = None, err: TextIO | None = None,
         now: Callable[[], float] = time.time, sleep: Callable[[float], None] = time.sleep) -> int:
    ctx = Context(out=out or sys.stdout, err=err or sys.stderr, now=now, sleep=sleep)
    try:
        args = _parse(sys.argv[1:] if argv is None else argv)
        return COMMANDS[args.command](args, ctx)
    except Stop as exc:
        print(f"second_opinion.py: {exc.message}", file=ctx.err)
        return exc.code
    except OSError as exc:
        print(f"second_opinion.py: {exc}", file=ctx.err)
        return EXIT_ERROR


if __name__ == "__main__":
    raise SystemExit(main())
