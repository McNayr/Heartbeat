#!/usr/bin/env python3
"""Which keys does the X server (XWayland) think are held? Read-only.

Usage:
  DISPLAY=:0 xkeys-held.py                               one reading
  DISPLAY=:0 xkeys-held.py --watch N [--device NAME]     N seconds; prints the focused
      window class and the held keys on every change (plus a 30 s heartbeat), and
      whether an input device whose name contains NAME is present
      (/proc/bus/input/devices), to time an unplug test.

Keys listed while a game window has focus and nobody touches the keyboard are
phantom keys. CET ignores its overlay key while any other key is down.
XWayland only reports keys while one of its windows has focus.
"""
import ctypes
import glob
import json
import os
import subprocess
import sys
import time

x = ctypes.cdll.LoadLibrary("libX11.so.6")
x.XOpenDisplay.restype = ctypes.c_void_p
x.XkbKeycodeToKeysym.restype = ctypes.c_ulong
x.XkbKeycodeToKeysym.argtypes = [ctypes.c_void_p, ctypes.c_ubyte, ctypes.c_int, ctypes.c_int]
x.XKeysymToString.restype = ctypes.c_char_p
x.XKeysymToString.argtypes = [ctypes.c_ulong]
x.XQueryKeymap.argtypes = [ctypes.c_void_p, ctypes.c_char * 32]
d = x.XOpenDisplay(os.environ.get("DISPLAY", ":0").encode())
if not d:
    sys.exit("cannot open the X display (set DISPLAY, e.g. :0)")


def held():
    buf = (ctypes.c_char * 32)()
    x.XQueryKeymap(d, buf)
    out = []
    for i in range(32):
        for b in range(8):
            if buf.raw[i] >> b & 1:
                kc = i * 8 + b
                name = x.XKeysymToString(x.XkbKeycodeToKeysym(d, kc, 0, 0))
                out.append(f"{kc}:{name.decode() if name else '?'}")  # X keycode = evdev code + 8
    return out


def focused():
    env = dict(os.environ)
    sigs = sorted(glob.glob(f"/run/user/{os.getuid()}/hypr/*"), key=os.path.getmtime)
    if sigs and "HYPRLAND_INSTANCE_SIGNATURE" not in env:
        env["HYPRLAND_INSTANCE_SIGNATURE"] = os.path.basename(sigs[-1])
    try:
        r = subprocess.run(["hyprctl", "activewindow", "-j"], capture_output=True, text=True, env=env, timeout=3)
        return json.loads(r.stdout).get("class", "?")
    except Exception:
        return "?"


def device_present(name):
    try:
        return name in open("/proc/bus/input/devices").read()
    except OSError:
        return None


args = sys.argv[1:]
if args[:1] == ["--watch"] and len(args) >= 2:
    device = args[args.index("--device") + 1] if "--device" in args else None
    end = time.time() + int(args[1])
    last, beat = None, 0.0
    while time.time() < end:
        state = (focused(), tuple(held()), device_present(device) if device else None)
        if state != last or time.time() - beat >= 30:
            extra = f" device:{'in' if state[2] else 'OUT'}" if device else ""
            print(time.strftime("%H:%M:%S"), state[0], list(state[1]), extra, flush=True)
            last, beat = state, time.time()
        time.sleep(1)
else:
    print("focused:", focused(), "| held now:", held() or "none")
