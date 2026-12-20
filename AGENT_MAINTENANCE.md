# Agent Maintenance

Last updated: 2026-11-01

Keeps the specialist-agent layer current and honest: upstream catalog status,
per-runtime compatibility, and the runtime smoke test. Strategy lives in
[AGENT_STRATEGY.md](./AGENT_STRATEGY.md); runtime mechanics in
[RUNTIMES.md](./RUNTIMES.md).

## Current Catalog Snapshot

Measured 2026-11-01 from `~/.codex/agents`:

- `175` TOML files; upstream source
  https://github.com/VoltAgent/awesome-codex-subagents, last compared at commit
  `16f880a2a0486f880da75d2baffcd68af4cc4811` (2026-10-28): `0` missing,
  `0` local-only, `0` changed.
- Model pins: `137` `gpt-5.6-sol`, `28` `gpt-5.6-terra`, `10` `gpt-5.6-luna`,
  `0` `gpt-5.3-codex-spark`.
- Sandbox: `100` `read-only`, `75` `workspace-write`.
- Generated routing index: [AGENT_CATALOG_INDEX.md](./AGENT_CATALOG_INDEX.md)
  (`scripts/hermes_agent_catalog_index.py`).

## Compatibility Ledger

Record only what was actually observed. "Unverified" is a valid and honest
status; do not upgrade it without a recorded test.

| Runtime | How specialists load | Status | Evidence |
| --- | --- | --- | --- |
| Codex CLI (`0.165.0`, default model `gpt-6-sol`) | reads TOMLs natively, honors `model` pins | **unverified** for `gpt-5.6-*` pins | last passing smoke was `eval-engineer` on `gpt-5.4` (2026-06-01); pins changed since |
| Antigravity (`agy`) | `~/.agents/skills/corp-sdlc-orchestrator` reads TOML `developer_instructions` into native subagents; ignores `model` pins | **unverified** at runtime | 2026-10-28 claim of "all 175, zero blocked" was self-reported by the same session; no recorded smoke output |
| Hermes | routes via `AGENT_CATALOG_INDEX.md`; TOMLs are prompt material, not native skills | prompt-routing only | see integrations/hermes/AGENT_CATALOG_ASSESSMENT.md |
| Claude Code | does not read TOMLs; uses built-in subagent types | n/a — map roles via [RUNTIMES.md](./RUNTIMES.md) | — |

Historical finding (resolved): `gpt-5.3-codex-spark` defaults failed under the
ChatGPT-backed Codex account (`2026-04-16` through `2026-06-01`, Codex
`0.130`–`0.133`). The `16f880a2` catalog sync removed every Spark pin.

If a Codex session rejects a `gpt-5.6-*` pin: pass an explicit supported `-m`
override, or run the role through a runtime that ignores pins. Record the
failure here the same session — do not keep retrying a known-bad default.

## Runtime Smoke Test

Run after catalog updates, runtime upgrades, or before trusting a ledger row.

1. Start a **fresh** session of the runtime under test.
2. Pick a low-risk read-only role (`code-mapper`, `search-specialist`,
   `docs-researcher`).
3. Prompt: *"Use the custom code-mapper agent to inspect Heartbeat and
   answer: which files define the Heartbeat startup path? Return only file
   paths and one-line roles. Do not edit files."*
4. **Pass**: agent spawns, completes without model-access errors, and names
   `START_HERE.md` / `AGENTS.md` / `bin/heartbeat.sh`.
   **Fail**: not visible after a fresh session, model-unsupported error, or
   cannot read local files.
5. Record result, date, runtime version, and the exact error (if any) in the
   ledger above and in [logs/EVAL_RESULTS.md](./logs/EVAL_RESULTS.md).

## Cadence

- **Before important sessions / weekly**: glance at the ledger; re-test any
  row older than the last runtime upgrade.
- **Upstream check (monthly or when a role is missing)**:

  ```bash
  "$HEARTBEAT_HOME/scripts/agent_upstream_check.sh"
  ```

  Update the snapshot above (commit, counts, missing/changed files, model pins),
  then regenerate the index:

  ```bash
  "$HEARTBEAT_HOME/scripts/hermes_agent_catalog_index.py" --format markdown > "$HEARTBEAT_HOME/AGENT_CATALOG_INDEX.md"
  ```

- **Deep review (monthly OS review)**: is the role table in
  [AGENT_STRATEGY.md](./AGENT_STRATEGY.md) still how we actually work? Promote a
  new specialist into the strategy only after one real session proved it useful.

## Decision Rules

- Do not install or document agents just because they are new.
- Prefer a small reliable subset over a huge unverified catalog.
- Record why a new agent matters before adding it to the workflow.
- Newly installed agents may need a fresh session before they are spawnable.
