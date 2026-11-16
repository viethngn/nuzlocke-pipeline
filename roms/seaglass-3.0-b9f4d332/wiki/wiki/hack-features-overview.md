# Hack Features Overview

**Summary**: What Seaglass changes compared with vanilla Emerald, according to the docs, with links to the topic pages.

**Sources**:
- `raw/pokemon-emerald-seaglass-documentation-v3-0.md`

**Last updated**: 2026-11-17

---

Seaglass is a visual overhaul of Emerald on the pokeemerald-expansion engine (source: raw/pokemon-emerald-seaglass-documentation-v3-0.md, p. 2). The docs describe it as not a difficulty hack: the changes mostly cut grind (source: raw/pokemon-emerald-seaglass-documentation-v3-0.md, p. 2).

## Battle and progression systems

- Gen 1-3 Pokémon plus cross-generation evolutions up to Gen 9, with many species given new types and stats. The values live in `extracted/`, not here (source: raw/pokemon-emerald-seaglass-documentation-v3-0.md, p. 2).
- Fairy type, the physical/special split and other expansion battle changes (source: raw/pokemon-emerald-seaglass-documentation-v3-0.md, p. 2).
- Party-wide EXP Share with soft level caps: see [[exp-share-and-level-caps]].
- Field moves without a move slot: see [[hm-system-revamp]].
- Type effectiveness and types shown in battle; the L button shows more move information (source: raw/pokemon-emerald-seaglass-documentation-v3-0.md, p. 3-4).
- Summary screen: press A to see IVs and EVs, and every Pokémon has at least two perfect IVs (source: raw/pokemon-emerald-seaglass-documentation-v3-0.md, p. 3).
- Following Pokémon in the overworld (source: raw/pokemon-emerald-seaglass-documentation-v3-0.md, p. 2).
- Optional Z-Moves: the Z-Power Ring and Z-Crystals come from the Devon Corporation after delivering Steven's letter. The docs call it fully optional (source: raw/pokemon-emerald-seaglass-documentation-v3-0.md, p. 2-3).

## Quality-of-life

- R toggles auto-run (source: raw/pokemon-emerald-seaglass-documentation-v3-0.md, p. 3). The executor must check position after a move, because one input can move more than one tile.
- Pokémon Box Link gives PC access anywhere; a Scientist in the Slateport Pokémon Center gives it after beating Wattson (source: raw/pokemon-emerald-seaglass-documentation-v3-0.md, p. 4 and 21). The item is also listed in `extracted/script_events.json`.
- Shiny odds are 1/4096 and there are two Shiny Charms: see [[shiny-charm-quest]].
- Item merchants: stat and evolution items at a few towns, and a stand in Petalburg whose stock grows with each badge. It sells battle items such as Ability Capsules, EXP Candies, stat feathers, Choice items and vitamins. Stock details are in `extracted/script_events.json` shop entries (source: raw/pokemon-emerald-seaglass-documentation-v3-0.md, p. 22).
- Nature Mints are sold at the Pretty Petal flower shop on Route 104 (source: raw/pokemon-emerald-seaglass-documentation-v3-0.md, p. 22).
- Pacifidlog Town can be reached from Slateport: an NPC with a Kirlia by the Pokémon Center helps after Team Aqua is beaten in the Museum (source: raw/pokemon-emerald-seaglass-documentation-v3-0.md, p. 3).
- Contests: the Contest Hall moved to Verdanturf Town and the Battle Tent to Lilycove, so contests are available early. An NPC in the Verdanturf hall resets a Pokémon's Sheen (source: raw/pokemon-emerald-seaglass-documentation-v3-0.md, p. 3).
- Game options (level caps, Hard Mode and others) are in a book on the player's desk: see [[hard-mode-and-options]].

## Minigames and side systems

- [[scuba-safari]], [[pinball-minigame]], [[wishing-well-and-wishing-stars]], [[dexnav]].
- Legendary side-story: [[legendary-quests]].
- In-game cheat codes: [[cheat-codes]] (forbidden in challenge runs).
- Extra Pokémon: [[easter-egg-pokemon]].

## Nuzlocke notes

Features that bypass the rules of a Nuzlocke (cheat codes, the Wishing Well's random Pokémon, gift eggs) need a ruling in `rules.yaml`. The pipeline's feature survey is `hack_features.yaml` at the ROM folder root.


## Related pages

- [[cheat-codes]]
- [[dexnav]]
- [[exp-share-and-level-caps]]
- [[hard-mode-and-options]]
- [[hm-system-revamp]]
- [[seaglass-documentation-v3-0]]
