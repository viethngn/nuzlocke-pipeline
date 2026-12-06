# Vanilla pokeemerald facts (M6 Task 1)

Source: pret/pokeemerald master `acea1ac95db43453ea86dc52b45919f7bbf3ac79` (2026-12-02); symbols branch
`34801648e774770df81fe27968075429778ebe31`. Paths below are relative to the pokeemerald repo root.
Target ROM: Pokemon Emerald (USA) rev 0, SHA-1 `f3ae088181bf583e55daf962a92bb46f4f1d07b7`.

**Layout rule.** The game is built with agbcc, which rounds every struct size up to a multiple of 4
(e.g. `struct Evolution` is 3 x u16 in C but 8 bytes in the ROM). Offsets below are the ROM offsets;
sizes were confirmed against the symbol sizes in the `.sym` file (size / entry count) and by the
self-check at the bottom. "Computed" means derived from the C layout plus that rule, not decoded.

## Symbols file

`pipeline/rom/data/symbols/f3ae088181bf583e55daf962a92bb46f4f1d07b7.sym` is `pokeemerald.sym` from the
symbols branch, unchanged. Format per line: `<addr hex> <l|g> <size hex> <name>`.

Matches `roms/emerald-us-f3ae0881/profile.json`: `gPlayerParty 020244ec` (size 0x258) and
`gPlayerPartyCount 020244e9` (size 1).

| Symbol | Address | Size | Entries x stride |
|---|---|---|---|
| gSpeciesInfo (vanilla `gBaseStats` was renamed; no `gBaseStats` symbol) | 0x083203CC | 0x2D10 | 412 x 28 |
| gBattleMoves | 0x0831C898 | 0x10A4 | 355 x 12 |
| gSpeciesNames | 0x083185C8 | 0x11B4 | 412 x 11 |
| gMoveNames | 0x0831977C | 0x1207 | 355 x 13 |
| gAbilityNames | 0x0831B6DB | 0x03F6 | 78 x 13 |
| gTypeNames | 0x0831AE38 | 0x007E | 18 x 7 |
| gItems | 0x085839A0 | 0x40CC | 377 x 44 |
| gTrainers | 0x08310030 | 0x8598 | 855 x 40 |
| gTrainerClassNames | 0x0830FCD4 | 0x035A | |
| gTypeEffectiveness | 0x0831ACE8 | 0x0150 | 336 bytes |
| gEvolutionTable | 0x0832531C | 0x4060 | 412 x 40 |
| gLevelUpLearnsets | 0x0832937C | 0x0670 | 412 pointers |
| gTMHMLearnsets | 0x0831E898 | 0x0CE0 | 412 x 8 |
| sTutorLearnsets (local) | 0x08615048 | 0x0670 | 412 x u32 |
| gTutorMoves | 0x0861500C | 0x003C | 30 x u16 |
| gWildMonHeaders | 0x08552D48 | 0x09C4 | 125 x 20 (entry 124 is the terminator: group 0xFF, num 0xFF, null pointers; read from the ROM) |
| sIngameTrades (local; not `sInGameTrades`) | 0x08338ED0 | 0x00F0 | 4 x 60 |
| sIngameTradeMail | 0x08338FC0 | 0x003C | |
| gExperienceTables | 0x0831F72C | 0x0CA0 | |
| gTrainerMoneyTable | 0x0831AEB8 | 0x00E0 | |
| gMapGroups | 0x08486578 | 0 (asm label) | |
| gScriptCmdTable / gScriptCmdTableEnd | 0x081DB67C / 0x081DBA08 | asm label | |
| gSpecialVars / gSpecials | 0x081DBA0C / 0x081DBA64 | asm label | |
| gBattleScriptsForMoveEffects | 0x082D86A8 | asm label | |

Names missing under the asked spelling: `gBaseStats` (use `gSpeciesInfo`), `sInGameTrades` (use
`sIngameTrades`), `gTutorLearnsets` (use local `sTutorLearnsets`).

