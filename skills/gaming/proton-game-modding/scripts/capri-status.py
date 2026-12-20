import glob, json, os, re, sys, time

# Read-only Capri (Cyberpunk 2077 mod) status: her volume and model settings (never her keys),
# the wait and status of each LLM call, and her recent log lines.
# Usage: capri-status.py <game dir> <since HH:MM>   (today's logs only)
game, since = sys.argv[1], sys.argv[2]
day = time.strftime("%Y-%m-%d")
KEY = re.compile(r"AIza[0-9A-Za-z_-]{20,}")

def saved(path):
    return time.strftime("%H:%M:%S", time.localtime(os.path.getmtime(path)))

cfg = os.path.join(game, "red4ext/plugins/CapriPersonalityConstruct/CapriVoz/config.json")
st = os.path.join(game, "r6/storages/CapriConstruct/settings.json")
a = json.load(open(cfg, encoding="utf-8-sig"))
b = json.load(open(st, encoding="utf-8-sig"))
print("config.json (saved %s):" % saved(cfg), {k: v for k, v in a.items() if "vol" in k.lower()})
show = {k: b.get(k) for k in ("provider", "geminiModel")}
show.update({k: v for k, v in b.items() if "vol" in k.lower()})
print("settings.json (saved %s):" % saved(st), show)

TS = re.compile(r"^\[(\d{4}-\d\d-\d\d) (\d\d:\d\d:\d\d)\.(\d+)\]")
def secs(hms, frac):
    h, m, s = map(int, hms.split(":"))
    return h * 3600 + m * 60 + s + float("0." + frac)

print("LLM calls since %s:" % since)
for path in sorted(glob.glob(os.path.join(game, "red4ext/logs/redhttpclient-%s-*.log" % day))):
    lines = open(path, encoding="utf-8", errors="replace").read().splitlines()
    pending = []
    for i, line in enumerate(lines):
        m = TS.match(line)
        if not m:
            continue
        t = m.group(2)
        if line.rstrip().endswith("HTTP request:"):
            pending.append((t, secs(t, m.group(3))))
        elif line.rstrip().endswith("HTTP response:") and pending:
            status = lines[i + 1].split("] ")[-1].strip() if i + 1 < len(lines) else "?"
            # She starts a new call only after the last one ended, so a response belongs to the
            # latest request; requests left over got no answer (HTTP 0 timeouts aren't logged).
            t0, s0 = pending.pop()
            for t_lost, _ in pending:
                if t_lost >= since:
                    print("  %s  no answer (failed or timed out)" % t_lost)
            pending = []
            if t0 < since:
                continue
            note = ""
            if " 200 " not in status + " ":
                for later in lines[i + 2:i + 40]:
                    if later.startswith("[20"):
                        break
                    if '"message": "' in later:
                        note = "  " + KEY.sub("[REDACTED]", later.strip())[:110]
                        break
            print("  %s  waited %6.1f s  %s%s" % (t0, secs(t, m.group(3)) - s0, status, note))
    for t0, _ in pending:
        if t0 >= since:
            print("  %s  no response logged yet" % t0)

gl = os.path.join(game, "bin/x64/plugins/cyber_engine_tweaks/gamelog.log")
cap = [l for l in open(gl, encoding="utf-8", errors="replace").read().splitlines()
       if "[Capri]" in l and l[1:11] == day and l[12:20] >= since]
print("gamelog.log (saved %s): %d [Capri] lines since %s, %d say she's still thinking"
      % (saved(gl), len(cap), since, sum("still thinking" in l for l in cap)))
for l in cap[-14:]:
    print("  " + KEY.sub("[REDACTED]", l)[12:190])

vl = os.path.join(game, "red4ext/plugins/CapriPersonalityConstruct/CapriVoz/cache/linux.log")
print("linux.log (saved %s), last lines:" % saved(vl))
for l in open(vl, encoding="utf-8", errors="replace").read().splitlines()[-5:]:
    print("  " + KEY.sub("[REDACTED]", l)[:170])
