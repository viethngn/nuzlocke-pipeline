# Wishing Well and Wishing Stars

**Summary**: The Rustboro wishing well turns a Wishing Star into a random Pokémon, like a Wonder Trade.

**Sources**:
- `raw/pokemon-emerald-seaglass-documentation-v3-0.md`

**Last updated**: 2026-11-17

---

On the east side of Rustboro City there is an old Wishing Well. Throwing a Wishing Star into it produces a random Pokémon, similar to Wonder Trade or a gacha system (source: raw/pokemon-emerald-seaglass-documentation-v3-0.md, p. 3 and 23). The docs say you can get rare Pokémon early this way.

## Where Wishing Stars come from

- One lies on the ground near the well; a little girl in Rustboro and a Hiker in Granite Cave give some (source: raw/pokemon-emerald-seaglass-documentation-v3-0.md, p. 22).
- An NPC on Mt. Chimney sells them once Team Aqua/Magma is cleared out (source: raw/pokemon-emerald-seaglass-documentation-v3-0.md, p. 22).
- A few more are scattered across the region, mostly the western half (source: raw/pokemon-emerald-seaglass-documentation-v3-0.md, p. 22).

The exact spots are in `extracted/script_events.json` (item_ball, gift_item, hidden_item, shop entries named Wishing Star). The extracted data also has a Verdanturf Town gift the docs do not list; see [[conflicts]].

The cheat code WISHINGSTR gives 99 stars and is forbidden in challenge runs: [[cheat-codes]].

## Nuzlocke notes

A well Pokémon is not a catch in an area. Whether it counts as the Rustboro encounter is a rules question for `rules.yaml`.


## Related pages

- [[cheat-codes]]
- [[conflicts]]
- [[hack-features-overview]]