## Vanilla ids and counts

| Fact | Value | Source |
|---|---|---|
| TYPE_NORMAL | 0 (expansion: TYPE_NONE is 0, Normal 1) | include/constants/pokemon.h:6 |
| TYPE_MYSTERY (the `???` type) | 9 | include/constants/pokemon.h:15 |
| NUMBER_OF_MON_TYPES | 18 (ids 0..17, incl. Mystery); TYPE_NONE = 255 | include/constants/pokemon.h:5,24 |
| NUM_SPECIES | 412 (= SPECIES_EGG; tables have ids 0..411) | include/constants/species.h:418,420 |
| SPECIES_OLD_UNOWN_B..Z | 252..276 (placeholders between Celebi and Treecko) | include/constants/species.h:257 |
| SPECIES_BULBASAUR / SPECIES_TREECKO | 1 / 277 | include/constants/species.h:5,283 |
| MOVES_COUNT | 355 (MOVE_TACKLE = 33) | include/constants/moves.h:360,37 |
| ITEMS_COUNT | 377 (last ITEM_OLD_SEA_MAP = 376) | include/constants/items.h:410,412 |
| ABILITIES_COUNT | 78 | include/constants/abilities.h:83 |
| TRAINERS_COUNT | 855 (TRAINER_ROXANNE_1 = 265) | include/constants/opponents.h:864,269 |
| TMs / HMs | 50 / 8 | include/constants/items.h:450-451 |
| TUTOR_MOVE_COUNT | 30 | include/constants/party_menu.h:45 |
| Name lengths (+1 terminator in tables) | species 10, move 12, ability 12, item 14, type 6, trainer 10, player 7 | include/constants/global.h:94-109 |

## SpeciesInfo (`gSpeciesInfo`, vanilla "gBaseStats") — 28 bytes (26 + 2 pad)
include/pokemon.h:297-325

| Off | Type | Field | Line |
|---|---|---|---|
| 0x00 | u8 | baseHP | 299 |
| 0x01 | u8 | baseAttack | 300 |
| 0x02 | u8 | baseDefense | 301 |
| 0x03 | u8 | baseSpeed | 302 |
| 0x04 | u8 | baseSpAttack | 303 |
| 0x05 | u8 | baseSpDefense | 304 |
| 0x06 | u8[2] | types | 305 |
| 0x08 | u8 | catchRate | 306 |
| 0x09 | u8 | expYield (u8, not u16) | 307 |
| 0x0A | u16 bitfield | evYield HP:2 Atk:2 Def:2 Spe:2 SpA:2 SpD:2 (LSB first) | 308-313 |
| 0x0C | u16 | itemCommon | 314 |
| 0x0E | u16 | itemRare | 315 |
| 0x10 | u8 | genderRatio | 316 |
| 0x11 | u8 | eggCycles | 317 |
| 0x12 | u8 | friendship | 318 |
| 0x13 | u8 | growthRate | 319 |
| 0x14 | u8[2] | eggGroups | 320 |
| 0x16 | u8[2] | abilities (2 slots, no hidden ability; slot = personality & 1) | 321 |
| 0x18 | u8 | safariZoneFleeRate | 322 |
| 0x19 | u8 bitfield | bodyColor:7, noFlip:1 | 323-324 |

Names are not in the struct: `gSpeciesNames[412][11]` (src/data/text/species_names.h:1).

## BattleMove (`gBattleMoves`) — 12 bytes (9 + 3 pad)
include/pokemon.h:327-338. All fields u8 except priority (s8).

| Off | Field |
|---|---|
| 0x00 | effect (EFFECT_* id) |
| 0x01 | power |
| 0x02 | type |
| 0x03 | accuracy |
| 0x04 | pp |
| 0x05 | secondaryEffectChance |
| 0x06 | target (MOVE_TARGET_* bits, below) |
| 0x07 | priority (s8) |
| 0x08 | flags: FLAG_MAKES_CONTACT 1<<0, PROTECT_AFFECTED 1<<1, MAGIC_COAT_AFFECTED 1<<2, SNATCH_AFFECTED 1<<3, MIRROR_MOVE_AFFECTED 1<<4, KINGS_ROCK_AFFECTED 1<<5 (include/constants/pokemon.h:211-216) |

