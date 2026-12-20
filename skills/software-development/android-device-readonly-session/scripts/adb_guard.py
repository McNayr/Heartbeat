#!/usr/bin/env python3
"""Read-only adb helpers with a live-screen tap guard (see SKILL.md).

Env: ADB_SERIAL (default: the only attached device), CAPTURE_DIR (default ./captures).
  shot NAME                     screencap to CAPTURE_DIR/NAME.png (nothing written on the phone)
  dump NAME                     visible UI text nodes -> CAPTURE_DIR/NAME-dump.txt and stdout
  safetap X Y NAME EXPECT       tap only a clickable node at X,Y whose label contains EXPECT and passes DENY
  safeswipe X1 Y1 X2 Y2 MS NAME swipe only if the start point is not on a clickable node
  tapnav X Y NAME               raw tap for fixed nav bars, ONLY after checking a fresh screenshot yourself
  record SECONDS NAME           screen clip -> NAME.mp4 (retimed) and NAME-sheet.png (1 fps contact sheet)
"""
import html, os, re, subprocess, sys, time

CAP = os.environ.get("CAPTURE_DIR") or os.path.join(os.getcwd(), "captures")
DENY = re.compile(r"BUY|\$|PURCHASE|CONFIRM|SIGN|LOG ?IN|REBOOT|RESET|PRESTIGE|TRANSCEND|WATCH|SPEND|UNLOCK|"
                  r"UPGRADE|\+\d|CANCEL|\u2715|DELETE|ERASE|RESTORE|SUBSCRIBE|TRIAL|CLAIM|REDEEM|PAY", re.I)


def serial() -> str:
    s = os.environ.get("ADB_SERIAL")
    if s:
        return s
    out = subprocess.run(["adb", "devices"], capture_output=True, text=True).stdout.splitlines()[1:]
    devs = [l.split()[0] for l in out if l.strip().endswith("device")]
    if len(devs) != 1:
        sys.exit(f"need exactly one authorized device (got {devs}); set ADB_SERIAL")
    return devs[0]


SERIAL = serial()


def adb_text(*args) -> str:
    return subprocess.run(["adb", "-s", SERIAL, *args], capture_output=True).stdout.decode("utf-8", "replace")


def adb_bytes(*args) -> bytes:
    return subprocess.run(["adb", "-s", SERIAL, *args], capture_output=True).stdout


def shot(name: str) -> str:
    os.makedirs(CAP, exist_ok=True)
    path = os.path.join(CAP, f"{name}.png")
    data = adb_bytes("exec-out", "screencap", "-p")
    with open(path, "wb") as f:
        f.write(data)
    print(f"shot {path} ({len(data):,} bytes)")
    return path


def live_nodes() -> list:
    """Fresh dump of the CURRENT screen: (x1, y1, x2, y2, clickable, text, desc), visible nodes only."""
    xml = adb_text("exec-out", "uiautomator", "dump", "/dev/tty")
    if xml.count('text="') < 3:  # animated screens: "could not get idle state"
        xml = adb_text("exec-out", "uiautomator", "dump", "--compressed", "/dev/tty")
    out = []
    for m in re.finditer(r"<node ([^>]*?)/?>", xml):
        a = dict(re.findall(r'([\w-]+)="([^"]*)"', m.group(1)))
        b = [int(v) for v in re.findall(r"\d+", a.get("bounds", ""))]
        if len(b) == 4 and b[2] > b[0] and b[3] > b[1]:  # off-screen nodes report [0,0][0,0]
            out.append((*b, a.get("clickable") == "true",
                        html.unescape(a.get("text", "")), html.unescape(a.get("content-desc", ""))))
    return out


def hits(nodes, x, y):
    return [n for n in nodes if n[0] <= x < n[2] and n[1] <= y < n[3]]


def dump(name: str) -> None:
    nodes = live_nodes()
    lines = [f"[{n[0]},{n[1]}][{n[2]},{n[3]}] click={n[4]} text={n[5]!r} desc={n[6]!r}" for n in nodes if n[5] or n[6]]
    os.makedirs(CAP, exist_ok=True)
    with open(os.path.join(CAP, f"{name}-dump.txt"), "w") as f:
        f.write("\n".join(lines) + "\n")
    print("\n".join(lines))
    print(f"{len(lines)} text nodes")


