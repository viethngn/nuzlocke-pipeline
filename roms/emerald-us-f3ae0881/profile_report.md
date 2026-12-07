# Profile report: emerald-us-f3ae0881

base `pokeemerald`, layout `vanilla`, verified: False

| symbol | address | vanilla | diff | evidence |
|---|---|---|---|---|
| gPlayerParty | 0x020244EC | 0x020244EC | +0x0 | 1 consecutive structs pass checksum; slot 1 species 280 confirmed; 1 candidate(s) ['0x20244ec']; confirmed by user; pret symbols f3ae088181bf583e55daf962a92bb46f4f1d07b7 |
| gPlayerPartyCount | 0x020244E9 | 0x020244E9 | +0x0 | byte at party-3 equals 1, matches the party screen; pret symbols f3ae088181bf583e55daf962a92bb46f4f1d07b7 |
| gEnemyParty | 0x02024744 | 0x02024744 | +0x0 | valid struct during battle (species 290, level 2), outside gPlayerParty; candidates ['0x2024744', '0x2038b68', '0x203c7c0', '0x203ca18']; pret symbols f3ae088181bf583e55daf962a92bb46f4f1d07b7 |
| gSaveBlock1Ptr | 0x03005D8C | 0x03005D8C | +0x0 | IWRAM pointer to 0x02025A28, = player x addr 0x02025A28 - 0; x candidates ['0x2025a28', '0x2037360', '0x2037364', '0x3005e5c', '0x3007d8c'], y candidates ['0x2025a2a', '0x2037362', '0x2037366', '0x3005e5e', '0x3006476', '0x300647a']; vanilla 0x03005D8C; pret symbols f3ae088181bf583e55daf962a92bb46f4f1d07b7 |
| gSaveBlock2Ptr | 0x03005D90 | 0x03005D90 | +0x0 | gSaveBlock1Ptr+4 holds EWRAM pointer 0x02024AB4; pret symbols f3ae088181bf583e55daf962a92bb46f4f1d07b7 |
| gMain | 0x030022C0 | 0x030022C0 | +0x0 | callback1/2 + vblankCallback(+0xC) are ROM pointers and vblankCounter2(+0x24) advances at 0x030022C0; callback2 0x08085E5D (overworld) -> 0x08038421 (battle); pret symbols f3ae088181bf583e55daf962a92bb46f4f1d07b7 |
| gBattleTypeFlags | 0x02022FEC | 0x02022FEC | +0x0 | u32 0x4 in a wild battle, 0xC (bit 3, BATTLE_TYPE_TRAINER, set) in a trainer battle; 4 candidate(s), pret symbol chosen over 0x02007E6C, 0x02024B60, 0x0203C7B8; pret symbols f3ae088181bf583e55daf962a92bb46f4f1d07b7: gBattleTypeFlags; pret symbols f3ae088181bf583e55daf962a92bb46f4f1d07b7 |
| gObjectEvents | 0x02037350 | 0x02037350 | +0x0 | pret/pokeemerald symbols branch; pret symbols f3ae088181bf583e55daf962a92bb46f4f1d07b7 |
| gMapHeader | 0x02037318 | 0x02037318 | +0x0 | u32 @0 is a ROM layout pointer with 20x20 (grid 35x34), u32 @4 is a ROM pointer; 1 candidate; re-checked across a warp: new grid 26x23 matches the new header; vanilla 0x02037318; pret symbols f3ae088181bf583e55daf962a92bb46f4f1d07b7 |
| gBackupMapLayout | 0x03005DC0 | 0x03005DC0 | +0x0 | IWRAM (w=35, h=34, ptr in EWRAM) = layout 20x20 + MAP_OFFSET margins (+15, +14); 1 matching candidate of 2 triples; vanilla 0x03005DC0; pret symbols f3ae088181bf583e55daf962a92bb46f4f1d07b7 |
| sb1.pos | 0x00000000 | 0x00000000 | +0x0 | x u16 at 0x02025A28 +1 on Right, -1 on Left; y at x+2 on Down/Up |
| sb1.location | 0x00000004 | 0x00000004 | +0x0 | map group/num at SaveBlock1+0x4 changed across warp (1,4 -> 0,9); SaveBlock1 relocated 0x02025A28 -> 0x02025A60 across the warp; all candidate offsets ['0x4', '0x5', '0x6', '0x7', '0x8', '0x9', '0xa', '0xb', '0x2d', '0x2e', '0x31', '0x32'] |
| sb2.playerName | 0x00000000 | 0x00000000 | +0x0 | text at SaveBlock2+0x0 decodes to 'AAAA', matches typed name |
| sb2.playerGender | 0x00000008 | 0x00000008 | +0x0 | byte at SaveBlock2+0x8 = 0, matches the answered gender |
| sb2.playerTrainerId | 0x0000000A | 0x0000000A | +0x0 | pret/pokeemerald include/global.h |
| gBattlescriptCurrInstr | 0x02024214 | | | gBattleScriptingCommandsTable 0x0831BD10: the only table with >= 248 Thumb pointers dispatched as `ldr =X; ldr [X]; ldrb; ldr =table; lsl #2; ldr [rA, rT]` (at 0x0803DE18, 0x0803E068, 0x0803E096, 0x080458BE); X = gBattlescriptCurrInstr 0x02024214; opcodes = the table slots in the engine's command order (data/pokeemerald_battle_script_cmds.json): yesnobox 0x67 -> 0x0804EBC0, yesnoboxlearnmove 0x5A -> 0x0804E038, yesnoboxstoplearningmove 0x5B -> 0x0804E3C8, trygivecaughtmonnick 0xF3 -> 0x08056BEC; endselectionscript 0x44 (the forfeit box: text rule); each prompt handler's pool holds gBattlescriptCurrInstr; gBattleCommunication 0x02024332: the one RAM word both yesnobox and trygivecaughtmonnick read a byte of at +0 (the state), and yesnobox at +1 (the cursor); gBattleScripting 0x02024474, learnMoveState at +0x1F: the one RAM word and offset both yesnoboxlearnmove and yesnoboxstoplearningmove read a byte at; state 1 = the yes/no input in all four (pokeemerald src/battle_script_commands.c Cmd_yesnobox, Cmd_yesnoboxlearnmove, Cmd_yesnoboxstoplearningmove, Cmd_trygivecaughtmonnick); pret symbols f3ae088181bf583e55daf962a92bb46f4f1d07b7 |
| gBattleCommunication | 0x02024332 | | | gBattleScriptingCommandsTable 0x0831BD10: the only table with >= 248 Thumb pointers dispatched as `ldr =X; ldr [X]; ldrb; ldr =table; lsl #2; ldr [rA, rT]` (at 0x0803DE18, 0x0803E068, 0x0803E096, 0x080458BE); X = gBattlescriptCurrInstr 0x02024214; opcodes = the table slots in the engine's command order (data/pokeemerald_battle_script_cmds.json): yesnobox 0x67 -> 0x0804EBC0, yesnoboxlearnmove 0x5A -> 0x0804E038, yesnoboxstoplearningmove 0x5B -> 0x0804E3C8, trygivecaughtmonnick 0xF3 -> 0x08056BEC; endselectionscript 0x44 (the forfeit box: text rule); each prompt handler's pool holds gBattlescriptCurrInstr; gBattleCommunication 0x02024332: the one RAM word both yesnobox and trygivecaughtmonnick read a byte of at +0 (the state), and yesnobox at +1 (the cursor); gBattleScripting 0x02024474, learnMoveState at +0x1F: the one RAM word and offset both yesnoboxlearnmove and yesnoboxstoplearningmove read a byte at; state 1 = the yes/no input in all four (pokeemerald src/battle_script_commands.c Cmd_yesnobox, Cmd_yesnoboxlearnmove, Cmd_yesnoboxstoplearningmove, Cmd_trygivecaughtmonnick); pret symbols f3ae088181bf583e55daf962a92bb46f4f1d07b7 |
| gBattleScripting.learnMoveState | 0x02024493 | | | gBattleScriptingCommandsTable 0x0831BD10: the only table with >= 248 Thumb pointers dispatched as `ldr =X; ldr [X]; ldrb; ldr =table; lsl #2; ldr [rA, rT]` (at 0x0803DE18, 0x0803E068, 0x0803E096, 0x080458BE); X = gBattlescriptCurrInstr 0x02024214; opcodes = the table slots in the engine's command order (data/pokeemerald_battle_script_cmds.json): yesnobox 0x67 -> 0x0804EBC0, yesnoboxlearnmove 0x5A -> 0x0804E038, yesnoboxstoplearningmove 0x5B -> 0x0804E3C8, trygivecaughtmonnick 0xF3 -> 0x08056BEC; endselectionscript 0x44 (the forfeit box: text rule); each prompt handler's pool holds gBattlescriptCurrInstr; gBattleCommunication 0x02024332: the one RAM word both yesnobox and trygivecaughtmonnick read a byte of at +0 (the state), and yesnobox at +1 (the cursor); gBattleScripting 0x02024474, learnMoveState at +0x1F: the one RAM word and offset both yesnoboxlearnmove and yesnoboxstoplearningmove read a byte at; state 1 = the yes/no input in all four (pokeemerald src/battle_script_commands.c Cmd_yesnobox, Cmd_yesnoboxlearnmove, Cmd_yesnoboxstoplearningmove, Cmd_trygivecaughtmonnick) |
| gStringVar4 | 0x02021FC4 | | | EWRAM buffer holds the encoded name then 'booted up the PC' within 40 bytes; 1 candidate(s): 0x02021FC4; vanilla prior 0x02021FC4; pret symbols f3ae088181bf583e55daf962a92bb46f4f1d07b7 |
| gPokemonStoragePtr | 0x03005D94 | | | IWRAM 0x03005D94 holds 0x0202985C; 14 box names ('BOX1'..'BOX14') decode as game text at +0x8344; pret symbols f3ae088181bf583e55daf962a92bb46f4f1d07b7 |
| sStartMenuActions | 0x02037610 | | | start menu: 7 (sMenu entry count) distinct u8 action ids at 0x02037610, each indexing the ROM table of {text, func} entries at 0x08510540; texts ['POKéDEX', 'POKéMON', 'BAG', '', 'SAVE', 'OPTION', 'EXIT']; 1 candidate; pret symbols f3ae088181bf583e55daf962a92bb46f4f1d07b7: sCurrentStartMenuActions; pret symbols f3ae088181bf583e55daf962a92bb46f4f1d07b7 |
| gStartMenuCursor | 0x0203CD92 | | | start menu: u8 +1 on Down and back on Up (2 cycles), it is sMenu.cursorPos (sMenu 0x0203CD90 + 2); 2 candidate(s) |
| gPartyMenuCursor | 0x0203CED1 | | | party menu: u8 +1 on Down and back on Up (2 cycles), reads [0, 1, 2, 7, 0] over Down x4 (slots 0..2, CANCEL, wrap); 2 cycling candidate(s), the only one that leaves 0..2 on CANCEL |
| gPlayerAvatar | 0x02037590 | | | turn in place (pressed Down, facing 4 -> 1, position unchanged): byte +0 reads 0x21 (on foot + controllable, no bike/surf/underwater bit) throughout, byte +2 (runningState) 0 -> 1 -> 0; 1 candidate(s). Player object is slot 0 and its sprite is 0, so spriteId/objectEventId read 0 and do not discriminate; pret symbols f3ae088181bf583e55daf962a92bb46f4f1d07b7 |
| gDisplayedStringBattle | 0x02022E2C | | | EWRAM buffer holds the encoded battle text (1 candidate(s): 0x02022E2C); 'What will' prompt starts here; pret symbols f3ae088181bf583e55daf962a92bb46f4f1d07b7 |
| gActionSelectionCursor | 0x020244AC | | | u8 0 at the FIGHT menu, +1 after Right, back to 0 after Left (2 cycles); 1 candidate(s): 0x020244AC; pret symbols f3ae088181bf583e55daf962a92bb46f4f1d07b7; widened to u8[4]: 1.9.3 u8[MAX_BATTLERS_COUNT]; entry 0 discovered earlier; every use is read back |
| gMoveSelectionCursor | 0x020244B0 | | | u8 0 in the move menu, +2 after Down, back to 0 after Up (2 cycles); lead has 4 move(s); 1 candidate(s): 0x020244B0; pret symbols f3ae088181bf583e55daf962a92bb46f4f1d07b7; widened to u8[4]: 1.9.3 u8[MAX_BATTLERS_COUNT]; entry 0 discovered earlier; every use is read back |
| gBattlerControllerFuncs | 0x03005D60 | | | u32 [0] is ROM pointer 0x08057589 in the action menu (also after B from the move menu) and 0x08057BFD in the move menu, constant across 4 / 3 snapshots over 30 frames; [1] is a ROM pointer throughout; constant 0x080597B5 during the RUN text; 1 candidate(s) after narrowing; pret symbols f3ae088181bf583e55daf962a92bb46f4f1d07b7 |
| gBagPosition.pocket | 0x0203CE5D | | | battle bag: byte +/-1 on Right/Left and restored; structural: cursorPosition[pocket] == pocket+3+2*pocket (pocket 1); 2 pocket and 14 cursor candidate(s) |
| gBagPosition.cursor | 0x0203CE62 | | | battle bag: byte +/-1 on Down/Up and restored; structural: cursorPosition[pocket] == pocket+3+2*pocket; 2 pocket and 14 cursor candidate(s) |
| gBagPosition | 0x0203CE58 | | | structural: struct BagPosition base = pocket byte 0x0203CE5D - 5; 2 pocket and 14 cursor candidate(s); pret symbols f3ae088181bf583e55daf962a92bb46f4f1d07b7 |
| sb1.bagPokeBalls | 0x00000650 | | | u16 item id 4 (POKé BALL) at SaveBlock1+0x650; quantity XOR key16 0x0704 == 5 (the in-game count); 4 candidate(s) |
| sb2.encryptionKey | 0x000000AC | | | u32 at SaveBlock2+0xAC has low 16 bits 0x0704, the key that makes the ball quantity read 5; vanilla offset |
| sNamingCursor | 0x0202065E | | | u16 x at +0, y at +2: follow Right/Left and Down/Up by 1 (2 cycles), steady when idle; lowest of 2 pair(s) |
| sNamingScreen | 0x02039F94 | | | pointer to the keyboard's heap block data 0x0200E7FC (aliases ['0x2039f94', '0x203ce54', '0x300090c']; evidence only, the runtime finds the block by its heap header): the name buffer +0x1800 went 0xFF -> character -> 0xFF on A then B; the page byte +0x1E22 cycled over Select; pret symbols f3ae088181bf583e55daf962a92bb46f4f1d07b7 |
| gBagPockets | 0x02039DD8 | | | 5 consecutive 8-byte entries (SaveBlock1 pointer, u8 capacity); regions tile SaveBlock1+0x560..0x848; entries for Items (+0x560, found by contents), Key Items (+0x5D8, found by contents), Poké Balls (+0x650, found by contents), TM/HM (+0x690, found by contents), Berries (+0x790, found by contents); pret symbols f3ae088181bf583e55daf962a92bb46f4f1d07b7 |
| sb1.flags | 0x00001270 | | | bit signature at SaveBlock1+0x1270: 5 set flag(s) [82, 116, 2144, 2145, 2240] are 1, 9 clear flag(s) [1, 2151, 2152, 2153, 2154, 2155, 2156, 2157, 2158] are 0; the only match in the first 0x3000 bytes; Signature of vanilla-live-1 save after getting the Pokedex (pokeemerald flags.h). |
| sb1.money | 0x00000490 | | | u32 at SaveBlock1+0x490 XOR SaveBlock2 encryptionKey 0x7B32E6E0 = 500, the trainer card amount; the only match |
| gMoveForgetCursor | 0x020128C2 | | | forget-move screen: byte +1 on Down and back on Up, 2 cycles; 1 candidate. It sits in the summary screen's heap struct (not a fixed global): evidence only, learn_move calibrates the cursor on the screen every time |
| sb1.vars | 0x0000139C | | | 1 pool(s) holding gSaveBlock1Ptr 0x03005D8C next to a RAM-pointer table (pools at 0x0809D68C); one table 0x081DBA0C (22 RAM pointers); one negative constant 0xFFFF939C in those pools: offset = K + 2 * VARS_START 0x4000 = 0x139C; equals the flags' end 0x1270 + 300 (SaveBlock1 order flags, vars: expansion 1.9.3 include/global.h); size 2 * VARS_COUNT 256 is the 1.9.3 constant (include/constants/vars.h), not read from code |
| sLockFieldControls | 0x03000F2C | | | u8 0 before/after, 1 while the PC message and menu show; 9 candidate(s): 0x02000AC5, 0x02000AC7, 0x02001E3C, 0x02001F7C, 0x02037375, 0x02037399, 0x020373BD, 0x020373E1, 0x03000F2C; vanilla prior 0x03000F2C; pret symbols f3ae088181bf583e55daf962a92bb46f4f1d07b7 |
| sMenu | 0x0203CD90 | | | byte x/x+1/x on Down/Up with menu struct shape; 1 candidate(s): 0x0203CD92; vanilla prior 0x0203CD90 |
| gWindows | 0x02020004 | | | entry 1 (sMenu.windowId) bg != 0xFF with menu open, 0xFF after close; all 32 bg values plausible; 1 candidate(s): 0x02020004; vanilla prior 0x02020004; pret symbols f3ae088181bf583e55daf962a92bb46f4f1d07b7 |
| gBattleMons | 0x02024084 | | | u16 species 281 + level/hp/maxHP/stats/moves/pp/nickname/personality matched the lead mon at +0x0..; entry 1 at +0x58 holds gEnemyParty[0] (species 288, level 3); layout discovered by value, not from the 1.9.3 header: species@0x0, attack@0x2, stats@0x2, defense@0x4, speed@0x6, spAttack@0x8, spDefense@0xA, moves@0xC, ivs@0x14, statStages@0x18, ability@0x20, types@0x21, pp@0x24, hp@0x28, level@0x2A, maxHP@0x2C, item@0x2E, nickname@0x30, personality@0x48, status1@0x4C, status2@0x50, otId@0x54; inferred (zero at discovery): item, status1, status2; pret symbols f3ae088181bf583e55daf962a92bb46f4f1d07b7: gBattleMons; pret symbols f3ae088181bf583e55daf962a92bb46f4f1d07b7 |
| gMultiUsePlayerCursor | 0x03005D74 | | | u8 battler ids [1, 2, 3] over Right, Right (Right steps forward) in the target picker of TACKLE (controller 0x08057825); 1.9.3 cursor order (0, 2, 3, 1) over the reachable battlers [2, 3, 1], starting on battler 1; 1 candidate(s): 0x03005D74; pret symbols f3ae088181bf583e55daf962a92bb46f4f1d07b7 |
| gTextPrinters | 0x020201B0 | | | pret symbols f3ae088181bf583e55daf962a92bb46f4f1d07b7 |
| sBoxCursorArea | 0x02039D78 | | | byte before the position: 0 in the box, 2 on the box title (Up from row 1); pret symbols f3ae088181bf583e55daf962a92bb46f4f1d07b7 |
| sBoxCursorPosition | 0x02039D79 | | | follows Right/Left by 1 and Down/Up by 6 over 3 cycles, steady when idle: 1 candidate (a cursor in the box); pret symbols f3ae088181bf583e55daf962a92bb46f4f1d07b7 |
| sPartyMenuInternal | 0x0203CEC4 | | | EWRAM pointer 0x02000010 at -13 bytes from gPartyMenuCursor; the only one of 64 words that lands 0..64 before sPartySubmenuActions 0x0200001F (offset 15); pret symbols f3ae088181bf583e55daf962a92bb46f4f1d07b7: sPartyMenuInternal; pret symbols f3ae088181bf583e55daf962a92bb46f4f1d07b7 |
| sPartySubmenuActions | 0x0200001F | | | party submenu: 4 (sMenu entry count) distinct u8 action ids at 0x0200001F, each indexing the ROM table of {text, func} entries at 0x08615C08; texts ['SUMMARY', 'SWITCH', 'ITEM', 'CANCEL']; 1 candidate; 9 candidates; the only one an EWRAM pointer near gPartyMenuCursor lands 0..64 before (PartyMenuInternal.actions): 0x0203CEC4 -> 0x02000010 (pret symbols f3ae088181bf583e55daf962a92bb46f4f1d07b7: sPartyMenuInternal); a heap field (PartyMenuInternal.actions, block 0x02000010 on this map): evidence only, never read; the submenu is read through sPartyMenuInternal + layouts.PartyMenuInternal.actions |
| gPartySubmenuCursor | 0x0203CD92 | | | party submenu: u8 +1 on Down and back on Up (2 cycles), it is sMenu.cursorPos (sMenu 0x0203CD90 + 2); 2 candidate(s) |
| sStorage.menuItems | 0x02003F10 | | | 5 8-byte entries {ROM text pointer, text id}: ['STORE', 'SUMMARY', 'MARK', 'RELEASE', 'CANCEL'] (ids [1, 6, 8, 7, 0]), found while the menu was open |
| sChooseBoxMenu.curBox | 0x0200533C | | | the box chooser's index: follows Right/Left by 1 over 3 cycles, steady when idle: 1 candidate (a heap struct member: re-verified on every use) |
| sMartInfo.itemList | 0x02039F68 | | | pointer to the ROM list of 11 item ids [4, 13, 14, 18, 17, 85, 86, 77, 75, 76, 121] at 0x08207D8C, followed by the u16 item count (read live: the list changes per clerk and badge count) |
| gBattleWeather | 0x020243CC | | | pret symbols f3ae088181bf583e55daf962a92bb46f4f1d07b7 |

