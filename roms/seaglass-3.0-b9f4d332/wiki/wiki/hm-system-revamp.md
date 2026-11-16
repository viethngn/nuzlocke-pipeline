# HM System Revamp

**Summary**: Field moves work without a move slot if the HM is in the bag and the badge is owned.

**Sources**:
- `raw/pokemon-emerald-seaglass-documentation-v3-0.md`

**Last updated**: 2026-11-17

---

If an HM is in the bag and the matching badge is owned, any Pokémon that can learn that HM can use it in the field without knowing the move (source: raw/pokemon-emerald-seaglass-documentation-v3-0.md, p. 3). This also means no HM slave is needed.

HM Waterfall comes from the Scuba Safari: the first time you set a high score you get HM07 Waterfall (source: raw/pokemon-emerald-seaglass-documentation-v3-0.md, p. 23). See [[scuba-safari]]. The extracted data has HM07 given on Pacifidlog Town's map script (`extracted/script_events.json`), which agrees on the place but cannot show the high-score condition.

The extraction report says the badge requirements per HM are the Gen 3 rule and not verified in the ROM (`extracted/extraction_report.md`). Treat them as unconfirmed.


## Related pages

- [[hack-features-overview]]
- [[scuba-safari]]
