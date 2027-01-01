---
name: dispatching-parallel-agents
description: "Use when 2+ tasks are independent. One subagent per domain."
version: 1.0.0
author: Hermes Agent (adapted from obra/superpowers)
license: MIT
platforms: [linux, macos, windows]
metadata:
  hermes:
    tags: [delegation, subagent, parallel, concurrency, debugging]
    related_skills: [subagent-driven-development, writing-plans, using-git-worktrees, systematic-debugging, verification-before-completion]
    upstream: https://github.com/obra/superpowers/tree/main/skills/dispatching-parallel-agents
---

# Dispatching Parallel Agents

## Overview

You delegate tasks to specialized agents with isolated context. By precisely crafting their instructions and context, you ensure they stay focused and succeed at their task. They should never inherit your session's context or history — you construct exactly what they need. This also preserves your own context for coordination work.

When you have multiple unrelated failures (different test files, different subsystems, different bugs), investigating them sequentially wastes time. Each investigation is independent and can happen in parallel.

**Core principle:** Dispatch one agent per independent problem domain. Let them work concurrently.

## When to Use

```
Multiple failures?
  └─ independent? ── no (related) → one agent investigates all
         └─ yes → can they run without shared state/files?
                    ├─ yes → parallel dispatch (one task per domain, one delegate_task call)
                    └─ no  → sequential agents
```

**Use when:**
- 3+ test files failing with different root causes
- Multiple subsystems broken independently
- Each problem can be understood without context from others
- No shared state between investigations
- Independent research or writing deliverables (one cited note or guide per topic)

**Don't use when:**
- Failures are related (fix one might fix others)
- Need to understand full system state
- Agents would interfere with each other

## The Pattern

### 1. Identify Independent Domains

Group failures by what's broken:
- File A tests: Tool approval flow
- File B tests: Batch completion behavior
- File C tests: Abort functionality

Each domain is independent - fixing tool approval doesn't affect abort tests.

### 2. Create Focused Agent Tasks

Each agent gets:
- **Specific scope:** One test file or subsystem
- **Clear goal:** Make these tests pass
- **Constraints:** Don't change other code
- **Expected output:** Summary of what you found and fixed

### 3. Dispatch in Parallel

Put all three tasks in ONE `delegate_task` call — tasks in the same call run concurrently (up to `delegation.max_concurrent_children`); one call per task, each after the previous returns, is sequential:

```python
delegate_task(tasks=[
    {"goal": "Fix the 3 failing tests in tests/agent_tool_abort_test.py",
     "context": abort_context},  # error output, test names, constraints, report shape: self-contained
    {"goal": "Fix the 2 failing tests in tests/batch_completion_test.py",
     "context": batch_context},
    {"goal": "Fix the failing test in tests/tool_approval_race_test.py",
     "context": approval_context},
])
```

Each child sees only its own `context` — repeat shared background in every task that needs it. The dispatch reply says how many completion units the call became. All of a unit's results arrive together, once its slowest child finishes. So send quick children, such as a scoped re-review or a lookup, in a separate call from long ones like an implementer or a fix round. Otherwise their results wait for the slowest child. Each call is one unit and takes one slot in the background pool (`delegation.max_concurrent_children`), which every session of the profile shares: other panes' running units hold slots, while `action="list"` shows only your children. A call past the cap is not queued; it runs synchronously and blocks you until its children end. Before a burst of calls, count the live units (manifests under `~/.hermes/cache/delegation/live/*/manifest.json` whose `completed` is null) and leave headroom; tasks you act on together can share a call to save slots. While they run, `delegate_task(action="list")` shows status and `action="steer"` queues a course correction into one child.

