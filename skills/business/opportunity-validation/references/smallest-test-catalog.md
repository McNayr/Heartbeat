# Smallest-Test Catalog

Stage 3 of the pipeline: buy the cheapest evidence that would change the
decision. Pick **one** test, write down the pass signal and the end date before
running it, and remember that **anything public is operator-gated** — Hermes
prepares the approval packet (what, where, exact copy, cost, pass signal, end
date, rollback); the operator publishes.

Order of escalation (cheapest and most private first). Move down only when the
cheaper test passed or cannot answer the riskiest assumption. Use
`before-you-build` to name that assumption first.

| # | Test | Answers | Pass signal (write the number down first) | Cost / gate |
| --- | --- | --- | --- | --- |
| 1 | **Problem conversations** (5–10 target users; `interview-script`) | does the pain exist, how do they cope today, what do they pay now | ≥ half describe the problem unprompted with a specific recent instance and a current workaround or spend | free; contacting strangers or posting a request is operator-gated |
| 2 | **Evidence desk check** (`customer-research` mode 2) | is anyone already paying / complaining | ≥ 2 independent paid-demand signals with opened URLs | free; no gate |
| 3 | **Landing page + waitlist** | will strangers raise a hand for the promise | visitor→signup rate against a threshold set in advance (write it down; a typical bar for cold traffic is a few percent), minimum N visitors | domain/hosting/form = spend + publish → gate |
| 4 | **Fake door** (listing, menu item, or "coming soon" button inside an existing channel) | do people click the thing where they already are | click-through on the door vs. neighbours, plus how many leave an email | publish → gate; must be honest ("not yet available"), never a fake purchase |
| 5 | **Store / marketplace page with a demo** (itch.io, Superhive, Play closed test, Steam wishlist) | does the channel's own traffic convert | wishlists/installs/downloads per impression vs. the category's visible baseline | account + fees → gate |
| 6 | **Working prototype shared with five target users** | does it do the job well enough to pay for | ≥ 3 of 5 complete the job without help and ask to keep it / ask the price | private build free; sharing publicly → gate |
| 7 | **Pre-sale** (deposit, pre-order, founding price) | will they pay before it exists | N paid pre-orders at the intended price, refundable, with a delivery date stated | merchant-of-record account + refund path → gate |
| 8 | **Manual delivery / concierge** (do the service by hand for the first buyers) | can the job be done, what does it really cost to deliver | paid engagements completed, hours per unit, repeat requests | contracts/payments → gate |

Rules that keep a test honest:

- **Commitment beats compliments.** Signal = time, reputation, or money spent
  (an intro, a waitlist email with a real address, a deposit). Praise, "I would
  definitely use this", and feature wishes are not signal.
- **Ask about the past, not the future.** "When did you last hit this? What did
  you do? What did it cost you?" — not "would you buy this?". Talk about their
  life, not the idea; the idea stays out of the first half of the conversation.
- **Set the threshold before the test.** A result is pass/fail against the
  number written in the ledger row; moving the bar afterwards is a kill signal
  for the process, not the candidate.
- **Smallest means smallest.** Two hours and no spend (pull the public data,
  rank, pick) beats a landing page; a landing page beats a build. The ledger's
  rank-1 test in pass 1 was exactly that: pull the public breakage list, rank by
  downloads × unfixed × paid analogue, pick two.
- **Reasonable exposure.** "No signal" only counts as a kill after the test
  reached the audience it was designed for (state the channel and the minimum
  N in the packet).
- **No fakery.** Fake doors say so; pre-sales are refundable with a date;
  no fake reviews, no invented numbers, no scraped lists for outreach.

## Approval packet template

```
Candidate:        <ledger row name>
Riskiest assumption: <from before-you-build>
Test:             <catalog #, one line>
Where:            <channel / URL to be created>
Copy:             <exact text, attached or inline>
Cost:             <$ and hours; accounts needed>
Pass signal:      <metric ≥ threshold within N visitors/days>
Ends:             <date>; decision rule: pass → stage 4, fail → Watchlist/Dropped
Rollback:         <take down / refund / close listing>
Needs operator:   <account | publish | spend | legal — tick all that apply>
```

## Provenance and licences

Catalog structure is the rubric's stage-3 list (landing page + waitlist, store
page with demo, prototype with five users, marketplace listing draft) extended
with the standard experiment ladder (conversations → landing page → fake door
→ pre-sale → manual delivery). The "past not future / commitment not
compliments" rules paraphrase Rob Fitzpatrick's *The Mom Test* principles as
summarised in deciqAI/knowledge-skills `the-mom-test` (MIT) and the experiment
ladder in whawkinsiv/solo-founder-skills `validate` (MIT); no upstream text was
copied. Honest-fake-door and refundable-pre-sale rules follow the
`income-generation` core rule (private).
