# Known Issues

**Summary**: The developer's list of known bugs, and what they mean for automated play.

**Sources**:
- `raw/pokemon-emerald-seaglass-documentation-v3-0.md`
- `raw/patchnotes_emeraldseaglass3-0.md`

**Last updated**: 2026-11-17

---

From the docs (source: raw/pokemon-emerald-seaglass-documentation-v3-0.md, p. 25):

- Graphics flicker after every turn in battle. This is semi-intentional: it prevents freezes and move animation problems.
- DexNav can occasionally bug out the game, most often in caves. Save before chaining ([[dexnav]]).
- Level Reset Bug: for one battle a Pokémon's level seems lowered, then it regains its level after. It can't be reproduced reliably.
- Safari Zone battles act as regular battles, and the Safari Zone UI is bugged. The patch notes add an NPC warning about this (source: raw/patchnotes_emeraldseaglass3-0.md).
- MyBoy crashes: use an emulator the developer recommends.
- PP text is yellow when learning a new move; Swinub and Piloswine follower palettes are bugged.
- Pinball physics are imperfect; press Start to leave the minigame if it freezes ([[pinball-minigame]]).

## Notes for this pipeline

The level reset bug can make the party panel and the battle level disagree for one fight; do not treat it as a data error. The visual flicker is expected.


## Related pages

- [[dexnav]]
- [[patch-notes-3-0]]
- [[pinball-minigame]]
