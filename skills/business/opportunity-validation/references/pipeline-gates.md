# Pipeline Stages, Gates, and Kill Criteria

Ported from Side Gigs `docs/OPPORTUNITY_RUBRIC.md` (2026-11-04),
`docs/AUTONOMY.md`, and `docs/DECISIONS.md` D-006. The gates are the same for
Jobs (services) and Cove (local business); their own `docs/AUTONOMY.md`
files add project-specific hard gates (Cove: Hermes never files, pays,
signs, or submits).

## Stages

| # | Stage | Exit condition | Who acts |
| --- | --- | --- | --- |
| 1 | **Candidate** | ledger row exists with sources | Hermes |
| 2 | **Evidence-checked** | demand and competition verified with opened links; eight scores recorded; band computed | Hermes |
| 3 | **Smallest test** | one test from the catalog chosen, cost and signal threshold written down; **anything public is operator-gated** | Hermes drafts, operator approves and publishes |
| 4 | **MVP build** | time-boxed (default four weeks part-time), own repo, tests where they pay, scope cut to one job-to-be-done | Hermes/operator build; test suite green before the ledger moves here |
| 5 | **Launch** | accounts, merchant-of-record, store fees, legal: **operator-gated** | operator |
| 6 | **Measure** | first dollar, first 10 paying users, refund and support load, time cost; scale, maintain, or kill at 60 days post-launch | both |

Rows are never deleted — only re-staged (`Candidate`, `Evidence-checked`,
`Smallest test`, `MVP build`, `Launch`, `Measure`, `Dropped`, `Watchlist`).

## Approval gates ("anything public is operator-gated")

Hermes may do **unattended**: web research in read-only mode; scoring and
ledger updates; validation plans and decision notes; drafting listing copy,
landing-page copy, pricing tables, launch checklists, outreach messages *for
review*; local prototypes and tests in a sandbox repo; running test suites.

Hermes **stops and asks** before anything that:

- creates an account (stores, marketplaces, payment processors, analytics,
  social, developer programs);
- publishes anything (listings, pages, public repos, posts, comments,
  outreach, emails, DMs, waitlist forms that go live);
- spends money (store/developer fees, domains, hosting, ads, paid data);
- deploys a publicly reachable service or changes DNS/VPS/firewall state;
- is a legal, tax, identity, or business-entity action, or accepts a platform
  agreement;
- uses scraped data or ToS-gray data as a product input;
- claims revenue, users, credentials, or results that are not documented facts.

A smallest test is therefore delivered as an **approval packet**: what will be
published where, the exact copy, what it costs, what signal counts as a pass,
when the test ends, and the rollback (take the page down, refund the
pre-sale). The operator publishes; Hermes measures.

## Preconditions before working a candidate

- The candidate has a ledger row with evidence links (no row, no work).
- Hermes bag status allows it: `NORMAL`/`CAUTION` for research fan-out;
  `CONSERVE` limits work to one local slice; `SAFE_HANDOFF` = stop.

## Stop conditions

- Any step needs an account, payment, legal acceptance, identity check, or
  public post → write the approval packet and stop.
- The evidence check reveals IP/trademark/platform-policy risk → veto; record
  as `Dropped` with the risk named.
- A command is blocked by a Hermes safety gate → report the exact command; do
  not retry via alternates.
- Usage telemetry drops to low/exhausted.

## Kill criteria

- Evidence check finds a strong, liked incumbent at a low price with no gap.
- Smallest test gets no signal from reasonable audience exposure.
- Platform, IP, or legal risk discovered.
- MVP exceeds its time box by more than 50 % without a clear reason.
- 60 days after launch: fewer than 5 paying users and no growth trend.

A kill is a ledger re-stage to `Dropped` with one line of reason; the row,
evidence, and scores stay for the next pass.

## Cross-cutting rules

Legal, ethical, truthful. No scraping against ToS, no trademark squatting, no
fake reviews, no fabricated numbers. The `income-generation` skill's core rule
applies to every lane.
