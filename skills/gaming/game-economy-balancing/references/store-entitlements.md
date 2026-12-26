# Store items and ownership

Part of `game-economy-balancing`. Use when building a game's store model, its shop page or a billing backend.

## The model

- Keep what was bought apart from what is owned.
  - Save the set of items bought, and answer ownership with one query, `owns(item)`.
  - Derive a bundle's contents inside `owns()`, never by granting extra items at purchase time. A restore rebuilds the bought set from the platform's list, and extras granted at purchase vanish with it.
- Every reader asks `owns()`, never the saved set. That covers the shop's owned marks, the item effects and the cosmetics unlocks.
  - Write that contract into the plan where the model is defined, so every later task's brief carries it.
  - A later check on the raw set locks bundle owners out of what they paid for.
- Before writing the one-line texts, check each bundle's contents against the standalone items. When a bundle contains a standalone item's content, the bundle owns that item and both texts say so. Otherwise a bundle owner can pay twice for the same thing.
- The saved set is editable by hand, so the platform's purchase list is the authority.
  - When a purchase query succeeds, the bought set becomes exactly that list, and refunds drop out.
  - A failed or offline query changes nothing.
- One product id per item. Adding an item touches every list of ids: the platform query, his store-console steps and any constraints table. After adding one, grep the plan for the old count.
- The bought set lives outside whatever a prestige or reset clears. Test that the real reset keeps it. Before the reset exists, reset everything else to a new game's values, check that the items stay, and write the duty into the reset task's plan text.
- Saving the set bumps the save format, with a migration from the previous version. An older build that meets the newer format must refuse to save, never silently drop the field.

## Item effects

- Apply every item's effect from `owns()` in one function the app calls at boot (before the offline catch-up, so time away pays at the owned rate), after each purchase, after each restore, and after each query that rebuilds the bought set. A refunded item's effect then goes off at once, not at the next launch.
- An effect held on the game-state object (an income multiplier) is derived, never saved. Any code that swaps that object (an import, a reload) applies the effects again, since a fresh object holds the default.
- A switch the effects set from ownership (auto-strike) overwrites any temporary state written through the same switch, such as an ability that pauses it, at the next purchase or restore. Keep the pause as its own state and derive the switch from both.

## Offers and fairness

- No offer in the first session.
  - The first session is the first launch, until the app closes.
  - On a phone the process can live in the background for days, so that rule alone can hold offers, and any reward gated on them, back for many sittings. End it also at a long break, judged on the time away the resume's catch-up pays, and pin both edges through the resume path. A load ends it at any length, so below the break a background stay and a kill-and-relaunch still differ. Seen: a design amended to a 30-minute break after its playtester called the offer-gated chips "such a rarity" (`task-22.9a-review.md`, check 3).
  - A launch that loads a save, or imports one from an export code, is past it: the player has played before.
  - A prestige does not restart it.
  - The shop entry is a place, not an offer, so it can show from the start.
- The fair-money rule (everything sold has a slower free path) covers what changes play. Cosmetics can be sold only. A paid-only play effect is his call, and the free-path test names it as the exception.
- Test the free-path rule as a partition (`test-driven-development`):
  - every item sits in exactly one bucket: has a free path, cosmetic, or named exception;
  - each bucket's members are pinned;
  - a mutant that moves one item between buckets must fail.

## Before his accounts exist

- Build against a fake store backend in dev builds only, behind the build's dev feature flag.
  - Label it TEST STORE on the page and beside every price.
  - Let it keep its own list of purchases in user storage, so purchase, failure, cancel and restore all have tests.
- Prices in the fake are estimates. His store console sets the real ones.
