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