## Mode signatures (callback2)

- overworld: 0x08085E5D
- battle: 0x08038421
- start_menu: 0x08085E5D
- party_menu: 0x081B01B1
- bag: 0x081AAD5D
- naming_screen: 0x080E4F59
- move_forget: 0x081BFAB5
- pc_storage: 0x080C7D55
- party_submenu: 0x081B01B1
- field_bag: 0x081AAD5D
- mart_list: 0x080DFD65
- load_map: 0x08085FCD
- egg_hatch: 0x08071A95

## Battle signatures (gBattlerControllerFuncs[0])

- action_menu: 0x08057589
- move_menu: 0x08057BFD
- yes_no: 0x08057505
- target_picker: 0x08057825
- party_select: 0x08059829

## Layout Storage

- boxes_off: +0x4
- boxes: +0xE
- per_box: +0x1E
- mon_size: +0x50
- names_off: +0x8344
- evidence: "IWRAM 0x03005D94 holds 0x0202985C; 14 box names ('BOX1'..'BOX14') decode as game text at +0x8344", 'currentBox byte = 0 < 14 boxes', 'names_off 0x8344 = boxes_off 4 + 14 boxes * 30 slots * 80 bytes', '1 boxed Pokemon decode with a valid checksum at that size, 0 fail'

