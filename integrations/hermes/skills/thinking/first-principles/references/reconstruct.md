# Reconstruct

Build the best solution from scratch using only the fundamental truths and hard
constraints found by Deconstruct and Challenge, or supplied by the caller.

## Done when

- Only hard constraints are listed as foundations. Soft constraints, assumptions
  and "how it's always been done" are excluded.
- The function to optimize is an outcome, not a method: "persist and retrieve
  user data reliably", not "we need a database".
- At least three blank-slate approaches appear, none shaped by the current
  solution and none dropped for looking infeasible. Each is checked: satisfies
  the hard constraints, achieves the function, simpler than current.
- The recommendation is the approach that maximizes simplicity, with its
  reasoning.
- A solution from an unrelated field is applied when one genuinely fits. No
  analogy is forced.
- When cost is in question, the solution is costed from material, compute or
  physical limits.
- The delta against the current approach is explicit: complexity, cost,
  performance, flexibility, what is eliminated, what is new, and what was right
  all along.
- The first implementation steps are named.

## Never

- Restate the current solution's price as the answer.
- Carry a soft constraint or assumption into the rebuild as if fundamental. If
  the operator set a limit the rebuild would break, say so and ask.
- Patch the inherited form when its assumptions are wrong.

## Output

```markdown
## Reconstruction: [Subject]

### Hard Constraints Only
1. [immutable constraint]

### Function to Optimize
[outcome, not method]

### Blank Slate Solutions
**Option A: [Name]**
- Approach:
- How it satisfies the constraints:
- Pros / Cons:

(Options B and C in the same shape)

### Cross-Domain Insights (omit if none applies)
- From [field]: [concept]

### Recommended Solution
**[Option X]** because [reasoning]

### Comparison
| Aspect | Current | Reconstructed | Delta |
|---|---|---|---|
| Complexity | | | |
| Cost | | | |
| Performance | | | |
| Flexibility | | | |

### Eliminated / Added / Kept
- [what was not fundamental] / [what is new] / [what was right]

### Operator Limits This Touches
- [soft constraint the operator set, and the question for them]

### Implementation Path
1. [first step]
```

## Example (upstream's, illustrative)

File storage for a web app. Hard constraints: bytes persist durably, are
retrievable by identifier, fit a known capacity. Options: object storage, SQLite
plus backups, content-addressed storage. Recommended: SQLite plus backups when
the data fits one machine. Eliminated: IAM configuration, CDN invalidation,
network latency. Added: a backup script, size monitoring, and a migration path
for when the limit is hit.

Rebuilds often land in one of three shapes: a component disappears (message
queue → direct calls), the form changes while the function stays (web app → CLI
for technical users), or separate steps merge (microservices → modular
monolith).
