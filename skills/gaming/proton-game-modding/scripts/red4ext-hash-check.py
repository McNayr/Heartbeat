#!/usr/bin/env python3
"""Which RED4ext plugins still ask for game addresses the installed patch no longer has?

After a Cyberpunk 2077 patch, a plugin built against the old RED4ext.SDK can stop
the game with "Failed to find the address for the hash (N) provided by the plugin".
RED4ext resolves those hashes from bin/x64/cyberpunk2077_addresses.json, so this
scan collects the 32-bit values each plugin passes as `mov ecx, imm32` right
before a call, keeps the call target whose arguments are mostly known hashes (the
SDK's resolver), and lists its arguments the address file lacks.

Read it as a hint, not a verdict:
- 0 stale = built for the installed patch (psiberx's 2.51 releases scanned 0).
- "shared" stale hashes, the same in 3+ plugins, mark an old SDK build; such
  plugins may still load and fail later, when that code first runs.
- It misses hashes passed another way: Mod Settings 0.2.38 stopped the game on a
  hash it loads into r8d, which this scan does not see. No output for a plugin
  (no pattern) proves nothing either; Rust plugins use other call shapes.
Read-only. Usage: red4ext-hash-check.py [GAME_DIR]
"""
import collections
import glob
import json
import os
import re
import sys

GAME = sys.argv[1] if len(sys.argv) > 1 else \
    "/path/to/SteamLibrary/steamapps/common/Cyberpunk 2077"
SKIP = {"EOSSDK-Win64-Shipping.dll", "xaudio2_9redist.dll"}   # bundled third-party DLLs
CALL = re.compile(rb"\xB9(.{4})(?:\xE8(.{4})|\xE9(.{4})|\xFF\x15(.{4}))", re.S)


def known_hashes(game):
    with open(os.path.join(game, "bin/x64/cyberpunk2077_addresses.json")) as fh:
        data = json.load(fh)
    return {int(e["hash"], 0) if str(e["hash"]).startswith("0x") else int(e["hash"])
            for e in data["Addresses"]}


def stale(path, hashes):
    """(known, stale list) for the resolver-like call target, or None without one."""
    data = open(path, "rb").read()
    groups = collections.defaultdict(set)
    for m in CALL.finditer(data):
        imm = int.from_bytes(m.group(1), "little")
        if imm < 0x01000000:
            continue
        rel = next(g for g in m.groups()[1:] if g is not None)
        groups[(m.lastindex, m.end() + int.from_bytes(rel, "little", signed=True))].add(imm)
    best = max(groups.values(), key=lambda vals: sum(v in hashes for v in vals), default=None)
    if not best or sum(v in hashes for v in best) < 2:
        return None
    return sum(v in hashes for v in best), sorted(v for v in best if v not in hashes)


def main():
    hashes = known_hashes(GAME)
    print(f"{len(hashes)} address hashes in the installed game")
    results = {}
    for dll in sorted(glob.glob(os.path.join(GAME, "red4ext/plugins/*/*.dll"))):
        if os.path.basename(dll) not in SKIP:
            results[os.path.basename(dll)] = stale(dll, hashes)
    counts = collections.Counter(v for r in results.values() if r for v in r[1])
    shared = {v for v, c in counts.items() if c >= 3}
    for name, r in results.items():
        if r is None:
            print(f"{name:34} no resolver pattern found (proves nothing)")
            continue
        known, miss = r
        own = [v for v in miss if v not in shared]
        verdict = "current" if not miss else "OLD SDK BUILD"
        print(f"{name:34} {verdict:13} known {known:3}  stale {len(miss):2} (plugin-specific {len(own)})")


if __name__ == "__main__":
    main()
