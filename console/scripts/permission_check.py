#!/usr/bin/env python3
"""List what your Hermes agents may do without asking, in plain words, riskiest first.

  permission_check.py [--json]

"Always allow" on a Hermes prompt saves a permission for that whole kind of command, in the command_allowlist of the
agent's profile. This reads that list, and the settings that skip the questions (approvals.mode, cron_mode,
single_query_mode and unattended_mode), from the config.yaml of the default profile and of every profile under
<hermes home>/profiles. For each saved permission it says what it allows, the worst that can happen, which agents hold
it and the exact command that removes it.

It only reads. It never changes a setting and has no option that does: the removal commands are for a person to run.
Each of them takes out one permission by name and leaves the rest as they are, so they work in any order, and each
names the Hermes home it is for. When Hermes could take an agent's folder for another one, or has a record that the agent
was deleted, there is no command but a sentence that says what to change by hand.

Exit codes: 0 nothing risky is saved · 1 a saved permission should not be permanent or is not known to this check, or
an agent may not ask: approvals.mode is missing or anything but manual, or one of the other three is on approve ·
2 usage · 3 cannot tell (a config could not be read). As a standing check, list 3 under `unknown_exit`. A mode the CEO
chose is listed as accepted instead, once it is in ACCEPTED_MODES below. On 1 and 3 one line starts with FAIL and says all
that is wrong; the commands that fix it come after.

HERMES_HOME names the Hermes home (a profile's home counts as its root), else ~/.hermes. ORCHESTRATOR_PROFILE names
Master Control's profile (default orchestrator). Needs PyYAML, which the Console's backend already uses. The
explanations are backend/heartbeat_console/approval_risks.json.
"""

from __future__ import annotations

import argparse
import contextlib
import importlib.util
import json
import os
import re
import shlex
import sys
from pathlib import Path
from typing import Any, TextIO

EXIT_OK, EXIT_RISKY, EXIT_UNKNOWN = 0, 1, 3
RISKS = Path(__file__).resolve().parents[1] / "backend" / "heartbeat_console" / "approval_risks.py"
ORDER = ("dangerous", "unknown", "careful", "routine")  # riskiest first
# An old Hermes saved the list as text; taken apart letter by letter, "podman *" would leave a lone `*`, which allows
# almost anything. So this prints nothing unless it reads a real list.
KEEP_THE_REST = ('import json,sys; saved = json.load(sys.stdin); isinstance(saved, list) or sys.exit("Nothing was removed: '
                 'this list is saved in an old form. Someone technical has to save it again as a list first."); '
                 'print(json.dumps([e for e in saved if not e == sys.argv[1]]))')
UNKNOWN_WHAT = "This check does not know this permission, so treat it as unsafe until someone technical has looked at it."
UNKNOWN_WORST = "Not known."
OFF_WHAT = "The safety questions are switched off: this agent does nearly everything without asking you."
OFF_WORST = "It deletes files, sends out passwords or breaks the computer, and you find out afterwards."
# approvals.mode, when it is not manual: (level, says, what, worst). None: the block or the mode is missing.
MODES: dict[str | None, tuple[str, str, str, str]] = {
    "off": ("dangerous", "never asks you anything", OFF_WHAT, OFF_WORST),
    "smart": ("careful", "lets an AI model answer some safety questions instead of you",
              "An AI model decides which risky steps look harmless, and those run without asking you.",
              "The model takes a harmful step for a harmless one, and you find out afterwards."),
    None: ("unknown", "has no setting that says it must ask you",
           "Nothing says when this agent must ask, so Hermes follows its own default. That can let an AI model answer instead of you.",
           "Risky steps run without asking you, and you find out afterwards."),
}
OTHER_MODE = ("unknown", "has a setting for its safety questions that this check does not know",
              "This check cannot say when this agent asks you, so treat it as unsafe until someone technical has looked at it.", UNKNOWN_WORST)
