# hermes-bag

Command-line helpers that make Heartbeat fast and crash-safe under Hermes, or
any agent with a terminal:

- **One startup read** instead of rereading every Heartbeat file: `prime`
  prints your active projects, each lane's next step and the operating mode,
  in at most 6 KB.
- **Lane checkpoints** that survive a crash, a context reset or a new
  session: `checkpoint` saves the task, the next step and the files to open
  first, and `prime --lane` reads them back.
- **Usage and log checks** that set the operating mode (normal, caution,
  conserve) and how many helper agents a session may start: `status`,
  `usage`, `logs`.

Python 3 standard library only, so there is nothing to install. Go into the folder first, then run only the command you need:

- `cd "$HEARTBEAT_HOME/hermes-bag"` moves into this folder.
- `python3 -m hermes_bag.cli prime` reads every active project (the "Open Heartbeat" read).
- `python3 -m hermes_bag.cli prime --project <slug> --lane <slug>` resumes one lane.
- `python3 -m hermes_bag.cli status --format markdown` shows the mode, agent caps and log risk.
- `python3 -m hermes_bag.cli checkpoint --json <payload.json> --target . --lane <slug>` saves a checkpoint.
- `python3 -m hermes_bag.cli --help` lists every command.

```bash
cd "$HEARTBEAT_HOME/hermes-bag"
python3 -m hermes_bag.cli prime
python3 -m hermes_bag.cli prime --project <slug> --lane <slug>
python3 -m hermes_bag.cli status --format markdown
python3 -m hermes_bag.cli checkpoint --json <payload.json> --target . --lane <slug>
python3 -m hermes_bag.cli --help
```

- The checkpoint payload is a JSON object with `active_task`, `next_step`,
  `completed`, `modified_files`, `verification`, `blockers` and `next_files`.
- It reads Heartbeat from the folder above this one; set `HEARTBEAT_HOME` to
  use another.
- It writes only here, to `checkpoints/` and `docs/FAILURES.md`. Git ignores
  both, so your clone stays clean.
- Claude usage comes from `hermes usage --provider anthropic`, so hermes-bag
  never touches a login token. Codex usage comes from Codex's own session
  logs under `~/.codex`, when there are any.
- Tests: `uv run --no-project --with pytest -- python -m pytest -q`, or
  `python3 -m pytest -q` where pytest is installed.