**File ownership is the hard constraint.** Concurrent children cannot negotiate: give each task an exclusive set of paths, put cross-cutting edits (registries, index files, app entry-point wiring, link rewrites, the commit) in a serial integration step you own, and write any shared contract to a file before fan-out. A child that needs a new route or hook exposes a module (a router, a plugin) and tests it against a minimal app of its own. You add the one-line include after you verify it, so no two children edit the shared entry file. Children building against a shared contract must assert required fields as a subset (`arrayContaining`, `>=`), never exact equality — a sibling may legitimately add fields while they work. When two children restructure one directory, split it by filename pattern and have each emit a migration map (old path → new path#anchor) so the integration step can rewrite links mechanically; commit with a pathspec (`git commit -m <msg> -- <paths>`) so one child's staged renames do not ride along with another's files. For plan-driven parallel work follow the "Parallel Implementers" rules in `writing-plans`; ramp concurrency in steps and drop back on the first 429/overload, compression failure, or test regression.

### 4. Review and Integrate

When agents return:
- Read each summary
- Verify fixes don't conflict
- Run full test suite
- Integrate all changes

## Agent Prompt Structure

Good agent prompts are:
1. **Focused** - One clear problem domain
2. **Self-contained** - All context needed to understand the problem
3. **Specific about output** - What should the agent return?

```markdown
Fix the 3 failing tests in src/agents/agent-tool-abort.test.ts:

1. "should abort tool with partial output capture" - expects 'interrupted at' in message
2. "should handle mixed completed and aborted tools" - fast tool aborted instead of completed
3. "should properly track pendingToolCount" - expects 3 results but gets 0

These are timing/race condition issues. Your task:

1. Read the test file and understand what each test verifies
2. Identify root cause - timing issues or actual bugs?
3. Fix by:
   - Replacing arbitrary timeouts with event-based waiting
   - Fixing bugs in abort implementation if found
   - Adjusting test expectations if testing changed behavior

Do NOT just increase timeouts - find the real issue.

Return: Summary of what you found and what you fixed.
```

## Common Mistakes

**❌ Too broad:** "Fix all the tests" - agent gets lost
**✅ Specific:** "Fix agent-tool-abort.test.ts" - focused scope

**❌ No context:** "Fix the race condition" - agent doesn't know where
**✅ Context:** Paste the error messages and test names

**❌ No constraints:** Agent might refactor everything
**✅ Constraints:** "Do NOT change production code" or "Fix tests only"

**❌ Vague output:** "Fix it" - you don't know what changed
**✅ Specific:** "Return summary of root cause and changes"

**❌ Exclusive paths that leave out the file defining a type the agent must extend:** the agent works around the fence. One builder widened an interface by TypeScript module augmentation from another file, and the parent had to move the field back.
**✅ Complete paths:** when the task adds a field or method to a shared interface, list the file that defines it in the agent's exclusive paths (or pre-add the field before dispatch).

**❌ Splitting work that is nearly done:** stopping a builder near its last step to split it wastes its progress and leaves half-edited files.
**✅ Parallelize the next feature instead:** let it finish, and dispatch the new feature's builders with paths that avoid it, or wait until it is integrated.

## When NOT to Use

**Related failures:** Fixing one might fix others - investigate together first
**Need full context:** Understanding requires seeing entire system
**Exploratory debugging:** You don't know what's broken yet
**Shared state:** Agents would interfere (editing same files, using same resources)

## Real Example from Session

**Scenario:** 6 test failures across 3 files after major refactoring

**Failures:**
- agent-tool-abort.test.ts: 3 failures (timing issues)
- batch-completion-behavior.test.ts: 2 failures (tools not executing)
- tool-approval-race-conditions.test.ts: 1 failure (execution count = 0)

**Decision:** Independent domains - abort logic separate from batch completion separate from race conditions

**Dispatch:**
```
Agent 1 → Fix agent-tool-abort.test.ts
Agent 2 → Fix batch-completion-behavior.test.ts
Agent 3 → Fix tool-approval-race-conditions.test.ts
```

**Results:**
- Agent 1: Replaced timeouts with event-based waiting
- Agent 2: Fixed event structure bug (threadId in wrong place)
- Agent 3: Added wait for async tool execution to complete

**Integration:** All fixes independent, no conflicts, full suite green

## Verification

After agents return:
1. **Review each summary** - Understand what changed
2. **Check for conflicts** - Did agents edit same code?
3. **Run full suite** - Verify all fixes work together
4. **Spot check** - Agents can make systematic errors

## Hermes Agent Integration

- `delegate_task` children inherit your toolsets minus blocked ones and know nothing of this conversation; the `context` string is their whole world.
- Write real values into every goal and context. `delegate_task` refuses a task whose text still holds an angle-bracket placeholder, so name the actual value (a package name, a path) or describe it in plain words.
- Give each task an `output_schema` (did / verified / could_not_verify / changed_paths / next_action) so the results are machine-checkable, then verify `changed_paths` on disk — summaries are self-reports (`verification-before-completion`).
- Put "no skill or memory edits; describe suggested skill changes in your final answer" in every brief. Children have `skill_manage`, and "write only your output file" reads to them as covering project files only. Siblings patching one skill race each other, and an unchecked rule loads into every later session. If `changed_paths` still lists a skill, check the new rule against the code before keeping it, or remove it. `changed_paths` can also miss skill writes, and the background skill review writes skills mid-session too. After each return, run `find ~/.hermes/skills -newer <a file older than the dispatch>` and scan what changed for private details (names, cities, addresses, tokens) before trusting it, because every later session loads it.
- Put "a command or fetch that an approval or consent guard refuses is reported in your final answer, never retried another way" in every brief. A simpler command that reaches the same resource is a retry. Children don't inherit the session's denied-action rule, and a refusal marks the operator's consent boundary even for public data. When a child reports a workaround, pass it on to the operator.
- When the repo backs a service the operator is using, every brief forbids restarting or stopping it, binding its ports, posting to its live APIs, and typing into the operator's terminals. Children test with fakes or a throwaway port. You restart the service and smoke-test it live after verifying their diffs.
- Children that must edit the same repo concurrently belong in separate worktrees (`using-git-worktrees`) or in a kanban board with per-task branches, not in one working tree.
- When one child changes a component that another child builds or tests against, freeze the reviewed version for the second child (`git -C <repo> archive <commit> <dir> | tar -x -C "$TMPDIR/<name>-frozen"`) and point its integration tests there. A moving target makes it chase failures the other child caused. Once both land, re-run those tests against the changed component.
- Steer at once when an input a running child depends on changes (`action="steer"`, one call per child). Three cases: a review finds bugs in reference code the child is copying (a simulator, an example client), so send the rules as a numbered list; the operator's answers arrive mid-run; or you find a fact that changes a verdict the children are making (a capability of the target platform their brief left out), so send the fact with its evidence paths and name the column or verdict to add, to each child whose slice it touches. Fixing the output after the child returns costs a second pass. A child that finished before the steer reached it reports the text as `missed_steer`: give its output that pass yourself.
- When the operator's answers are still pending (a `clarify` form timed out) and the work is in-bounds, don't hold the fan-out for them. Dispatch with every option covered and a closing "What changes with the answers" section in each output, then steer the children when the answers land. Most research has to cover the options anyway; the answers mostly decide the design that follows.
- A reviewer of code that another child is still editing reads a pinned commit (`git show <commit>:<path>`) and runs tests in a scratch copy of the repo, so all its evidence comes from one version.
- Operator preference: Claude subagents run unlimited here and are meant to be used freely. When a request has two or more independent research or drafting parts, fan them out instead of doing them one after another. Stay within the session's agent cap: hermes-bag `status` sets it; ask before going above it. Keep Codex and Antigravity use minimal.
- Settle shared facts before the fan-out and state them in every child's `context`. For example, read the make and model off full-resolution photo crops yourself and attach the photos with `images`. Otherwise each child spends calls re-identifying the thing, and the children may disagree. Settle only what you read clearly, such as decal text or a printed URL. Pass specs estimated from a photo (tire size, gear count) as "to confirm": children treat settled facts as given, and small sidewall print is easy to misread. Findings from an earlier session go in the same way, as claims to verify or correct with evidence, never as settled facts: a summary written to support a decision can harden "ships only as X" into "works only in X".
- When children write notes that link to each other, give each child its siblings' exact note titles. Put the shared background in one child, and tell the others to link to that note instead of researching it again.
- For cited research, brief each child from the research-child brief template in the `grounded-citations` skill (it is listed among that skill's linked templates). The template gives each child its own citation ledger and makes it save a skeleton file early. For a read-only study of a large local source tree (an outside project's release, a vendor repo), pin it first: clone the exact tag into scratch and check the commit against the recorded one. Read its own summary docs and size the tree (largest docs, files per folder) before splitting slices by doc weight, and put the shared contract in a file every child reads first: source path, read-only rules, one fact-sheet shape per component (what it is, how it works, what it needs: runtime, OS, paid keys, background services; built or only designed, in the doc's own words; `path:line` evidence), numbers from tools, the child's judgment labeled as such, and a size cap.
- Right after a dispatch returns, write a checkpoint naming the delegation id, the output paths and the transcript paths (`session-boundary-context-handoff`). Don't wait for the end of the turn: a compaction later in the turn can drop the id from context. A lost id shows in `delegate_task(action="list")` while the children run, or as the newest directory under `~/.hermes/cache/delegation/live/`. With the checkpoint, a fresh session can check the files instead of trusting the children's own reports.
- A host sleep (lid closed, the operator travelling) freezes children mid-call. They can come back `status=interrupted` ("waiting for model response") with a nearly finished output on disk. Resume such a child with `delegate_task(action="continue", subagent_id=..., message=...)` and a finish-only brief: no new research; run its checks (`verify` for a cited report); mark what it cannot support as unverified; return what the checker printed. It keeps its compacted context and scratch evidence, so it finishes in minutes, where a re-dispatch repeats the whole run. When the operator says he is leaving with the laptop, first record each child's state in the handoff: its `list` status, its output size, and whether its Sources section exists. Record both return paths too. If the pane is still open, results land on their own. If the pane closed, the children are gone: verify what exists and re-dispatch only what is missing. Notes the children write under `~/.hermes/cache/scratch` are pruned after a day idle. Before a durable doc cites one, move it to a durable folder and cite that path: a git-ignored project folder such as `state/<topic>/` when it holds host addresses or account data.
- Browsing children share the default `browser_exec` session (one daemon) with you and with each other unless each gets its own `session` name, so the parent's page loads can stall while they browse. Name a session per browsing child in its brief, and use a named session of your own for reads while children run. For server-rendered pages, curl plus tag-stripping needs no browser at all.
- Concurrent children can share one terminal shell, working directory and exported variables included: a sibling's `export` or `cd` changes the others', and a deleted sibling scratch dir left as the working directory fails later calls, yours too, with `cd: … No such file or directory`. In every brief, require `workdir=` on each terminal call and literal paths instead of shell variables (the research brief template in `grounded-citations` says this). Pass `workdir=` on your own first terminal call after a fan-out returns.
- Long autonomous runs (the operator says to keep going without them): keep the agent cap full. When a batch returns, dispatch the next batch first, then verify and publish the returned one while the new children work. The new children may read the returned drafts as context, but they cite the drafts' underlying sources, never the drafts, which are still unverified. Do the small no-input drafting yourself between batches. End each turn with a one-line status: batch results re-enter as new messages and continue the chain without the operator. Finish with a short list of only what needs the operator in person, each item pointing to its ready artifact (`paperwork-drafting`, Minimal Work for the Operator).
