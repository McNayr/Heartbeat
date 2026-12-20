# Hermes skills

Skills written for [Hermes](https://hermes-agent.nousresearch.com/docs) while
running this setup: how to work (plans, reviews, debugging, worktrees), how to
drive the tools around it (Obsidian, Herdr, Hermes profiles, Android, Godot,
self-hosted services), and a few for other work (game design, vehicle
engineering, business ideas). Hermes loads a skill when a task matches its
description.

Install them all with `skills/install_skills.sh`. `--check` only reports; a
skill you already have and changed stays as it is unless you add `--force`,
which keeps your old copy. The Heartbeat and opsec skills install with
`integrations/hermes/install_heartbeat_skill.sh` and
`integrations/hermes/install_opsec_skill.sh`.

Some skills name tools, folders or hosts from the machine they were written
on: read those as examples and adjust them to yours. A few point to skills or
notes that stayed private because they held personal details; skip those
pointers. Eight are adapted from
[obra/superpowers](https://github.com/obra/superpowers) under the MIT license:
see [THIRD_PARTY.md](./THIRD_PARTY.md).

| Skill | Use it when |
| --- | --- |
| [autonomous-ai-agents/agent-llm-backends](./autonomous-ai-agents/agent-llm-backends/SKILL.md) | Use when self-hosting an LLM for agents. Tool-calls first. |
| [business/opportunity-validation](./business/opportunity-validation/SKILL.md) | Use when scoring or testing a business idea. Evidence first. |
| [business/paperwork-drafting](./business/paperwork-drafting/SKILL.md) | Use when drafting filings, letters, guides. Operator signs. |
| [creative/procedural-wallpaper-pillow](./creative/procedural-wallpaper-pillow/SKILL.md) | Use when rendering procedural art in Pillow. No banding. |
| [creative/svg-engineering-drawings](./creative/svg-engineering-drawings/SKILL.md) | Use when generating SVG drawings in Python. Test labels. |
| [devops/hermes-profile-fleet](./devops/hermes-profile-fleet/SKILL.md) | Use when adding Hermes profiles beside a live gateway. |
| [devops/self-hosted-services](./devops/self-hosted-services/SKILL.md) | Use when self-hosting a Docker service. Pin, smoke, gate. |
| [devops/ssh-remote-access](./devops/ssh-remote-access/SKILL.md) | Use when SSH/RDP/VPN access fails. Network, then auth. |
| [engineering/suspension-geometry-design](./engineering/suspension-geometry-design/SKILL.md) | Use when setting wishbone hardpoints. Check all travel. |
| [engineering/tube-frame-fea-sizing](./engineering/tube-frame-fea-sizing/SKILL.md) | Use when sizing a tube frame by FE. Topology before wall. |
| [engineering/vehicle-package-review](./engineering/vehicle-package-review/SKILL.md) | Use when reviewing a vehicle package. Check what boxes hide. |
| [gaming/game-design](./gaming/game-design/SKILL.md) | Use when designing game features or story. Stage the scope. |
| [gaming/game-economy-balancing](./gaming/game-economy-balancing/SKILL.md) | Use when a game's pace, money or store needs work. Measure. |
| [gaming/proton-game-modding](./gaming/proton-game-modding/SKILL.md) | Use when modding/playing Proton games, Decks. Check loaders. |
| [media/strudel-offline-render](./media/strudel-offline-render/SKILL.md) | Use when rendering Strudel music offline. Pin, lint, wrap. |
| [note-taking/obsidian-control](./note-taking/obsidian-control/SKILL.md) | Use when driving Obsidian or its plugins. REST API first. |
| [note-taking/obsidian-operator-qa](./note-taking/obsidian-operator-qa/SKILL.md) | Use when asking or updating operator Qs. Obsidian notes. |
| [productivity/captcha-protected-login-handoff](./productivity/captcha-protected-login-handoff/SKILL.md) | Human-in-the-loop workflow for legitimate logins on CAPTCHA- or 2FA-protected sites, including TradingView, without bypassing anti-abuse controls. |
| [software-development/android-cli-builds](./software-development/android-cli-builds/SKILL.md) | Use when building a small Android/TV app by CLI. No Gradle. |
| [software-development/android-device-readonly-session](./software-development/android-device-readonly-session/SKILL.md) | Use when driving a phone over adb. Read-only; own builds. |
| [software-development/bash-scripting](./software-development/bash-scripting/SKILL.md) | Use when writing or fixing bash scripts. Locks, flakes. |
| [software-development/brainstorming](./software-development/brainstorming/SKILL.md) | Use when starting new work. Clarify intent, design, approve. |
| [software-development/dispatching-parallel-agents](./software-development/dispatching-parallel-agents/SKILL.md) | Use when 2+ tasks are independent. One subagent per domain. |
| [software-development/executing-plans](./software-development/executing-plans/SKILL.md) | Use when running a plan inline. TDD per task, final review. |
| [software-development/finishing-a-development-branch](./software-development/finishing-a-development-branch/SKILL.md) | Use when a branch is done and green. Offer merge/PR/keep. |
| [software-development/godot-headless-ci](./software-development/godot-headless-ci/SKILL.md) | Use when running Godot 4 headless (CI, GUT). Trust no rc. |
| [software-development/local-agent-stores](./software-development/local-agent-stores/SKILL.md) | Use when reading Hermes/Claude/Codex/Herdr stores read-only. |
| [software-development/python-urllib-offline-probing](./software-development/python-urllib-offline-probing/SKILL.md) | Use when testing urllib code offline. Fake the connection. |
| [software-development/react-flow-vitest-jsdom](./software-development/react-flow-vitest-jsdom/SKILL.md) | Use when testing @xyflow/react in vitest+jsdom. Shim DOM. |
| [software-development/receiving-code-review](./software-development/receiving-code-review/SKILL.md) | Use when review feedback arrives. Verify first, no flattery. |
| [software-development/using-git-worktrees](./software-development/using-git-worktrees/SKILL.md) | Use when work needs isolation. Detect, then create worktree. |
| [software-development/verification-before-completion](./software-development/verification-before-completion/SKILL.md) | Use when about to claim done. Run the proof, show output. |
| [software-development/writing-skills](./software-development/writing-skills/SKILL.md) | Use when creating or editing a skill. TDD for docs: test it. |
| [workflow/herdr-app](./workflow/herdr-app/SKILL.md) | Use when driving or theming Herdr app or hc. Verify files. |
| [workflow/project-docs-reference](./workflow/project-docs-reference/SKILL.md) | Find, trust, and cite local project documentation before answering or acting when a task concerns an existing project/workspace. |
| [workflow/session-boundary-context-handoff](./workflow/session-boundary-context-handoff/SKILL.md) | Use when a Hermes/Heartbeat session is large, phase-complete, near compaction, or resuming project work; decide when to checkpoint and recommend /new, and retrieve context from source files in the right order. |
| [workflow/vault-brain](./workflow/vault-brain/SKILL.md) | Use when a lane needs recall or operator asks. Vault first. |
