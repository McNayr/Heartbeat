# Research Report and Ledger Row Formats

From Side Gigs `docs/OPPORTUNITY_RUBRIC.md` ("Research Report Format") and
`docs/OPPORTUNITY_LEDGER.md` ("Row Template"). Reports are raw research:
nothing enters a ledger until the main session (or operator) has verified the
file and spot-checked at least two evidence links per top candidate.

## Discovery / validation report

Path: `docs/research/YYYY-MM-DD-<lane>.md` in the consuming project. One
section per candidate, in this order:

1. **Name** and **one-line pitch**
2. **Target buyer**
3. **Demand evidence** — links that were opened, one line each on what the page shows (counts, prices, dates)
4. **Incumbents and their weaknesses** — links, price, rating/review count, last update
5. **Monetization and price point** — model + the number people already pay
6. **MVP scope** — part-time weeks, against verified skills only
7. **Distribution channel** — and the payment path (merchant-of-record?)
8. **Risks** — platform, IP/trademark, legal, maintenance, support
9. **Smallest test** — catalog entry, pass signal, cost, gate
10. **Eight scores with one-line justifications**, in ledger order, then **total /40** and the band (`python3 scripts/score.py --scores …`)
11. **Could not verify** — every claim without an opened URL
12. **Approval gate** — what the operator must do before stage 3/5

The report ends with **Top 3 and why**, then **Rejected ideas** (one line each,
so they are not re-researched next pass).

Report rules: every number has a URL the author opened; a search snippet is
not an opened page; primary pages beat listicles; nothing is asserted about
revenue, users, or credentials that is not a documented fact.

## Ledger row

```
### Opportunity: NAME

- Date added:
- Lane:
- Target buyer:
- Demand evidence (links):
- Incumbents and gap (links):
- Monetization and price point:
- MVP scope (part-time weeks):
- Distribution channel:
- Risks:
- Smallest test:
- Approval gate:
- Scores (demand / gap / build / distribution / monetization / low-maintenance / low-risk / first-dollar):
- Total /40:
- Stage and decision:
- Follow-up:
```

Table form (used by the Side Gigs ledger): Rank | Candidate | Lane |
Score /40 | Stage | Demand evidence | Incumbents / gap | Monetization |
Smallest test | Approval gate | Decision. Mark evidence as **Verified** only
when a human session opened the page; everything else is "report-only".

## Jobs-style row (services, cashflow)

For a service or gig lane the Jobs ledger adds: Category, Legal/ethical notes,
Capital required, Time-to-cash estimate, Operator fit evidence, First smallest
no-side-effect test, Approval gate, Score vector
(`legal / speed / no-cost / fit / low-risk / usage-efficiency`, each 1–5),
Decision, Follow-up. Keep the eight-criterion score alongside it so the two
ledgers stay comparable.

## Scoring with the script

```bash
# text, ledger order: demand,gap,build,distribution,monetization,low-maintenance,low-risk,first-dollar
python3 scripts/score.py --scores 5,4,4,5,4,3,4,4 --name "Blender 5.x add-ons"
# JSON in, JSON out (for a report generator)
printf '%s' '{"name":"x","scores":{"demand":5,"gap":4,"buildability":4,"distribution":5,"monetization":4,"low_maintenance":3,"low_risk":4,"first_dollar":4},"legal_ethical_doubt":false}' \
  | python3 scripts/score.py - --json
# force the veto when the doubt is not captured by the low_risk score
python3 scripts/score.py --scores 5,5,5,5,5,5,3,5 --veto --name "needs scraped data"
```

Exit code 2 means the input was malformed (not eight integers 1–5); the band is
never guessed from partial input.
