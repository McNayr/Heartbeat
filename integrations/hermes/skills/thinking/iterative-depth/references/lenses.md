# The Eight Lenses

Ordered from concrete to abstract and from commonly useful to specialized, so a
short run using the early ones covers the most ground. Pick what the problem
calls for.

## 1. Literal: surface requirements

- **Question:** What did they explicitly say?
- **Focus:** Parse the exact words. Every stated requirement, constraint and
  preference, with no interpretation.
- **Yields:** criteria for every stated requirement.
- **Prompt:** "List every concrete, testable requirement explicitly stated in
  this request. Do not infer, only extract."
- **Grounded in:** requirements elicitation.

## 2. Stakeholder: who else cares?

- **Question:** Who and what is affected, and what does each need?
- **Focus:** End users, maintainers, administrators, downstream systems, future
  developers.
- **Yields:** criteria for needs missing from the request.
- **Prompt:** "Identify every stakeholder affected by this work. What
  requirement would each add that the requester didn't mention?"
- **Grounded in:** viewpoint-oriented requirements engineering, triangulation.

## 3. Failure: what goes wrong?

- **Question:** What could fail? What would an adversary exploit?
- **Focus:** Assume it exists, then break it: error states, races, security
  holes, data corruption, user confusion, load.
- **Yields:** anti-criteria and defensive criteria.
- **Prompt:** "This ships tomorrow. List every way it fails in the first week.
  Be adversarial."
- **Grounded in:** misuse cases, pre-mortem, STRIDE.

## 4. Temporal: past, present, future

- **Question:** How does this change over time?
- **Focus:** Why the problem exists now, what was tried, what will change.
  Migration, backward compatibility, scale.
- **Yields:** criteria for durability and migration.
- **Prompt:** "What context created this request? What will change in 3-12
  months that could invalidate this solution?"
- **Grounded in:** causal layered analysis, progressive elaboration.

## 5. Experiential: how should it feel?

- **Question:** When this works perfectly, what is the experience?
- **Focus:** Speed, elegance, confidence, trust. The difference between "works"
  and "works beautifully".
- **Yields:** quality-of-experience criteria.
- **Prompt:** "What makes someone say 'this is exactly what I wanted' instead of
  'this technically works'?"
- **Grounded in:** appreciative inquiry, de Bono's red hat.

## 6. Constraint inversion: what if?

- **Question:** What if we removed every constraint? What if we added extreme
  ones?
- **Focus:** Infinite time and resources, then offline, 100 ms, zero
  dependencies. Both directions expose hidden assumptions.
- **Yields:** criteria that show what is truly essential.
- **Prompt:** "Which constraints are we assuming that weren't stated? Remove
  them: what changes? Impose extreme ones: what is essential?"
- **Grounded in:** TRIZ, lateral thinking, reframing.

## 7. Analogical: what patterns apply?

- **Question:** What similar problems have been solved before?
- **Focus:** Other codebases, industries and fields: what worked, and what
  mistakes were made.
- **Yields:** criteria from proven patterns.
- **Prompt:** "What are 3-5 analogous problems in other domains? What criteria
  would their solutions imply here?"
- **Grounded in:** cognitive flexibility theory, cross-domain transfer.

## 8. Meta: is this the right question?

- **Question:** Is the framing itself correct?
- **Focus:** Is the request a symptom of something deeper? Is there a reframing
  that dissolves the problem?
- **Yields:** criteria that reframe or expand the problem definition.
- **Prompt:** "Forget the specific request. What is the underlying need? Would a
  reframing produce a better outcome?"
- **Grounded in:** hermeneutic circle, double-loop learning, soft systems
  methodology.
