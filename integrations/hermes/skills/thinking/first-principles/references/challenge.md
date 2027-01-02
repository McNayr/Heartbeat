# Challenge

Classify every assumption and constraint as hard, soft or unvalidated, and name
the ones worth challenging. Use the classification table in `SKILL.md`.

## Done when

- Everything presented as a constraint (requirements, "we have to..."
  statements, best practices, budget and timeline limits, policy) is listed and
  classified by the test: is it a law of physics, or a choice someone made?
- Every classification carries its evidence. A constraint with no stated reason
  does not count as classified.
- At least one element treated as hard is reclassified, or the analysis says
  that every constraint survived and why.
- Every SOFT constraint is traced to who decided it, why, and whether the reason
  still holds.
- Every ASSUMPTION has its evidence, its counter-evidence and a test that could
  disprove it.
- The "remove it" test is applied to each non-hard constraint, and those whose
  removal unlocks significant value are listed with what becomes possible.
- Hidden constraints, so assumed that nobody stated them ("of course we need a
  database"), get their own list. These are the most dangerous ones.
- It ends with actions: assumptions to validate and how, soft constraints to
  raise and with whom, hard constraints to accept and design around.
- Output is sized to the question. A brief pass returns the classification with
  evidence and the constraints worth challenging.

## Never

- Classify a policy, convention, choice or market price as HARD.
- End with nothing reclassified and no stated reason.

## Output (full run)

```markdown
## Constraint Analysis: [Subject]

### All Stated Constraints
1. [Constraint]

### HARD (physics/reality)
| Constraint | Why it's hard | Cannot be changed because |
|---|---|---|

### SOFT (policy/choice)
| Constraint | Who decided | Original reason | Still valid? | If removed? |
|---|---|---|---|---|

### ASSUMPTIONS (unvalidated)
| Assumption | Evidence | Counter-evidence | Test to validate |
|---|---|---|---|

### Hidden Constraints Found
- [implicit assumption never stated]

### Constraints Worth Challenging
1. **[Constraint]**: [why, and what becomes possible]

### Recommended Actions
- [ ] Validate assumption [X] by [method]
- [ ] Raise soft constraint [Y] with [stakeholder]
- [ ] Accept hard constraint [Z] and design around it
```

## Worked example: "Enterprise Software Requirements"

Illustrative figures. Stated: 10,000 concurrent users, 99.99% uptime, SAP
integration, SOC 2 audit, approved vendor list, 24/7 support, IE11 support.

**HARD:** none identified. None of these is physics; all are choices.

**SOFT**

| Constraint | Who decided | Original reason | Still valid? | If removed? |
|---|---|---|---|---|
| 10k concurrent | Capacity planning | Peak load estimate | Maybe: check actual usage | Right-size infrastructure |
| 99.99% uptime | SLA template | Standard enterprise SLA | Maybe: check actual need | 99.9% = 10x cheaper |
| SAP integration | Finance team | Existing ERP | Yes, but scope negotiable | Simpler integration |
| SOC 2 | Security policy | Customer requirement | Yes, but scope matters | Focus on relevant controls |
| Approved vendors | Procurement | Risk management | Questionable | Better or cheaper options |
| 24/7 support | Sales promise | Customer expectation | Check contract | Business hours might suffice |
| IE11 support | Legacy policy | Old corporate standard | No: IE11 is dead | Modern stack, 30% less effort |

**ASSUMPTIONS**

| Assumption | Evidence | Counter-evidence | Test |
|---|---|---|---|
| "Need 10k concurrent" | Capacity doc | Actual peak: 847 | Check logs |
| "Customers require 99.99%" | Sales said so | No SLA penalties paid | Review contracts |
| "Must support IE11" | 2019 policy | IE11 end of life, 0.1% traffic | Check analytics |

**Worth challenging**

1. **IE11 support**: dead browser; removes 30% of frontend complexity.
2. **10k concurrent**: actual peak is 847; right-size.
3. **99.99% uptime**: 99.9% is likely sufficient at a tenth of the cost.
4. **Approved vendor list**: may exclude better options for no real risk
   reduction.
