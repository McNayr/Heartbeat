#!/usr/bin/env python3
"""List Android SDK archives from Google's repository XML.

Usage: list_sdk_archives.py [PREFIX ...]
  PREFIX filters package paths, for example 'build-tools;35' or
  'platforms;android-34'. Default: every build-tools and platforms package.

Prints one row per full (non-patch) archive for linux or any host:
  path | channel | host[/arch] | archive | bytes | sha1
Download from https://dl.google.com/android/repository/<archive> and check
with `sha1sum -c`. channel-0 is stable; skip rc and preview revisions when
pinning a build. Known pin to sanity-check the output: build-tools;35.0.0 is
build-tools_r35_linux.zip, 61958799 bytes,
sha1 2cfaa0bbb2336e9ec18ed3ecea84fa2e2af607bc.
"""
import sys
import urllib.request
import xml.etree.ElementTree as ET

URL = "https://dl.google.com/android/repository/repository2-3.xml"


def _local(tag: str) -> str:
    return tag.split("}")[-1]


def rows(data: bytes, prefixes: tuple):
    root = ET.fromstring(data)
    for pkg in root.iter():
        if _local(pkg.tag) != "remotePackage":
            continue
        path = pkg.get("path", "")
        if not path.startswith(prefixes):
            continue
        channel = ""
        for child in pkg:
            if _local(child.tag) == "channelRef":
                channel = child.get("ref", "")
        for arch in pkg.iter():
            if _local(arch.tag) != "archive":
                continue
            host = cpu = ""
            complete = None
            for child in arch:
                name = _local(child.tag)
                if name == "host-os":
                    host = (child.text or "").strip()
                elif name == "host-arch":
                    cpu = (child.text or "").strip()
                elif name == "complete":
                    complete = child
            # <patches> hold delta zips; only <complete> is a full archive.
            if complete is None or host not in ("", "linux"):
                continue
            vals = {_local(el.tag): (el.text or "").strip() for el in complete}
            if vals.get("url"):
                where = "/".join(x for x in (host or "any", cpu) if x)
                yield (path, channel, where, vals["url"],
                       vals.get("size", ""), vals.get("checksum", ""))


def main(argv) -> int:
    prefixes = tuple(argv) or ("build-tools;", "platforms;")
    with urllib.request.urlopen(URL, timeout=60) as resp:
        data = resp.read()
    for row in rows(data, prefixes):
        print(" | ".join(row))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
