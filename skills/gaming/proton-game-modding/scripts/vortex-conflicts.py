#!/usr/bin/env python3
"""Read-only: files that 2+ staged Vortex mods provide, and whose copy is deployed.

Usage: vortex-conflicts.py [GAME_DIR STAGING_DIR]   (default: Cyberpunk 2077 in Steam's default library)

Also lists staged mods with no deployed file: disabled mods, collection entries,
and mods whose files all lose to another mod (Vortex's "redundant mods"). A
duplicate entry of the same mod that deploys nothing still gets update offers:
remove it (user's yes) instead of updating it.
"""
import collections
import json
import os
import sys

GAME = os.path.expanduser("~/.local/share/Steam/steamapps/common/Cyberpunk 2077")
STAGING = os.path.expanduser("~/Vortex/cyberpunk2077")


def main(argv):
    game, staging = (argv[0], argv[1]) if len(argv) >= 2 else (GAME, STAGING)
    with open(os.path.join(game, "vortex.deployment.json"), encoding="utf-8") as fh:
        dep = json.load(fh)
    files = dep["files"] if isinstance(dep, dict) else dep
    winner = {f["relPath"].replace("\\", "/").lower(): f["source"] for f in files}
    deployed = collections.Counter(winner.values())
    owners = collections.defaultdict(list)
    mods = [m for m in sorted(os.listdir(staging))
            if os.path.isdir(os.path.join(staging, m)) and not m.endswith(".installing")]
    for mod in mods:
        root = os.path.join(staging, mod)
        for dp, _, names in os.walk(root):
            for n in names:
                if n.startswith("__folder_managed_by_vortex"):
                    continue
                rel = os.path.relpath(os.path.join(dp, n), root).replace("\\", "/").lower()
                owners[rel].append(mod)
    print("staged mod folders: %d; mods with deployed files: %d" % (len(mods), len(deployed)))
    for m in mods:
        if m not in deployed:
            print("  no deployed files: " + m)
    pairs = collections.defaultdict(list)
    for rel, ms in owners.items():
        if len(ms) > 1:
            pairs[tuple(ms)].append(rel)
    if not pairs:
        print("no file is provided by more than one staged mod")
    for ms, rels in sorted(pairs.items(), key=lambda x: -len(x[1])):
        wins = collections.Counter(winner.get(r, "-") for r in rels)
        print("%d shared: %s" % (len(rels), " | ".join(m[:44] for m in ms)))
        print("   deployed from: " + ", ".join("%s x%d" % (w[:44], c) for w, c in wins.items()))
        for r in sorted(rels)[:5]:
            print("     " + r)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