# The one place for a mode other than manual that the CEO chose: profile -> mode, such as {"worker-a": "smart"}. Only on his
# word, in a reviewed commit. It is listed as accepted and does not fail the check. `off` is reported even when it is here.
ACCEPTED_MODES: dict[str, str] = {}
# The settings for when nobody is there to answer: (name, when it counts). Hermes's default, deny, stops a risky step.
UNATTENDED = (
    ("cron_mode", "scheduled jobs"),
    ("single_query_mode", "one-off requests sent from a command line"),
    ("unattended_mode", "work that starts by itself, such as a message from another program"),
)
APPROVE_WORDS = ("approve", "off", "allow", "yes")  # what Hermes takes as approve (approval/context.py)
# What Hermes takes for a profile under profiles/ (hermes_constants.py: PROFILE_ID_RE, _PROFILE_IDENTITY_MARKERS and
# named_profile_is_live): a folder with such a name and one of these files, and no record of its deletion in .deleted.
PROFILE_NAME = re.compile(r"[a-z0-9][a-z0-9_-]{0,63}")
PROFILE_FILES = ("config.yaml", ".env", "SOUL.md", "profile.yaml", "auth.json", "state.db")
RESERVED_NAMES = ("hermes", "test", "tmp", "root", "sudo")  # Hermes refuses these after --profile (hermes_cli/_startup_fast.py)


class Problem(Exception):
    pass


def load_risks() -> Any:
    spec = importlib.util.spec_from_file_location("heartbeat_approval_risks", RISKS)
    if spec is None or spec.loader is None:
        raise Problem(f"cannot load {RISKS}")
    module = importlib.util.module_from_spec(spec)
    try:
        spec.loader.exec_module(module)
        module.load()  # the module itself forgives a broken file; a check must not
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        raise Problem(f"cannot read the explanations next to {RISKS}: {exc}") from exc
    return module


# --------------------------------------------------------------------------- reading the profiles


def hermes_root() -> Path:
    """The Hermes home to read, absolute, so that a command names the same folder wherever somebody runs it."""
    home = Path(os.environ.get("HERMES_HOME") or Path.home() / ".hermes").expanduser()
    with contextlib.suppress(OSError):  # the folder this was started from may be gone: hermes_command looks at that again
        home = home.absolute()
        if ".." in home.parts:  # ../worker-a is a profile's home too; any other path stays as it was given
            home = Path(os.path.realpath(home))
    return home.parent.parent if home.parent.name == "profiles" else home


def _may_be_there(path: Path | str) -> bool:
    """False only when nothing is there for sure. os.path.lexists also says no when it was not allowed to look."""
    try:
        os.lstat(path)
    except (FileNotFoundError, NotADirectoryError):
        return False
    except OSError:
        return True
    return True


def is_leftover(folder: Path) -> bool:
    """Whether this entry of profiles/ is surely no profile: no folder, or one without any file of a profile that Hermes
    also rules out by its name (.deleted) or by the record of its deletion.

    This skips less than Hermes: a folder with such a file may be started by naming it in HERMES_HOME, whatever it is called,
    and one that lost all its files without a record is worth a look."""
    if not _may_be_there(f"{folder}/"):  # with the slash, a plain file or a dead link is not there
        return True
    if any(_may_be_there(folder / name) for name in PROFILE_FILES):
        return False
    return not PROFILE_NAME.fullmatch(folder.name) or os.path.lexists(folder.parent / ".deleted" / folder.name)


def known_by_name(folder: Path) -> bool:
    """Whether Hermes surely takes this folder under profiles/ for the profile of that name (named_profile_is_live)."""
    return (PROFILE_NAME.fullmatch(folder.name) is not None and folder.name not in RESERVED_NAMES
            and any(os.path.lexists(folder / name) for name in PROFILE_FILES)
            and not _may_be_there(folder.parent / ".deleted" / folder.name))


def profile_configs(root: Path) -> dict[str, Path]:
    """Profile name -> its config.yaml, the default profile first, also where that file is missing. Empty when none has one."""
    if not _may_be_there(f"{root}/"):
        raise Problem(f"there is no Hermes home at {root}")
    try:
        folders = sorted((root / "profiles").iterdir())
    except (FileNotFoundError, NotADirectoryError):
        folders = []
    except OSError as exc:
        raise Problem(f"cannot list the profiles in {root}: {exc.strerror or exc}") from exc
    # Hermes ignores a folder profiles/default; here it would take the place of the real default profile (skipped_default)
    homes = {"default": root} | {p.name: p for p in folders if p.name != "default" and not is_leftover(p)}
    configs = {name: home / "config.yaml" for name, home in homes.items()}
    return configs if any(_may_be_there(path) for path in configs.values()) else {}


def skipped_default(root: Path) -> list[str]:
    """A problem when profiles/default, which is not read, holds a file of a profile or may not be looked into."""
    folder = root / "profiles" / "default"
    try:
        listed = folder.name in os.listdir(folder.parent)
    except (FileNotFoundError, NotADirectoryError):
        return []
    except OSError:
        listed = True  # not known, so not ruled out
    if not listed or not any(_may_be_there(folder / name) for name in PROFILE_FILES):
        return []
    return [f"what an agent in {folder} may do is unknown: Hermes skips a folder of that name, but HERMES_HOME may still start it"]


