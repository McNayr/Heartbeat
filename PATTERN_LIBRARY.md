# Pattern Library

Last updated: 2026-11-02

Use this to capture reusable operating or documentation patterns that should
help more than one project.

## How To Use This File

- keep entries short
- prefer named patterns
- link to the detailed project doc or runbook when needed
- update patterns when a better version replaces the old one

## Entry Format

### Pattern: short name

- type:
- when to use:
- why it works:
- apply it like this:
- source examples:
- status:

## Current Patterns

### Pattern: Resume stack

- type: session recovery
- when to use: resuming any active project
- why it works: separates live state from long-form project explanation
- apply it like this: `orientation -> project brief -> CURRENT_STATE -> SESSION_SAVE -> TODO -> CHRONOLOGY -> active runbook`
- status: active

### Pattern: Problem memory before re-diagnosis

- type: efficiency and reliability
- when to use: the same friction appears again
- why it works: prevents spending tokens and time re-deriving the same workaround
- apply it like this: check `RECURRING_PROBLEMS.md` or the project runbook before broad troubleshooting
- status: active

### Pattern: First real user rollout gate

- type: production-readiness and auth rollout
- when to use: a project is about to let its first real external user touch a new auth or portal flow
- why it works: it forces the session to stop polishing abstractions and verify the real customer path end to end
- apply it like this: verify admin access first, define the entitlement model, validate IdP to app to gateway behavior, then run one real-user or realistic impersonation pass before calling the flow ready
- status: active

### Pattern: Promote learning into layered memory

- type: documentation and memory hygiene
- when to use: a session learned something useful and needs to decide where it should live
- why it works: it keeps restart state small while still preserving reusable project and cross-project knowledge
- apply it like this: put current truth in state/save docs, put reusable project knowledge in `LESSONS_LEARNED.md` or `RECURRING_PROBLEMS.md`, and put cross-project lessons into Heartbeat
- status: active

### Pattern: Dedicated auth entrypoints instead of overloaded legacy pages

- type: auth and portal migration
- when to use: a project is redesigning login or launcher flows on top of an existing site or framework page structure
- why it works: dedicated access and dashboard routes avoid fighting legacy semantics like `my-account`, `portal`, or framework-specific account pages
- apply it like this: introduce explicit login handoff and authenticated launcher routes first, validate them, then redirect or de-emphasize the old entrypoints later
- status: active

### Pattern: Low-friction onboarding doctrine

- type: identity and operations
- when to use: a project needs repeatable onboarding across an IdP, access gateway, and application launcher
- why it works: the safest operator experience is simple enough to execute consistently under time pressure
- apply it like this: make the target workflow `create user in IdP, assign entitlements, done`, then automate low-privilege downstream provisioning early so operators do not hand-build every app account
- status: active

### Pattern: Promote live contract changes into durable memory immediately

- type: documentation and handoff reliability
- when to use: routes, auth entrypoints, app names, onboarding flow, or deployment contract changes live
- why it works: state docs alone are enough for immediate continuation but not enough for clean future resumes, reviews, or rollouts
- apply it like this: update `CURRENT_STATE.md` first, then in the same session promote the change into the relevant `DECISIONS.md`, `LESSONS_LEARNED.md`, and runbook entries
- status: active

### Pattern: Mid-project Heartbeat adoption needs an extraction pass

- type: migration and memory hygiene
- when to use: Heartbeat is introduced after a project already has substantial history, live changes, or long chronology/state drift
- why it works: older projects often contain valuable knowledge only in chronology, save files, or scattered notes, which makes clean-resume behavior weak until that knowledge is extracted
- apply it like this: perform a deliberate extraction pass into `DECISIONS.md`, `LESSONS_LEARNED.md`, `RECURRING_PROBLEMS.md`, `IMPROVEMENTS.md`, and any missing runbooks before relying on fresh-session resume
- status: active

### Pattern: One source, many runtime links

- type: multi-runtime operations
- when to use: the same procedure must work in several agent tools
- why it works: each tool auto-loads a different file or skill directory; a
  single source plus pointer files and symlinks means one edit updates every
  tool, and nothing forks
- apply it like this: canonical `AGENTS.md` + tiny `CLAUDE.md`/`GEMINI.md`
  pointers; one skill under `integrations/skills/` symlinked into each tool by
  `scripts/install_runtime_links.sh`; verify with `--check`
- status: active

### Pattern: Data-driven self-test

- type: documentation reliability
- when to use: a doc system has registries, links, and generated summaries
- why it works: checking invariants (every brief registered, links resolve,
  generators cover the source, no hard-coded counts, size budgets) catches
  drift that a hard-coded file list cannot
- apply it like this: derive expectations from the registry and the disk at
  test time; fail loudly; warn on staleness
- status: active

### Pattern: Switch runtime before degrading

- type: usage limits
- when to use: one agent tool hits a 5-hour or weekly limit mid-project
- why it works: cloud runtimes have separate quotas and resume from the same
  files at full quality; local fallback models are lower confidence
- apply it like this: close out, open another runtime, `Open Heartbeat`;
  local Hermes only when every cloud option is exhausted
- status: active
