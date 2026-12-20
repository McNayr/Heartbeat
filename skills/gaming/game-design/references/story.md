# Story design for games

Part of `game-design`. Read it when designing or writing a game's story, cast or lore.

## Procedure

1. Read the game's design for its hooks:
   - what the core loop turns up;
   - what a prestige reset keeps and what it clears;
   - the bosses;
   - the upgrade structure;
   - the archive or log screens.
2. Get his intent in his own words (`brainstorming`), and record them.
3. Offer the structure as release stages, and recommend the first for the base game:
   - one story everyone uncovers;
   - a few key choices with two or three endings;
   - a branching story.

   The later stages go to updates or story DLC.
4. Write the design doc. Cover:
   - the world, and the secret that a late reveal turns on;
   - the player: who he is, and why a reset keeps secrets from him (he forgets; what he recovered stays);
   - the cast: who each is, their arc, their twist, and their place in play, such as an ally who offers a perk path or an antagonist who builds the bosses;
   - the arc mapped to runs and chapters, with run counts marked as estimates for the pacing sim;
   - a tone guide;
   - the delivery hooks for each system;
   - the base-game scope and the anti-goals;
   - open questions, numbered once: the ending's tone, a lead's gender, the names.

   Mark story content you wrote for his reaction `(draft)`, beside brainstorming's other provenance marks.
5. Plan the hooks with the phases they ride on.
6. Plan the writing in passes:
   - the opening (prologue and first chapter) first, so the early game hooks the player;
   - the rest while the later phases are built.

   He approves the design, then each chapter before it ships.

## Rules that shape it

- The story rides the game's own systems, never cutscenes:
  - The early story is cryptic and comes through what the core loop turns up: fragments, logs, files. Every early fragment is true, and none explains itself.
  - Each reset opens a chapter. The reset is also why the player is stronger.
  - People reach out across runs. Allies offer the perk paths, so getting stronger comes from people in the story. Antagonists build the bosses.
- Delivery is text in the interface's own voice:
  - log lines and messages, at most about three lines at a time on a play screen;
  - the full texts in an archive screen;
  - a chapter card at each reset;
  - a name, a portrait and one taunt line for each boss.
- Nothing mechanical needs reading: a player who skips every line still progresses.
- Story text lives in data, never in code: a beat table, with the save recording which beats fired.
  - Each beat has a trigger, a channel and its lines.
  - Triggers are a depth, a file decoded, a boss beaten, a reset count, or time in a run.
  - Leave room in the format for a choice and a flag, so the later stages slot in and DLC adds rows.

## Writing

- Banter carries the fun. Restraint carries the sad parts: short, flat lines and no melodrama.
- Keep the player character unnamed and ungendered, so a romance or a rivalry works for any player. A lead's gender is his call.
- The ending's tone is his call. Ask it as a numbered question.