def tap(x: int, y: int, name: str) -> None:
    adb_text("shell", "input", "tap", str(x), str(y))
    time.sleep(1.5)
    shot(name)


def safetap(x: int, y: int, name: str, expect: str) -> None:
    nodes = live_nodes()
    if not nodes:
        sys.exit("REFUSED: no UI dump for the current screen; check a fresh screenshot and decide by hand")
    clickable = [n for n in hits(nodes, x, y) if n[4]]
    if not clickable:
        sys.exit(f"REFUSED: nothing clickable at ({x},{y}) on the live screen")
    texts = []
    for c in clickable:  # the button's own label plus the labels of children inside it
        texts += [n[5] + " " + n[6] for n in nodes if c[0] <= n[0] and n[2] <= c[2] and c[1] <= n[1] and n[3] <= c[3]]
    label = " | ".join(t.strip() for t in texts if t.strip())
    if DENY.search(label):
        sys.exit(f"REFUSED: target looks unsafe: {label!r}")
    if expect.lower() not in label.lower():
        sys.exit(f"REFUSED: expected {expect!r} but the live target is {label!r}")
    print(f"tap ({x},{y}) on {label!r}")
    tap(x, y, name)


def safeswipe(x1: int, y1: int, x2: int, y2: int, ms: int, name: str) -> None:
    nodes = live_nodes()
    if not nodes:
        sys.exit("REFUSED: no UI dump for the current screen")
    on = [n for n in hits(nodes, x1, y1) if n[4] and (n[2] - n[0]) < 1000]  # full-width containers are fine
    if on:
        sys.exit(f"REFUSED: swipe starts on clickable {[(n[5] or n[6]) for n in on]!r}")
    adb_text("shell", "input", "swipe", str(x1), str(y1), str(x2), str(y2), str(ms))
    time.sleep(1.5)
    shot(name)


def record(seconds: int, name: str) -> None:
    os.makedirs(CAP, exist_ok=True)
    raw, mp4, sheet = (os.path.join(CAP, name + s) for s in (".h264", ".mp4", "-sheet.png"))
    with open(raw, "wb") as f:
        f.write(subprocess.run(["adb", "-s", SERIAL, "exec-out", "screenrecord", "--time-limit", str(seconds),
                                "--size", "720x1600", "--output-format=h264", "-"], capture_output=True).stdout)
    frames = int(subprocess.run(["ffprobe", "-v", "error", "-count_frames", "-select_streams", "v:0", "-show_entries",
                                 "stream=nb_read_frames", "-of", "csv=p=0", raw], capture_output=True, text=True).stdout.strip() or 0)
    rate = max(frames / seconds, 1)  # raw h264 carries no timestamps: spread the frames over the real time
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-r", f"{rate:.3f}", "-i", raw, "-r", "30", "-c:v", "libx264",
                    "-crf", "26", "-preset", "veryfast", "-an", mp4], check=True)
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-i", mp4, "-vf",
                    "fps=1,scale=360:-1,tile=4x2:padding=6:color=white", "-frames:v", "1", sheet], check=True)
    os.remove(raw)
    print(f"record {mp4} ({frames} frames over {seconds}s) and {sheet}")


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    cmd, rest = sys.argv[1], sys.argv[2:]
    if cmd == "shot":
        shot(rest[0])
    elif cmd == "dump":
        dump(rest[0])
    elif cmd == "safetap":
        safetap(int(rest[0]), int(rest[1]), rest[2], rest[3])
    elif cmd == "safeswipe":
        safeswipe(int(rest[0]), int(rest[1]), int(rest[2]), int(rest[3]), int(rest[4]), rest[5])
    elif cmd == "tapnav":
        tap(int(rest[0]), int(rest[1]), rest[2])
    elif cmd == "record":
        record(int(rest[0]), rest[1])
    else:
        sys.exit(f"unknown command {cmd}\n{__doc__}")
