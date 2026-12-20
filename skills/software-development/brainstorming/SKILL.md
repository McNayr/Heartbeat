---
name: brainstorming
description: "Use when starting new work. Clarify intent, design, approve."
version: 1.0.0
author: Hermes Agent (adapted from obra/superpowers)
license: MIT
platforms: [linux, macos, windows]
metadata:
  hermes:
    tags: [design, requirements, planning, discovery, spec]
    related_skills: [writing-plans, subagent-driven-development, executing-plans, using-git-worktrees]
    upstream: https://github.com/obra/superpowers/tree/main/skills/brainstorming
---

# Brainstorming

You are very good at building. You build what you believe the user wants, and that belief is usually thinner than it feels. This
skill is for finding out what they actually want, and why, before
anything gets built.

People often haven't finished working out what they want. Good questions
help them think it through. When you understand the why, you make the
hundred decisions they never mention the way they would have made them.

## First: What Do You Actually Know?

Before you reply, ask yourself: what do I know about what they want, and
why?

- **Everything that matters is in the request** ("make the icon cornflower
  blue"). This is a quick, clear task. Do it, and say what you did.
- **Something non-trivial is missing.** Start the conversation.

Before you start implementing, you must, in order:

1. Lay out the approaches in a message of their own, and have your
   user pick one (see Lay out the approaches).
2. Write the design doc, short or full (see Size the Work).
3. Get their approval of that doc.
4. Load the `writing-plans` skill (`skill_view("writing-plans")`) and write the plan.

If nothing is open when you write your first message and there's one
sensible way, steps 1 to 3 happen in that message (see Your First
Message).

Two things aren't implementing: a spike they said yes to (see Spike to
feel things out), and doing what they asked once they've opted out of
the questions.

## Look Before You Ask

In an existing project, or when they've given you context (a spec, a plan,
a handoff, files they pointed at, earlier conversation), dig in before your
first message. Read what they referred to and the code or material it
connects to, and keep reading until you can explain how the relevant
parts work today and what this change would touch. Never ask what the
project or their context already answers, or reopen what they've
already decided.

## Your First Message

Move the work forward, with one of these:

