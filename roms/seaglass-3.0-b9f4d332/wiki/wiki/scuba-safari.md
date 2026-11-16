# Scuba Safari

**Summary**: Pacifidlog Town's underwater minigame: rules, scoring and rewards, including HM Waterfall.

**Sources**:
- `raw/pokemon-emerald-seaglass-documentation-v3-0.md`

**Last updated**: 2026-11-17

---

## How to start

Talk to the Sailor NPC on the eastern platform of Pacifidlog Town. The Dive HM is not needed; you are moved to a patchwork of underwater areas (source: raw/pokemon-emerald-seaglass-documentation-v3-0.md, p. 22). It combines the Safari Zone with Johto's Bug Catching Contest.

## Rules

1. You have 200 steps (tiles of swimming) before the game ends.
2. You have 5 encounters in total to capture a Pokémon for scoring. After the 5th, time ends.
3. A Pokémon is judged on rarity, level, IVs and remaining HP.
4. Different areas and seagrass patches have different encounter tables.

(source: raw/pokemon-emerald-seaglass-documentation-v3-0.md, p. 22)

## Score

Score = rarity score + (level x 3) + the six IVs added together + remaining HP (source: raw/pokemon-emerald-seaglass-documentation-v3-0.md, p. 22). The docs' example: rarity 100, level 5, all IVs 31, 25 HP left gives 326. The rarity scores are not in the docs; if they matter, they are ROM data.

## Rewards

- First time you set a high score: HM07 Waterfall (source: raw/pokemon-emerald-seaglass-documentation-v3-0.md, p. 23).
- Afterwards: a random item from a pool (shards, nuggets, pearls, evolution items and others).
- A new high score gives 5 Heart Scales and a random TM from a pool of strong moves (source: raw/pokemon-emerald-seaglass-documentation-v3-0.md, p. 23).

## Nuzlocke notes

Encounters in the minigame are listed in the docs' table as `Pacifidlog Scuba Safari` (source: raw/pokemon-emerald-seaglass-documentation-v3-0.md, p. 5-19). The encounter-per-area rule in `rules.yaml` should say whether the minigame counts as an area. See [[hm-system-revamp]] for the Waterfall unlock.


## Related pages

- [[hm-system-revamp]]
- [[known-issues]]
- [[pinball-minigame]]
