# Agent Strategy

Last updated: 2026-11-06

How to decide whether to delegate, which roles to use, how to brief them, and
when review is required. Runtime-neutral: roles here are abstract; the
per-runtime names (Claude Code subagent types, Codex/VoltAgent TOMLs,
Antigravity subagents, Hermes `delegate_task` or kanban cards) live in
[RUNTIMES.md](./RUNTIMES.md).

Multi-agent runs follow the stage gates in
[TEAM_EXECUTION_CONTRACT.md](./TEAM_EXECUTION_CONTRACT.md). Catalog upkeep lives
in [AGENT_MAINTENANCE.md](./AGENT_MAINTENANCE.md).

## The One Rule

Use the smallest team that actually answers the question. Escalate when
evidence says the smaller team is failing or the cost of being wrong is high.
Not minimal for its own sake, not a full team because the catalog is large.

- Map first, build second, review third, document last.
- The main thread owns integration and final judgment. Always.
- One agent per question. Never two agents on the same question.
- Agent output is transient; project docs are the durable memory.

## Decision Tree

1. **Is the path clear?** No → one mapper (or map in the main thread if small).
2. **What kind of work is it?**
   - understand → mapper
   - fix unclear failure → debugger
   - build with known ownership → one builder
   - check risk → reviewer
   - record settled facts → docs role
3. **Is there special risk or domain depth?** (security, auth, architecture,
   framework-specific constraints) → use the matching specialist; otherwise stay
   with the general role.
4. **Need a second agent?** Only if the first answered a different question, the
   workstream is clearly separate, or review is cheaper than being wrong.
5. **Need a synthesizer?** Only after multiple independent findings exist.

## Roles

| Role | Use for | Codex/Antigravity examples |
| --- | --- | --- |
| Mapper | find code paths, docs, owners, constraints (read-only) | `code-mapper`, `research-analyst`, `search-specialist`, `docs-researcher` |
| Builder | bounded change with clear ownership | `backend-developer`, `frontend-developer`, `fullstack-developer`, framework specialists |
| Debugger | failure not yet understood | `debugger`, `error-detective`, `browser-debugger`, `incident-responder` |
| Reviewer | correctness, regression, security, architecture | `reviewer`, `code-reviewer`, `architect-reviewer`, `security-auditor` |
| Docs | write durable docs after facts settle | `documentation-engineer`, `technical-writer`, `api-documenter` |
| Synthesizer | compress several independent findings | `knowledge-synthesizer` |

Specialist areas worth reaching for when the work genuinely calls for them:
evals (`eval-engineer`, `prompt-regression-tester`, `hallucination-investigator`),
AI governance (`ai-governance-auditor`, `model-risk-manager`,
`policy-guardrail-designer`), platform design (`golden-path-designer`,
`idp-architect`). Use a niche specialist only when the domain is genuinely
specialized, the cost of being wrong is high, or a generic builder would miss
domain constraints.

## Team Shapes And Ceilings

| Mode | Active agents | Typical shape | Use when |
| --- | --- | --- | --- |
| `solo` | 0–1 | main thread, or main + one mapper | path clear or small, local change |
| `paired` | 2 | mapper→builder, builder→reviewer, debugger→builder | moderate risk, clear scope |
| `squad` | 3 | mapper + builder + reviewer | cross-layer, real design or reliability risk |
| `squad+` | 4 | + second builder or docs role | scopes cleanly disjoint and integrator named |
| `kanban board` | ≤ ceiling per active worker | durable cards with parents, reviews, and handoffs; workers claim cards as the gateway dispatches them (Hermes kanban, see [RUNTIMES.md](./RUNTIMES.md)) | long or parallel pipelines that outlive one session, or work split across profiles; the board holds many cards, but the ceilings above still apply to concurrently *active* workers |
| `hc lane` | counts toward the ceilings above | a Herdr terminal per role from a template (`heartbeat-worker-a/-b`, `-claude-code`, `-codex`, `-antigravity`), steered with `hc send`, collected with `hc wait --children` ([integrations/herdr/HERMES_IN_HERDR.md](./integrations/herdr/HERMES_IN_HERDR.md)) | long-running, interactive, or cross-runtime work the operator may watch or take over |

Any shape may add an **Antigravity second-opinion / reviewer slot**
(`heartbeat-antigravity`, Gemini via `agy`): an independent model family for
plan or design review, whole-repo or whole-document reads, multimodal input,
Google-ecosystem tasks, and overflow when the Anthropic weekly window runs high.
It counts as one active agent; findings only, never a builder of record.

