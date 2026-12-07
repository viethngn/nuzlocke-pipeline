# pokeemerald-expansion 1.15.2 facts (M6 expansion slice, D-522)

Sources:
- `upstream`: pokeemerald-expansion tag `expansion/1.15.2`, commit `6798f72e`.
- `hns`: Heart & Soul tag `Release-v2.0.6`, commit `167aa6d5`.

How the files were made:
- `scripts/gen_engine_data.py` compiles each tree's own headers with arm-none-eabi-gcc, using the Makefile's release flags plus `-DEMERALD` (upstream) or `-DPOKEMON_HNS`.
- The upstream run writes `layout_expansion_1_15_2.json` and the `expansion_1_15_2_*.json` files.
- The hns run writes `roms/pokemon-hns-79ee6df0/engine_patch.json`, which holds only what hns changes.

ROM checks:
- Each check was decoded from the H&S ROM (SHA-1 `79ee6df0…`) using the base files merged with the patch.
- The ROM was read only, with `uv run python`.
- Table addresses come from the source inventory: species `0x087E6544`, moves `0x087B5C68`, items `0x0878EFC0`, gTMHMItemMoveIds `0x0878EE2C` and gTrainers `0x084C17E8`.

Each line gives: the fact; its cite (`file:line` names the definition, and the offset comes from the compile); the ROM check.

## Structs
- SpeciesInfo: 260 bytes upstream, 268 in hns. levelUpLearnset/teachableLearnset/evolutions are at 148/152/160 upstream and 152/156/164 in hns. Cite: upstream include/pokemon.h:390, hns include/pokemon.h:395. ROM: Bulbasaur (1) reads 45/49/49/45/65/65, types 13/4, catch 45, exp 64, abilities (65, 0, 34); its evolution is (1 EVO_LEVEL, 16, 2) and its first learnset row is move 33 at level 1.
- MoveInfo: 68 bytes. type/category/power are bitfields at byte 10; accuracy/target at byte 12; pp at 14; priority, strikeCount, criticalHitStage and numAdditionalEffects in the word at 20; the 1-bit flags from byte 21; additionalEffects at 40. Cite: include/move.h:75 (both). ROM: Pound reads EFFECT_HIT, power 40, acc 100, TARGET_SELECTED, pp 35, makesContact 1. Karate Chop reads power 50, pp 25, crit stage 1.
- `randomizerInvalid` (byte 29 bit 7) is a hns-only move flag, carried in the patch. Cite: hns include/move.h:75. Not checked on the ROM.
- MoveTarget is an enum, with TARGET_NONE 0 through TARGET_ALL_BATTLERS 14. Cite: upstream include/constants/battle.h:715, hns :727. ROM: Pound target 1 = TARGET_SELECTED.
- AdditionalEffect: 4 bytes. moveEffect u8 at 0, flag bits in byte 1, multistring at 2, chance at 3. Cite: include/move.h:29. Not checked on the ROM.
- AbilityInfo: 28 bytes, name inline at 0 (17 bytes), description at 20. Cite: upstream include/pokemon.h:533, hns :542. Not checked here; the inventory's name finder found it.
- ItemInfo: 44 bytes. The name is a pointer at 20; holdEffect/param are at 28/29; pocket is byte 30 bits 3-7; battleUsage is at 33. Cite: include/item.h:67. ROM: item 4 reads "MASTER BALL", price 0, pocket POCKET_POKE_BALLS, battleUsage 8. Item 472 reads "LEFTOVERS" with HOLD_EFFECT_LEFTOVERS (41) and param 10.
- Pockets: upstream has ITEMS 0, POKE_BALLS 1, TM_HM 2, BERRIES 3, KEY_ITEMS 4. hns (I_COMBINE_BAG_POCKETS TRUE) adds MEDICINE 1 and shifts the rest to 2-5. Cite: upstream include/constants/item.h:4; hns include/constants/item.h:7, include/config/item.h:55. ROM: Poké Ball (1) is pocket 2, Potion (28) pocket 1, Oran Berry (520) pocket 4 and Old Rod (709) pocket 5.
- TM moves come from gTMHMItemMoveIds, a table of {u16 itemId, u16 moveId} with a failsafe {0, 0} row at index 0; secondaryId is 0. Cite: include/item.h:96, src/item.c:45. ROM: row 1 is (582 TM01, 264 "FOCUS PUNCH") and item 582's secondaryId is 0.
- Trainer: 52 bytes. ai_flags is a u64 at 0, party at 8, class at 28, music:7/gender:1 at byte 29, name at 31 (11 bytes), battleType at byte 42 bits 0-1, partySize at 43. gTrainers is [DIFFICULTY_COUNT 3][TRAINERS_COUNT], with DIFFICULTY_NORMAL 1. Cite: include/data.h:115,208, src/data.c:232. ROM: Normal row, trainer 402 reads "FALKNER", class 142, 2 mons.
- TRAINERS_COUNT: 855 upstream, 653 in hns (TRAINERS_COUNT_HNS). Cite: upstream include/constants/opponents.h:874; hns include/constants/opponents.h:875, include/constants/opponents_hns.h:678. ROM: Falkner was read at row stride 653.
- TrainerMon: 36 bytes. species at 20, heldItem at 22, lvl at 26, nature/gender/isShiny bits at byte 29, tags at 32. Cite: include/data.h:59. ROM: Falkner's mons read Pidgey (16) Lv 8, and Noctowl (164) Lv 11 holding item 523 ITEM_SITRUS_BERRY.
- Evolution: 12 bytes {method, param, targetSpecies, pad, params pointer at 8}, ending at method 0xFFFF. EvolutionParam is 8 bytes {condition, arg1, arg2, arg3}, ending at CONDITIONS_END 39. Cite: include/pokemon.h:374,382. ROM: Bulbasaur, as above.
- LevelUpMove: 4 bytes {move, level}, ending at 0xFFFF. MAX_LEVEL_UP_MOVES is 20 upstream and 40 in hns. Cite: include/pokemon.h:616/625; upstream include/constants/pokemon.h:182, hns :184. ROM: Bulbasaur's learnset reads move 33 at level 1.
- WildPokemonHeader: 84 bytes. mapGroup and mapNum, then 4 time slots (TIME_MORNING..TIME_NIGHT) of 20 bytes each. Each slot holds pointers in the order land, water, rockSmash, fishing, hidden. Cite: include/wild_encounter.h:30,39, include/constants/rtc.h:98/101. Not checked here; the inventory found 167 headers at 0x091856C4.
- InGameTrade: 60 bytes. Its struct text is taken from src/trade.c: upstream :151, hns :152. Not checked on the ROM.
- Type chart: a 21x21 matrix of uq4_12_t (4 bytes); 1x is 4096. Cite: include/battle_main.h:125, include/fpmath.h:15. Not checked here; the inventory found it at 0x08475D1C.
- BattlePokemon: 136 bytes. status1 is at 80, volatiles at 84, otId at 128, isShiny at 133. Volatiles is 44 bytes, and its bitfields are listed in the layout as [byte, bit, width] from its start. Cite: include/pokemon.h:327,337. Not checked on the ROM; it is for PR 2.
- SaveBlock1: hns adds a u16 saveVersion at 0, so pos is at 4 (upstream 0), location at 8, playerParty at 572, money at 1172, bag at 1380, flags at 6540 and vars at 6844. The size is 15760 (upstream 15568). Cite: hns include/global.h:1198-1200, upstream :1093. Not checked; these are discovered live per ROM.
- Bag pockets: hns has 6 pockets with 236/60/39/160/66/92 slots; upstream has 5 pockets with 30/30/16/64/46. Cite: hns include/global.h:1174, include/constants/global.h:122-127. Not checked.

