#!/usr/bin/env python3
"""Change one Steam per-game setting in Steam's VDF files, safely.

Steam must be closed: it rewrites both files on exit. Each edit backs the
file up first (<file>.steam-backup-<stamp>), changes one value, writes
atomically and re-parses to verify. Every other byte stays as it was.

  steam-app-config.py launch-options <appid> --expect OLD --set NEW [--apply]
      Steam > game > Properties > Launch Options
      (userdata/<id>/config/localconfig.vdf, apps/<appid>/LaunchOptions).
      --expect must match the current value ("" when none is set yet is
      not supported: set it once in Steam's UI).
  steam-app-config.py compat-tool <appid> --set TOOL [--apply]
      Properties > Compatibility > Force a tool, for this game only
      (config/config.vdf, CompatToolMapping/<appid>, priority 250 like the UI).
      TOOL is Steam's internal name: proton_experimental, proton_9, ... or a
      compatibilitytools.d folder name such as GE-Proton11-12-x86_64.
  steam-app-config.py show <appid>
  steam-app-config.py --self-test

Without --apply nothing is written. Options: --steam-root DIR (default
~/.local/share/Steam), --user ID (when userdata has several accounts).
"""
import argparse
import glob
import os
import shutil
import subprocess
import sys
import tempfile
import time

MAPPING = ["installconfigstore", "software", "valve", "steam", "compattoolmapping"]


def tokens(text):
    """Yield (kind, value, start, end) for quoted strings and braces."""
    i, n = 0, len(text)
    while i < n:
        c = text[i]
        if c == '"':
            j, buf = i + 1, []
            while j < n and text[j] != '"':
                if text[j] == "\\" and j + 1 < n:
                    buf.append(text[j:j + 2])
                    j += 2
                    continue
                buf.append(text[j])
                j += 1
            yield ("str", "".join(buf), i, j + 1)
            i = j + 1
        elif c in "{}":
            yield ("open" if c == "{" else "close", c, i, i + 1)
            i += 1
        elif text.startswith("//", i):
            j = text.find("\n", i)
            i = n if j == -1 else j
        else:
            i += 1


def walk(text):
    """Yield ("kv", path, key, value, start, end) and ("close", path, None, None, pos, pos)."""
    stack, pending = [], None
    for kind, val, s, e in tokens(text):
        if kind == "open":
            stack.append(pending or "")
            pending = None
        elif kind == "close":
            yield ("close", [k.lower() for k in stack], None, None, s, s)
            if stack:
                stack.pop()
            pending = None
        elif pending is None:
            pending = val
        else:
            yield ("kv", [k.lower() for k in stack], pending, val, s, e)
            pending = None


def launch_options(text, appid):
    return [(v, s, e) for kind, path, k, v, s, e in walk(text)
            if kind == "kv" and k == "LaunchOptions" and path[-2:] == ["apps", appid]]


def compat_mapping(text):
    """Return ({appid: {key: value}}, closing-brace position) of CompatToolMapping."""
    entries, close = {}, None
    for kind, path, k, v, s, e in walk(text):
        if kind == "close" and path == MAPPING:
            close = s
        elif kind == "kv" and path[:5] == MAPPING and len(path) == 6:
            # path[5] is lower-cased; appids are digits, so that is harmless
            entries.setdefault(path[5], {})[k] = v
    return entries, close


def steam_running():
    for args in (["pgrep", "-f", "[r]eaper SteamLaunch"], ["pgrep", "-x", "steam"]):
        if subprocess.run(args, capture_output=True).returncode == 0:
            return " ".join(args)
    return None


def write_verified(path, new_text, check, skip_running_check=False):
    if not skip_running_check:
        who = steam_running()
        if who:
            raise SystemExit(f"ABORT: Steam or a game is running ({who}); it would overwrite {path}")
    backup = f"{path}.steam-backup-{time.strftime('%Y%m%d-%H%M%S')}"
    shutil.copy2(path, backup)
    tmp = path + ".tmp-steam-app-config"
    with open(tmp, "w", encoding="utf-8", errors="surrogateescape") as f:
        f.write(new_text)
    shutil.copymode(path, tmp)
    os.replace(tmp, path)
    ok = check(read(path))
    print(f"backup: {backup}")
    print("re-parse:", "OK" if ok else "MISMATCH (restore the backup)")
    return 0 if ok else 1