No split field: physical/special is by type (Gen 3). Names: `gMoveNames[355][13]` (src/data/text/move_names.h:1).

## MOVE_TARGET bits — include/battle.h:46-53
SELECTED 0, DEPENDS 1<<0, USER_OR_SELECTED 1<<1, RANDOM 1<<2, BOTH 1<<3, USER 1<<4,
FOES_AND_ALLY 1<<5, OPPONENTS_FIELD 1<<6.

## Item (`gItems`) — 44 bytes
include/item.h:10-26. Offsets 0x00-0x1A decoded by the self-check (name, id, price, pocket); the rest computed.

| Off | Type | Field | Line |
|---|---|---|---|
| 0x00 | u8[14] | name (in-struct, unlike expansion pointers) | 12 |
| 0x0E | u16 | itemId | 13 |
| 0x10 | u16 | price | 14 |
| 0x12 | u8 | holdEffect | 15 |
| 0x13 | u8 | holdEffectParam | 16 |
| 0x14 | ptr | description | 17 |
| 0x18 | u8 | importance | 18 |
| 0x19 | bool8 | registrability (unused) | 19 |
| 0x1A | u8 | pocket | 20 |
| 0x1B | u8 | type | 21 |
| 0x1C | ptr | fieldUseFunc | 22 |
| 0x20 | u8 | battleUsage | 23 |
| 0x24 | ptr | battleUseFunc | 24 |
| 0x28 | u8 | secondaryId (+3 pad) | 25 |

