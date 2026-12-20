# Agent catalogs

Specialist agents for Claude Code and Codex: a code reviewer, a debugger, a
security auditor, a technical writer and many more, one file each. The agent
you work with hands a task to one of them;
[AGENT_CATALOG_INDEX.md](../AGENT_CATALOG_INDEX.md) helps pick which.

| Folder | For | Files | Source |
| --- | --- | --- | --- |
| [claude-code/](./claude-code/) | Claude Code (`~/.claude/agents/`) | 172 `.md` | [VoltAgent/awesome-claude-code-subagents](https://github.com/VoltAgent/awesome-claude-code-subagents) at `d58092ecba03` |
| [codex/](./codex/) | Codex (`~/.codex/agents/`) | 175 `.toml` | [VoltAgent/awesome-codex-subagents](https://github.com/VoltAgent/awesome-codex-subagents) at `16f880a2a048` |

Both catalogs are VoltAgent's work under the MIT license; each folder keeps
its `LICENSE`. The files are copied unchanged: they are the exact ones this
setup runs.

## Install

```bash
agents/install_agents.sh            # copies them in; a file you changed is left alone
agents/install_agents.sh --check    # only reports
agents/install_agents.sh --force    # also replaces changed files (your copies are backed up first)
```

Add `--claude` or `--codex` to install just one catalog.

## Keep them current

[AGENT_MAINTENANCE.md](../AGENT_MAINTENANCE.md) has the health check
(`scripts/agent_maintenance_check.sh`) and how to compare with upstream.