def read(path):
    with open(path, encoding="utf-8", errors="surrogateescape") as f:
        return f.read()


def localconfig_path(root, user):
    if user:
        return os.path.join(root, "userdata", user, "config", "localconfig.vdf")
    found = sorted(glob.glob(os.path.join(root, "userdata", "*", "config", "localconfig.vdf")))
    if len(found) != 1:
        raise SystemExit(f"ABORT: {len(found)} localconfig.vdf files; pass --user <id>")
    return found[0]


def cmd_launch_options(a, skip_running_check=False):
    path = a.file or localconfig_path(a.steam_root, a.user)
    text = read(path)
    hits = launch_options(text, a.appid)
    if len(hits) != 1:
        print(f"ABORT: expected one LaunchOptions under apps/{a.appid} in {path}, found {len(hits)}")
        return 1
    cur, s, e = hits[0]
    print(f"{path}\ncurrent: {cur!r}")
    if cur == a.set:
        print("already set")
        return 0
    if cur != a.expect:
        print(f"ABORT: current value is not the expected {a.expect!r}")
        return 1
    if '"' in a.set or "\\" in a.set:
        print("ABORT: the new value needs VDF escaping; set it in Steam's UI instead")
        return 1
    print(f"new:     {a.set!r}")
    if not a.apply:
        print("dry run: pass --apply to write")
        return 0
    out = text[:s] + '"' + a.set + '"' + text[e:]
    return write_verified(path, out, lambda t: [h[0] for h in launch_options(t, a.appid)] == [a.set],
                          skip_running_check)


def cmd_compat_tool(a, skip_running_check=False):
    path = a.file or os.path.join(a.steam_root, "config", "config.vdf")
    text = read(path)
    entries, close = compat_mapping(text)
    if close is None:
        print(f"ABORT: no CompatToolMapping block in {path}")
        return 1
    print(f"{path}\ncurrent: { {k: v.get('name') for k, v in entries.items()} }")
    if entries.get(a.appid, {}).get("name") == a.set:
        print("already set")
        return 0
    if a.appid in entries:
        print(f"ABORT: {a.appid} already maps to {entries[a.appid].get('name')!r}; change it in Steam's UI")
        return 1
    line_start = text.rfind("\n", 0, close) + 1
    indent = text[line_start:close]
    if indent.strip():
        print("ABORT: unexpected text before CompatToolMapping's closing brace")
        return 1
    ki, vi = indent + "\t", indent + "\t\t"
    block = (f'{ki}"{a.appid}"\n{ki}{{\n{vi}"name"\t\t"{a.set}"\n'
             f'{vi}"config"\t\t""\n{vi}"priority"\t\t"250"\n{ki}}}\n')
    print("insert:\n" + block.replace("\t", "  ").rstrip())
    if not a.apply:
        print("dry run: pass --apply to write")
        return 0
    out = text[:line_start] + block + text[line_start:]

    def check(t):
        after, _ = compat_mapping(t)
        return after.get(a.appid, {}).get("name") == a.set and \
            {k: v for k, v in after.items() if k != a.appid} == entries

    return write_verified(path, out, check, skip_running_check)


def cmd_show(a):
    lc = a.file or localconfig_path(a.steam_root, a.user)
    hits = launch_options(read(lc), a.appid)
    print("LaunchOptions:", [h[0] for h in hits] or "(none)")
    entries, _ = compat_mapping(read(os.path.join(a.steam_root, "config", "config.vdf")))
    print("CompatToolMapping:", entries.get(a.appid, "(none: global default)"),
          "| default:", entries.get("0", {}).get("name"))
    return 0