def read_config(path: Path, yaml: Any) -> dict[str, Any]:
    if not _may_be_there(path):
        return {}  # nothing is saved, and no mode is set
    try:
        doc = yaml.safe_load(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError, yaml.YAMLError) as exc:
        # a YAML error quotes the line it stopped at, and a config may hold keys: name the error, not its text
        raise Problem(f"cannot read {path} ({type(exc).__name__})") from exc
    if doc is None:
        return {}
    if not isinstance(doc, dict):
        raise Problem(f"{path} is not a settings file")
    return doc


def saved_permissions(config: dict[str, Any], path: Path, yaml: Any) -> list[str]:
    """command_allowlist as Hermes reads it (approval/allowlist_file.py): a list of strings, or that list as text."""
    raw = config.get("command_allowlist")
    if isinstance(raw, str):
        try:
            raw = yaml.safe_load(raw)
        except yaml.YAMLError:
            raw = False
    elif raw is None:
        raw = []
    if not isinstance(raw, list) or any(not isinstance(item, str) for item in raw):
        raise Problem(f"command_allowlist in {path} is not a list of names; Hermes ignores it, but it needs a look")
    return sorted(set(raw))


def approval_mode(config: dict[str, Any]) -> str | None:
    """approvals.mode in small letters, None when the block or the mode is missing, "?" when it is not a word."""
    approvals = config.get("approvals")
    mode = approvals.get("mode") if isinstance(approvals, dict) else None
    if mode is False:  # YAML reads a bare `off` as false
        return "off"
    return mode.strip().lower() if isinstance(mode, str) else None if mode is None else "?"


def accepted_mode(profile: str, mode: str | None) -> bool:
    """Whether the CEO chose this mode for this profile. Never for a missing mode, nor for questions that are off."""
    return mode not in (None, "off") and ACCEPTED_MODES.get(profile) == mode


def switched_off(config: dict[str, Any], profile: str) -> list[dict[str, str]]:
    """The settings that skip the safety questions, each with its texts and the value that brings them back."""
    found = []
    mode = approval_mode(config)
    if mode != "manual" and not accepted_mode(profile, mode):
        level, says, what, worst = MODES.get(mode, OTHER_MODE)
        found.append({"setting": "approvals.mode", "level": level, "says": says, "what": what, "worst": worst, "safe": "manual"})
    approvals = config.get("approvals")
    for name, when in UNATTENDED if isinstance(approvals, dict) else ():
        if str(approvals.get(name)).strip().lower() in APPROVE_WORDS:  # here a bare `off` is false, which Hermes takes as deny
            found.append({
                "setting": f"approvals.{name}", "level": "dangerous", "says": f"does not ask you during {when}",
                "what": f"The safety questions are switched off for {when}: risky steps run although nobody is there to say yes.",
                "worst": OFF_WORST, "safe": "deny"})
    return found


# --------------------------------------------------------------------------- the answer


def agent_name(profile: str) -> str:
    if profile == "default":
        return "your main Hermes agent"
    if profile == (os.environ.get("ORCHESTRATOR_PROFILE") or "orchestrator"):
        return "Master Control"
    return f"the agent {profile}"


def profile_home(root: Path, profile: str) -> Path:
    return root if profile == "default" else root / "profiles" / profile


def was_deleted(root: Path, profile: str) -> bool | None:
    """Whether Hermes has a record that this profile was deleted. None when this may not look."""
    record = root / "profiles" / ".deleted" / profile
    if profile == "default" or not _may_be_there(record):
        return False
    return True if os.path.lexists(record) else None


def hermes_command(root: Path, profile: str) -> str | None:
    """`hermes` for exactly this agent. It always names the home that was read, because the terminal it is pasted into may
    have another one in HERMES_HOME. None when no command is sure to reach the agent, and for a deleted profile: Hermes
    refuses to write to one, by name or by path (hermes_constants.py).

    Hermes trims the name after --profile and makes it lowercase (hermes_cli/profiles.py: normalize_profile_name), so
    `Worker-A` would change worker-a. Under sudo it looks for a name that is no live profile in the calling user's home
    (hermes_cli/main.py). And it refuses RESERVED_NAMES. Such a folder is named by its path instead, which Hermes takes as
    it is, but for two things: it trims HERMES_HOME and fills in its variables (hermes_cli/_startup_fast.py)."""
    if was_deleted(root, profile):
        return None
    home, flag = root, f" --profile {_quoted(profile)}"
    if profile != "default" and not known_by_name(profile_home(root, profile)):
        home, flag = profile_home(root, profile), ""
    path = str(home)
    if not home.is_absolute() or "$" in path or path != path.strip():
        return None
    return f"env HERMES_HOME={_quoted(path)} hermes{flag}"


