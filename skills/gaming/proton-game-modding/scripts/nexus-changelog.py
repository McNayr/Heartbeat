#!/usr/bin/env python3
"""Read-only: Nexus changelogs for the files newer than an installed version.

Uses Nexus Mods' public v2 GraphQL API: no API key, and no Cloudflare page
(the website shows automated browsers one).

Usage: nexus-changelog.py [--game-id 3333] MODID:INSTALLED [MODID:INSTALLED ...]
Cyberpunk 2077 is game id 3333. Take MODID and INSTALLED from vortex_check_updates
(nexusModId and version), not from staging folder names.
"""
import json
import re
import sys
import time
import urllib.request

API = "https://api.nexusmods.com/v2/graphql"
FIELDS = "version date name category description changelogText"


def ver(v):
    return tuple(int(x) for x in re.findall(r"\d+", v or "0")[:4])


def query(q):
    req = urllib.request.Request(API, data=json.dumps({"query": q}).encode(),
                                 headers={"Content-Type": "application/json",
                                          "User-Agent": "hermes-nexus-changelog"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.load(resp)


def main(argv):
    game = "3333"
    if "--game-id" in argv:
        i = argv.index("--game-id")
        game = argv[i + 1]
        del argv[i:i + 2]
    if not argv:
        print(__doc__)
        return 2
    for arg in argv:
        mid, _, have = arg.partition(":")
        r = query('{ modFiles(modId: "%s", gameId: "%s") { %s } }' % (mid, game, FIELDS))
        if r.get("errors"):
            print("== Nexus %s: %s" % (mid, json.dumps(r["errors"])[:300]))
            continue
        files = r["data"]["modFiles"] or []
        newer = sorted((f for f in files if ver(f.get("version")) > ver(have)), key=lambda f: f["date"])
        print("== Nexus %s: installed %s, %d newer file(s)" % (mid, have or "?", len(newer)))
        for f in newer:
            print("  %s  %s  %s  [%s]" % (f["version"], time.strftime("%Y-%m-%d %H:%M", time.localtime(f["date"])),
                                         (f.get("name") or "")[:60], f.get("category") or ""))
            desc = re.sub(r"<br\s*/?>", " ", f.get("description") or "").strip()
            if desc:
                print("     desc: " + desc[:240])
            for line in (f.get("changelogText") or [])[:15]:
                print("     - " + line.replace("\n", " ")[:220])
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
