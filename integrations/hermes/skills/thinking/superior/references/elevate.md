# Elevate

The Superior pass itself.

## Steps

1. Write the scope line, the real goal and the real constraints, before any
   approach.
2. Map the whole inferred scope from evidence (code, docs, configs): components,
   entry points, data flow, boundaries, scale, dependencies, and the goal served.
   For a large scope, split the reading across `delegate_task` subagents.
3. Write the superior approach using the definition in `SKILL.md`, before
   rereading our current plan.
4. Compare it with ours in the gap table.
5. Turn every gap into a change, or name the real limit that blocks it.

## Modes

| Mode | When | How |
|---|---|---|
| **Light** | default; a quick lens during other work | One inline pass. Write the superior approach first, then compare. |
| **Full** | depth requested, high stakes, or our plan already exists and anchoring is likely | A fresh subagent writes the superior approach blind. You build the gap table and changed plan. |

### Full-mode brief

Send one read-only `delegate_task` subagent:

- the task and the real goal behind it
- the scope map and its sources (paths, docs, where each figure came from), with
  the instruction to survey that scope itself before proposing anything
- the hard constraints: physics, and everything the operator set
- the superior mind definition from `SKILL.md`, verbatim
- the instruction to return only the superior approach, concrete from first move
  to finished, plus what that mind knows that a typical practitioner would not

**Never include our plan, draft or preferred option.** That omission is the
reason full mode exists.

## Done when

- The approach is specific enough to execute and is not our plan with stronger
  adjectives.
- The gap table holds every material difference. Each row names which of our
  limits caused it and a verdict: adopt, partial, or blocked by a named real
  limit.
- Every knowledge gap became a lookup we can run now.
- The changed plan says what we will do differently, or why ours held.
- Adopted gaps are written into the project's plan. When the caller is
  read-only, they come back as recommended edits.

## Never

- Accept "we're not that smart" as a verdict. Find the nearest executable
  version.
- Hand over an approach that needs omniscience or resources nobody has.
- Drop a constraint the operator set: a budget, security gate, preference or
  permission boundary. Only imagined limits go.
- Change silently what is being built. That goes to the operator as a question
  before anyone builds it.

## Output

```markdown
## Superior: [task]

**Real goal:** [the outcome behind the request]
**Scope:** [inferred scope], from [what was asked], because [reason]

### Scope map
[components, boundaries, data flow, scale, dependencies, each from evidence]

### The superior approach
[first move to finished]

### Gap table
| Superior mind does | We were going to | Our limit | Verdict |
|---|---|---|---|
| | | knowledge / convention / invented constraint / framing / effort / habit | adopt / partial / blocked: [real limit] |

### Changed plan
[what we now do differently, or why ours held]

**Biggest lift:** [the one gap that matters most]
```

When the caller set a length, fit it: drop the headings and the printed map, but
keep the scope line, the approach, the material gaps with verdicts, and the
changed plan.
