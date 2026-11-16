# Seaglass 3.0 wiki — Conflicts

**Summary**: Disagreements between wiki claims and the data extracted from the ROM. Extracted data wins until a human rules otherwise.

**Sources**: (operational file — not backed by a specific source)

**Last updated**: 2026-11-17

---

One row per conflict:

| Page | Claim | Source | Extracted value |
|------|-------|--------|-----------------|
| [[legendary-quests]] | Eon Ticket comes from the Mossdeep Sailor after the Mossdeep Gym (docs p. 20) | `raw/pokemon-emerald-seaglass-documentation-v3-0.md` | `extracted/script_events.json` also has an Eon Ticket gift (script 0x08315057, flag 2227) on an object in 17 town maps, about one per town (maps 2.3, 3.2, 4.6 and more, including 14.4 Mossdeep), besides the Mossdeep Sailor's script (0x0827A02A). The gym condition cannot be read from the extraction. Not ruled. |
| [[wishing-well-and-wishing-stars]] | Wishing Stars come from Rustboro (ground, girl), Granite Cave (Hiker), Mt. Chimney (shop) and a few across the west (docs p. 22) | `raw/pokemon-emerald-seaglass-documentation-v3-0.md` | `extracted/script_events.json` also has a gift of 3 in Verdanturf Town (map 0.14) and a ground item in Slateport (map 0.1), which the docs do not mention. The docs say "a few", so this may be an omission, not a contradiction. |
| [[easter-egg-pokemon]] | Tinkatink egg from a Team Aqua Grunt on Route 115 (docs p. 19) | `raw/pokemon-emerald-seaglass-documentation-v3-0.md` | No `gift_mon` entry for Tinkatink outside the forbidden cheat codes in `extracted/script_events.json`; the egg gift may be a different script type the extractor does not read. Unverified. |
| [[seaglass-documentation-v3-0]] | Beldum is wild only in New Mauville, plus Steven's gift (docs p. 19) | `raw/pokemon-emerald-seaglass-documentation-v3-0.md` | `extracted/encounters.json` also has Beldum on Route 130 (map 0.45, land) and New Mauville (24.53, L20); the gift is Mossdeep City (map 14.7, L5). |

Checked and found consistent: Exp. Share gift in Petalburg City; HM07 Waterfall given in Pacifidlog Town (the high-score condition is not visible in the extraction); Shiny Charm gift in Fortree City; Pokémon Box Link gift in Slateport; Castform gift on Route 119; Spiky-Eared Pichu gift in Fallarbor; Celebi, Mewtwo, Mew, Deoxys, Ho-Oh, Lugia, the Regis, the Legendary birds and the three beasts at the places the docs name; Applin land encounter in Littleroot; Dratini rod encounters in Meteor Falls; Feebas good rod on Route 119.