LOCALCONFIG = '''"UserLocalConfigStore"
{
\t"Software"
\t{
\t\t"Valve"
\t\t{
\t\t\t"Steam"
\t\t\t{
\t\t\t\t"apps"
\t\t\t\t{
\t\t\t\t\t"42"
\t\t\t\t\t{
\t\t\t\t\t\t"LastPlayed"\t\t"1"
\t\t\t\t\t\t"LaunchOptions"\t\t"run.py %command%"
\t\t\t\t\t}
\t\t\t\t\t"43"
\t\t\t\t\t{
\t\t\t\t\t\t"LaunchOptions"\t\t"other %command%"
\t\t\t\t\t}
\t\t\t\t}
\t\t\t}
\t\t}
\t}
}
'''
CONFIG = '''"InstallConfigStore"
{
\t"Software"
\t{
\t\t"Valve"
\t\t{
\t\t\t"Steam"
\t\t\t{
\t\t\t\t"CompatToolMapping"
\t\t\t\t{
\t\t\t\t\t"0"
\t\t\t\t\t{
\t\t\t\t\t\t"name"\t\t"GE-Proton11-12-x86_64"
\t\t\t\t\t\t"config"\t\t""
\t\t\t\t\t\t"priority"\t\t"75"
\t\t\t\t\t}
\t\t\t\t}
\t\t\t\t"Tools"
\t\t\t\t{
\t\t\t\t}
\t\t\t}
\t\t}
\t}
}
'''


def self_test():
    fails = []
    with tempfile.TemporaryDirectory() as d:
        lc, cf = os.path.join(d, "localconfig.vdf"), os.path.join(d, "config.vdf")
        open(lc, "w").write(LOCALCONFIG)
        open(cf, "w").write(CONFIG)
        ns = argparse.Namespace
        base = dict(steam_root=d, user=None, apply=True)
        # wrong expectation refuses and leaves the file alone
        if cmd_launch_options(ns(file=lc, appid="42", expect="x", set="A=1 run.py %command%", **base), True) != 1 \
                or read(lc) != LOCALCONFIG:
            fails.append("launch-options: mismatch not refused")
        # real edit changes only app 42's value
        rc = cmd_launch_options(ns(file=lc, appid="42", expect="run.py %command%", set="A=1 run.py %command%", **base), True)
        t = read(lc)
        if rc or launch_options(t, "42")[0][0] != "A=1 run.py %command%" or launch_options(t, "43")[0][0] != "other %command%" \
                or t.replace("A=1 ", "", 1) != LOCALCONFIG:
            fails.append("launch-options: edit wrong")
        if not glob.glob(lc + ".steam-backup-*"):
            fails.append("launch-options: no backup")
        # compat tool insert keeps the default and parses back
        rc = cmd_compat_tool(ns(file=cf, appid="1091500", set="proton_experimental", **base), True)
        entries, _ = compat_mapping(read(cf))
        if rc or entries.get("1091500", {}).get("priority") != "250" or entries.get("0", {}).get("name") != "GE-Proton11-12-x86_64":
            fails.append("compat-tool: insert wrong")
        # a second, different tool for the same app is refused
        if cmd_compat_tool(ns(file=cf, appid="1091500", set="proton_9", **base), True) != 1:
            fails.append("compat-tool: overwrite not refused")
    print("SELF-TEST", "FAIL: " + "; ".join(fails) if fails else "PASS (5 checks)")
    return 1 if fails else 0


def main(argv):
    if argv[:1] == ["--self-test"]:
        return self_test()
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--steam-root", default=os.path.expanduser("~/.local/share/Steam"))
    p.add_argument("--user")
    p.add_argument("--file", help=argparse.SUPPRESS)
    sub = p.add_subparsers(dest="cmd", required=True)
    s1 = sub.add_parser("launch-options")
    s1.add_argument("appid")
    s1.add_argument("--expect", required=True)
    s1.add_argument("--set", required=True)
    s1.add_argument("--apply", action="store_true")
    s2 = sub.add_parser("compat-tool")
    s2.add_argument("appid")
    s2.add_argument("--set", required=True)
    s2.add_argument("--apply", action="store_true")
    s3 = sub.add_parser("show")
    s3.add_argument("appid")
    a = p.parse_args(argv)
    return {"launch-options": cmd_launch_options, "compat-tool": cmd_compat_tool, "show": cmd_show}[a.cmd](a)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
