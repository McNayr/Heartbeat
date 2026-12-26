---
name: bash-scripting
description: Use when writing or fixing bash scripts. Locks, flakes.
version: 1.0.0
author: Hermes Agent
license: MIT
metadata:
  hermes:
    tags: [bash, shell, scripts, pipefail, locks, idempotent, self-test]
    related_skills: [local-system-resources, systematic-debugging]
---

# Bash scripting

Helper scripts on this machine (Heartbeat `scripts/`, project
`scripts/<svc>.sh`, SRV07 checks) are run by launchers, self-tests, and
several agent panes at once. Write them so a caller can trust one output line
and can run them twice, or concurrently, without harm.

## When to Use

- Writing a helper under a repo's `scripts/`: a status or check command, a
  start-if-down launcher step, a self-test section.
- A script or self-test fails intermittently, or only under load.
- Wiring a new step into a launcher such as Heartbeat `scripts/preflight.sh`.
- Any script written along the way for another task: a remote script run
  over `ssh`, a script the operator runs, a one-off migration. Load this
  before writing it, not after it misbehaves.
- A script that ships to other machines (a public kit, someone's Mac): write
  it for bash 3.2 and BSD tools, and test it that way before calling it
  portable (`references/macos-portability.md`).

## Procedure

1. Read the caller first: which flags it passes (`--check`, `--status`),
   whether it runs under `set -e`, and what it greps from the output. Match the
   existing scripts' conventions (output prefixes, runtime dir, usage header).
2. Header comment: purpose, modes, env knobs, where logs go. Use
   `set -uo pipefail` for helpers that report, and handle each failure
   explicitly. Leave out `-e` in a script that runs several checks: every
   check must still print after a FAIL, and the verdict line comes last.
3. Put side effects behind the default mode and give check-only callers a
   read-only mode.
4. Verify (below), then wire it into the launcher and run the launcher's own
   self-test.

## Rules

- `producer | grep -q pat` under `pipefail` is a flake: grep exits at the
  first match, the producer's next write dies of SIGPIPE (141), and the
  pipeline fails. It fails more often under load, and reliably when the match
  comes early in output longer than the 64 KiB pipe buffer (`pg_restore -l`,
  `docker logs`). Capture first:
  `out=$(producer 2>/dev/null); grep -q pat <<<"$out"`, or count, since
  `grep -c` reads all its input: `[ "$(producer | grep -c pat)" != 0 ]`.
  The failure hides well: a `|| die` guard aborts on a match, and a wait
  loop's `producer | grep -q pat && break` never breaks, so the loop just
  runs to its time limit. Audit with `grep -n '| *grep -q' scripts/*.sh`.
- `$?` after a pipeline is the last command's status: `grep pat f | sort;
  echo $?` reports `sort`, not grep. Read `${PIPESTATUS[0]}` right after the
  pipeline, or capture first and test the capture. Record the parsed fact in
  a log or doc, never a probe's raw output.
- A command substitution in the line that reads `$?` runs first and resets
  it: `echo "$(basename "$log") rc=$?"` after a failed test run prints
  basename's 0. Save `rc=$?` alone on the line right after the command, then
  build the message.
- Under `set -e` a failing step ends the script: put any step the caller relies
  on regardless (bringing a service up) before steps that can fail (a
  self-test), and wrap optional sub-steps so they never fail the caller:
  `"$BASE/scripts/x.sh" || printf 'X: WARN x.sh failed\n'`.
- Read-only means read-only: a `--status`/`--check` path starts nothing and
  writes no tracked file, and it is the only mode a self-test calls. Give a
  side-effecting helper an opt-out env var (`<NAME>_AUTOSTART=0`).
- Several panes run the same launch at once. Serialize with an atomic
  `mkdir "$XDG_RUNTIME_DIR/<app>/<name>.lock"`, clear a stale lock with
  `find "$LOCK" -maxdepth 0 -mmin +2`, set `trap 'rmdir "$LOCK"' EXIT` only
  after acquiring, then re-check the condition. Cache once-per-boot results
  under `$XDG_RUNTIME_DIR` (cleared at boot), writing `<file>.tmp` then `mv`.
- Liveness: a health endpoint, the unit state, or a pid file plus start time.
  For a run the agent started in the background with the terminal tool, ask
  its process handle (`process_manage` poll) or read what the run leaves (its
  output file's last line, the ref it moves). Never `pgrep -f` or
  `ps ax | grep`, which also match the agent's wrapper shell
  (`local-system-resources`, "Find what actually runs"). A check that nothing
  is left running, if it must match command lines, brackets one letter of the
  pattern (`pgrep -fa '[G]radleDaemon'`, `ps ax | grep '[l]and\.sh'`). The tool's `bash -c` wrapper carries
  the pattern in its own command line, and the bracketed form no longer
  matches that line. Keep the bare word out of the rest of that command too:
  an `echo "GradleDaemon:"` label in the same call makes the wrapper match
  again. So does a path argument naming what you count, such as a
  `git -C <dir>` beside a check for processes that read `<dir>`. Count only processes of the expected binary (`/proc/<pid>/comm`, or `pgrep -c -x <name>`): a `timeout`, `nice` or `env` wrapper carries its child's command line, so a command-line count reads each wrapped engine twice.
- A long-running process a script starts runs as a transient user unit, not
  `&`/`nohup`: `local-system-resources` `references/background-services.md`.
  Where there is no systemd (macOS), branch on `uname -s` and run it as its
  own process group with a pid file (`references/macos-portability.md`).
- Output one line per result with a stable prefix (`OK`/`WARN`/`FAIL`/`INFO`,
  or `<Thing>: up|started|down|WARN ...`) so a caller or a model can quote it
  without reading more. Never print secrets: report keys as set/unset, and
  redact JSON or env files you show
  (`sed -E 's/("(token|key|secret)[^"]*": *")[^"]*/\1<redacted>/Ig'`).
- Run a multi-step script on another host as a file:
  `ssh HOST 'bash -s' -- ARGS < script.sh` (Python: `ssh HOST 'python3 -' < x.py`).
  It stays a file you can `bash -n` and shellcheck, needs no nested quoting,
  and its heredocs never sit on the local command line, where approval
  detection scans them. Hand a secret to a remote or container command on
  stdin (`docker exec -i C tool --password-file /dev/stdin`, fed by
  `subprocess.run(..., input=secret)` or a redirect from a mode-600 file),
  never as an argument: every user on that host can read argv through `ps`
  and `/proc/<pid>/cmdline`.
- A script that reads a secret into a variable runs `set +x` right before
  that read, after every `source`. A `set +x` at the top is undone by a
  sourced local env file that turns on `set -x` for debugging, and the trace
  then prints the expanded assignment (an exported `SHELLOPTS=xtrace` or
  `bash -x` does the same). Prove it with a case whose fake local env file
  runs `set -x`, and count the secret in the output with
  `grep -c -F -f <secret file>`; never judge by eye, since tool output may
  mask it.
- A file other scripts `source` (an env file) must leave its caller alone: no
  `set`/`shopt` in it, and end each command substitution with `|| true`.
  `X="${X:-$(cmd | awk ...)}"` returns the substitution's status, so a
  failing `cmd` silently ends a `set -euo pipefail` caller.
- `grep -c` exits 1 when it counts 0, though it prints `0`. So
  `n=$(ps -eo comm --no-headers | grep -c -x godot)` ends a `set -euo pipefail`
  caller exactly when nothing runs, with no message: write
  `n=$(... | grep -c pat || true)`. Seen: a snapshot script sourced an
  engine-count helper and died right after writing its marker file whenever
  0 engines ran, so its import never ran (nebula-idle
  `task-22.8c-evidence/`: `grep-c-repro-run1.txt` shows rc=1 and nothing
  past the count; `snapshots-run1.txt` shows five snapshots with no import
  log; `sets/play_sets-5389571-run1.out` shows their lines blank after the
  colon; the fix and its note are in `scripts/engine_wait.sh` and
  `scripts/make_snap.sh`).
- A local override file that an env file sources must let the caller's
  environment win: write `X="${X:-value}"` there, and make the header state
  the real order. A plain `X=value` silently beats a one-off `X=other cmd`
  run, and a header that claims otherwise sends that run to the wrong target.
- Resolve a script's own directory with
  `REPO="$(CDPATH= cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"`.
  With `CDPATH` set, a relative `cd` searches it and prints the directory it
  chose, so the capture can be another tree, or two lines. A launcher meant
  to be symlinked into PATH (`~/.local/bin/<cmd>`) resolves the link first,
  or `dirname` points at `~/.local/bin`: `readlink -f "${BASH_SOURCE[0]}"`
  (GNU, and macOS 12.3+).
- Autodetect a device, port or instance only when exactly one candidate
  exists:
  `adb devices | awk 'NR>1 && $2=="device" {n++; s=$1} END {if (n==1) print s}'`.
  With two, leave it empty and print WAIT: the first of several is an
  arbitrary pick that later commands then act on.
- Prepend to PATH in a sourced file with a starts-with guard:
  `case "$PATH" in "$DIR:"*) ;; *) PATH="$DIR:$PATH" ;; esac`. Re-sourcing
  then never stacks it, and it still wins over a system binary when the
  caller already has `$DIR` later in PATH (a contains-check would skip it).
- Guard an empty pattern before `grep -F "$X"` or `git grep -F "$X"`: an
  empty pattern matches every line, so a must-find-nothing check fails on
  every file and a must-find check passes vacuously. Test `[ -n "$X" ]`
  first and print WAIT or SKIP when the value is empty.
- A scan that reads grep's match lines goes blind on some input: `hits=$(grep -n pat f)`, `grep -o`, or an allow-list filter such as `unknown=$(grep -vxF "$KNOWN" <<<"$stderr")`.
  - The trigger is a NUL byte or, in a UTF-8 locale, bytes that are not valid UTF-8.
  - GNU grep then suppresses those lines and prints only `binary file matches` (on stderr since 3.5). It still exits 0.
  - So a must-find-nothing check passes, and an allow-list filter reports only the known lines. For example, `printf 'ok\n\xffbad\n' | grep -vxF ok` prints nothing and returns 0.
  - Add `-a` (or run under `LC_ALL=C`), or decide on grep's exit status, which still reports the match.
- `find -size -1M` rounds each file's size up to whole units before it
  compares, so it matches only empty files (`-1k` likewise). Give byte limits
  with the `c` suffix:
  `find SRC -maxdepth 1 -type f -size -1000000c -exec cp -a {} DST/ \;`.
  Print the count you copied (`ls DST | wc -l`), because a filter that
  matched nothing still exits 0.
- Match a key in `key = value` text with a left boundary:
  `(^|[^[:alnum:]_])key *=`. Without one, the pattern also fires on every key
  that ends in that word (`damage_type` for `type`), so the scan fails
  legitimate files.
- A wrapper around a test runner must not take its verdict from the runner's
  exit code alone. Probe the runner's rc-0 failures first: a mistyped test
  path, an empty suite, an unprepared project, one file that fails to load
  beside passing ones, an error outside any test, and a part the runner
  skipped with its own error line while running the rest (GUT logs
  `[GUT ERROR]` for a missing file in a comma list or a missing config dir).
  Then fail on each: capture the output to a file, grep every error marker
  (the runner's own included), require its summary to show at least one test
  ran, and reject list separators in an argument meant to be one path. GUT
  9.7.1 exits 0 in all of these; Godot specifics are in `godot-headless-ci`.
- A test case that checks only that nothing changed (HEAD, a file, a
  process count) also passes when the command under test never ran: a
  harness typo, a wrong path, or `env "$@" cmd`, which runs an option such as
  `--startup` as the command and fails before `cmd` starts. Pair each
  nothing-changed check with a positive check on the same run (the line it
  must print, its exit code), and have the harness's run helper split
  `VAR=value` words from options itself.
- A script that builds and then checks an artifact a later step uses must
  publish it only by a rename: write it under a temporary name in the same
  directory, `mv` it (and any sidecar, such as an APK's `.idsig`; sidecar
  first) into place only after every check passed, rename a failure to
  `<name>.rejected`, and clear the temporary name at the start. A run killed
  part-way (Ctrl-C, an agent's tool timeout) then never leaves an unchecked
  file where the next step looks; a trap alone misses SIGKILL, and moving a
  failure aside after the checks misses a run that dies mid-check. Keep the
  real extension in the temporary name (`r1-dev-unchecked.apk`, not
  `r1-dev.apk.tmp`): exporters check it (Godot's Android export requires
  `*.apk`). When a later script publishes files it derives from this one's
  output (a check that turns an exported bundle into an APK set and a
  universal APK), clear those derived files at this script's start too: a
  new or failed run otherwise leaves the previous input's checked artifact
  at its final path, out of step with the new input.
  Publishing a directory follows the same rule, with three traps:
  - `rename(2)`, and Python's `Path.rename`, silently replaces an empty
    directory at the target, and fails on a non-empty one (ENOTEMPTY) or a
    file (ENOTDIR). So refuse an existing target before you build. The check
    and the rename are now two steps where `mkdir` was one, so also map the
    rename's error to your "already exists" message.
  - In shell, use `mv -T tmp target`: plain `mv` moves `tmp` inside an
    existing directory.
  - `mktemp -d` and `tempfile.mkdtemp` create mode 0700, and the published
    directory keeps it. `chmod` it first if other users read it.
- Time-limit a child that starts children of its own (Godot running Gradle)
  with plain `timeout -k 10 LIMIT cmd`, not `--foreground`. Plain mode gives
  it a process group of its own and sends the limit's TERM to that whole
  group; `--foreground` signals the direct child only, so its children run
  on and can write output after the script has failed. That group is outside
  the script's own, so Ctrl-C or a tool timeout no longer reaches it. Run it
  as `timeout ... & pid=$!; wait "$pid" 2>/dev/null` (bash defers a trap
  while a foreground child runs, but `wait` returns at once). Then
  `trap 'stop INT' INT` (likewise TERM and HUP), where `stop` does
  `p=$(jobs -p); [ -z "$p" ] || { kill -TERM $p; wait $p; }; trap - "$1";
  kill -"$1" $$`, so the caller still sees the script die of its signal.
  Signal `$(jobs -p)`, not a stored `$pid`: a signal that lands between `&`
  and `pid=$!` finds the variable empty and leaves the child running. A test
  can hold that window open: run the script with `BASH_ENV` pointing at a
  file holding `set -T` and
  `trap '[[ $BASH_COMMAND == *"=\$!" ]] && { : > "$MARK"; sleep 2; }' DEBUG`,
  then send the signal once `$MARK` exists. The `2>/dev/null` on
  `wait` hides bash's own `Killed` notice, which it prints to stderr when the
  grace KILL ends the job. Exit codes: 124 means the limit hit; 137 means the
  child ignored TERM and got the KILL (or something else SIGKILLed it).
- Take a value that follows a fixed phrase from the end of the match, never by
  counting words: `grep -o 'check end [0-9:]*' log | awk '{print $NF}'`, or
  `${m##* }` on a captured match. `cut -d' ' -f<N>` with a miscounted N, or
  after the phrase gains a word, prints an empty field and exits 0. Guard any
  value that feeds a write: `[ -n "$v" ] || exit 1`.
- Write numeric gates to fail closed:
  `if ! [ "$n" -gt 0 ] 2>/dev/null; then fail; fi`. `[ "$n" -eq 0 ]`
  errors (status 2) on an empty or non-numeric value, the `if` takes the
  other branch, and a count that failed to parse reads as success.
- Check a numeric env knob with a regex before any arithmetic, and fall
  back to its default: `POLLS=${APP_POLLS:-60}; [[ $POLLS =~ ^[1-9][0-9]*$ ]] || POLLS=60`
  (a sleep interval: `^[0-9]+([.][0-9]+)?$`). Bash arithmetic (`(( ))`,
  `$(( ))`, `[[ $a -lt $b ]]`) evaluates a variable's text as an expression:
  under `set -u` a word such as `abc` aborts the script as an unbound
  variable, and a value like `a[$(cmd)]` runs `cmd`. A junk `sleep` interval
  fails at once, so a poll loop spins. A script that must always exit 0 (a
  watcher, a cosmetic hook) otherwise dies on a typo in its unit's
  environment. Test junk values (`abc`, `0`, `-1`, empty) and expect rc 0.
- Never edit a script file while bash is running it. Bash reads a script as it goes, and parses a whole loop before running it. So a running job finishes that loop from the old text, then resumes reading at its old byte offset in the new file and runs whatever fragment sits there. Write the new version under a new name and `mv` it into place (the running bash keeps the old inode), or wait until the run ends.
- Time steps with `s=$EPOCHREALTIME; ...;
  awk -v s="$s" -v e="$EPOCHREALTIME" 'BEGIN{printf "%.1f", e-s}'`.
  `$EPOCHREALTIME` is bash 5: under macOS's bash 3.2 it is unset, so `set -u`
  aborts; a script that must run there times with `date +%s`.

## Verify

- `bash -n <script>`; `shellcheck -S warning <script>` when installed.
- Run the failure path (expect its WARN/FAIL line), the read-only mode, and a
  late-write case for every `| grep -q` you keep:
  `bash -c 'set -o pipefail; { echo hit; sleep 0.2; echo more; } | grep -q hit; echo $?'`
  prints 141.
- A sourced file leaves options alone: snapshot `{ set +o; shopt -p; } >file`
  in the caller's own shell before and after sourcing, for a default and a
  `set -euo pipefail` caller. A `$(set +o)` snapshot runs in a subshell that
  drops errexit, so it misses a `set -e`.
- Prove every check of a toolchain or env checker can FAIL: run a scratch
  copy under a fake `HOME` and with fake tool scripts first on `PATH`. The
  missing-env-file RED proves only the gate. Give each command its own
  `env -i HOME=<scratch> PATH=<dirs> bash -c '...'`. Never `export HOME=` in
  the agent's terminal: it keeps its environment between calls, so later
  commands (scanners, installers) silently run against the scratch home.
- Concurrency in one terminal call (the agent terminal refuses `&` in
  foreground commands):
  `printf '1\n2\n' | xargs -P2 -I{} sh -c '<script> > "$TMPDIR/run{}.out" 2>&1'`.
- Kill-test a publish-by-rename script: start it in its own session
  (`subprocess.Popen(..., start_new_session=True)`), let a fake slow check
  (an env knob in a stand-in tool on `PATH`) write a mark file and sleep, then
  `os.killpg` the group with SIGTERM and with SIGINT, as a timeout or Ctrl-C
  does. Assert that the final name is absent, then that the next normal run
  ends green with nothing temporary left. When the script time-limits a
  child, also kill while the child runs. Have the fake child write its pid,
  and make one fake child ignore TERM (`trap '' TERM`) and one start a
  background grandchild that writes late. Then assert that the pid is gone,
  that nothing appears a few seconds later, and that stderr is empty.
- Re-run the caller's self-test several times. Treat an intermittent failure
  under load as the pipefail case above until proven otherwise.
