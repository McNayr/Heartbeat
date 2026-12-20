---
name: opportunity-validation
description: "Use when scoring or testing a business idea. Evidence first."
version: 1.0.0
author: Hermes Agent
license: MIT
platforms: [linux, macos, windows]
metadata:
  hermes:
    tags: [business, validation, opportunity, rubric, scoring, smallest-test, side-gigs, jobs, cove]
    related_skills: [before-you-build, customer-research, interview-script, market-sizing, competitor-analysis, pricing, launch, income-generation]
---

# Opportunity Validation

## Overview

Score a product, service, or local-business idea against the Side Gigs
rubric (eight criteria, /40), decide validate / watchlist / drop, and design
the smallest test that would change the decision.

**Core principle:** evidence that someone already pays for, or visibly
struggles without, the thing comes before any score. "Nobody has built this"
is a warning, not a selling point.

**Triggers:** "validate", "score this idea", "is this worth building",
"smallest test", "should we pursue", a new ledger candidate in Side Gigs,
Jobs, or Cove.

## Workflow

1. **Row first.** Confirm the ledger row exists with sources
   (`references/report-format.md`). No row → create it as `Candidate`; no
   work beyond research until it exists.
2. **Evidence check.** Hunt the demand and competition evidence the rubric
   accepts (`customer-research` mode 2, `competitor-analysis`,
   `market-sizing` for the bottom-up number). Open every URL you cite; a
   snippet is not an opened page. Unverifiable claims go in **Could not
   verify**.
3. **Score.** Eight criteria 1–5 with one-line justifications against the
   anchors in [references/rubric.md](references/rubric.md). Buildability is
   scored against the operator's *verified* skills only; when the brief or
   the user profile shows relevant experience that list lacks (hands-on
   repair work for a hardware idea), keep that score, add one sensitivity
   line saying whether crediting it would change the band, and list it as a
   profile gap for the operator to confirm. Physical products (engines,
   lithium batteries, kits) also get the veto checks in `rubric.md`. Then run
   `python3 scripts/score.py --scores d,g,b,dist,m,maint,risk,fd --name "<x>"`
   (absolute dir: `skill_dir` from `skill_view`) — it applies the bands and
   the veto; it never picks scores.
4. **Band → action.** 32+ validate now; 24–31 watchlist with one cheap
   evidence check; <24 drop and keep the row. Any legal/ethical doubt (or a
   legal/IP/platform-risk score of 1) vetoes regardless of total.
5. **Smallest test.** Name the riskiest assumption (`before-you-build`), pick
   one test from [references/smallest-test-catalog.md](references/smallest-test-catalog.md),
   write the pass number and end date **before** running it, and deliver an
   approval packet. **Anything public is operator-gated**
   ([references/pipeline-gates.md](references/pipeline-gates.md)).
6. **Report.** Per-candidate section in the project's `docs/research/`
   report, top 3 and why, rejected ideas, could-not-verify list; re-stage the
   ledger row. Pricing of the eventual offer: `pricing`; launch plan: `launch`.

## Quick reference

| Total /40 | Band | Next move |
| --- | --- | --- |
| 32+ | validate | smallest test (gated if public) |
| 24–31 | watchlist | one cheap evidence check, re-score |
| <24 | drop | keep the row, note why |
| any, with legal/ethical doubt | **veto → drop** | name the risk in the row |

Ledger score order: demand / gap / build / distribution / monetization /
low-maintenance / low-risk / first-dollar.

Stages: Candidate → Evidence-checked → Smallest test → MVP build (4-week box)
→ Launch (operator) → Measure (60-day scale/maintain/kill). Rows are never
deleted, only re-staged.

## Approval gates (what Hermes does unattended)

Research, scoring, ledger rows, drafts of copy/pricing/checklists/outreach
*for review*, local prototypes and tests. Everything else — accounts,
publishing, spending, deploying, legal/tax/identity, contacting people,
posting, claims about results — stops at an approval packet (what, where,
exact copy, cost, pass signal, end date, rollback). Cove adds its own hard
gates (no filing, paying, signing, submitting).

## Rationalizations to refuse

| Excuse | Reality |
| --- | --- |
| "Nobody has built this — huge gap." | Usually a non-market. Gap scores need abandoned/hated/overpriced incumbents **and** demand signals. |
| "One Reddit thread was very enthusiastic." | A single post is not evidence; find paid incumbents, complaint volume, search intent, or manual workarounds. |
| "It scored 31 — round up to validate." | 31 is watchlist. Buy one cheap evidence check instead of a build. |
| "The legal risk is only a 2, the total is 36." | A 1 vetoes; a 2 is a named risk that goes in the row and the stop conditions. Never average away doubt. |
| "I'll just post the waitlist page, it's harmless." | Publishing is operator-gated. Write the approval packet. |
| "The operator probably knows Blender / has the hardware." | Open questions in `OPERATOR_PROFILE.md` are unknowns; score buildability on verified skills only. |
| "Delete the dropped row to keep the ledger clean." | Rows are never deleted; the next pass needs the reason. |
| "The snippet already shows the install count." | Open the page. Unopened = Could not verify. |

## Red flags

Scores without URLs · a 5 justified by adjectives · the test designed after
the result · "we" excitement in a demand justification · any number about
revenue, users, or credentials that is not a documented fact · a public step
taken without a packet.

## Files

- [references/rubric.md](references/rubric.md) — criteria/anchors, evidence rules, bands, cross-cutting checks, veto, physical-product veto checks, monetization, hunting grounds
- [references/pipeline-gates.md](references/pipeline-gates.md) — stages, approval gates, stop conditions, kill criteria
- [references/smallest-test-catalog.md](references/smallest-test-catalog.md) — eight tests, pass signals, honesty rules, approval packet template
- [references/report-format.md](references/report-format.md) — report sections, ledger row templates, script usage
- `scripts/score.py` — bands + veto; tests: `python3 -m unittest scripts/test_score.py`

Related: `income-generation` keeps the money-lane policy and routes here for
the method; `before-you-build` is the pre-mortem inside step 5.