def by_hand(root: Path, profile: str, change: str) -> str:
    """What stands in the place of a command that could change another agent, or that Hermes would refuse. Harmless when
    somebody runs it."""
    path = _quoted(str(profile_home(root, profile) / "config.yaml"))
    why = ("this agent was deleted, and Hermes refuses to change a deleted one" if was_deleted(root, profile)
           else "Hermes could take this folder for another one")
    return f"No command: {why}. Someone technical has to {change} by hand in {path}"


def _quoted(name: str) -> str:
    """The name of a permission or a folder as one word for bash. Characters that could redraw the screen are written out as
    $'\\x1b', and a byte of a file name that is no text, which Python keeps as U+DC80 to U+DCFF, as that byte."""
    if name.isprintable():
        return shlex.quote(name)
    return "$'" + "".join(
        f"\\{c}" if c in "\\'" else c if c.isprintable() else "".join(
            f"\\x{byte:02x}" for byte in c.encode("utf-8", "surrogateescape" if "\udc80" <= c <= "\udcff" else "replace"))
        for c in name) + "'"


def fix_command(root: Path, profile: str, setting: str, safe: str) -> str:
    hermes = hermes_command(root, profile)
    return f"{hermes} config set {setting} {safe}" if hermes else by_hand(root, profile, f"set {setting} to {safe}")


def remove_command(root: Path, profile: str, permission: str) -> str:
    """Reads the list, leaves this one out and saves the rest. By name, because a position changes with every removal.
    When it does not read a real list, `config set` gets an empty text and refuses it, so nothing changes."""
    hermes = hermes_command(root, profile)
    if hermes is None:
        return by_hand(root, profile, f"take {_quoted(permission)} out of command_allowlist")
    return (f'{hermes} config set command_allowlist "$({hermes} config get command_allowlist --json --raw'
            f' | python3 -c {shlex.quote(KEEP_THE_REST)} {_quoted(permission)})"')


def check(root: Path) -> dict[str, Any]:
    result: dict[str, Any] = {"ok": False, "exit": EXIT_UNKNOWN, "hermes_home": str(root), "profiles": [], "never_ask": [],
                              "accepted": [], "permissions": [], "problems": []}
    problems: list[str] = result["problems"]
    try:
        import yaml
    except ImportError:
        problems.append("this Python has no PyYAML; run the check with the Console backend's Python")
        return result
    try:
        risks = load_risks()
        configs = profile_configs(root)
    except Problem as exc:
        problems.append(str(exc))
        return result
    if not configs:
        problems.append(f"no config.yaml in {root} or its profiles")
    problems += skipped_default(root)

    holders: dict[str, list[str]] = {}
    for profile, path in configs.items():
        try:
            config = read_config(path, yaml)
            result["profiles"].append(profile)
            mode = approval_mode(config)
            if accepted_mode(profile, mode):
                result["accepted"].append({"profile": profile, "agent": agent_name(profile), "setting": "approvals.mode", "mode": mode})
            for off in switched_off(config, profile):
                safe = off.pop("safe")
                result["never_ask"].append({
                    "profile": profile, "agent": agent_name(profile), **off,
                    "fix": fix_command(root, profile, off["setting"], safe)})
            for permission in saved_permissions(config, path, yaml):
                holders.setdefault(permission, []).append(profile)
        except Problem as exc:
            problems.append(str(exc))
    result["never_ask"].sort(key=lambda item: ORDER.index(item["level"]))
    with_command = {item["profile"] for item in result["never_ask"]}.union(*holders.values())
    unsure = [_short(agent_name(p)) for p in configs if p in with_command and was_deleted(root, p) is None]
    if unsure:
        problems.append(f"unknown whether Hermes deleted {', '.join(unsure)}, and it refuses a command for a deleted agent: "
                        f"cannot look into {root / 'profiles' / '.deleted'}")

    for permission, profiles in holders.items():
        agents = " and ".join(agent_name(p) for p in profiles)
        explained = risks.explain([permission], agents) or {
            "level": "unknown", "what": UNKNOWN_WHAT, "worst": UNKNOWN_WORST, "always": None, "always_ok": None}
        result["permissions"].append({"permission": permission, **explained, "holders": [
            {"profile": p, "agent": agent_name(p), "remove": remove_command(root, p, permission)} for p in profiles]})
    result["permissions"].sort(key=lambda p: (ORDER.index(p["level"]), p["always_ok"] is True, p["permission"]))

    risky = bool(result["never_ask"]) or any(p["always_ok"] is not True for p in result["permissions"])
    result["exit"] = EXIT_RISKY if risky else EXIT_UNKNOWN if problems else EXIT_OK
    result["ok"] = result["exit"] == EXIT_OK
    return result


