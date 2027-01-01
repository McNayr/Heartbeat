# program-status — OSC 7501 Program Status for Hermes sessions

A Hermes plugin that reports a session's turn state to its terminal with the
Program Status Protocol (OSC 7501, rev 0.4): `working` when a turn starts,
`done` / `error` / `idle` when it ends, `blocked` (`permission` / `question` /
`auth`) while a person must answer. herdr-core (`hc get <t>` → `status`,
`hc wait`), Ghostty, Fut and Otty read it;
other terminals ignore the sequence.

Hermes 0.23 runs every turn in the profile's gateway, so the plugin resolves the
client's pty from the session (client env `PROGRAM_STATUS_TTY`, the CLI's
`terminal-sessions/` breadcrumb, or `HC_TERMINAL_ID` → `hc get`) and writes the
report there, non-blocking, one write per state change. Stdlib only.

```sh
# tests (repo root)
python3 -m unittest discover -s integrations/hermes/plugins/program-status/tests -v
bash integrations/hermes/plugins/program-status/tests/test_install.sh
# install into a profile, then enable it in that profile's config.yaml
integrations/hermes/install_program_status_plugin.sh --profile worker-a
integrations/hermes/install_program_status_plugin.sh --check --profile worker-a
```

Config the installer prints (never applied by it):

```yaml
plugins:
  enabled: [program-status]
terminal:
  client_env_passthrough: [PROGRAM_STATUS_TTY, HC_TERMINAL_ID]
```

Background subagents (`delegate_task`): a turn that ends while its subagents run stays `working` ("N subagents running in the background") until the last `subagent_stop`, then reports `done` with the turn's reply.

Behaviour, evidence and caveats: `integrations/herdr/HERMES_IN_HERDR.md` §1.
