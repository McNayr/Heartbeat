# Explanatory Selection

Rank candidates and advance only those that give a comparatively hard-to-vary
causal explanation of the target.

## Done when

- Every candidate has all eight parts below, with the target defined
  independently of the candidate's own vocabulary.
- Every candidate reports an outcome for all five stress tests in
  `hard-to-vary.md`.
- Explanatory quality is ranked separately from empirical support and from
  rhetorical appeal.

## Never advance a candidate that

- only restates labels
- explains only report, access, attention or integration when the target differs
- invokes an unfalsifiable intrinsic property
- declares an identity with no causal consequences
- keeps its fit through arbitrary after-the-fact changes

## Output: eight parts per candidate

1. **Target:** phenomenon and observations.
2. **Causal core:** short chain from mechanism to outcome.
3. **Necessary roles:** each core component, relation or parameter and its job.
4. **Counterfactuals:** effects of ablation and parameter substitution.
5. **Rival comparison:** a simpler or serious rival, and a target observation it
   does not explain.
6. **Risky prediction:** an outcome that could demote or falsify the candidate.
7. **Cross-context behavior:** predictions across states, perturbations,
   development, failure or recovery.
8. **Remaining residue:** what is still unexplained.

Return the ranked survivors with these parts, the stress-test outcomes, and a
hard-to-vary score with its reason. If none survives, say so.
