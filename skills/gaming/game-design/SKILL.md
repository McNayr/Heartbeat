---
name: game-design
description: "Use when designing game features or story. Stage the scope."
version: 1.0.0
author: Hermes Agent
license: MIT
metadata:
  hermes:
    tags: [game-design, scope, roadmap, story, narrative, prestige, idle, incremental, mobile]
    related_skills: [brainstorming, writing-plans, game-economy-balancing, subagent-driven-development]
---

# Game Design

## When to Use

- He brings a feature idea for a game being built: an ability, a skill tree, player-made combos, a leaderboard, a story.
- You are deciding what a game's first release holds, and the build order that gets there.
- You are designing or writing a game's story, cast or lore, or a story update. Also read `references/story.md`.

Related skills:
- The conversation follows `brainstorming`: intent, approaches, design doc, approval.
- Numbers follow `game-economy-balancing`: pace, prices, reward sizes and the store.
- This skill holds his standing calls for games, and how a new idea enters a running build.

## His standing calls

- **The game first.**
  - No release, outside playtest, store listing, ads or account work until the game is fully playable.
  - He judges a build as a game or a demo, and a demo isn't ready.
  - Phone checks of each landed task go on meanwhile.
  - Store, ads and release are the plan's last phases.
- **Stage big ideas.**
  - When ideas pile up mid-build, propose the smallest version that serves the first release, plus an ordered list for after launch.
  - He takes staging, and sees updates and paid DLC as the home of the richer versions.
  - Offer a structure as release stages, for example one story now, key choices next and branching later. Recommend the first.
- **A restart levels the player up.** A prestige reset keeps something he can see and opens something new, such as a chapter or a perk path, so it never reads as starting over.
- **Depth without typed code.** Player-made builds come from combining what they unlocked, such as perks or rule cards snapped together, never from writing code.
- **Opt-in, never in the way.** Abilities, bonus rewards, ads and story text are all opt-in, and none stops play.
- **Respect the player's time.** Play fits whatever time a day gives, long or short, and nothing needs the player constantly: time away pays, and a run that can go no further says so, with what a reset pays then, instead of leaving him trying.
- **Built for the long term.** He wants a game played for months: always a next goal, upgrade paths in every system, the prestige currency spent on more than power (some cosmetics only it unlocks), and a further prestige layer once the first runs thin. Stage these like any big idea.
- **IP: borrow mechanics, never names.**
  - A work named for tone sets the tone only: take no names, characters, terms or plot from it.
  - Also check the game's own terms against the games whose mechanics it borrows. A lore word that matches another game's page name breaks the same rule.
  - Every name is a placeholder until a trademark check and the project's banned-terms scan.

## How a new idea enters a running build

1. Record his words verbatim in the project's decisions log, in the turn they arrive.
2. Grep the design for the systems the idea touches and for any non-goal it hits, such as an online leaderboard against an offline-only release. The reply can then say where it fits.
3. Reply with:
   - what it would be in the first release, or that it waits until after launch;
   - the order of what's deferred;
   - only the questions he alone decides, each with your pick first.

   Values are estimates until his phone check.
4. On his answer, in one pass:
   - add a design section with provenance marks, pointing to any separate design doc;
   - add a plan phase at task level ("plan in detail when it starts"), placed in the build order;
   - add the decisions-log entry with his words, on the branch that holds the log's newest entry.

   Commit the design and the plan on main by pathspec.
5. A large creative design, such as a story or a world, gets its own design doc through `brainstorming`. He approves it before any of it is built.

## Pitfalls

- A feature that needs its own screen or cutscene competes with the core game for build time, while a hook on an existing system costs a data row. Prefer the hook.
- A small ask that changes an existing screen (buying several at once) need not wait for the larger task that owns that screen.
  - Cut it as its own task on the fewest files.
  - Build it beside the running wave when it shares no file with a running task.
  - Amend the larger task's plan to build on it.
  - When he names a control to copy ("like the bots"), reuse that control's states, labels and code, so the two screens stay one pattern.
- A reward sized from one income source strands when a retune moves earnings elsewhere. Size it from the header's passive income (`game-economy-balancing`, step 6).
- Say what an idea builds on from the shipped build's code, not the design's release table. A system the table places in an earlier release (rule cards, an archive page) may not be built yet, and a note that leans on it promises what isn't there.
- A display that grows with an upgrade (one lane row per level) can outgrow the phone's view late in a run and bury the page's controls under it. Test such a display at its late-game size against the view's height. A growing display goes below a page's controls, never above them.
- Never make a large display that only shows something into a Button. On a phone, a swipe that starts on a Button can read as a tap, even when an emulated-touch test says the swipe scrolls. Make it a plain Control that passes touches on to the page.
- Feedback effects (pulses, rings, shakes) must cover automated actions too, such as auto-strike's or a bot's breaks. If they filter out auto events, the game goes quiet exactly when the player automates, and he reports that the effect never happens. When he asks for feedback on an action, first check the existing effect's event filters (an `if e.auto: continue`) and its strength, before you design a new one.
- When he reports a screen that looks broken, read his save and a screenshot before changing code. A display that grew with his progress looks like a bug and needs a layout fix, not a revert. Offer the layout choices in one single-select question.
- A design amendment written mid-build goes stale wherever a task in flight moves a number. Before naming a value, diff each in-flight task branch against the base (`git diff <base> task-<id> -- <sim dir>`) and read the pending drafts; write a number they move as its rule and constant name, so the landing does not falsify the design.
