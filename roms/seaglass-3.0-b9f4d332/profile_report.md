# Profile report: seaglass-3.0-b9f4d332

base `pokeemerald-expansion`, layout `expansion`, verified: False

| symbol | address | vanilla | diff | evidence |
|---|---|---|---|---|
| gPlayerParty | 0x02019C20 | 0x020244EC | -0xa8cc | 1 consecutive structs pass checksum; slot 1 species 255 confirmed; 1 candidate(s) ['0x2019c20']; confirmed by user |
| gPlayerPartyCount | 0x02019C1D | 0x020244E9 | -0xa8cc | byte at party-3 equals 1, matches the party screen |
| gEnemyParty | 0x02019E78 | 0x02024744 | -0xa8cc | valid struct during battle (species 265, level 2), outside gPlayerParty; candidates ['0x200cbf0', '0x2019e78', '0x201acd8', '0x201af30', '0x201c2d4', '0x201c550', '0x201ca54', '0x201ccd0'] |
| gSaveBlock1Ptr | 0x030051B8 | 0x03005D8C | -0xbd4 | IWRAM pointer to 0x0200C9A0, = player x addr 0x0200C9A0 - 0; x candidates ['0x200565c', '0x2005660', '0x200c9a0', '0x3001186', '0x3005728'], y candidates ['0x200565e', '0x2005662', '0x200c9a2', '0x2039886', '0x3001146', '0x300572a']; vanilla 0x03005D8C |
| gSaveBlock2Ptr | 0x030051BC | 0x03005D90 | -0xbd4 | gSaveBlock1Ptr+4 holds EWRAM pointer 0x0200B9C8 |
| gMain | 0x030014B4 | 0x030022C0 | -0xe0c | live 2026-11-16: vblankCounter2 (+0x24) advanced 63 over 60 frames; callback2 (+4) 0x08179791 in overworld, 0x08080549 in wild battle (Wurmple Lv2, Route 101); discovery first picked 0x030014B8 (savedCallback misread as callback2), corrected |
| gBattleTypeFlags | 0x020002C0 | 0x02022FEC | -0x22d2c | u32 0x4 in a wild battle, 0xC (bit 3, BATTLE_TYPE_TRAINER, set) in a trainer battle; 3 candidate(s), nearest below gBattleMons chosen over 0x0201ACD0, 0x03007C78 |
| gObjectEvents | 0x0200564C | 0x02037350 | -0x31d04 | player ObjectEvent (active+isPlayer, currentCoords (8,10)) at 0x0200564C is slot 0; all 16 slots well-formed (active or cleared), unique array; 2 active; follower slot (localId 0xFE) at [1]; vanilla 0x02037350 |
| gMapHeader | 0x0200B04C | 0x02037318 | -0x2c2cc | u32 @0 is a ROM layout pointer with 9x8 (grid 24x22), u32 @4 is a ROM pointer; 1 candidate; warp re-check skipped (--only path); vanilla 0x02037318 |
| gBackupMapLayout | 0x03002464 | 0x03005DC0 | -0x395c | IWRAM (w=24, h=22, ptr in EWRAM) = layout 9x8 + MAP_OFFSET margins (+15, +14); 1 matching candidate of 1 triples; vanilla 0x03005DC0 |
| sb1.pos | 0x00000000 | 0x00000000 | +0x0 | x u16 at 0x0200C9A0 +1 on Right, -1 on Left; y at x+2 on Down/Up |
| sb1.location | 0x00000004 | 0x00000004 | +0x0 | map group/num at SaveBlock1+0x4 changed across warp (0,9 -> 1,0); SaveBlock1 relocated 0x0200C9A0 -> 0x0200C978 across the warp; all candidate offsets ['0x4', '0x5', '0x6', '0x27', '0x28', '0x2d', '0x2e', '0x31', '0x32'] |
| sb2.playerName | 0x00000000 | 0x00000000 | +0x0 | text at SaveBlock2+0x0 decodes to 'Berlioz', matches typed name |
| sb2.playerGender | 0x00000008 | 0x00000008 | +0x0 | added by hand (2026-11-23, fix round 4 Task 26), not by a discover run: measured live (fix round 3 Task 33 live session; fix round 4 Task 2 read it again): one read of *gSaveBlock2Ptr + 8 gave 0 with the boy player sprite on screen; vanilla offset (pret/pokeemerald include/global.h); 1 (girl) not observed on this ROM |
| sb2.playerTrainerId | 0x0000000A | 0x0000000A | +0x0 | u16 at SaveBlock2+0xA = 14218, matches trainer card |
| gStringVar4 | 0x0203B124 | | | live 2026-11-16 PC probe: encoded player name followed by "booted up the PC" within 40 bytes; 1 candidate; TV probe decodes "MOM might like this program..."; vanilla prior 0x02021FC4 |
| sMenu | 0x02018AD4 | | | live PC menu: cursorPos byte at +2 (0x02018AD6) goes x -> x+1 on Down -> x on Up; 1 candidate; vanilla prior 0x0203CD90 |
| gWindows | 0x0203B9C0 | | | live PC menu: entry 1 (= sMenu.windowId) bg != 0xFF while open, 0xFF after close; all 32 bg values plausible; 1 candidate; vanilla prior 0x02020004 |
| sLockFieldControls | 0x03005644 | | | live: 0 when free and while walking, 1 during the PC message+menu and the TV message, 0 after close (2 independent scripts); 4 candidates behaved identically: 0x02005671 (inside gObjectEvents: follower frozen flag, excluded), 0x0201F3D0, 0x0201F510 (EWRAM alternates), 0x03005644 (IWRAM, chosen: vanilla keeps it in IWRAM) |
| gDisplayedStringBattle | 0x020000CC | | | EWRAM buffer holds the encoded battle text (1 candidate(s): 0x020000CC); 'What will' prompt starts here |
| gBattleMons | 0x02000360 | | | u16 species 255 + level/hp/maxHP/stats/moves/pp/nickname/personality matched the lead mon at +0x0..; entry 1 at +0x60 holds gEnemyParty[0] (species 263, level 2); layout discovered by value, not from the 1.9.3 header: species@0x0, attack@0x2, stats@0x2, defense@0x4, speed@0x6, spAttack@0x8, spDefense@0xA, moves@0xC, ivs@0x14, statStages@0x18, ability@0x20, types@0x22, pp@0x25, hp@0x2A, level@0x2C, maxHP@0x2E, item@0x30, nickname@0x32, personality@0x4C, status1@0x50, status2@0x54, otId@0x58; inferred (zero at discovery): item, status1, status2 |
| gActionSelectionCursor | 0x02000834 | | | u8 0 at the FIGHT menu, +1 after Right, back to 0 after Left (2 cycles); 1 candidate(s): 0x02000834; widened to u8[4]: 1.9.3 u8[MAX_BATTLERS_COUNT]; entry 0 discovered earlier; every use is read back |
| gMoveSelectionCursor | 0x02000838 | | | u8 0 in the move menu, +1 after Right, back to 0 after Left (2 cycles); lead has 2 move(s) (fewer than 3, so Right/Left used instead of Down/Up); 1 candidate(s): 0x02000838; widened to u8[4]: 1.9.3 u8[MAX_BATTLERS_COUNT]; entry 0 discovered earlier; every use is read back |
| gBattlerControllerFuncs | 0x03002244 | | | u32 [0] is ROM pointer 0x0805CD35 in the action menu (also after B from the move menu) and 0x0805D5CD in the move menu, constant across 4 / 3 snapshots over 30 frames; [1] is a ROM pointer throughout; constant 0x080666D1 during the RUN text; 1 candidate(s) after narrowing |
| sb1.bagPokeBalls | 0x00000740 | | | u16 item id 1 (POKé BALL) at SaveBlock1+0x740; quantity XOR key16 0xC110 == 5 (the in-game count); 2 candidate(s) |
| sb2.encryptionKey | 0x000000AC | | | u32 at SaveBlock2+0xAC has low 16 bits 0xC110, the key that makes the ball quantity read 5; vanilla offset |
| sb2.autoRun | 0x00000F2C | | | measured live on a test run, 2026-11-20 (Route 116), five toggles labelled by the game's message: bit 0 of 0x0200C8D8 read 1 after every "Auto Run Enabled." and 0 after every "Auto Run Disabled.", and stayed 1 through a 5-step walk; gSaveBlock2Ptr read 0x0200B9AC then, so SaveBlock2+0xF2C (vanilla sizeof(SaveBlock2) is 0xF2C: Seaglass appended it); read through the pointer, the save blocks relocate |
| gBagPosition.pocket | 0x0200B0F1 | | | battle bag: byte +/-1 on Right/Left and restored; structural: cursorPosition[pocket] == pocket+3+2*pocket (pocket 1); 2 pocket and 53 cursor candidate(s) |
| gBagPosition.cursor | 0x0200B0F6 | | | battle bag: byte +/-1 on Down/Up and restored; structural: cursorPosition[pocket] == pocket+3+2*pocket; 2 pocket and 53 cursor candidate(s) |
| gBagPosition | 0x0200B0EC | | | structural: struct BagPosition base = pocket byte 0x0200B0F1 - 5; 2 pocket and 53 cursor candidate(s) |
| sb1.flags | 0x000013C0 | | | bit signature at SaveBlock1+0x13C0: 6 set flag(s) [1000, 1598, 1895, 1613, 1883, 1815] are 1, 10 clear flag(s) [1545, 1546, 2151, 2152, 2153, 2154, 2155, 2156, 2157, 2158] are 0; the only match in the first 0x3000 bytes; Signature of run-001's save at 0 badges. Trainer flags = 0x500 + trainer id; item-ball and badge flags from extracted/script_events.json. |
| sb1.money | 0x00000490 | | | u32 at SaveBlock1+0x490 XOR SaveBlock2 encryptionKey 0x56FB5BBB = 3556, the trainer card amount; the only match |
| gBagPockets | 0x0200B0B8 | | | 5 consecutive 8-byte entries (SaveBlock1 pointer, u8 capacity); regions tile SaveBlock1+0x560..0x998; entries for Items (+0x560, found by contents), Key Items (+0x6A0, found by contents), Poké Balls (+0x740, found by contents), TM/HM (+0x790, found by contents) |
| gPokemonStoragePtr | 0x030051C0 | | | IWRAM 0x030051C0 holds 0x0200FFBC; 14 box names ('BOX1'..'BOX14') decode as game text at +0x8344 |
| gPlayerAvatar | 0x0200588C | | | turn in place (pressed Down, facing 2 -> 1, position unchanged): byte +0 reads 0x21 (on foot + controllable, no bike/surf/underwater bit) throughout, byte +2 (runningState) 0 -> 1 -> 0; 1 candidate(s). Player object is slot 0 and its sprite is 0, so spriteId/objectEventId read 0 and do not discriminate |
| sStartMenuActions | 0x0201D334 | | | start menu: 7 (sMenu entry count) distinct u8 action ids at 0x0201D334, each indexing the ROM table of {text, func} entries at 0x0895F500; texts ['POKéDEX', 'POKéMON', 'BAG', 'DEXNAV', '', 'SAVE', 'OPTION']; 1 candidate |
| gStartMenuCursor | 0x02018AD6 | | | start menu: u8 +1 on Down and back on Up (2 cycles), it is sMenu.cursorPos (sMenu 0x02018AD4 + 2); 6 candidate(s) |
| gPartyMenuCursor | 0x0201996D | | | party menu: u8 +1 on Down and back on Up (2 cycles), reads [0, 1, 2, 3, 4, 5, 7, 0] over Down x7 (slots 0..5, CANCEL, wrap); 3 cycling candidate(s), the only one that leaves 0..5 on CANCEL |
| sPartySubmenuActions | 0x0201D82F | | | party submenu: 6 (sMenu entry count) distinct u8 action ids at 0x0201D82F, each indexing the ROM table of {text, func} entries at 0x0869ECF0; texts ['SUMMARY', 'SWITCH', 'FOLLOWER', 'ITEM', 'POKéDEX', 'CANCEL']; 1 candidate; a heap field (PartyMenuInternal.actions = *sPartyMenuInternal + 15; the heap runs 0x0201D810-0x02039810, D-142): evidence only, never read. Live 2026-11-20 in the Rustboro Pokémon Center this address held [2, 0, 0, 0, 0, 3] (decoded FOLLOWER, SUMMARY x4, SET) while the submenu showed six entries at pointer 0x0201DA9C + 15 |
| gPartySubmenuCursor | 0x02018AD6 | | | party submenu: u8 +1 on Down and back on Up (2 cycles), it is sMenu.cursorPos (sMenu 0x02018AD4 + 2); 2 candidate(s) |
| sBoxCursorArea | 0x0201A174 | | | byte before the position: 0 in the box, 2 on the box title (Up from row 1) |
| sBoxCursorPosition | 0x0201A175 | | | follows Right/Left by 1 and Down/Up by 6 over 3 cycles, steady when idle: 1 candidate (a cursor in the box) |
| sStorage.menuItems | 0x02021720 | | | 5 8-byte entries {ROM text pointer, text id}: ['STORE', 'SUMMARY', 'MARK', 'RELEASE', 'CANCEL'] (ids [1, 6, 8, 7, 0]), found while the menu was open |
| sChooseBoxMenu.curBox | 0x02022B4C | | | the box chooser's index: follows Right/Left by 1 over 3 cycles, steady when idle: 1 candidate (a heap struct member: re-verified on every use) |
| sNamingCursor | 0x0203983E | | | u16 x at +0, y at +2: follow Right/Left and Down/Up by 1 (2 cycles), steady when idle; lowest of 2 pair(s) |
| sNamingScreen | 0x0200B0E8 | | | pointer to the keyboard's heap block data 0x0202D6F0 (aliases ['0x200b0e8', '0x2018c48', '0x3005a34']; evidence only, the runtime finds the block by its heap header): the name buffer +0x1800 went 0xFF -> character -> 0xFF on A then B; the page byte +0x1E22 cycled over Select |
| sMartInfo.itemList | 0x0201D284 | | | pointer to the ROM list of 11 item ids [1, 28, 43, 44, 47, 120, 114, 125, 121, 122, 199] at 0x082A1110, followed by the u16 item count (read live: the list changes per clerk and badge count) |
| gTextPrinters | 0x0203B540 | | | disassembly (fix round 5, Task 7 review): IsTextPrinterActive 0x0800663C is ldr r3,=0x0203B540; r0 = id*9; r0 <<= 2; ldrb [r3+r0, #0x1B], so gTextPrinters[0] = 0x0203B540, stride 0x24; AddTextPrinter's literal pool 0x080065A4/A8 holds 0x0203B51C (sTempTextPrinter, the address recorded before) then 0x0203B540. Equal to the verified mechanics.battle_text_wait.printer; while "A POKéMON's on the hook!" was on screen two EWRAM words, 0x24 apart (the TextPrinter stride), pointed into that ROM string (0x08967AFC and the same string's later character): printer[0].currentChar and printer[1].currentChar. Recorded by hand from that live check (no discovery step yet); static EWRAM, so stable across sessions. The fishing texts ("Oh! A bite!", "Not even a nibble...") are ROM strings printed directly: they never pass through gStringVar4. |
| gMoveForgetCursor | 0x020218EA | | | forget-move screen (the field's, after TM Facade on a 4-move Pokémon): a stricter ladder than the +1/-1 cycle: the byte reads k, k+1, k+2, k+3 over three Down presses (steady while idle) and is back at k after three Up presses; 1 candidate (the summary screen's animated tiles satisfy the plain cycle 85 times). It sits in the summary screen's heap struct (not a fixed global): learn_move re-reads it before every A |
| sPartyMenuInternal | 0x02019960 | | | EWRAM pointer 0x0201D820 at -13 bytes from gPartyMenuCursor; the only one of 64 words that lands 0..64 before sPartySubmenuActions 0x0201D82F (offset 15); live 2026-11-20 (test run, Rustboro Pokémon Center, slot submenu open with SUMMARY, SWITCH, FOLLOWER, ITEM, POKéDEX, CANCEL): the pointer read 0x0201DA9C, not the field's 0x0201D820 (the heap is laid out differently there); pointer + 15 (layouts.PartyMenuInternal.actions) held [0, 1, 2, 8, 32, 7], the six entries on screen |
| gMultiUsePlayerCursor | 0x030022E4 | | | u8 battler ids [1, 2, 3] over Right, Right (Right steps forward) in the target picker of Absorb (controller 0x0805CF85); 1.9.3 cursor order (0, 2, 3, 1) over the reachable battlers [2, 3, 1], starting on battler 1; 1 candidate(s): 0x030022E4 |
| gStatuses3 | 0x020005CC | | | 1 queued pair(s): exactly bit(s) ['leech_seed'] flipped on at the implied index; unchanged in 4 other pair(s) (the word went 0 -> 5: STATUS3_LEECHSEED with the seeder, battler 1, in bits 0-1); ROM code: CanBattlerEscape (1.9.3 src/battle_util.c:6528; 0x080C65A2-0x080C65EE) tests gBattleMons[b].status2, then the word at 0x020005CC + 4 * b for bit 10 (STATUS3_ROOTED) and bit 31 (STATUS3_SKY_DROPPED); 143 literal pools hold 0x020005CC, 3 hold 0x0200068C; save states: every Leech Seed value seen in 6297 states of this ROM's runs is 4, 5 or 7 (bit 2 with a seeder of the other side); replaces 0x0200068C (gPauseCounterBattle, a frame counter that read 4 in the one pair) |
| gBattleWeather | 0x0200074C | | | 4 queued pair(s): ['weather_rain', 'weather_sand', 'weather_sun'] set exactly one of its B_WEATHER_* bits in this u16 (expansion layout, mechanics.WEATHER_BITS); unchanged in 1 other pair(s) |
| sb1.vars | 0x000014EC | | | 4 pool(s) holding gSaveBlock1Ptr 0x030051B8 next to a RAM-pointer table (pools at 0x0810D0F8, 0x0810D140, 0x0810D188, 0x0810D1E0); one table 0x0826DD10 (22 RAM pointers); one negative constant 0xFFFFCA76 in those pools: offset = 2 * (C + VARS_START 0x4000) = 0x14EC; equals the flags' end 0x13C0 + 300 (SaveBlock1 order flags, vars: expansion 1.9.3 include/global.h); size 2 * VARS_COUNT 256 is the 1.9.3 constant (include/constants/vars.h), not read from code |
| gBattlescriptCurrInstr | 0x02000510 | | | gBattleScriptingCommandsTable 0x084CE95C: the only table with >= 256 Thumb pointers dispatched as `ldr =X; ldr [X]; ldrb; ldr =table; lsl #2; ldr [rA, rT]` (at 0x08086214, 0x08086684, 0x080866DA, 0x080CA4FE); X = gBattlescriptCurrInstr 0x02000510; opcodes = the table slots in the engine's command order (data/expansion_1_9_3_battle_script_cmds.json): yesnobox 0x67 -> 0x0809A934, yesnoboxlearnmove 0x5A -> 0x08099CF0, yesnoboxstoplearningmove 0x5B -> 0x0809A0C0, trygivecaughtmonnick 0xF3 -> 0x080A7390; endselectionscript 0x44 (the forfeit box: text rule); each prompt handler's pool holds gBattlescriptCurrInstr; gBattleCommunication 0x02000690: the one RAM word both yesnobox and trygivecaughtmonnick read a byte of at +0 (the state), and yesnobox at +1 (the cursor); gBattleScripting 0x020007E8, learnMoveState at +0x1F: the one RAM word and offset both yesnoboxlearnmove and yesnoboxstoplearningmove read a byte at; state 1 = the yes/no input in all four (1.9.3 src/battle_script_commands.c Cmd_yesnobox, Cmd_yesnoboxlearnmove, Cmd_yesnoboxstoplearningmove, Cmd_trygivecaughtmonnick) |
| gBattleCommunication | 0x02000690 | | | gBattleScriptingCommandsTable 0x084CE95C: the only table with >= 256 Thumb pointers dispatched as `ldr =X; ldr [X]; ldrb; ldr =table; lsl #2; ldr [rA, rT]` (at 0x08086214, 0x08086684, 0x080866DA, 0x080CA4FE); X = gBattlescriptCurrInstr 0x02000510; opcodes = the table slots in the engine's command order (data/expansion_1_9_3_battle_script_cmds.json): yesnobox 0x67 -> 0x0809A934, yesnoboxlearnmove 0x5A -> 0x08099CF0, yesnoboxstoplearningmove 0x5B -> 0x0809A0C0, trygivecaughtmonnick 0xF3 -> 0x080A7390; endselectionscript 0x44 (the forfeit box: text rule); each prompt handler's pool holds gBattlescriptCurrInstr; gBattleCommunication 0x02000690: the one RAM word both yesnobox and trygivecaughtmonnick read a byte of at +0 (the state), and yesnobox at +1 (the cursor); gBattleScripting 0x020007E8, learnMoveState at +0x1F: the one RAM word and offset both yesnoboxlearnmove and yesnoboxstoplearningmove read a byte at; state 1 = the yes/no input in all four (1.9.3 src/battle_script_commands.c Cmd_yesnobox, Cmd_yesnoboxlearnmove, Cmd_yesnoboxstoplearningmove, Cmd_trygivecaughtmonnick) |
| gBattleScripting.learnMoveState | 0x02000807 | | | gBattleScriptingCommandsTable 0x084CE95C: the only table with >= 256 Thumb pointers dispatched as `ldr =X; ldr [X]; ldrb; ldr =table; lsl #2; ldr [rA, rT]` (at 0x08086214, 0x08086684, 0x080866DA, 0x080CA4FE); X = gBattlescriptCurrInstr 0x02000510; opcodes = the table slots in the engine's command order (data/expansion_1_9_3_battle_script_cmds.json): yesnobox 0x67 -> 0x0809A934, yesnoboxlearnmove 0x5A -> 0x08099CF0, yesnoboxstoplearningmove 0x5B -> 0x0809A0C0, trygivecaughtmonnick 0xF3 -> 0x080A7390; endselectionscript 0x44 (the forfeit box: text rule); each prompt handler's pool holds gBattlescriptCurrInstr; gBattleCommunication 0x02000690: the one RAM word both yesnobox and trygivecaughtmonnick read a byte of at +0 (the state), and yesnobox at +1 (the cursor); gBattleScripting 0x020007E8, learnMoveState at +0x1F: the one RAM word and offset both yesnoboxlearnmove and yesnoboxstoplearningmove read a byte at; state 1 = the yes/no input in all four (1.9.3 src/battle_script_commands.c Cmd_yesnobox, Cmd_yesnoboxlearnmove, Cmd_yesnoboxstoplearningmove, Cmd_trygivecaughtmonnick) |
| gBattleResults.battleTurnCounter | 0x03002299 | | | read 0..3 at the action menus of turns 1-4 (outside the heap); +4 over a locked span with one action menu; candidates 0x03002299 |
| gMain.inBattle | 0x030018ED mask 0x02 | | | gMain+0x439 bit mask 0x02: set in every battle snapshot (action menu, party screen), clear on the overworld and the field party screen (7 snapshots) |

## Mode signatures (callback2)

- overworld: 0x08179791
- battle: 0x08080549
- bag: 0x0814E8D9
- start_menu: 0x08179791
- party_menu: 0x0817DE91
- party_submenu: 0x0817DE91
- field_bag: 0x0814E8D9
- pc_storage: 0x081BBC35
- naming_screen: 0x08176881
- mart_list: 0x081F5A0D
- move_forget: 0x081C8309
- load_map: 0x08179991
- title: 0x08204311
- main_menu: 0x08160551
- pokenav: 0x081CE291
- fly_map: 0x081E1845 (live test run-live-checks-4, 2026-12-03: the Fly map's callback2 on all 8 flights; 0x081E15E1 is its init during the fade-in, D-299)

## Battle signatures (gBattlerControllerFuncs[0])

- action_menu: 0x0805CD35
- move_menu: 0x0805D5CD
- yes_no: 0x0805CC2D
- target_picker: 0x0805CF85
- show_targets: 0x0805D4AD
- show_field: 0x0805D3D5
- party_select: 0x0805F34D

## Layout BattlePokemon

- species: +0x0 (found by value: u16 255 (anchor))
- attack: +0x2 (found by value: u16 11 (5 consecutive stats))
- stats: +0x2 (found by value: atk, def, spe, spa, spd are consecutive u16)
- defense: +0x4 (found by value: u16 9 (5 consecutive stats))
- speed: +0x6 (found by value: u16 12 (5 consecutive stats))
- spAttack: +0x8 (found by value: u16 12 (5 consecutive stats))
- spDefense: +0xA (found by value: u16 10 (5 consecutive stats))
- moves: +0xC (found by value: 4 x u16 moves [10, 45, 0, 0])
- ivs: +0x14 (found by value: u32 low 30 bits == packed IVs 0x04EFFD0D)
- statStages: +0x18 (found by value: 8 x u8 == 6 (neutral stages))
- ability: +0x20 (found by value: u16 66 is one of the species' abilities [3, 66, 128] (1 candidate(s), nearest types))
- types: +0x22 (found by value: u8 11,11 then third byte 0x0A (1 candidate(s)))
- pp: +0x25 (found by value: 4 x u8 pp [32, 40, 0, 0])
- hp: +0x2A (found by value: u16 hp 18)
- level: +0x2C (found by value: u8 level 5 (3 candidate(s), nearest to hp))
- maxHP: +0x2E (found by value: u16 maxHP 20)
- item: +0x30 (inferred (zero at discovery): right after maxHP (header order))
- nickname: +0x32 (found by value: nickname bytes 'Hotwings')
- personality: +0x4C (found by value: u32 personality 0xD66E69AC)
- status1: +0x50 (inferred (zero at discovery): right after personality (header order))
- status2: +0x54 (inferred (zero at discovery): right after status1 (header order))
- otId: +0x58 (found by value: u32 otId 0xBA1A378A)

## Layout Bag

- balls_pocket: +0x1
- pockets.Items: SaveBlock1+0x560, 80 slots (gBagPockets[0] = SaveBlock1+0x560, capacity 80 (exact); 2 non-empty slot(s) from SaveBlock1+0x560, every item in items.json pocket 'Items', quantities 1..999 after XOR with key16 0x4D78: Potion x7, X Speed x1)
- pockets.Poké Balls: SaveBlock1+0x740, 20 slots (gBagPockets[1] = SaveBlock1+0x740, capacity 20 (exact); 1 non-empty slot(s) from SaveBlock1+0x740, every item in items.json pocket 'Poké Balls', quantities 1..999 after XOR with key16 0x4D78: Poké Ball x10)
- pockets.TM/HM: SaveBlock1+0x790, 70 slots (gBagPockets[2] = SaveBlock1+0x790, capacity 70 (exact); 2 non-empty slot(s) from SaveBlock1+0x790, every item in items.json pocket 'TM/HM', quantities 1..999 after XOR with key16 0x4D78: Tm01 x1, Tm40 x1)
- pockets.Berries: SaveBlock1+0x8A8, 60 slots (gBagPockets[3] = SaveBlock1+0x8A8, capacity 60 (exact); no item in this pocket yet; named by enum order (index 3); unverified)
- pockets.Key Items: SaveBlock1+0x6A0, 40 slots (gBagPockets[4] = SaveBlock1+0x6A0, capacity 40 (exact); 1 non-empty slot(s) from SaveBlock1+0x6A0, every item in items.json pocket 'Key Items', quantities 1..999 after XOR with key16 0x4D78: Old Rod x1)

## Layout Storage

- boxes_off: +0x4
- boxes: +0xE
- per_box: +0x1E
- mon_size: +0x50
- names_off: +0x8344
- evidence: "IWRAM 0x030051C0 holds 0x0200FFBC; 14 box names ('BOX1'..'BOX14') decode as game text at +0x8344", 'currentBox byte = 0 < 14 boxes', 'names_off 0x8344 = boxes_off 4 + 14 boxes * 30 slots * 80 bytes', '1 boxed Pokemon decode with a valid checksum at that size, 0 fail'

## Layout AutoRun

- mask: +0x1
- on: +0x1

## Layout PlayerAvatar

- flags_off: +0x0 (walking flags byte 0x21)
- running_state_off: +0x2 (0 -> 1 -> 0 over a turn in place)
- mach_bike_bit: +0x2 (round 6 live: Mach Bike got on by the bag's USE at Oldale (10,3): flags 0x21 -> 0x22 at once and held; off by the bag's WALK on Route 101 (10,4): 0x22 -> 0x21 (bit 0x02))
- surf_bit: +0x8 (read set right after the tool's own Surf at 0.34 (25,43), frame 22203 (bit 0x08 of flags; tile behaviour 0x15))
- bike_frame_counter_off: +0xA (round 6 live: holding Down on the Mach Bike from Oldale (10,3), byte +0x0A read 0 -> 1 (first 2 frames) -> 2 (by frame 8) and held while the dash went on, back to 1 then 0 as it stopped; byte +0x0B read 0 -> 1 -> 3 in the same dash (bikeSpeed))
- underwater_bit: +0x10 (round 6 live (run-live-checks-3): flags 0x21 on land at Mossdeep, then travel_to's own Dive from Route 124 (44,35) to Underwater 0.50: flags read 0x10 at 0.50 (10,3) and (15,5) (bit 0x10 alone; surf bit clear); after emerging at Route 124 (44,35) and at Seafloor Cavern 24.27 (10,17) flags read 0x28 again)
- surf_bit_confirmed: true

## Layout FieldMenus

- field_bag_callback: +0x8179C41
- party_submenu_items_table: +0x869ECF0
- start_menu_items_table: +0x895F500
- start_menu_entries: 'POKéDEX', 'POKéMON', 'BAG', 'DEXNAV', '', 'SAVE', 'OPTION'
- party_submenu_entries: 'SUMMARY', 'SWITCH', 'FOLLOWER', 'ITEM', 'POKéDEX', 'CANCEL'

## Layout PCStorage

- cols: +0x6
- menu_entry: +0x8
- main_menu_table: +0x8942540
- main_menu: 'MOVE POKéMON', 'DEPOSIT POKéMON', 'WITHDRAW POKéMON', 'MOVE ITEMS', 'SEE YA!'
- evidence.pc_menu: '3 entries, cursor 0, text "Berlioz\'s PC" (the player\'s PC name was the last string built); the ROM name list at 0x0895CBAC is ["SOMEONE\'S PC", "LANETTE\'S PC", "\'s PC", \'LOG OFF\']: entry 0 is the storage PC'
- evidence.main_menu: "5 entries open; the ROM {text, description} table at 0x08942540 lists ['MOVE POKéMON', 'DEPOSIT POKéMON', 'WITHDRAW POKéMON', 'MOVE ITEMS', 'SEE YA!'] in menu order (entry i of the menu = entry i of the table)"
- evidence.pc_storage: 'callback2 0x081BBC35 after choosing WITHDRAW POKéMON (the box screen: shared by every mode)'
- evidence.cursor: '0x0201A174 area, 0x0201A175 position: position +1 on Right, +6 on Down; area 0 in the box and 2 on the title; on the title Right/Left move the displayed box (storage struct byte 0: 1 -> 2 -> 1)'
- evidence.mon_menu: "open when gWindows[sMenu.windowId] exists and is 2 tiles per entry high; the entries at 0x02021720 (a heap struct member: re-verified on every use) are ['STORE', 'SUMMARY', 'MARK', 'RELEASE', 'CANCEL']"
- evidence.chooser: 'opens with STORE; index byte 0x02022B4C follows Right/Left; closed with B (nothing deposited)'
- pc_menu.names_table: 144034732
- pc_menu.names: ["SOMEONE'S PC", "LANETTE'S PC", "'s PC", 'LOG OFF']
- pc_menu.entries: 3
- areas.box: 0
- areas.title: 2
- areas.party: 1

## Layout NamingScreen

- rows: +0x4
- cols: +0x8
- max_chars: +0xC
- buffer_off: +0x1800
- page_off: +0x1E22
- template_off: +0x1E28
- aliases: 50354772
- grids.upper: ['ABCDEF .', 'GHIJKL ,', 'MNOPQRS ', 'TUVWXYZ ']
- grids.lower: ['abcdef .', 'ghijkl ,', 'mnopqrs ', 'tuvwxyz ']
- grids.symbols: ['01234   ', '56789   ', '!?♂♀/-  ', "…“”‘'   "]
- grid_addr.upper: 141156212
- grid_addr.lower: 141156180
- grid_addr.symbols: 141156244
- evidence.naming_screen: 'callback2 0x08176881, not a known screen, with the ROM keyboard grids found, a live heap block holding a naming template, and A/B typing then deleting one character'
- evidence.cursor: 'u16 x/y at 0x0203983E; 97 cells explored with Left/Right/Up/Down/Select; the keyboard wraps, the button column (x = 8) is shorter, and a page switch lands on a clamped cell'
- evidence.buffer: 'name buffer = struct + 0x1800; page byte = struct + 0x1E22; typed 1 char per page then B'
- evidence.max_chars: 'ROM template at struct + 0x1E28: byte 1 = 12'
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
- moves.1:8,1: {'Left': '1:7,1', 'Right': '1:0,1', 'Up': '1:8,0', 'Down': '1:8,2', 'Select': '2:8,1'}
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
- moves.2:7,1: {'Left': '2:6,1', 'Right': '2:8,1', 'Up': '2:7,0', 'Down': '2:7,2', 'Select': '0:5,1'}
- moves.2:7,2: {'Left': '2:6,2', 'Right': '2:8,1', 'Up': '2:7,1', 'Down': '2:7,3', 'Select': '0:5,2'}
- moves.2:7,3: {'Left': '2:6,3', 'Right': '2:8,2', 'Up': '2:7,2', 'Down': '2:7,0', 'Select': '0:5,3', 'Start': '2:8,2'}
- moves.2:8,0: {'Left': '2:7,0', 'Right': '2:0,0', 'Up': '2:8,2', 'Down': '2:8,1', 'Select': '0:6,0'}
- moves.2:8,1: {'Left': '2:7,2', 'Right': '2:0,2', 'Up': '2:8,0', 'Down': '2:8,2', 'Select': '0:6,1'}
- moves.2:8,2: {'Left': '2:7,3', 'Right': '2:0,3', 'Up': '2:8,1', 'Down': '2:8,0', 'Select': '0:6,2'}

## Layout Mart

- sell_divisor: +0x4
- sell_bag_callback: +0x81F5901
- menu_table: +0x895CE8C
- menu: 'BUY', 'SELL', 'QUIT'
- evidence.clerk: "A opens a 3-entry menu (overworld task); the ROM {text, func} table at 0x0895CE8C lists ['BUY', 'SELL', 'QUIT']"
- evidence.buy_prompt: "A on item 1 opens the quantity window (it overwrites gStringVar4 with its own text); A again: 'Poké Ball? And you wanted 1?\\nThat will be ¥200.': (item, quantity, total) parsed = ('Poké Ball', 1, 200), total = items.json price x quantity"
- evidence.sell: "SELL opens the bag with callback 0x081F5901 (the field bag's is 0x08179C41); 1 x Poké Ball (price 200) -> 'I can pay ¥50.\\nWould that be okay?': offer 50 = price / 4"

## Layout PartyMenuInternal

- actions: +0xF
