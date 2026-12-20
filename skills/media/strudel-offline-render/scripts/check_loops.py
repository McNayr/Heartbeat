#!/usr/bin/env python3
"""Check rendered game-loop WAVs: exact length, format, peak, and a click-free seam.

Usage: /usr/bin/python3 check_loops.py --bpm 108 [--beats 64] [--rate 44100] [--channels 2] FILE.wav ...
Prints one OK, FAIL or SKIP line per file and exits 1 if any file fails.
Needs numpy (the system python3 has it). Reads 16-bit PCM WAV only; make a 16-bit copy of anything else.
"""
import argparse
import math
import sys
import wave
from fractions import Fraction

import numpy as np


def check(path, frames_expected, rate, channels, edge_ms):
    with wave.open(path) as w:
        n, ch, width, sr = w.getnframes(), w.getnchannels(), w.getsampwidth(), w.getframerate()
        if width != 2:
            return "SKIP", f"{8 * width}-bit; check a 16-bit copy (ffmpeg -i in -c:a pcm_s16le out.wav)"
        x = np.frombuffer(w.readframes(n), dtype="<i2").reshape(-1, ch).astype(np.int32)
    if len(x) < 4:
        return "FAIL", f"{len(x)} frames: too short to check"
    problems = []
    if sr != rate:
        problems.append(f"rate {sr}, expected {rate}")
    if ch != channels:
        problems.append(f"{ch} channels, expected {channels}")
    if len(x) != frames_expected:
        problems.append(f"{len(x)} frames, expected {frames_expected}")
    # A seamless loop's last-to-first step is no bigger than the steps just inside either end.
    edge = max(2, min(len(x) // 2, int(sr * edge_ms / 1000)))
    wrap = int(np.abs(x[0] - x[-1]).max())
    inner = int(max(np.abs(np.diff(x[:edge], axis=0)).max(), np.abs(np.diff(x[-edge:], axis=0)).max()))
    if wrap > max(inner, 2):  # 2 LSB of slack for near-silent edges
        problems.append(f"seam step {wrap} > largest edge step {inner}: a click at the loop point")
    peak = int(np.abs(x).max())
    if peak >= 32767:
        problems.append("full-scale samples (clipping)")
    peak_db = 20 * math.log10(peak / 32768) if peak else float("-inf")
    detail = f"{len(x)} frames, {sr} Hz, {ch} ch, peak {peak_db:.2f} dBFS, seam step {wrap} (edge max {inner})"
    if problems:
        return "FAIL", detail + " | " + "; ".join(problems)
    return "OK", detail


def main():
    ap = argparse.ArgumentParser(description="Check rendered game-loop WAVs.")
    ap.add_argument("files", nargs="+")
    ap.add_argument("--bpm", type=Fraction, required=True)
    ap.add_argument("--beats", type=int, default=64)
    ap.add_argument("--rate", type=int, default=44100)
    ap.add_argument("--channels", type=int, default=2)
    ap.add_argument("--edge-ms", type=float, default=20.0)
    a = ap.parse_args()
    exact = Fraction(a.beats * 60) / a.bpm * a.rate
    if exact.denominator != 1:
        print(f"FAIL {a.beats} beats at {a.bpm} BPM is {float(exact):.3f} frames at {a.rate} Hz, not a whole number")
        return 1
    frames = int(exact)
    if frames % 128:
        print(f"WARN {frames} frames is not a whole number of 128-frame render quanta (SKILL.md, tempo rule)")
    failed = False
    for path in a.files:
        status, detail = check(path, frames, a.rate, a.channels, a.edge_ms)
        failed = failed or status == "FAIL"
        print(f"{status} {path}: {detail}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