## Constants and ids
- Script commands: upstream has 231 table slots, and 230 are in the file. Slot 0x79 (SCR_OP_GIVEMON is ScrCmd_nop1) has no macro and is left out, as in 1.9.3. Compared with 1.9.3, these change: trainerbattle 0x5C becomes fixed size (41 bytes; the trainer id is at +3); 0x7C becomes checkfieldmove (byte, byte); 0xDC fadescreenswapbuffers gains a byte; 0xE5 hidefollower and 0xE6 getbraillestringwidth are new. Cite: asm/macros/event.inc, data/script_cmd_table.inc. Not checked here; the inventory found gScriptCmdTable 0x08293BF0 with 247 entries.
- hns script commands 0xE7-0xF6: applymovement2 through checkpartymove, 16 commands, in the patch. Cite: hns data/script_cmd_table.inc:256-271. The ROM count of 247 matches.
- Battle script commands: 256, with opcodes from enum BattleScriptOpcode. Cite: include/constants/battle_script_commands.h:4, upstream src/battle_script_commands.c:585. Not checked here; the inventory's prompt finder worked with these opcodes.
- STRINGID: 0-695 upstream, and gBattleStringsTable is indexed directly. hns appends STRINGID_WILDPKMNDROPPEDITEM 696 and STRINGID_DROPPEDITEMBAGFULL 697. Cite: include/constants/battle_string_ids.h:4, hns :703-704. Not checked here; the inventory found the table at 0x08477838 with 698 slots.
- B_TXT placeholders: 0-71 upstream; hns adds B_TXT_RIVAL_NAME 72. Cite: include/battle_message.h, hns :90. Not checked.
- EFFECT_* (333), MOVE_EFFECT_* (131, MOVE_EFFECT_NONE 0 included), HOLD_EFFECT_* (130) and the evolution enums: the methods are EVO_NONE 0, EVO_LEVEL 1 … EVO_SPIN 8, and there are 39 IF_* conditions. Cite: include/constants/{battle_move_effects.h:4, battle.h:462, hold_effects.h:4, pokemon.h:272/322 (hns :276/326)}. ROM: Pound's effect 1 = EFFECT_HIT; Leftovers' hold effect 41 = HOLD_EFFECT_LEFTOVERS; Bulbasaur's method 1 = EVO_LEVEL.

## Mechanics (layout `mechanics`)
- FLAG_BADGE01_GET: 0x867 upstream (SYSTEM_FLAGS + 7, 8 badges); 0x880 in hns (SYS_FLAGS 0x860 + 0x20, 16 badges). Cite: upstream include/constants/flags.h:1359; hns include/constants/flags_hns.h:1225,1238. Not checked; this is for live discover.
- I_COMBINE_BAG_POCKETS: hns only, TRUE. Cite: hns include/config/item.h:55.
- OW_TIME_OF_DAY_ENCOUNTERS: FALSE upstream, TRUE in hns. OW_TIME_OF_DAY_FALLBACK: TIME_MORNING upstream, TIME_DAY in hns. Cite: include/config/overworld.h:95/97 (hns :96/98). Not checked here; the inventory found 257 non-morning slots in use.