def _shown(text: str) -> str:
    """A text on one line, without characters that could redraw the screen."""
    return "".join(c if c.isprintable() else "?" for c in text)


def _short(agent: str) -> str:
    """An agent's name for the FAIL line, which the engine cuts: a longer name than Hermes takes must not push out the next."""
    longest = len("the agent ") + 64
    return agent if len(agent) <= longest else f"{agent[:longest - 3]}..."


def _not_permanent(result: dict[str, Any]) -> str:
    """How many saved permissions should go, in words; "" when none should."""
    risky = sum(p["always_ok"] is not True for p in result["permissions"])
    return f"{risky} saved permission{'s' if risky != 1 else ''} should not be permanent" if risky else ""


def fail_line(result: dict[str, Any]) -> str:
    """All that is wrong in one line, the agents that may not ask first. standing_checks.py shows only the lines that start
    with FAIL, and at most four of them, so a line for each agent could drop one."""
    agents: dict[str, list[str]] = {}
    for item in result["never_ask"]:
        agents.setdefault(item["says"], []).append(_short(item["agent"]))
    wrong = [f"{says}: {', '.join(names)}" for says, names in agents.items()]
    wrong += [text for text in [_not_permanent(result)] if text]
    wrong += [f"could not check everything: {problem}" for problem in result["problems"]]
    return "FAIL  " + _shown("; ".join(wrong))


def report(result: dict[str, Any]) -> list[str]:
    permissions, never_ask = result["permissions"], result["never_ask"]
    lines: list[str] = []
    if not_permanent := _not_permanent(result):
        lines.append(f"{not_permanent}.")
    elif permissions or result["profiles"]:
        clean = "no saved permission is a risky one." if permissions else "no agent has a saved permission."
        lines.append(f"Unknown: this check could not read everything. In what it read, {clean}" if result["problems"]
                     else clean.capitalize())
    lines += [f"{item['agent'][0].upper()}{item['agent'][1:]} {item['says']}." for item in never_ask]
    lines += [f"Accepted by the CEO: {item['agent']} has {item['setting']} on {item['mode']}." for item in result["accepted"]]
    lines += [f"Could not check everything: {problem}" for problem in result["problems"]]
    if not result["ok"]:
        lines.append(fail_line(result))
    for item in never_ask:
        lines += ["", f"{item['level'].upper()}  {item['what']}", f"  Worst case: {item['worst']}", f"  Who: {item['agent']}",
                  "  To make it safe again:", f"    {item['fix']}"]
    for p in permissions:
        lines += ["", f"{p['level'].upper()}  {p['what']}", f"  Worst case: {p['worst']}"]
        if p["always"]:
            now = p["always"].removeprefix("From then on, ")
            lines.append(f"  Saved now: {now[0].upper()}{now[1:]}")
        lines += [f"  Who: {', '.join(h['agent'] for h in p['holders'])}", f"  Hermes calls it: {p['permission']}"]
        for h in p["holders"]:
            lines += [f"  To remove it from {h['agent']}:", f"    {h['remove']}"]
    return [_shown(line) for line in lines]  # a folder's or permission's name may hold line breaks; _quoted keeps them out of commands


def main(argv: list[str] | None = None, out: TextIO | None = None) -> int:
    parser = argparse.ArgumentParser(prog="permission_check.py", description="What your Hermes agents may do without asking. Only reads.")
    parser.add_argument("--json", action="store_true", help="print the result as JSON")
    args = parser.parse_args(argv)
    result = check(hermes_root())
    print(json.dumps(result, indent=2) if args.json else "\n".join(report(result)), file=out or sys.stdout)
    return result["exit"]


if __name__ == "__main__":
    raise SystemExit(main())
