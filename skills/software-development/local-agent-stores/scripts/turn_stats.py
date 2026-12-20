#!/usr/bin/env python3
"""Read-only Hermes turn-latency probe: where did a session's time go?

  turn_stats.py                                   current session ($HERMES_SESSION_ID)
  turn_stats.py --session <id-prefix>             another session
  turn_stats.py --title-like 'Open heartbeat%' --days 4   turn-1 table across sessions

Sources: ~/.hermes/state.db (opened mode=ro) and the "API call #N" lines of
~/.hermes/logs/agent.log* (read oldest first). Within a turn (one user row to
the next) a gap ending in an assistant row counts as model time and a gap
ending in a tool row as tool time. Calls logged under the session id outside
every turn window are background work such as review forks (memory/skill
nudges); their numbering restarts at #1.
"""
import argparse
import datetime as dt
import glob
import os
import re
import sqlite3

HOME = os.path.expanduser("~/.hermes")
CALL = re.compile(
    r"^(\S+ \S+),\d+ INFO \[([^\]]+)\] agent\.conversation_loop: API call #(\d+): (.*)$"
)
PAD = 2.0  # slack in seconds: log stamps are whole seconds


def log_files():
    def age(path):
        suffix = path.rsplit(".", 1)[-1]
        return -int(suffix) if suffix.isdigit() else 0

    return sorted(glob.glob(os.path.join(HOME, "logs", "agent.log*")), key=age)


def load_calls():
    calls = {}
    for path in log_files():
        with open(path, errors="replace") as fh:
            for line in fh:
                if "API call #" not in line:
                    continue
                m = CALL.match(line.strip())
                if not m:
                    continue
                rest = m.group(4)
                kv = dict(re.findall(r"(\w+)=([^\s\]]+)", rest))
                cache = re.search(r"cache=\S+ \((\d+%)\)", rest)
                calls.setdefault(m.group(2), []).append({
                    "ts": dt.datetime.strptime(m.group(1), "%Y-%m-%d %H:%M:%S").timestamp(),
                    "n": int(m.group(3)),
                    "in": int(kv.get("in") or 0),
                    "out": int(kv.get("out") or 0),
                    "lat": float((kv.get("latency") or "0").rstrip("s") or 0),
                    "cache": cache.group(1) if cache else "-",
                })
    return calls


def turns(con, sid):
    rows = con.execute(
        "select role, timestamp from messages where session_id=? order by timestamp, rowid",
        (sid,),
    ).fetchall()
    starts = [t for role, t in rows if role == "user"]
    result = []
    for i, t0 in enumerate(starts):
        t1 = starts[i + 1] if i + 1 < len(starts) else float("inf")
        seg = [(role, t) for role, t in rows if t0 <= t < t1]
        asst = [t for role, t in seg if role == "assistant"]
        if not asst:
            continue
        model = tool = 0.0
        for (_, a), (role, b) in zip(seg, seg[1:]):
            if role == "assistant":
                model += b - a
            elif role == "tool":
                tool += b - a
        result.append({
            "start": t0,
            "end": max(asst),
            "model": model,
            "tool": tool,
            "tools": sum(1 for role, _ in seg if role == "tool"),
        })
    return result


def within(call, turn):
    return turn["start"] - PAD <= call["ts"] <= turn["end"] + PAD


def fmt_call(c):
    stamp = dt.datetime.fromtimestamp(c["ts"]).strftime("%H:%M:%S")
    return "  %s #%-3d in=%7d out=%6d %6.1fs cache=%s" % (
        stamp, c["n"], c["in"], c["out"], c["lat"], c["cache"])


def show_session(con, calls, ref):
    row = con.execute(
        "select id, title from sessions where id like ? order by started_at desc limit 1",
        (ref + "%",),
    ).fetchone()
    if not row:
        raise SystemExit("no session matches %r" % ref)
    sid, title = row
    print("session %s  %s" % (sid[:44], title or ""))
    cl = calls.get(sid, [])
    ts = turns(con, sid)
    for i, t in enumerate(ts, 1):
        inside = [c for c in cl if within(c, t)]
        print("turn %d: %.0fs wall; model %.0fs, tools %.0fs; %d API calls, %d output tokens, %d tool results"
              % (i, t["end"] - t["start"], t["model"], t["tool"], len(inside),
                 sum(c["out"] for c in inside), t["tools"]))
        for c in inside:
            print(fmt_call(c))
    extra = [c for c in cl if not any(within(c, t) for t in ts)]
    if extra:
        print("outside turns (background work, e.g. review forks): %d calls, %.0fs, %d output tokens"
              % (len(extra), sum(c["lat"] for c in extra), sum(c["out"] for c in extra)))
        for c in extra:
            print(fmt_call(c))


def show_table(con, calls, pattern, days):
    rows = con.execute(
        "select id, title, started_at from sessions where title like ? "
        "and started_at > strftime('%s','now',?) order by started_at",
        (pattern, "-%d days" % days),
    ).fetchall()
    print("%-11s  %-24s %6s %5s %5s %8s %7s %6s"
          % ("started", "title", "turn1", "calls", "tools", "out_tok", "in#1", "llm_s"))
    for sid, title, started in rows:
        ts = turns(con, sid)
        if not ts:
            continue
        t = ts[0]
        cl = [c for c in calls.get(sid, []) if within(c, t)]
        first_in = cl[0]["in"] if cl else 0
        print("%-11s  %-24s %5.0fs %5d %5d %8d %7d %5.0fs" % (
            dt.datetime.fromtimestamp(started).strftime("%m-%d %H:%M"),
            (title or "")[:24], t["end"] - t["start"], len(cl), t["tools"],
            sum(c["out"] for c in cl), first_in, sum(c["lat"] for c in cl)))


def main():
    ap = argparse.ArgumentParser(description="Read-only Hermes turn-latency probe.")
    ap.add_argument("--session", default=os.environ.get("HERMES_SESSION_ID", ""),
                    help="session id or prefix (default: $HERMES_SESSION_ID)")
    ap.add_argument("--title-like", help="SQL LIKE pattern on sessions.title: turn-1 table")
    ap.add_argument("--days", type=int, default=4, help="look-back for --title-like (default 4)")
    args = ap.parse_args()
    con = sqlite3.connect("file:%s?mode=ro" % os.path.join(HOME, "state.db"), uri=True)
    calls = load_calls()
    if args.title_like:
        show_table(con, calls, args.title_like, args.days)
    elif args.session:
        show_session(con, calls, args.session)
    else:
        ap.error("pass --session or --title-like (no $HERMES_SESSION_ID in this shell)")


if __name__ == "__main__":
    main()
