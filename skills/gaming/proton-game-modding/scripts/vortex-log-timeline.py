#!/usr/bin/env python3
"""Timeline of Vortex installs, failures, fallbacks and deployments from vortex.log.

  vortex-log-timeline.py [--since 2026-01-31T15:52] [--follow SECONDS]
                         [--until-staged NAME ... --staging DIR] [--log PATH]

--since is a prefix of the log's UTC timestamps. --follow polls every 8 s for
that many seconds, printing new events; with --until-staged it stops early once
the staging folder holds a finished folder starting with each NAME (end a NAME
with a space to avoid prefix clashes, e.g. 'redscript ').
"""
import argparse
import re
import time
from pathlib import Path

DEFAULT_LOG = Path.home() / '.config/Vortex/vortex.log'
MOD_ID = re.compile(r'"modId":"([^"]+)"')
DETAIL = re.compile(r'"details":[{]"message":"([^"]{0,160})')
MESSAGE = re.compile(r'"(?:message|errors)":"([^"]{0,160})')
DEPLOYED = re.compile(r'deployment [{]"added":[1-9]')
REQUEUE = re.compile(r'"error":"([^"]{0,80})')


def events(log, since):
    out = []
    with open(log, encoding='utf-8', errors='replace') as f:
        for line in f:
            ts = line[:23]
            if ts < since:
                continue
            t = ts[11:19]
            if 'installing to {' in line:
                m = MOD_ID.search(line)
                out.append(f'{t} INSTALL  ' + (m.group(1)[:80] if m else '?'))
            elif '] install error {' in line or 'extraction reported error' in line:
                m = DETAIL.search(line) or MESSAGE.search(line)
                out.append(f'{t} FAILED   ' + (m.group(1) if m else line[40:200].rstrip()))
            elif 'Reverting to Fallback' in line:
                out.append(f'{t} fallback (the game extension did not recognize the layout)')
            elif DEPLOYED.search(line):
                i = line.index('{')
                out.append(f'{t} deployed ' + line[i:i + 80].rstrip())
            elif 'requeued for retry' in line:
                m = REQUEUE.search(line)
                out.append(f'{t} requeued (' + (m.group(1) if m else '?') + ')')
    return out


def staged(staging, names):
    try:
        done = [d.name for d in Path(staging).iterdir() if d.is_dir() and not d.name.endswith('.installing')]
    except OSError:
        return False
    return all(any(d.startswith(n) for d in done) for n in names)


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('--log', default=str(DEFAULT_LOG))
    ap.add_argument('--since', default='', help='UTC timestamp prefix, e.g. 2026-01-31T15:52')
    ap.add_argument('--follow', type=int, default=0, metavar='SECONDS')
    ap.add_argument('--until-staged', nargs='*', default=[], metavar='NAME')
    ap.add_argument('--staging', help='the game staging folder, for --until-staged')
    args = ap.parse_args()
    deadline = time.time() + args.follow
    shown = None
    while True:
        ev = events(args.log, args.since)
        for e in (ev[-80:] if shown is None else ev[shown:]):
            print(e, flush=True)
        shown = len(ev)
        if time.time() >= deadline:
            break
        if args.until_staged and args.staging and staged(args.staging, args.until_staged):
            break
        time.sleep(8)


if __name__ == '__main__':
    main()