## Trainer (`gTrainers`) — 40 bytes
include/data.h:80-92 (offsets are pret's own comments).

| Off | Type | Field |
|---|---|---|
| 0x00 | u8 | partyFlags (F_TRAINER_PARTY_CUSTOM_MOVESET 1<<0, F_TRAINER_PARTY_HELD_ITEM 1<<1; include/constants/trainers.h:375-376) |
| 0x01 | u8 | trainerClass |
| 0x02 | u8 | encounterMusic_gender (bit 7 = female) |
| 0x03 | u8 | trainerPic |
| 0x04 | u8[11] | trainerName |
| 0x10 | u16[4] | items |
| 0x18 | bool8 | doubleBattle |
| 0x1C | u32 | aiFlags |
| 0x20 | u8 | partySize |
| 0x24 | ptr | party (union; variant chosen by partyFlags) |

### Party-mon variants — include/data.h:35-65
All four begin `iv u16 @0x00, lvl u8 @0x02, (pad @0x03), species u16 @0x04`. No nature, ability,
EVs or gender fields: nature and ability come from the generated personality.

| partyFlags | Struct (line) | Extra fields | Size |
|---|---|---|---|
| 0 | TrainerMonNoItemDefaultMoves (35) | — | 8 |
| 2 | TrainerMonItemDefaultMoves (42) | heldItem u16 @0x06 | 8 |
| 1 | TrainerMonNoItemCustomMoves (50) | moves u16[4] @0x06 | 16 |
| 3 | TrainerMonItemCustomMoves (58) | heldItem u16 @0x06, moves u16[4] @0x08 | 16 |

All four strides decoded in the self-check.

## Evolution (`gEvolutionTable[412][5]`) — 8 bytes per entry, 40 per species
include/pokemon.h:355-360 (method u16 @0, param u16 @2, targetSpecies u16 @4, pad @6);
EVOS_PER_MON 5 (include/constants/pokemon.h:257); table src/data/pokemon/evolution.h:1. Empty entry
is method 0. Methods 1..15 (EVO_FRIENDSHIP .. EVO_BEAUTY): include/constants/pokemon.h:241-255
(EVO_LEVEL 4, EVO_TRADE 5, EVO_TRADE_ITEM 6, EVO_ITEM 7).

## Level-up learnset (`gLevelUpLearnsets[412]` of pointers)
Each list is u16 `(level << 9) | move`, ended by 0xFFFF. src/data/pokemon/level_up_learnsets.h:1;
LEVEL_UP_MOVE_ID 0x01FF, LEVEL_UP_MOVE_LV 0xFE00, LEVEL_UP_END 0xFFFF (include/constants/pokemon.h:166-168);
struct LevelUpMove (packed, move:9 level:7) include/pokemon.h:349-353.

## TM/HM and tutor learnsets
- `gTMHMLearnsets[412]`: 8 bytes (two u32) per species, one bit per TM01..TM50 then HM01..HM08
  (58 bits, bit 0 of word 0 = TM01). src/data/pokemon/tmhm_learnsets.h:9-19; read via `as_u32s`
  in src/pokemon.c:6259-6271. Bit order from FOREACH_TMHM: UNVERIFIED by decode.
- `sTutorLearnsets[412]`: u32 per species, bit n = `gTutorMoves[n]` (30 u16 move ids).
  src/data/pokemon/tutor_learnsets.h:1,35-37. Not decoded: UNVERIFIED by decode.

## Type chart (`gTypeEffectiveness[336]`) — src/battle_main.c:335-449
Flat list of u8 triples `(attacker type, defender type, multiplier)`; multiplier 0/5/10/20 =
x0/x0.5/x1/x2 (include/battle_main.h:31-34). Pairs not listed are x1. A `(0xFE, 0xFE, 0)` triple
(TYPE_FORESIGHT) separates the Ghost immunities that Foresight/Odor Sleuth ignore; `(0xFF, 0xFF, 0)`
(TYPE_ENDTABLE) ends it (include/battle_main.h:37-38, src/battle_main.c:445,448). Type ids are vanilla
(Normal 0, Mystery 9). Expansion uses a 2-D matrix with Normal 1 instead.

## Wild encounters — include/wild_encounter.h:6-27

| Struct | Size | Fields |
|---|---|---|
| WildPokemon (6) | 4 | minLevel u8 @0, maxLevel u8 @1, species u16 @2 |
| WildPokemonInfo (13) | 8 | encounterRate u8 @0, wildPokemon ptr @4 |
| WildPokemonHeader (19) | 20 | mapGroup u8 @0, mapNum u8 @1, landMonsInfo @4, waterMonsInfo @8, rockSmashMonsInfo @0x0C, fishingMonsInfo @0x10 (null ptr = none) |

Slot counts (12 land / 5 water / 5 rock smash / 10 fishing): UNVERIFIED here.

## InGameTrade (`sIngameTrades[4]`) — 60 bytes
src/trade.c:150-164 (offsets computed; nickname, species, otName, requestedSpecies decoded).

| Off | Type | Field |
|---|---|---|
| 0x00 | u8[11] | nickname |
| 0x0C | u16 | species |
| 0x0E | u8[6] | ivs |
| 0x14 | u8 | abilityNum |
| 0x18 | u32 | otId |
| 0x1C | u8[5] | conditions |
| 0x24 | u32 | personality |
| 0x28 | u16 | heldItem |
| 0x2A | u8 | mailNum |
| 0x2B | u8[11] | otName |
| 0x36 | u8 | otGender |
| 0x37 | u8 | sheen |
| 0x38 | u16 | requestedSpecies |

## status2 / status3 bits — include/constants/battle.h:129-178
status2 (u32): CONFUSION bits 0-2, FLINCHED 1<<3, UPROAR bits 4-6, UNUSED 1<<7, BIDE bits 8-9,
LOCK_CONFUSE bits 10-11, MULTIPLETURNS 1<<12, WRAPPED bits 13-15, INFATUATION bits 16-19 (one per
battler), FOCUS_ENERGY 1<<20, TRANSFORMED 1<<21, RECHARGE 1<<22, RAGE 1<<23, SUBSTITUTE 1<<24,
DESTINY_BOND 1<<25, ESCAPE_PREVENTION 1<<26, NIGHTMARE 1<<27, CURSED 1<<28, FORESIGHT 1<<29,
DEFENSE_CURL 1<<30, TORMENT 1<<31.

status3 (u32): LEECHSEED_BATTLER bits 0-1, LEECHSEED 1<<2, ALWAYS_HITS bits 3-4, PERISH_SONG 1<<5,
ON_AIR 1<<6, UNDERGROUND 1<<7, MINIMIZED 1<<8, CHARGED_UP 1<<9, ROOTED 1<<10, YAWN bits 11-12,
IMPRISONED_OTHERS 1<<13, GRUDGE 1<<14, CANT_SCORE_A_CRIT 1<<15, MUDSPORT 1<<16, WATERSPORT 1<<17,
UNDERWATER 1<<18, INTIMIDATE_POKES 1<<19, TRACE 1<<20. SEMI_INVULNERABLE = UNDERGROUND|ON_AIR|UNDERWATER.

## MapHeader / MapEvents — include/global.fieldmap.h
- MapHeader (171-191), 0x1C bytes: mapLayout ptr @0, events ptr @4, mapScripts ptr @8, connections
  ptr @0x0C, music u16 @0x10, mapLayoutId u16 @0x12, regionMapSectionId u8 @0x14, cave @0x15,
  weather @0x16, mapType @0x17, filler[2] @0x18, flags bitfield @0x1A (allowCycling:1, allowEscaping:1,
  allowRunning:1, showMapName:5), battleType @0x1B.
- MapEvents (145-155), 20 bytes: objectEventCount, warpCount, coordEventCount, bgEventCount (u8 each
  @0-3), then pointers objectEvents @4, warps @8, coordEvents @0x0C, bgEvents @0x10.
- ObjectEventTemplate (92-110), 0x18 bytes: script ptr @0x10, flagId u16 @0x14.
- Equal to expansion 1.9.3 at the offsets the pipeline uses (MAP_HEADER_SIZE 0x1C in
  pipeline/world/mapdata.py:14; events 0x04, scripts 0x08, mapsec 0x14 in pipeline/rom/extract/maps.py:17-19).
  A field-by-field comparison with expansion's source: UNVERIFIED (expansion not cloned here).

## Character set
`pipeline/rom/charmap.py` is already built from pret/pokeemerald `charmap.txt`, so the codec needs no
change. Differences from Seaglass seen in data: names are stored upper case (`BULBASAUR`, `TACKLE`,
`POTION`); names are fixed-width in-struct or table arrays (11/13/13/14/7 bytes), 0xFF-terminated;
empty ability slot reads `-------`. No other difference noticed.

## Self-check output
Script: `.scratch/selfcheck_vanilla_facts.py` (git-ignored), run with
`PYTHONPATH=. uv run python .scratch/selfcheck_vanilla_facts.py <emerald.gba>`; it uses only the offsets
above and the addresses from the `.sym` file.

```
species 1 BULBASAUR: HP/Atk/Def/Spe/SpA/SpD = 45/49/49/45/65/65 types=GRASS/POISON catch=45 expYield=64 growth=3 abilities=['OVERGROW', '-------']
  learnset: L1 TACKLE, L4 GROWL, L7 LEECH SEED, L10 VINE WHIP ...
  evo[0]: method=4 param=16 -> IVYSAUR
species 277 TREECKO: HP/Atk/Def/Spe/SpA/SpD = 40/45/35/70/65/55 types=GRASS/GRASS catch=45 expYield=65 growth=3 abilities=['OVERGROW', '-------']
  learnset: L1 POUND, L1 LEER, L6 ABSORB, L11 QUICK ATTACK ...
  evo[0]: method=4 param=16 -> GROVYLE
move 33 TACKLE: effect=0 power=35 type=NORMAL acc=95 pp=35 target=0 flags=0x33
trainer 265 ROXANNE: partyFlags=3 class=32 double=0 aiFlags=0x7 partySize=3
  GEODUDE L12 iv=100 item=0 moves=['TACKLE', 'DEFENSE CURL', 'ROCK THROW', 'ROCK TOMB']
  GEODUDE L12 iv=100 item=0 moves=['TACKLE', 'DEFENSE CURL', 'ROCK THROW', 'ROCK TOMB']
  NOSEPASS L15 iv=200 item=139 moves=['BLOCK', 'HARDEN', 'TACKLE', 'ROCK TOMB']
item 13 POTION: id=13 price=300 pocket=1
type chart: 111 triples (incl. foresight marker); WATER->FIRE mult=[20] (20 = x2)
wild header 0: map 0.16 land rate=20 first slots=[(2, 2, 'WURMPLE'), (2, 2, 'POOCHYENA'), (2, 2, 'WURMPLE')]
trade 0: nick=DOTS species=SEEDOT ot=KOBE wants=RALTS
variant partyFlags=0: trainer 3 GRUNT -> ['ZUBAT L31', 'CARVANHA L31']
variant partyFlags=1: trainer 38 FELIX -> ['MEDICHAM L43', 'CLAYDOL L43']
variant partyFlags=3: trainer 115 DAPHNE -> ['LUVDISC L39', 'LUVDISC L39']
variant partyFlags=2: trainer 187 NOB -> ['MACHOP L33', 'MACHOKE L33', 'MACHOKE L33', 'MACHAMP L33']
```

## Independent check (testing sub-agent, 2026-12-06)
All nine checks passed with a second script that read only the offsets above: base stats (Bulbasaur, Pikachu,
Treecko, Mudkip), POUND 40 / THUNDERBOLT 95 Electric, chart cells, POTION 300 pocket 1, Wattson's party, Mudkip's
learnset and Charmander to Charmeleon at 16, Route 101 slots, species 0..411 (412 out of range), Pikachu's TM/HM bits.

Settled from pret (sources under `.scratch/pret/pokeemerald`):
- **TM/HM bit order:** bit i is the i-th entry of `FOREACH_TMHM` in `include/constants/tms_hms.h` (lines 4-66). TM01
  is bit 0 of word 0; HM01 (CUT) is bit 50. Thunderbolt TM24 is bit 23; Surf is bit 52 (word 1, bit 20).
- **Wild slots** (`src/data/wild_encounters.json`, lines 6-35): land 12 slots, rates 20,20,10,10,10,10,5,5,4,4,1,1;
  water 5 slots (60,30,5,4,1); rock smash 5 (same rates); fishing 10 (70,30,60,20,20,40,40,15,4,1; old rod slots
  0-1, good rod 2-4, super rod 5-9). The rates are code constants (`ENCOUNTER_CHANCE_*`); only each area's
  `encounterRate` byte is in the ROM tables.
- **Tutor bits (decoded, Task 5):** bit n of `sTutorLearnsets[species]` is `gTutorMoves[n]`, n = `TUTOR_MOVE_*`
  (`include/constants/party_menu.h:15-44`, MEGA_PUNCH 0 .. FURY_CUTTER 29; `src/party_menu.c:2063-2068`). On the
  Emerald ROM, `gTutorMoves` (0x0861500C) equals `src/data/pokemon/tutor_learnsets.h:1-33` entry by entry, and every
  species listed in `sTutorLearnsets` (387 of 412; the rest are 0) decodes to exactly its `TUTOR(...)` set
  (Bulbasaur 0x25B4409A, Treecko 0x2BB4C0FF). In the same pass all 412 `gTMHMLearnsets` entries decoded equal to
  `tmhm_learnsets.h` under FOREACH_TMHM order, and `sTMHMMoves` (0x08616040, 58 x u16) equals FOREACH_TMHM's moves.
