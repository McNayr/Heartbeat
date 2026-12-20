# Routing Policy (confirmed by the operator 2026-11-18)

Which runtime/model the orchestrator should pick for a task. Claude (via
Hermes) orchestrates; it may hand work to another runtime when that runtime is
genuinely better placed. Every dispatch is visible in Herdr and, when durable,
on the kanban board.

| Task shape | Preferred runtime | Why |
| --- | --- | --- |
| Long, tool-heavy, multi-step work; anything needing Heartbeat context, skills, memory, cron, gateway, kanban | **Hermes** (profile worker in an hc terminal via `hermes-hb`, or `delegate_task`) | full tool stack, skills, durable board |
| Deep coding inside one repo with its own harness, large refactors, test loops | **Claude Code** in an hc terminal (`heartbeat-claude-code`) | strongest coding harness, native repo tooling |
| Second opinion, OpenAI-model-specific strengths, or when Claude usage is constrained | **Codex CLI** in an hc terminal (`heartbeat-codex`, `codex --no-daemon`) | independent model family, Codex OAuth budget |
| Very large-context reads (whole repo / long documents), multimodal input (images, PDFs, video), an independent second opinion or plan review, Google-ecosystem tasks, overflow when the Anthropic weekly window is high | **Gemini / Antigravity CLI** (`agy`) in an hc terminal (`heartbeat-antigravity`; non-interactive `agy -p`) | Gemini context window and multimodality, third model family, separate (Google) budget |
| IDE-driven or visual/UI iteration the operator will continue by hand | **Antigravity** IDE | operator-facing editor flow |
| Cheap/local/offline or privacy-sensitive bulk work | local models (Ollama/llama.cpp via Hermes fallback) | cost, privacy |

Surface rule (details: `Heartbeat/integrations/herdr/HERMES_IN_HERDR.md`
§5): result needed now and the parent verifies it → `delegate_task`; a card
trail, dependencies, or another profile later → kanban; a human may take over,
the worker is not Hermes, or the work outlives the turn → hc terminal from a
`heartbeat-*` template.

Rules:

- Smallest team that answers the question (Heartbeat `AGENT_STRATEGY.md`).
- Local dispatch is allowed; remote, production, identity, and money actions are gated.
- Record every durable outcome in the project's docs, never only in chat.

How the orchestrator dispatches (2026-11-18): Claude Code, Codex and `agy` jobs go through
`scripts/dispatch.py` (`ask`, `edit` or `session` mode, one hc terminal per job, labelled
`by=orchestrator`; details and measured behaviour in `docs/ORCHESTRATOR.md` → Runtimes).
Codex and Antigravity are small paid plans: at most 3 jobs each at once. Headless `agy`
one-shots cannot run shell commands, so send `agy` reading, review and file-editing work.
