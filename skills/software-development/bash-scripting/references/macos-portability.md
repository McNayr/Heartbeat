# Shell scripts that must run on macOS

macOS ships bash 3.2.57 and BSD tools, and Homebrew leaves `/bin/bash` alone.
`#!/usr/bin/env bash` finds a newer bash only when the user installed one and
put it first on PATH, so write for 3.2.

## Substitutions

- `mapfile -t A < <(cmd)` -> `while IFS= read -r l; do A+=("$l"); done < <(cmd)`.
- An empty array under `set -u` (bash < 4.4 calls it unbound) -> `${A[@]+"${A[@]}"}`.
- bash 4/5 only: `declare -A`, `${v,,}`, `&>>`, `|&`, `$EPOCHREALTIME` (unset
  in 3.2, so `set -u` aborts).
- `find ... -printf '%f\n'` -> `find ... | sed 's|.*/||'`.
- `date -d @T` / `date -d STR` -> try the GNU form first, then BSD
  `date -r T` / `date -j -f FMT STR +%s`.
- `sha256sum` -> a helper that falls back to `shasum -a 256`.
- `stty -F DEV` -> BSD `stty -f DEV`.
- `/proc/self/fd/0`, `/proc/<pid>` -> `tty`, `ps -o ... -p PID`; Python helpers
  that read `/proc` return "unknown" off Linux instead of failing.
- `diff -r -x PAT` -> compare `find` file lists, then `cmp` each file
  (BusyBox `diff` has no `-x`).
- `sed -i` -> BSD needs `sed -i ''`; write a temp file and `mv` instead.
- `readlink -f` -> GNU and macOS 12.3+ only.
- `systemd-run`, `journalctl`, `setsid`, `ss`, `xdg-open` -> branch on
  `uname -s` (macOS opens a URL with `open`).

Audit a tree first:
`grep -nE 'mapfile|readarray|-printf|date -d|sha256sum|stty -F|/proc/|EPOCHREALTIME|declare -A' scripts/*.sh`.

## Background services without systemd

- Start: `set -m; nohup cmd >>"$LOG" 2>&1 </dev/null & echo "$!" >"$PIDFILE"; set +m`.
  Job control gives the job its own process group, so it outlives the script
  and a Ctrl-C in the user's terminal does not reach it.
- Stop the whole group: `kill -- "-$(cat "$PIDFILE")" || kill "$(cat "$PIDFILE")"`,
  then remove the pid file.
- Before starting: the health check answers -> report up. The health check
  fails but `kill -0 "$(cat "$PIDFILE")"` succeeds -> it runs but is
  unreachable from here (an agent sandbox can block localhost); say so
  instead of starting a second copy.
- Pid files go under `~/Library/Caches/<app>`, logs under
  `~/Library/Logs/<app>`. Starting at login needs a launchd agent; add one
  only when asked.
- Test the branch on Linux through an override that defaults to `uname -s`
  (`<APP>_OS=Darwin`), with scratch runtime and log dirs and an unused port:
  start, status, stop, then confirm nothing listens (`ss -ltn | grep -c ':PORT '`).

## Test before a Mac is available

1. macOS's bash in a container, on a writable copy:
   `docker run --rm -v "$KIT:/kit:ro" bash:3.2 bash -c 'apk add -q git python3 ripgrep curl >/dev/null 2>&1; cp -a /kit /w; cd /w; ...'`.
   - Copy first: on the read-only mount `python3 -m py_compile` cannot write
     `__pycache__`, and a self-test reports that as a syntax error.
   - The image's userland is BusyBox, not BSD (its `date` has no `-j`): a
     BSD-only flag failing there says nothing about macOS. The stand-ins in
     step 2 cover BSD flags.
   - Run harness pipelines under `bash -c`: the image's `sh` has no
     `PIPESTATUS`.
   - `git status` on the copy fails with "dubious ownership" (uid mismatch),
     a container artifact.
2. BSD-tool stand-ins: a PATH dir holding `/usr/bin` minus GNU `date`,
   `find`, `stty` and `sha*sum`, plus shims that refuse the GNU-only flags
   (`date -d`, `find -printf`) and a `shasum`. Run the scripts with that dir
   first on PATH.
3. Python: run the test suites on the oldest version you will claim
   (`uv run --python 3.11 --with pytest python -m pytest ...`) and write that
   floor into the setup doc.
4. In the handoff, name what is still unverified on real hardware.
