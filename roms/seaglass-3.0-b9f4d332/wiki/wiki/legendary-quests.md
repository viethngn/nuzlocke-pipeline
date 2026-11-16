# Legendary Quests

**Summary**: How to unlock the legendary Pokémon through the Mossdeep Sailor storyline and other events.

**Sources**:
- `raw/pokemon-emerald-seaglass-documentation-v3-0.md`

**Last updated**: 2026-11-17

---

All Gen 1-3 legendaries can be encountered. Kyogre, Groudon, the Regi trio and Rayquaza work as in normal Emerald. The others, which were event-locked or absent in Emerald, are reached through a storyline with a Sailor in Mossdeep who has an eyepatch and slightly different clothes (source: raw/pokemon-emerald-seaglass-documentation-v3-0.md, p. 20). Most should be possible before the Elite Four. Levels and map data are ROM facts: see the static_mon entries in `extracted/script_events.json`.

## The Sailor

He stands on a hill in Mossdeep near the large telescope (source: raw/pokemon-emerald-seaglass-documentation-v3-0.md, p. 20).

| Quest | How to unlock | Notes |
|-------|---------------|-------|
| Latios or Latias | Talk to the Sailor after beating the Mossdeep Gym to get the Eon Ticket. It also unlocks the S.S. Tidal ship and more quests. | Which Lati you meet is random and resets with every Elite Four completion. **Save before going to Southern Island** if you want a specific one. |
| Mew | Old Sea Map: show the Sailor the Pokédex entry for Rhydon. | Faraway Island. |
| Ho-Oh and Lugia | Mystic Ticket: show the Sailor the Pokédex entry for Octillery. | Navel Rock. |
| Deoxys | Aurora Ticket: show the Sailor the Pokédex entry for Rayquaza. | Birth Island. |

(source: raw/pokemon-emerald-seaglass-documentation-v3-0.md, p. 20, 22)

The S.S. Tidal Ticket is given by the Sailor after the 7th gym (source: raw/pokemon-emerald-seaglass-documentation-v3-0.md, p. 22). After the first three Sailor quests, when he says he is going exploring for more legendaries (source: raw/pokemon-emerald-seaglass-documentation-v3-0.md, p. 20-21):

- **Celebi**: Route 119, interact with the Sailor in front of the birdhouse/shrine north of the Weather Institute.
- **Mewtwo**: Steven's Room in Granite Cave, interact with the Sailor in the room.
- **Raikou, Entei, Suicune**: Shoal Cave Ice Room; the Sailor summons one of the three at random. Defeating the Elite Four again resets it.
- **Articuno, Zapdos, Moltres**: Mt. Pyre summit; same random summon and reset.

## Other legendaries

- **Jirachi**: talk to the woman next to the White Rock in Mossdeep, then interact with the White Rock with a Wishing Star in the bag (source: raw/pokemon-emerald-seaglass-documentation-v3-0.md, p. 20).
- **Regis, Kyogre, Groudon, Rayquaza**: normal Emerald ways (source: raw/pokemon-emerald-seaglass-documentation-v3-0.md, p. 20). The docs' encounter table (p. 19) says Latias and Latios roam after the Elite Four, while the legendary section sends you to Southern Island. The extracted data has both as static encounters on Southern Island, which matches the legendary section.

## Nuzlocke notes

Each is a static encounter. The random summons and the Lati roll mean a failed catch may not be repeatable until the next Elite Four clear, so save-scumming rules matter. The extracted data lists the Eon Ticket with other givers; see [[conflicts]].


## Related pages

- [[conflicts]]
- [[hack-features-overview]]
- [[wishing-well-and-wishing-stars]]