**Surface rule.** Result needed now and the parent verifies it →
`delegate_task`; a card trail, dependencies, or another profile later → kanban;
a human may take over, the worker is not Hermes, or the work outlives the turn
→ hc terminal from a template.

More than 4 active agents should be rare and justified in writing. The
usage/limit mode in [USAGE_AND_LIMITS.md](./USAGE_AND_LIMITS.md) can lower these
ceilings. A usage monitor that reports per-runtime agent caps
may replace them; for example: Claude is unlimited in NORMAL
and CAUTION, so fan out as wide as the work genuinely splits; Codex and
Antigravity are capped at 3 agents each; CONSERVE allows 1 and SAFE_HANDOFF 0
on every runtime.

**Ramp and record.** Wide Claude fan-out under Hermes needs no authorization;
Hermes' `delegation.max_concurrent_children` is the hard ceiling per call.
Watch for 429/overload responses, context-compression failures, and self-test
regressions; on the first failure drop back to the last clean width. Record the
observed ceiling (date, model, width, failure mode) in
[SESSION_LEARNINGS.md](./SESSION_LEARNINGS.md) or the project's docs so the
next session starts from evidence rather than re-running the experiment.

## Routing Matrix

| Task shape | Risk | Team | Max |
| --- | --- | --- | --- |
| trivial local change | low | main thread | 0 |
| unclear code path | low–med | mapper | 1 |
| bug, unclear failure | med | debugger → builder once understood | 2 |
| bounded feature | med | mapper → builder (+ reviewer if material) | 2 |
| architecture / planning | med–high | mapper/researcher + architect reviewer | 2 |
| cross-layer feature | high | mapper + builder + reviewer | 3 |
| incident / runtime failure | high | debugger + incident role (+ builder) | 3 |
| security, auth, identity | high | security reviewer + builder + reviewer (+ docs) | 4 |
| docs / handoff | low | docs role | 1 |
| prompt or agent-workflow regression | med | eval engineer + regression tester | 2 |
| long or parallel pipeline (many bounded cards, reviews, handoffs) | med | kanban board; each card staffed by the shapes above | ceiling per active worker |

## When Review Is Required

**Required** when the change:

- touches auth, identity, secrets, or external exposure
- crosses subsystem or service boundaries
- alters migrations, data handling, or persistence
- can break user-facing workflows, or has a high rollback cost
- was delegated and needs independent checking

**Strongly preferred** for medium-or-larger changes, subtle bugs, builders that
reported open risks, or behavior changes that alter docs/runbooks.

**Optional** for small, local, easily verified changes with low blast radius.
Optional means the main thread decides — not forbidden.

## Prompt Contracts

Every delegated role gets: one concrete question or task, a bounded scope, a
required output shape, and a stop condition.

| Role | Must include | Returns | Stop when |
| --- | --- | --- | --- |
| Mapper | exact question, repo/file scope | file refs, likely edit points, constraints, recommended next role | path is clear enough for the next step |
| Builder | exact change, owned files, boundaries not to cross | files changed, what changed, open risks, tests run | bounded change complete or blocked |
| Reviewer | artifact, focus (correctness/regression/security/architecture) | findings only, file refs, severity, missing tests | findings exhausted |
| Synthesizer | exact inputs, decision to support | non-overlapping conclusions, conflicts, next action | inputs compressed to one actionable summary |
| Docs | which docs, source findings, sections to revise | docs changed, truth recorded, docs still missing | project truth updated, restart guidance clear |

Every delegated result, on any runtime, should also state: what it did, what it
verified, what it could **not** verify, what changed in durable docs or runtime
state, and the next recommended action.

## Anti-Patterns

- delegating the immediate blocking step the main thread needs now
- multiple agents answering the same question
- write-capable agents before code ownership is clear
- reviewers before there is something concrete to review
- orchestration/synthesizer agents for small tasks or a single input
- long vague prompts ("investigate everything", "think deeply and tell me all")
- relying on agent output without recording it in project docs
- spawning a full "corporate SDLC" team for work a pair would finish

## Self-Check

If a session feels like it is under- or over-using agents, answer:

1. What budget mode are we in? ([USAGE_AND_LIMITS.md](./USAGE_AND_LIMITS.md))
2. What team mode fits this work?
3. Which role is missing — mapping, implementation, review, or docs — or which
   agent is no longer contributing and should be closed?
