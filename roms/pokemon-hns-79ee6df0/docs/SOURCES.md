# Heart & Soul v2.0.6 documents

Fetched 2026-12-07 for ROM `Pokémon Heart and Soul (v2.0.6).gba`, SHA-1 `79ee6df0869c1773c8c6a5f764afc1f8d833d8bb`.

- **Official player documentation** (version 2.0.6), https://pokemonhns-development.github.io/pokehns-expansion-documentation/
  Each page is saved as plain text (`<page>.md`); the raw HTML is in `html/` (git-ignored, about 28 MB).
  - `moves` and `pokedex` load their lists with JavaScript, so their text files are nearly empty. The data is in
    `html/`, and the ROM extraction has it anyway.
  - The site itself says `walkthrough` was written for an older version. Trust the generated pages (encounters,
    trainers, items, statics) over it where they disagree.
- **Source repo**: https://github.com/PokemonHnS-Development/pokehns-expansion, tag `Release-v2.0.6` (commit
  `167aa6d5`). It is built on **pokeemerald-expansion 1.15.2** (`include/constants/expansion.h`).
  - `repo-README.md` and `repo-FEATURES.md` are copies.
  - `release-notes.md` holds every GitHub release's notes.
  - A clone for reading the source is in git-ignored `.scratch/pokehns-expansion/`.
- Other places with no text saved: Discord https://discord.gg/KmuvXJrS9M, Hackdex https://www.hackdex.app/hack/pokemon-heart-and-soul