## Layout FieldMenus

- field_bag_callback: +0x8086195
- start_menu_items_table: +0x8510540
- party_submenu_items_table: +0x8615C08
- start_menu_entries: 'POKéDEX', 'POKéMON', 'BAG', '', 'SAVE', 'OPTION', 'EXIT'
- party_submenu_entries: 'SUMMARY', 'SWITCH', 'ITEM', 'CANCEL'

## Layout PlayerAvatar

- flags_off: +0x0 (walking flags byte 0x21)
- running_state_off: +0x2 (0 -> 1 -> 0 over a turn in place)
- surf_bit: +0x8 (PLAYER_AVATAR_FLAG_SURFING prior 0x08: read clear (flags 0x21) while walking; unconfirmed until the player is seen surfing)
- surf_bit_confirmed: false

## Layout BattlePokemon

- species: +0x0 (found by value: u16 281 (anchor))
- attack: +0x2 (found by value: u16 31 (5 consecutive stats))
- stats: +0x2 (found by value: atk, def, spe, spa, spd are consecutive u16)
- defense: +0x4 (found by value: u16 26 (5 consecutive stats))
- speed: +0x6 (found by value: u16 25 (5 consecutive stats))
- spAttack: +0x8 (found by value: u16 36 (5 consecutive stats))
- spDefense: +0xA (found by value: u16 28 (5 consecutive stats))
- moves: +0xC (found by value: 4 x u16 moves [10, 45, 116, 52])
- ivs: +0x14 (found by value: u32 low 30 bits == packed IVs 0x3859464A)
- statStages: +0x18 (found by value: 8 x u8 == 6 (neutral stages))
- ability: +0x20 (found by value: u8 66 is one of the species' abilities [66] (1 candidate(s), nearest types))
- types: +0x21 (found by value: u8 10,1 then third byte 0x00 (1 candidate(s)))
- pp: +0x24 (found by value: 4 x u8 pp [32, 40, 30, 25])
- hp: +0x28 (found by value: u16 hp 38)
- level: +0x2A (found by value: u8 level 16 (1 candidate(s), nearest to hp))
- maxHP: +0x2C (found by value: u16 maxHP 46)
- item: +0x2E (inferred (zero at discovery): right after maxHP (header order))
- nickname: +0x30 (found by value: nickname bytes 'COMBUSKEN')
- personality: +0x48 (found by value: u32 personality 0x1E95DC7E)
- status1: +0x4C (inferred (zero at discovery): right after personality (header order))
- status2: +0x50 (inferred (zero at discovery): right after status1 (header order))
- otId: +0x54 (found by value: u32 otId 0xA74BA223)

## Layout Bag

- balls_pocket: +0x1
- pockets.Items: SaveBlock1+0x560, 30 slots (gBagPockets[0] = SaveBlock1+0x560, capacity 30 (exact); 1 non-empty slot(s) from SaveBlock1+0x560, every item in items.json pocket 'Items', quantities 1..999 after XOR with key16 0x6086: POTION x1)
- pockets.Poké Balls: SaveBlock1+0x650, 16 slots (gBagPockets[1] = SaveBlock1+0x650, capacity 16 (exact); 1 non-empty slot(s) from SaveBlock1+0x650, every item in items.json pocket 'Poké Balls', quantities 1..999 after XOR with key16 0x6086: POKé BALL x8)
- pockets.TM/HM: SaveBlock1+0x690, 64 slots (gBagPockets[2] = SaveBlock1+0x690, capacity 64 (exact); 2 non-empty slot(s) from SaveBlock1+0x690, every item in items.json pocket 'TM/HM', quantities 1..999 after XOR with key16 0x6086: TM28 x1, HM02 x1)
- pockets.Berries: SaveBlock1+0x790, 46 slots (gBagPockets[3] = SaveBlock1+0x790, capacity 46 (exact); 1 non-empty slot(s) from SaveBlock1+0x790, every item in items.json pocket 'Berries', quantities 1..999 after XOR with key16 0x6086: ORAN BERRY x1)
- pockets.Key Items: SaveBlock1+0x5D8, 30 slots (gBagPockets[4] = SaveBlock1+0x5D8, capacity 30 (exact); 1 non-empty slot(s) from SaveBlock1+0x5D8, every item in items.json pocket 'Key Items', quantities 1..999 after XOR with key16 0x6086: MACH BIKE x1)

## Layout NamingScreen

- rows: +0x4
- cols: +0x8
- max_chars: +0xA
- buffer_off: +0x1800
- page_off: +0x1E22
- template_off: +0x1E28
- grids.upper: ['ABCDEF .', 'GHIJKL ,', 'MNOPQRS ', 'TUVWXYZ ']
- grids.lower: ['abcdef .', 'ghijkl ,', 'mnopqrs ', 'tuvwxyz ']
- grids.symbols: ['01234   ', '56789   ', '!?♂♀/-  ', "…“”‘'   "]
- grid_addr.upper: 140033632
- grid_addr.lower: 140033600
- grid_addr.symbols: 140033664
- evidence.naming_screen: 'callback2 0x080E4F59, not a known screen, with the ROM keyboard grids found, a live heap block holding a naming template, and A/B typing then deleting one character'
- evidence.cursor: 'u16 x/y at 0x0202065E; 97 cells explored with Left/Right/Up/Down/Select; the keyboard wraps, the button column (x = 8) is shorter, and a page switch lands on a clamped cell'
- evidence.buffer: 'name buffer = struct + 0x1800; page byte = struct + 0x1E22; typed 1 char per page then B'
- evidence.max_chars: 'ROM template at struct + 0x1E28: byte 1 = 10'
- evidence.start: 'START moves the cursor to cell (2, 8, 2) (the OK button); A was never pressed on it'
- pages.symbols: 0
- pages.upper: 1
- pages.lower: 2
- moves.0:0,0: {'Left': '0:6,0', 'Right': '0:1,0', 'Up': '0:0,3', 'Down': '0:0,1', 'Select': '1:0,0'}
- moves.0:0,1: {'Left': '0:6,1', 'Right': '0:1,1', 'Up': '0:0,0', 'Down': '0:0,2', 'Select': '1:0,1'}
- moves.0:0,2: {'Left': '0:6,1', 'Right': '0:1,2', 'Up': '0:0,1', 'Down': '0:0,3', 'Select': '1:0,2'}
- moves.0:0,3: {'Left': '0:6,2', 'Right': '0:1,3', 'Up': '0:0,2', 'Down': '0:0,0', 'Select': '1:0,3'}
- moves.0:1,0: {'Left': '0:0,0', 'Right': '0:2,0', 'Up': '0:1,3', 'Down': '0:1,1', 'Select': '1:1,0'}
- moves.0:1,1: {'Left': '0:0,1', 'Right': '0:2,1', 'Up': '0:1,0', 'Down': '0:1,2', 'Select': '1:1,1'}
- moves.0:1,2: {'Left': '0:0,2', 'Right': '0:2,2', 'Up': '0:1,1', 'Down': '0:1,3', 'Select': '1:1,2'}
- moves.0:1,3: {'Left': '0:0,3', 'Right': '0:2,3', 'Up': '0:1,2', 'Down': '0:1,0', 'Select': '1:1,3'}
- moves.0:2,0: {'Left': '0:1,0', 'Right': '0:3,0', 'Up': '0:2,3', 'Down': '0:2,1', 'Select': '1:2,0'}
- moves.0:2,1: {'Left': '0:1,1', 'Right': '0:3,1', 'Up': '0:2,0', 'Down': '0:2,2', 'Select': '1:2,1'}
- moves.0:2,2: {'Left': '0:1,2', 'Right': '0:3,2', 'Up': '0:2,1', 'Down': '0:2,3', 'Select': '1:2,2'}
- moves.0:2,3: {'Left': '0:1,3', 'Right': '0:3,3', 'Up': '0:2,2', 'Down': '0:2,0', 'Select': '1:2,3'}
- moves.0:3,0: {'Left': '0:2,0', 'Right': '0:4,0', 'Up': '0:3,3', 'Down': '0:3,1', 'Select': '1:3,0'}
- moves.0:3,1: {'Left': '0:2,1', 'Right': '0:4,1', 'Up': '0:3,0', 'Down': '0:3,2', 'Select': '1:3,1'}
- moves.0:3,2: {'Left': '0:2,2', 'Right': '0:4,2', 'Up': '0:3,1', 'Down': '0:3,3', 'Select': '1:3,2'}
- moves.0:3,3: {'Left': '0:2,3', 'Right': '0:4,3', 'Up': '0:3,2', 'Down': '0:3,0', 'Select': '1:3,3'}
- moves.0:4,0: {'Left': '0:3,0', 'Right': '0:5,0', 'Up': '0:4,3', 'Down': '0:4,1', 'Select': '1:4,0'}
- moves.0:4,1: {'Left': '0:3,1', 'Right': '0:5,1', 'Up': '0:4,0', 'Down': '0:4,2', 'Select': '1:4,1'}
- moves.0:4,2: {'Left': '0:3,2', 'Right': '0:5,2', 'Up': '0:4,1', 'Down': '0:4,3', 'Select': '1:4,2'}
- moves.0:4,3: {'Left': '0:3,3', 'Right': '0:5,3', 'Up': '0:4,2', 'Down': '0:4,0', 'Select': '1:4,3'}
- moves.0:5,0: {'Left': '0:4,0', 'Right': '0:6,0', 'Up': '0:5,3', 'Down': '0:5,1', 'Select': '1:5,0'}
- moves.0:5,1: {'Left': '0:4,1', 'Right': '0:6,1', 'Up': '0:5,0', 'Down': '0:5,2', 'Select': '1:5,1'}
- moves.0:5,2: {'Left': '0:4,2', 'Right': '0:6,1', 'Up': '0:5,1', 'Down': '0:5,3', 'Select': '1:5,2'}
- moves.0:5,3: {'Left': '0:4,3', 'Right': '0:6,2', 'Up': '0:5,2', 'Down': '0:5,0', 'Select': '1:5,3'}
- moves.0:6,0: {'Left': '0:5,0', 'Right': '0:0,0', 'Up': '0:6,2', 'Down': '0:6,1', 'Select': '1:8,0'}
- moves.0:6,1: {'Left': '0:5,1', 'Right': '0:0,1', 'Up': '0:6,0', 'Down': '0:6,2', 'Select': '1:8,1'}
- moves.0:6,2: {'Left': '0:5,3', 'Right': '0:0,3', 'Up': '0:6,1', 'Down': '0:6,0', 'Select': '1:8,2'}
- moves.1:0,0: {'Left': '1:8,0', 'Right': '1:1,0', 'Up': '1:0,3', 'Down': '1:0,1', 'Select': '2:0,0'}
- moves.1:0,1: {'Left': '1:8,1', 'Right': '1:1,1', 'Up': '1:0,0', 'Down': '1:0,2', 'Select': '2:0,1'}
- moves.1:0,2: {'Left': '1:8,1', 'Right': '1:1,2', 'Up': '1:0,1', 'Down': '1:0,3', 'Select': '2:0,2'}
- moves.1:0,3: {'Left': '1:8,2', 'Right': '1:1,3', 'Up': '1:0,2', 'Down': '1:0,0', 'Select': '2:0,3'}
- moves.1:1,0: {'Left': '1:0,0', 'Right': '1:2,0', 'Up': '1:1,3', 'Down': '1:1,1', 'Select': '2:1,0'}
- moves.1:1,1: {'Left': '1:0,1', 'Right': '1:2,1', 'Up': '1:1,0', 'Down': '1:1,2', 'Select': '2:1,1'}
- moves.1:1,2: {'Left': '1:0,2', 'Right': '1:2,2', 'Up': '1:1,1', 'Down': '1:1,3', 'Select': '2:1,2'}
- moves.1:1,3: {'Left': '1:0,3', 'Right': '1:2,3', 'Up': '1:1,2', 'Down': '1:1,0', 'Select': '2:1,3'}
- moves.1:2,0: {'Left': '1:1,0', 'Right': '1:3,0', 'Up': '1:2,3', 'Down': '1:2,1', 'Select': '2:2,0'}
- moves.1:2,1: {'Left': '1:1,1', 'Right': '1:3,1', 'Up': '1:2,0', 'Down': '1:2,2', 'Select': '2:2,1'}
- moves.1:2,2: {'Left': '1:1,2', 'Right': '1:3,2', 'Up': '1:2,1', 'Down': '1:2,3', 'Select': '2:2,2'}
- moves.1:2,3: {'Left': '1:1,3', 'Right': '1:3,3', 'Up': '1:2,2', 'Down': '1:2,0', 'Select': '2:2,3'}
- moves.1:3,0: {'Left': '1:2,0', 'Right': '1:4,0', 'Up': '1:3,3', 'Down': '1:3,1', 'Select': '2:3,0'}
- moves.1:3,1: {'Left': '1:2,1', 'Right': '1:4,1', 'Up': '1:3,0', 'Down': '1:3,2', 'Select': '2:3,1'}
- moves.1:3,2: {'Left': '1:2,2', 'Right': '1:4,2', 'Up': '1:3,1', 'Down': '1:3,3', 'Select': '2:3,2'}
- moves.1:3,3: {'Left': '1:2,3', 'Right': '1:4,3', 'Up': '1:3,2', 'Down': '1:3,0', 'Select': '2:3,3'}
- moves.1:4,0: {'Left': '1:3,0', 'Right': '1:5,0', 'Up': '1:4,3', 'Down': '1:4,1', 'Select': '2:4,0'}
- moves.1:4,1: {'Left': '1:3,1', 'Right': '1:5,1', 'Up': '1:4,0', 'Down': '1:4,2', 'Select': '2:4,1'}
- moves.1:4,2: {'Left': '1:3,2', 'Right': '1:5,2', 'Up': '1:4,1', 'Down': '1:4,3', 'Select': '2:4,2'}
- moves.1:4,3: {'Left': '1:3,3', 'Right': '1:5,3', 'Up': '1:4,2', 'Down': '1:4,0', 'Select': '2:4,3'}
- moves.1:5,0: {'Left': '1:4,0', 'Right': '1:6,0', 'Up': '1:5,3', 'Down': '1:5,1', 'Select': '2:5,0'}
- moves.1:5,1: {'Left': '1:4,1', 'Right': '1:6,1', 'Up': '1:5,0', 'Down': '1:5,2', 'Select': '2:5,1'}
- moves.1:5,2: {'Left': '1:4,2', 'Right': '1:6,2', 'Up': '1:5,1', 'Down': '1:5,3', 'Select': '2:5,2'}
- moves.1:5,3: {'Left': '1:4,3', 'Right': '1:6,3', 'Up': '1:5,2', 'Down': '1:5,0', 'Select': '2:5,3'}
- moves.1:6,0: {'Left': '1:5,0', 'Right': '1:7,0', 'Up': '1:6,3', 'Down': '1:6,1', 'Select': '2:6,0'}
- moves.1:6,1: {'Left': '1:5,1', 'Right': '1:7,1', 'Up': '1:6,0', 'Down': '1:6,2', 'Select': '2:6,1'}
- moves.1:6,2: {'Left': '1:5,2', 'Right': '1:7,2', 'Up': '1:6,1', 'Down': '1:6,3', 'Select': '2:6,2'}
- moves.1:6,3: {'Left': '1:5,3', 'Right': '1:7,3', 'Up': '1:6,2', 'Down': '1:6,0', 'Select': '2:6,3'}
- moves.1:7,0: {'Left': '1:6,0', 'Right': '1:8,0', 'Up': '1:7,3', 'Down': '1:7,1', 'Select': '2:7,0'}
- moves.1:7,1: {'Left': '1:6,1', 'Right': '1:8,1', 'Up': '1:7,0', 'Down': '1:7,2', 'Select': '2:7,1'}
- moves.1:7,2: {'Left': '1:6,2', 'Right': '1:8,1', 'Up': '1:7,1', 'Down': '1:7,3', 'Select': '2:7,2'}
- moves.1:7,3: {'Left': '1:6,3', 'Right': '1:8,2', 'Up': '1:7,2', 'Down': '1:7,0', 'Select': '2:7,3'}
- moves.1:8,0: {'Left': '1:7,0', 'Right': '1:0,0', 'Up': '1:8,2', 'Down': '1:8,1', 'Select': '2:8,0'}
- moves.1:8,1: {'Left': '1:7,2', 'Right': '1:0,2', 'Up': '1:8,0', 'Down': '1:8,2', 'Select': '2:8,1'}
- moves.1:8,2: {'Left': '1:7,3', 'Right': '1:0,3', 'Up': '1:8,1', 'Down': '1:8,0', 'Select': '2:8,2'}
- moves.2:0,0: {'Left': '2:8,0', 'Right': '2:1,0', 'Up': '2:0,3', 'Down': '2:0,1', 'Select': '0:0,0'}
- moves.2:0,1: {'Left': '2:8,1', 'Right': '2:1,1', 'Up': '2:0,0', 'Down': '2:0,2', 'Select': '0:0,1'}
- moves.2:0,2: {'Left': '2:8,1', 'Right': '2:1,2', 'Up': '2:0,1', 'Down': '2:0,3', 'Select': '0:0,2'}
- moves.2:0,3: {'Left': '2:8,2', 'Right': '2:1,3', 'Up': '2:0,2', 'Down': '2:0,0', 'Select': '0:0,3'}
- moves.2:1,0: {'Left': '2:0,0', 'Right': '2:2,0', 'Up': '2:1,3', 'Down': '2:1,1', 'Select': '0:1,0'}
- moves.2:1,1: {'Left': '2:0,1', 'Right': '2:2,1', 'Up': '2:1,0', 'Down': '2:1,2', 'Select': '0:1,1'}
- moves.2:1,2: {'Left': '2:0,2', 'Right': '2:2,2', 'Up': '2:1,1', 'Down': '2:1,3', 'Select': '0:1,2'}
- moves.2:1,3: {'Left': '2:0,3', 'Right': '2:2,3', 'Up': '2:1,2', 'Down': '2:1,0', 'Select': '0:1,3'}
- moves.2:2,0: {'Left': '2:1,0', 'Right': '2:3,0', 'Up': '2:2,3', 'Down': '2:2,1', 'Select': '0:2,0'}
- moves.2:2,1: {'Left': '2:1,1', 'Right': '2:3,1', 'Up': '2:2,0', 'Down': '2:2,2', 'Select': '0:2,1'}
- moves.2:2,2: {'Left': '2:1,2', 'Right': '2:3,2', 'Up': '2:2,1', 'Down': '2:2,3', 'Select': '0:2,2'}
- moves.2:2,3: {'Left': '2:1,3', 'Right': '2:3,3', 'Up': '2:2,2', 'Down': '2:2,0', 'Select': '0:2,3'}
- moves.2:3,0: {'Left': '2:2,0', 'Right': '2:4,0', 'Up': '2:3,3', 'Down': '2:3,1', 'Select': '0:3,0'}
- moves.2:3,1: {'Left': '2:2,1', 'Right': '2:4,1', 'Up': '2:3,0', 'Down': '2:3,2', 'Select': '0:3,1'}
- moves.2:3,2: {'Left': '2:2,2', 'Right': '2:4,2', 'Up': '2:3,1', 'Down': '2:3,3', 'Select': '0:3,2'}
- moves.2:3,3: {'Left': '2:2,3', 'Right': '2:4,3', 'Up': '2:3,2', 'Down': '2:3,0', 'Select': '0:3,3'}
- moves.2:4,0: {'Left': '2:3,0', 'Right': '2:5,0', 'Up': '2:4,3', 'Down': '2:4,1', 'Select': '0:4,0'}
- moves.2:4,1: {'Left': '2:3,1', 'Right': '2:5,1', 'Up': '2:4,0', 'Down': '2:4,2', 'Select': '0:4,1'}
- moves.2:4,2: {'Left': '2:3,2', 'Right': '2:5,2', 'Up': '2:4,1', 'Down': '2:4,3', 'Select': '0:4,2'}
- moves.2:4,3: {'Left': '2:3,3', 'Right': '2:5,3', 'Up': '2:4,2', 'Down': '2:4,0', 'Select': '0:4,3'}
- moves.2:5,0: {'Left': '2:4,0', 'Right': '2:6,0', 'Up': '2:5,3', 'Down': '2:5,1', 'Select': '0:5,0'}
- moves.2:5,1: {'Left': '2:4,1', 'Right': '2:6,1', 'Up': '2:5,0', 'Down': '2:5,2', 'Select': '0:5,1'}
- moves.2:5,2: {'Left': '2:4,2', 'Right': '2:6,2', 'Up': '2:5,1', 'Down': '2:5,3', 'Select': '0:5,2'}
- moves.2:5,3: {'Left': '2:4,3', 'Right': '2:6,3', 'Up': '2:5,2', 'Down': '2:5,0', 'Select': '0:5,3'}
- moves.2:6,0: {'Left': '2:5,0', 'Right': '2:7,0', 'Up': '2:6,3', 'Down': '2:6,1', 'Select': '0:5,0'}
- moves.2:6,1: {'Left': '2:5,1', 'Right': '2:7,1', 'Up': '2:6,0', 'Down': '2:6,2', 'Select': '0:5,1'}
- moves.2:6,2: {'Left': '2:5,2', 'Right': '2:7,2', 'Up': '2:6,1', 'Down': '2:6,3', 'Select': '0:5,2'}
- moves.2:6,3: {'Left': '2:5,3', 'Right': '2:7,3', 'Up': '2:6,2', 'Down': '2:6,0', 'Select': '0:5,3'}
- moves.2:7,0: {'Left': '2:6,0', 'Right': '2:8,0', 'Up': '2:7,3', 'Down': '2:7,1', 'Select': '0:5,0'}
- moves.2:7,1: {'Left': '2:6,1', 'Right': '2:8,1', 'Up': '2:7,0', 'Down': '2:7,2', 'Select': '0:5,1', 'Start': '2:8,2'}
- moves.2:7,2: {'Left': '2:6,2', 'Right': '2:8,1', 'Up': '2:7,1', 'Down': '2:7,3', 'Select': '0:5,2'}
- moves.2:7,3: {'Left': '2:6,3', 'Right': '2:8,2', 'Up': '2:7,2', 'Down': '2:7,0', 'Select': '0:5,3'}
- moves.2:8,0: {'Left': '2:7,0', 'Right': '2:0,0', 'Up': '2:8,2', 'Down': '2:8,1', 'Select': '0:6,0'}
- moves.2:8,1: {'Left': '2:7,1', 'Right': '2:0,1', 'Up': '2:8,0', 'Down': '2:8,2', 'Select': '0:6,1'}
- moves.2:8,2: {'Left': '2:7,3', 'Right': '2:0,3', 'Up': '2:8,1', 'Down': '2:8,0', 'Select': '0:6,2'}

## Layout PCStorage

- cols: +0x6
- menu_entry: +0x8
- main_menu_table: +0x85716C0
- main_menu: 'WITHDRAW POKéMON', 'DEPOSIT POKéMON', 'MOVE POKéMON', 'MOVE ITEMS', 'SEE YA!'
- pc_menu.names_table: 140032880
- pc_menu.names: ["SOMEONE'S PC", "LANETTE'S PC", "'s PC", 'LOG OFF']
- pc_menu.entries: 3
- evidence.pc_menu: '3 entries, cursor 0, text "AAAA\'s PC" (the player\'s PC name was the last string built); the ROM name list at 0x0858BB70 is ["SOMEONE\'S PC", "LANETTE\'S PC", "\'s PC", \'LOG OFF\']: entry 0 is the storage PC'
- evidence.main_menu: "5 entries open; the ROM {text, description} table at 0x085716C0 lists ['WITHDRAW POKéMON', 'DEPOSIT POKéMON', 'MOVE POKéMON', 'MOVE ITEMS', 'SEE YA!'] in menu order (entry i of the menu = entry i of the table)"
- evidence.pc_storage: 'callback2 0x080C7D55 after choosing WITHDRAW POKéMON (the box screen: shared by every mode)'
- evidence.cursor: '0x02039D78 area, 0x02039D79 position: position +1 on Right, +6 on Down; area 0 in the box and 2 on the title; on the title Right/Left move the displayed box (storage struct byte 0: 0 -> 1 -> 0)'
- evidence.mon_menu: "open when gWindows[sMenu.windowId] exists and is 2 tiles per entry high; the entries at 0x02003F10 (a heap struct member: re-verified on every use) are ['STORE', 'SUMMARY', 'MARK', 'RELEASE', 'CANCEL']"
- evidence.chooser: 'opens with STORE; index byte 0x0200533C follows Right/Left; closed with B (nothing deposited)'
- areas.box: 0
- areas.title: 2
- areas.party: 1

## Layout PartyMenuInternal

- actions: +0xF

## Layout Mart

- sell_divisor: +0x2
- sell_bag_callback: +0x80DFC49
- menu_table: +0x8589A10
- menu: 'BUY', 'SELL', 'QUIT'
- evidence.clerk: "A opens a 3-entry menu (overworld task); the ROM {text, func} table at 0x08589A10 lists ['BUY', 'SELL', 'QUIT']"
- evidence.buy_prompt: "A on item 1 opens the quantity window (it overwrites gStringVar4 with its own text); A again: 'POKé BALL? And you wanted 1?\\nThat will be ¥200.': (item, quantity, total) parsed = ('POKé BALL', 1, 200), total = items.json price x quantity"
- evidence.sell: "SELL opens the bag with callback 0x080DFC49 (the field bag's is 0x08086195); 1 x POKé BALL (price 200) -> 'I can pay ¥100.\\nWould that be okay?': offer 100 = price / 2"