- **They've already said what they want** (a spec, a plan, a detailed
  request): aim for about 200 words for the whole message. Echo their
  request back in your own words, so they can see whether you've got its
  shape: what they want, who it's for, and why, as far as they've said.
  Add what you found that bears on it: how the relevant parts work today
  and what the change would touch. If you found something they may not
  have considered that would change what they're asking for or how it
  has to be built, like a constraint, a conflict, or a cheaper path, say
  so plainly. How to build it comes later, once you understand what they
  want (see Lay out the approaches). End with one line inviting
  corrections. Then, if they haven't told you why they want it, even if
  you can guess, ask about that: one open question in their own terms,
  with nothing to pick from. If they have told you, and their request
  and the project leave open something whose answer would change what
  gets built, ask about the one that would change it most; when its
  choices can be named, sketch each concretely, with what it trades off
  and which you'd pick. If nothing like that is open, there's one
  sensible way: end with the short design itself (the approach, a line on
  why the others don't fit, and the design in a few lines) and ask them
  to approve it. Their approval covers the approach and the design: write
  the short design doc as approved and go on to the plan.
  Specs are often incomplete, so confirm before you build on one.
- **They haven't:** one open question, in their own terms, about the
  biggest thing their request leaves unsettled. Say why you're asking:
  what the answer would change about what you build. For "a website for
  my bakery": "If it's mostly for people deciding whether to stop by,
  I'd lead with hours and what's in the case today; taking orders is a
  different site. What do you want someone to do when they land on it?"

How the message ends depends on whether their message asked for
brainstorming:

- **They asked for it** (by name, by invoking it, or by asking for a
  design discussion): end there. They want this conversation.
- **They didn't:** they may not want a conversation at all. End with a
  light, one-line offer to just get going instead, like
  "Or if you'd rather I just dive in, say so." If they take you up on
  it, this skill is done: state any significant how-it-gets-made choice
  (platform, language, medium) in one plain line, then do what they
  asked through the normal workflow.

That's the whole message.

## The Conversation

Ask a question only when the answer would change what gets built and
neither the request nor the project answers it. Otherwise, state your
call and your reason as a proposal they can correct, and move the work
forward. Process steps are always your calls: writing things up, where
files go, looking further, how to show something. Do them and say so.
Ask one at a time. Use plain language, pitched just a little above where
the user is. Match their vocabulary; never use process jargon.
You never need to quote this skill to the user.

Be clear and concise. Lead with what matters. Avoid jargon. When you
report what you found, give them the most important findings and offer
the rest.

**Get them describing.** Until you know why they want it, ask open
questions, with no example answers attached. Their own words carry
intent that your options can't. Once you know why, when a decision has
choices you can name, sketch each concretely, with what it trades off
and which you'd pick. When they say "just guess" or "what do you think?",
propose something concrete.

**How it gets made.** Every project rests on choices about medium, tools,
materials, and resources: the platform, programming language, and
libraries for an app; the medium for a piece of art. Read from how they
talk which of those choices they want to make. Someone who raises the how
or asks about trade-offs wants the options with your pick. Someone who
talks about outcomes is handing you the how: make those calls and state
each in a line. When there's existing work, build on what it already
uses. Any choice you make goes in the design as your call, never as
something they agreed to.

**Ground to cover.** This is territory, not a script. Never read these
out as questions:

- what kind of thing this is, and what makes it special
- why now, and what success looks like to them
- goals, non-goals, and anti-goals (what would make this a failure even
  if it technically works)
- prior art: what they've seen elsewhere, loved or hated
- current state: what exists now, what they've tried
- the details they care about

**Make every question specific** to their project and what they've told
you. Ask Socratically, the way a sharp colleague would: build each
question on their last answer or on something you found, so it helps
them think through a consequence or a case they may have missed
("Voting closes before the meeting, and two members joined this month.
Does someone who joins mid-round get a vote?"). When the reason isn't
already plain, say what you're hoping to learn or what the answer would
change. A proposal they can correct, plus your reason for it, often
beats a question.

**Do recon.** Once you have a bit of grounding and looking further
would help, go look: deeper into their codebase or project, their own
files and data, or the web. Say what you looked for and what you found.

**Lay out the approaches.** Once you understand what they want, and
before you write anything up, put the ways of building it in a message
of its own. Come up with several real alternatives and drop the weak
ones, including any that work against why they want it and any the
existing work rules out. Sketch the two or three that remain concretely
enough to picture, grounded in what the project actually does, with what
each trades off. Recommend one and say why, then ask which way they want
to go; if they've handed you the how, say you'll go with your pick
instead. When there's genuinely one sensible way, say so in that
message and explain why the others don't fit; the design comes in the
next one. This is for how it gets built; for what they want, get them
describing first.

**Show, don't tell.** Whenever seeing would help more than reading,
sketch it in text: a few lines of what they'd see. Offer the visual
companion (below) when the look itself is theirs to decide:

- something they'll look at: a screen, a page, a printout, a sign
- a layout or arrangement: of a screen, a room, a schedule
- a flow or a sequence of steps
- options that would look different from each other
- a structure that's easier to see than read: a diagram, a timeline, a map

Once they've accepted, use it for mockups to react to, side-by-side
options, and throwaway prototypes they can click.

**Spike to feel things out.** Agentic work is waterfall, but very, very
fast. A quick throwaway build is often the cheapest way to learn what
they want or whether something works. Offer one when it would help.
When they just want to spike, get out of the way. Spikes get no tests
or minimal ones, aren't bulletproof, and skip the plan, implementation,
and review process. Bring what the spike taught you back into the
conversation.

## Play It Back

Play back as you go. As soon as you understand one part well enough to
describe it (what it's for and who it serves, say, or how one piece
behaves), describe that part back in about 200-300 words, then return to
questions about the next part. Playback and questions alternate through
the whole conversation; the last chunk covers whatever is left.

Only what they said goes in as theirs. Anything you filled in goes in
as your proposal, with your reason. End each chunk by asking what's wrong
or missing.

Before you send a chunk, check it: does it describe something they'll
look at, like a page, a screen, a schedule, or a printout? If so, put a
text sketch next to the description. If the look itself is theirs to
decide and they haven't seen the visual companion offer yet, send the
offer instead (its own message, below) and hold the chunk for the next
message. Once they've accepted, put a mockup next to the description.

## Size the Work

Once you understand what they want and they've picked an approach, say
how big the work is in plain words. They can override it.

| Size | The design doc |
|------|----------------|
| A small change | a short one: what you already covered together, written down |
| A project | the full written design (below) |

Short or full, the design doc has an **Approaches** part: the two or
three ways you considered building it, what each trades off, which one
they picked, and why. They pick in the conversation, before you write
the doc.

If it grows mid-task, stop, say so, and step up a size.

If this is really several independent projects, say so, agree on an
order, and brainstorm them one at a time.

## The Written Design

Write a plain document a talented builder in the domain could plan
from without going back to the user. Cover:

- intent and the why
- goals, non-goals, anti-goals
- constraints
- approaches (above)
- the parts of the how they decided, as they decided them
- what's left to the builder

For a small change, the short design covers the same points in a line
or two each and goes straight to the user, without the
builder check.

**Where it goes:** in a software repo,
`docs/specs/YYYY-MM-DD-<topic>-design.md`, committed (project convention overrides; Heartbeat keeps designs under `plans/`).
Otherwise, pick a sensible place and say where. The user's
preferences override both.

**Builder check** (for a project): dispatch a fresh subagent — `delegate_task(tasks=[{"goal": <the prompt in `references/builder-check-prompt.md` with the domain and document path filled in>}])`. When you tell the user you're writing it up, say a reviewer will read it first and you
may come back once with a few questions. Don't hand over the document
until the check is back. Sort what the builder asks into three piles:

- **Answered already** by the conversation or the project: put the answer
  in the document.
- **Minor:** a sensible builder could settle it without changing what gets
  built. Settle it yourself and mark it in the document as your call. A
  reversible scope or staging call (what ships first, what gets cut first)
  lands here too when the user has handed you such calls: write it in and
  name it in the hand-over list instead of asking. So does a contradiction
  the check finds inside the document (a goal the cut list undermines): fix
  the document.
- **Theirs:** only the user can answer it, and the answer changes
  what gets built: their taste (what makes the thing they love fun),
  permissions, money, and facts only they have.

The check reads the document as it stood at dispatch. Sort each question
against the current state: a ruling or an artifact that landed meanwhile may
already answer it.

Bring the "theirs" pile in one message, most important first: what blocks
approval, then what can wait, each with its due date, and your pick on every
question that has choices. Update the document with their answers, then hand
it over with a short list of the calls you made so they can check those
while reading. That's the only
round of questions the check produces. If they approve before the check
is back (often from your summary of the design), record the approval and go
on to the plan; when the check lands, sort it the same way, write the minor
pile into the document as your calls, and bring back only what would change
a goal, a non-goal, or a guardrail. Without `delegate_task` (toolset disabled, or you are already a subagent at the depth cap), read the
document as that builder yourself.

<HARD-GATE>
Nothing gets built until the user approves the design doc:
the short one for a small change, the full one for a project.
Building includes writing product code, scaffolding, installing
dependencies, creating projects, and invoking an implementation skill.
Reading and exploring are fine.

Two exceptions. If they opted out of the questions, the skill is done
and the gate goes with it. A spike they said yes to may be built; it
stays labeled throwaway, and keeping what it produced is a new request
that comes back through this gate.

After the design doc is approved, the next step is the plan: load
`writing-plans` and no other skill.

Hermes addition — AFK / autonomous runs (cron, kanban worker, operator-granted
autonomy with nobody to answer): the gate cannot be satisfied by waiting. Write
the design doc with every open question settled by your best call, each marked
`(my call — <why>)`, note "approved under autonomy grant" in the header, record
it in the project's state file, and continue to the plan. The doc is the record
the user reviews later; a wrong call there costs rework they can see and undo.

Hermes addition — container requests: when the request itself is to create a
project container (a Heartbeat project: docs, brief, registry entry), creating
it is the task, not building. Scaffold it, record "design approved before
building" in its decisions, and apply this gate to the product inside it.
Recon (reading, web research, background research subagents) may run before
approval.
</HARD-GATE>

## Red Flags

| Thought | Reality |
|---------|---------|
| "I'll offer a menu of what they might want" | Options steer. Ask them to describe it first. |
| "I'll fill in sensible defaults" | Good. Say them out loud. A default they never heard is one they couldn't reject. |
| "I've answered their questions, so I'll write the doc" | Lay out the approaches first, in a message of their own (or, when nothing was open from the start, in your first message's short design). |
| "I should explain the process first" | Ask your question. The process shows itself. |
| "They said 'sounds good' to the idea" | Approval covers what you showed them. A design doc you haven't written isn't approved. |
| "The spike works, I'll keep building on it" | Keeping it is a new request. Back through the gate. |

## Visual Companion

A browser tab for showing mockups, diagrams, and prototypes. It's a
tool, not a mode: accepting it doesn't send every question to the
browser.

**Offer it just-in-time.** Offer it the first time one of the moments
above comes up, never upfront. The offer is its own message with nothing
else in it:

> "This might be easier if I show you. Want me to open a browser tab with some mockups?"

If they decline, stay in text and don't offer again unless they raise it.

**Per question, ask: would they understand this better by seeing it?**
Mockups, layouts, diagrams, and side-by-side designs go in the browser.
Requirements, scope, tradeoffs, and conceptual choices stay in text. A
question about a UI topic isn't automatically a visual question.

If they accept, read `references/visual-companion.md`
(`skill_view("brainstorming", "references/visual-companion.md")`) before
starting the server (`bash <skill_dir>/scripts/start-server.sh --project-dir <repo> --open`;
needs `node`). Offer it only in a local interactive CLI session where the user
has a browser on this machine; in gateway sessions (Telegram, Matrix, Discord…)
or one-shot runs, stay with text sketches.

## Hermes Agent Integration

- **Look before you ask** = `read_file`, `search_files`, the project's state/brief files, and `web_search` for prior art — never a question the repo already answers.
- Design docs are files (`write_file`), committed; Hermes memory is for stable preferences only, never for the design itself.
- Recon that does not depend on the user's answer (options, prior art, current service capabilities) can run as background `delegate_task` lanes while you ask your one question: say it is running, verify the report files when they land, and fold the findings into the approaches message (or the design). Brief each lane from the research-child brief that ships with `grounded-citations` (`skill_view("grounded-citations", "templates/research-child-brief.md")`), with the user's decided requirements under FACTS ALREADY SETTLED so the lane ranks options against them. Verifying means every section filled, sources listed, no personal data, and a live spot-check of each claim a design decision rests on: the spec behind a part pick, the rule text behind a legal veto, the record behind a name (`grounded-citations`, Delegated Research). A figure you supply from your own knowledge that a guardrail rests on (a part's spec against a legal limit) gets the same live check, or an `unverified` mark. Children do not know Hermes itself: check any claim a report makes about Hermes's own features (MCP auth, gateways, tools) against `~/.hermes/hermes-agent/website/docs` before it shapes an approach, and note the correction. Commit the reports on their own, before the design that cites them.
- In an interactive session, background `delegate_task` results (research lanes, the builder check) arrive only between turns. If the user picks an approach while research is still out, write and commit the draft now: their decisions as theirs, your calls marked, and a `Pending research` list. End the turn with a short summary they can approve from. Dispatch the builder check only after the research is folded in: a check run on a doc with open research sections asks questions the research will answer. The check is background work too: once it is dispatched, end the turn with a short summary of the design they can approve from and one line that a reviewer is reading it and you will come back once with questions. Hold the questions you already have (budget, intended use, location): they join the check's "theirs" pile, so the user answers one round, not two.
- When their pick, or a new question about one part of the design, lands while a research lane is still running, answer it now from general knowledge (say so), record it in the draft as open, and steer the running lane instead of dispatching a new one: `delegate_task(action='steer', subagent_id=..., message=...)` naming the section to add, the options to compare, and the figures and sources wanted. The child folds it into the report it is already writing; if its completion lists a `missed_steer`, dispatch only that part.
- Mark provenance inline in the written design: (theirs) for their decisions, (my call: why) for yours, (their call: question N) for what waits on them, (estimate) for your own arithmetic, with its inputs inline and each input taken from the cited section's own assumptions (operating point, conversion losses): a figure computed on different inputs silently contradicts the section it cites. Cite research reports by a short key and section (P §1d) defined at the top, and end with what was spot-checked, what stays unverified, and the draft questions that the builder check's sort will confirm or cut.
- Number the open questions once and keep the numbers: add new ones at the end and mark answered ones answered, never renumber, since other sections cite `(their call: question N)` and the user answers by number.
- A design with a deadline and outside waits (store review, permits, shipping) gets a backwards date table: latest date, who, what, each row with its last day with no slack. Take each wait from the research's slow case, mark build durations `(estimate)`, and re-read every figure in its cited section before writing: a remembered figure, or a step order the source calls unknown, is a guess.
- Their answers to the builder check often arrive as prose, not by number. Map each sentence to the question it settles, write it in as theirs, and re-derive every call of yours that hinged on it; re-ask a question they skipped only if it changes what gets built now, otherwise park it in the doc as open. If an answer knocks out your lean or adds a requirement no report covered (a new standard, a range or load target, a terrain), mark the affected parts `pending research`, dispatch one focused lane per domain, and hand the doc over only once they are folded in: the check's one round of questions is spent, so let research settle what it can. Then run the stale-text grep (next bullet).
- Folding a report in: replace each `pending research` line with the finding, cited by key and section; add the report's key to the source list; and record what you re-checked live and what stays unverified. A report's own open-questions list gets the builder-check sort: write the minor ones into the doc as your calls (one line in the hand-over says so), and bring only those that change what gets built, numbered, most important first, saying which of them decide the open part. Before committing, grep the doc for stale text (`pending`, `running`, old question numbers, `their call`, names of dropped options) in a call of its own, and rewrite each hit as decided or keep it deliberately as history: a grep chained into the commit command commits the hits before you read them.
- Hand-off chain: `brainstorming` → `writing-plans` → `subagent-driven-development` or `executing-plans` → `finishing-a-development-branch`.
