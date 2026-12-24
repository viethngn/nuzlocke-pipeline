# Profile report: pokemon-hns-79ee6df0

base `unknown`, layout `expansion`, verified: False

| symbol | address | vanilla | diff | evidence |
|---|---|---|---|---|
| gPlayerParty | 0x02034764 | 0x020244EC | +0x10278 | 1 consecutive structs pass checksum; slot 1 species 152 confirmed; most ROM literals of the valid structs: 0x02034764 x642, 0x02000240 x74, 0x020371F4 x3, 0x0203744C x3, 0x020126F4 x0; confirmed by user |
| gPlayerPartyCount | 0x020342A4 | 0x020244E9 | +0xfdbb | byte equals 1, the valid structs in a row, matches the party screen; a ROM function names only it and the party and writes it (functions naming the party that write it: 0x020342A4 x8) |
| gEnemyParty | 0x020342B4 | 0x02024744 | +0xfb70 | valid struct during battle (species 163, level 2), outside gPlayerParty; most ROM literals of the candidates: 0x020342B4 x274, 0x020371F4 x3, 0x0203744C x3, 0x02012750 x0, 0x0201E100 x0, 0x03004DA0 x0 |
| gSaveBlock1Ptr | 0x030041D8 | 0x03005D8C | -0x1bb4 | IWRAM pointer to 0x0201251C, = player x addr 0x02012520 - 4; x candidates ['0x2001804', '0x2001808', '0x2001810', '0x2001814', '0x2012520', '0x203a472', '0x203a78e', '0x300619c'], y candidates ['0x2001806', '0x200180a', '0x2001850', '0x2012522', '0x203a296', '0x203a47e', '0x300619e']; vanilla 0x03005D8C; layout SaveBlock1.pos 4 (matched) |
| gSaveBlock2Ptr | 0x030041D4 | 0x03005D90 | -0x1bbc | gSaveBlock1Ptr-4 holds EWRAM pointer 0x020162DC |
| gMain | 0x03005BD8 | 0x030022C0 | +0x3918 | callback1/2 + vblankCallback(+0xC) are ROM pointers and vblankCounter2(+0x24) advances at 0x03005BD8; callback2 0x0819A011 (overworld) -> 0x080847F5 (battle) |
| gBattleTypeFlags | 0x020000AC | 0x02022FEC | -0x22f40 | u32 0x4 in a wild battle, 0xC (bit 3, BATTLE_TYPE_TRAINER, set) in a trainer battle; 7 candidate(s), nearest below gBattleMons chosen over 0x020175F4, 0x02017850, 0x0203018C, 0x0203715C, 0x0300028C, 0x03000370 |
| gObjectEvents | 0x020017F4 | 0x02037350 | -0x35b5c | player ObjectEvent (active+isPlayer, currentCoords (62,14)) at 0x020017F4 is slot 0; all 16 slots well-formed (active or cleared), unique array; 5 active; follower slot (localId 0xFE) at [3]; vanilla 0x02037350 |
| gMapHeader | 0x02001D0C | 0x02037318 | -0x3560c | u32 @0 is a ROM layout pointer with 70x32 (grid 85x46), u32 @4 is a ROM pointer; 1 candidate; re-checked across a warp: new grid 55x28 matches the new header; vanilla 0x02037318 |
| gBackupMapLayout | 0x0300306C | 0x03005DC0 | -0x2d54 | IWRAM (w=85, h=46, ptr in EWRAM) = layout 70x32 + MAP_OFFSET margins (+15, +14); 1 matching candidate of 1 triples; vanilla 0x03005DC0 |
| sb1.pos | 0x00000004 | 0x00000000 | +0x4 | x u16 at 0x02012520 +1 on Right, -1 on Left; y at x+2 on Down/Up |
| sb1.location | 0x00000008 | 0x00000004 | +0x4 | map group/num at SaveBlock1+0x8 changed across warp (0,0 -> 1,0); SaveBlock1 relocated 0x020124E0 -> 0x020124E8 across the warp; all candidate offsets ['0x4', '0x5', '0x6', '0x7', '0x8', '0x35', '0x36'] |
| sb2.playerName | 0x00000000 | 0x00000000 | +0x0 | text at SaveBlock2+0x0 decodes to 'A', matches typed name |
| sb2.playerGender | pending | 0x00000008 | | |
| sb2.playerTrainerId | pending | 0x0000000A | | |
| gBattlescriptCurrInstr | 0x02000128 | | | gBattleScriptingCommandsTable 0x084816F8: the only table with >= 256 Thumb pointers dispatched as `ldr =X; ldr [X]; ldrb; ldr =table; lsl #2; ldr [rA, rT]` (at 0x080C754A); X = gBattlescriptCurrInstr 0x02000128; opcodes = the table slots in the engine's command order (data/expansion_1_15_2_battle_script_cmds.json): yesnobox 0x66 -> 0x080AE8E4, yesnoboxlearnmove 0x59 -> 0x080AEC68, yesnoboxstoplearningmove 0x5A -> 0x080AEA7C, trygivecaughtmonnick 0xD5 -> 0x080AE168; endselectionscript 0x43 (the forfeit box: text rule); each prompt handler's pool holds gBattlescriptCurrInstr; gBattleCommunication 0x020001BC: the one RAM word both yesnobox and trygivecaughtmonnick read a byte of at +0 (the state), and yesnobox at +1 (the cursor); gBattleScripting 0x020000E8, learnMoveState at +0x1F: the one RAM word and offset both yesnoboxlearnmove and yesnoboxstoplearningmove read a byte at; state 1 = the yes/no input in all four (1.15.2 src/battle_script_commands.c Cmd_yesnobox, Cmd_yesnoboxlearnmove, Cmd_yesnoboxstoplearningmove, Cmd_trygivecaughtmonnick) |
| gBattleCommunication | 0x020001BC | | | gBattleScriptingCommandsTable 0x084816F8: the only table with >= 256 Thumb pointers dispatched as `ldr =X; ldr [X]; ldrb; ldr =table; lsl #2; ldr [rA, rT]` (at 0x080C754A); X = gBattlescriptCurrInstr 0x02000128; opcodes = the table slots in the engine's command order (data/expansion_1_15_2_battle_script_cmds.json): yesnobox 0x66 -> 0x080AE8E4, yesnoboxlearnmove 0x59 -> 0x080AEC68, yesnoboxstoplearningmove 0x5A -> 0x080AEA7C, trygivecaughtmonnick 0xD5 -> 0x080AE168; endselectionscript 0x43 (the forfeit box: text rule); each prompt handler's pool holds gBattlescriptCurrInstr; gBattleCommunication 0x020001BC: the one RAM word both yesnobox and trygivecaughtmonnick read a byte of at +0 (the state), and yesnobox at +1 (the cursor); gBattleScripting 0x020000E8, learnMoveState at +0x1F: the one RAM word and offset both yesnoboxlearnmove and yesnoboxstoplearningmove read a byte at; state 1 = the yes/no input in all four (1.15.2 src/battle_script_commands.c Cmd_yesnobox, Cmd_yesnoboxlearnmove, Cmd_yesnoboxstoplearningmove, Cmd_trygivecaughtmonnick) |
| gBattleScripting.learnMoveState | 0x02000107 | | | gBattleScriptingCommandsTable 0x084816F8: the only table with >= 256 Thumb pointers dispatched as `ldr =X; ldr [X]; ldrb; ldr =table; lsl #2; ldr [rA, rT]` (at 0x080C754A); X = gBattlescriptCurrInstr 0x02000128; opcodes = the table slots in the engine's command order (data/expansion_1_15_2_battle_script_cmds.json): yesnobox 0x66 -> 0x080AE8E4, yesnoboxlearnmove 0x59 -> 0x080AEC68, yesnoboxstoplearningmove 0x5A -> 0x080AEA7C, trygivecaughtmonnick 0xD5 -> 0x080AE168; endselectionscript 0x43 (the forfeit box: text rule); each prompt handler's pool holds gBattlescriptCurrInstr; gBattleCommunication 0x020001BC: the one RAM word both yesnobox and trygivecaughtmonnick read a byte of at +0 (the state), and yesnobox at +1 (the cursor); gBattleScripting 0x020000E8, learnMoveState at +0x1F: the one RAM word and offset both yesnoboxlearnmove and yesnoboxstoplearningmove read a byte at; state 1 = the yes/no input in all four (1.15.2 src/battle_script_commands.c Cmd_yesnobox, Cmd_yesnoboxlearnmove, Cmd_yesnoboxstoplearningmove, Cmd_trygivecaughtmonnick) |
| sLockFieldControls | 0x03001FDD | | | u8 0 before/after, 1 while the PC message and menu show; 4 candidate(s): 0x02001819, 0x02018E30, 0x02018F70, 0x03001FDD; guide address pokemon-hns-79ee6df0/guide.sym sLockFieldControls 0x03001FCC (built from source, not exact): 0x03001FDD is 0x11 from it, the next candidate 0xfe905c |
| gStringVar4 | 0x0203B8D4 | | | EWRAM buffer holds the encoded name then 'booted up the PC' within 40 bytes; 1 candidate(s): 0x0203B8D4; vanilla prior 0x02021FC4 |
| sMenu | 0x02033788 | | | byte x/x+1/x on Down/Up with menu struct shape; 1 candidate(s): 0x0203378A; vanilla prior 0x0203CD90 |
| gWindows | 0x0203C7A0 | | | entry 1 (sMenu.windowId) bg != 0xFF with menu open, 0xFF after close; all 32 bg values plausible; 1 candidate(s): 0x0203C7A0; vanilla prior 0x02020004 |
| gPokemonStoragePtr | 0x030041DC | | | IWRAM 0x030041DC holds 0x02009EF4; 14 box names ('BOX1'..'BOX14') decode as game text at +0x8344 |
| sb1.flags | 0x0000198C | | | bit signature at SaveBlock1+0x198C: 1 set flag(s) [2192] are 1, 16 clear flag(s) [2176, 2177, 2178, 2179, 2180, 2181, 2182, 2183, 2184, 2185, 2186, 2187, 2188, 2189, 2190, 2191] are 0; of 172 signature matches, the one at the engine layout's SaveBlock1.flags (pokeemerald-expansion 1.15.2); written by nuz onboard --auto from the profile and its engine data: flag_bases.system_flags (the Pokémon received flag) set, badge_flags clear (a save after the intro, before any badge) |
| sb1.bagPokeBalls | 0x00000A04 | | | u16 item id 1 (POKé BALL) at SaveBlock1+0xA04; quantity XOR key16 0x7A2E == 4 (the in-game count); 4 candidate(s) |
| sb2.encryptionKey | 0x000000AC | | | u32 at SaveBlock2+0xAC has low 16 bits 0x7A2E, the key that makes the ball quantity read 4; vanilla offset |
| gBagPockets | 0x02006DD0 | | | 6 consecutive 8-byte entries (SaveBlock1 pointer, u8 capacity); regions tile SaveBlock1+0x564..0xF98; entries for Key Items (+0x914, found by contents), Poké Balls (+0xA04, found by contents), TM/HM (+0xAA0, found by contents), Berries (+0xD20, found by contents), Medicine (+0xE28, found by contents) |
| gPlayerAvatar | 0x020017C4 | | | turn in place (pressed Down, facing 4 -> 1, position unchanged): byte +0 reads 0x21 (on foot + controllable, no bike/surf/underwater bit) throughout, byte +2 (runningState) 0 -> 1 -> 0; 1 candidate(s). Player object is slot 0 and its sprite is 0, so spriteId/objectEventId read 0 and do not discriminate |
| sStartMenuActions | 0x0203B8B8 | | | start menu: 8 (sMenu entry count) distinct u8 action ids at 0x0203B8B8, each indexing the ROM table of {text, func} entries at 0x08D69544; texts ['POKéDEX', 'POKéMON', 'BAG', 'PokéGEAR', '', 'SAVE', 'OPTION', 'EXIT']; 1 candidate |
| gStartMenuCursor | 0x0203378A | | | start menu: u8 +1 on Down and back on Up (2 cycles), it is sMenu.cursorPos (sMenu 0x02033788 + 2); 2 candidate(s) |
| gBattleMons | 0x02000420 | | | u16 species 152 + level/hp/maxHP/stats/moves/pp/nickname/personality matched the lead mon at +0x0..; entry 1 at +0x88 holds gEnemyParty[0] (species 161, level 2); layout discovered by value, not from the 1.9.3 header: species@0x0, attack@0x2, stats@0x2, defense@0x4, speed@0x6, spAttack@0x8, spDefense@0xA, moves@0xC, ivs@0x14, statStages@0x18, ability@0x20, types@0x22, pp@0x25, hp@0x2A, level@0x2C, maxHP@0x2E, item@0x30, nickname@0x32, personality@0x4C, status1@0x50, status2@0x54, otId@0x80; inferred (zero at discovery): item, status1, status2 |
| gDisplayedStringBattle | 0x02000680 | | | EWRAM buffer holds the encoded battle text (1 candidate(s): 0x02000680); 'What will' prompt starts here |
| gActionSelectionCursor | 0x020003A4 | | | u8 0 at the FIGHT menu, +1 after Right, back to 0 after Left (2 cycles); 1 candidate(s): 0x020003A4; widened to u8[4]: 1.9.3 u8[MAX_BATTLERS_COUNT]; entry 0 discovered earlier; every use is read back |
| gMoveSelectionCursor | 0x020003A8 | | | u8 0 in the move menu, +2 after Down, back to 0 after Up (2 cycles); lead has 3 move(s); 1 candidate(s): 0x020003A8; widened to u8[4]: 1.9.3 u8[MAX_BATTLERS_COUNT]; entry 0 discovered earlier; every use is read back |
| gBattlerControllerFuncs | 0x03002F54 | | | u32 [0] is ROM pointer 0x0805D1C5 in the action menu (also after B from the move menu) and 0x0805C091 in the move menu, constant across 4 / 3 snapshots over 30 frames; [1] is a ROM pointer throughout; constant 0x08061F39 during the RUN text; 1 candidate(s) after narrowing |
| sNamingCursor | 0x0203A792 | | | u16 x at +0, y at +2: follow Right/Left and Down/Up by 1 (2 cycles), steady when idle; lowest of 2 pair(s) |
| sBoxCursorPosition | 0x020349DC | | | follows Right/Left by 1 and Down/Up by 6 over 3 cycles, steady when idle: 1 candidate (a cursor in the box) |
| sBoxCursorArea | 0x020349C8 | | | 0 in the box, 2 on the box title (Up from row 1), 0 back, 1 in deposit mode's party list; 3 byte(s) did so before deposit mode |
| sStorage.menuItems | 0x02017DF0 | | | 5 8-byte entries {ROM text pointer, text id}: ['STORE', 'SUMMARY', 'MARK', 'RELEASE', 'CANCEL'] (ids [1, 6, 8, 7, 0]), found while the menu was open |
| sChooseBoxMenu.curBox | 0x02018FF8 | | | the box chooser's index: follows Right/Left by 1 over 3 cycles, steady when idle: 1 candidate (a heap struct member: re-verified on every use) |
| sb1.money | 0x00000494 | | | u32 at SaveBlock1+0x494 XOR SaveBlock2 encryptionKey 0x07BB5553 = 3428, the trainer card amount; the only match |
| gPartyMenuCursor | 0x02034205 | | | party menu: u8 +1 on Down and back on Up (2 cycles), reads [0, 1, 2, 3, 4, 5, 7, 0] over Down x7 (slots 0..5, CANCEL, wrap); 2 cycling candidate(s), the only one that leaves 0..5 on CANCEL |
| sPartySubmenuActions | 0x0201728F | | | party submenu: 4 (sMenu entry count) distinct u8 action ids at 0x0201728F, each indexing the ROM table of {text, func} entries at 0x087DA5F4; texts ['SUMMARY', 'SWITCH', 'ITEM', 'CANCEL']; 1 candidate; 29 candidates; the only one an EWRAM pointer near gPartyMenuCursor lands 0..64 before (PartyMenuInternal.actions): 0x02034210 -> 0x02017280; a heap field (PartyMenuInternal.actions, block 0x02017280 on this map): evidence only, never read; the submenu is read through sPartyMenuInternal + layouts.PartyMenuInternal.actions |
| sPartyMenuInternal | 0x02034210 | | | EWRAM pointer 0x02017280 at +11 bytes from gPartyMenuCursor; the only one of 64 words that lands 0..64 before sPartySubmenuActions 0x0201728F (offset 15) |
| gPartySubmenuCursor | 0x0203378A | | | party submenu: u8 +1 on Down and back on Up (2 cycles), it is sMenu.cursorPos (sMenu 0x02033788 + 2); 2 candidate(s) |
| gBagPosition.pocket | 0x02006E0D | | | battle bag: byte +/-1 on Right/Left and restored; structural: cursorPosition[pocket] == pocket+3+2*pocket (pocket 2); 2 pocket and 26 cursor candidate(s) |
| gBagPosition.cursor | 0x02006E14 | | | battle bag: byte +/-1 on Down/Up and restored; structural: cursorPosition[pocket] == pocket+3+2*pocket; 2 pocket and 26 cursor candidate(s) |
| gBagPosition | 0x02006E08 | | | structural: struct BagPosition base = pocket byte 0x02006E0D - 5, 6 pockets; 2 pocket and 26 cursor candidate(s) |
| sNamingScreen | 0x02006E28 | | | pointer to the keyboard's heap block data 0x02027264 (aliases ['0x2006e28', '0x20338fc', '0x3000254']; evidence only, the runtime finds the block by its heap header): the name buffer +0x1800 went 0xFF -> character -> 0xFF on A then B; the page byte +0x1E22 cycled over Select |
| gMoveForgetCursor | 0x0202B330 | | | forget-move screen: byte +1 on Down and back on Up, 2 cycles; 1 candidate. It sits in the summary screen's heap struct (not a fixed global): evidence only, learn_move calibrates the cursor on the screen every time |
| sMartInfo.itemList | 0x0203A1C0 | | | pointer to the ROM list of 12 item ids [1, 2, 28, 29, 43, 45, 46, 47, 44, 114, 130, 120] at 0x08D632E0, followed by the u16 item count (read live: the list changes per clerk and badge count) |
| gMultiUsePlayerCursor | 0x03002FE1 | | | u8 battler ids [1, 2, 3] over Right, Right (Right steps forward), the only one of 2 candidate(s): 0x020003AC, 0x03002FE1 its code names in the target picker of Body Slam (controller 0x0805BB79); 1.9.3 cursor order (0, 2, 3, 1) over the reachable battlers [2, 3, 1], starting on battler 1; 1 candidate(s): 0x03002FE1 |

## Mode signatures (callback2)

- overworld: 0x0819A011
- battle: 0x080847F5
- bag: 0x081685B5
- start_menu: 0x0819A011
- party_menu: 0x0819D771
- field_bag: 0x081685B5
- pc_storage: 0x081D4091
- load_map: 0x08196E51
- party_submenu: 0x0819D771
- naming_screen: 0x08191BD5
- move_forget: 0x081DD5E1
- mart_list: 0x0820F161

## Battle signatures (gBattlerControllerFuncs[0])

- action_menu: 0x0805D1C5
- move_menu: 0x0805C091
- target_picker: 0x0805BB79
- show_targets: 0x0805B67D
- party_select: 0x0805A9A1
- yes_no: 0x080597F9
- show_field: 0x0805B7C5

## Layout Storage

- boxes_off: +0x4
- boxes: +0xE
- per_box: +0x1E
- mon_size: +0x50
- names_off: +0x8344
- evidence: "IWRAM 0x030041DC holds 0x02009EF4; 14 box names ('BOX1'..'BOX14') decode as game text at +0x8344", 'currentBox byte = 0 < 14 boxes', 'names_off 0x8344 = boxes_off 4 + 14 boxes * 30 slots * 80 bytes', 'no boxed Pokemon in this save: slot size 80 follows from the name position (+ the 80-byte BoxPokemon prior), not a checksum'

## Layout Bag

- balls_pocket: +0x2
- pockets.Items: SaveBlock1+0x564, 236 slots (gBagPockets[0] = SaveBlock1+0x564, capacity 236 (exact); no item in this pocket yet; named by enum order (index 0); unverified)
- pockets.Medicine: SaveBlock1+0xE28, 92 slots (gBagPockets[1] = SaveBlock1+0xE28, capacity 92 (exact); 2 non-empty slot(s) from SaveBlock1+0xE28, every item in items.json pocket 'Medicine', quantities 1..999 after XOR with key16 0x9252: Potion x3, Rare Candy x3)
- pockets.Poké Balls: SaveBlock1+0xA04, 39 slots (gBagPockets[2] = SaveBlock1+0xA04, capacity 39 (exact); 1 non-empty slot(s) from SaveBlock1+0xA04, every item in items.json pocket 'Poké Balls', quantities 1..999 after XOR with key16 0x9252: Poké Ball x13)
- pockets.TM/HM: SaveBlock1+0xAA0, 160 slots (gBagPockets[3] = SaveBlock1+0xAA0, capacity 160 (exact); 1 non-empty slot(s) from SaveBlock1+0xAA0, every item in items.json pocket 'TM/HM', quantities 1..999 after XOR with key16 0x9252: Tm01 x1)
- pockets.Berries: SaveBlock1+0xD20, 66 slots (gBagPockets[4] = SaveBlock1+0xD20, capacity 66 (exact); 1 non-empty slot(s) from SaveBlock1+0xD20, every item in items.json pocket 'Berries', quantities 1..999 after XOR with key16 0x9252: Oran Berry x1)
- pockets.Key Items: SaveBlock1+0x914, 60 slots (gBagPockets[5] = SaveBlock1+0x914, capacity 60 (exact); 2 non-empty slot(s) from SaveBlock1+0x914, every item in items.json pocket 'Key Items', quantities 1..999 after XOR with key16 0x9252: Exp. Share x1, Gb Player x1)

## Layout PlayerAvatar

- flags_off: +0x0 (walking flags byte 0x21)
- running_state_off: +0x2 (0 -> 1 -> 0 over a turn in place)
- surf_bit: +0x8 (PLAYER_AVATAR_FLAG_SURFING prior 0x08: read clear (flags 0x21) while walking; unconfirmed until the player is seen surfing)
- surf_bit_confirmed: false

## Layout FieldMenus

- field_bag_callback: +0x819A5A1
- party_submenu_items_table: +0x87DA5F4
- start_menu_items_table: +0x8D69544
- start_menu_entries: 'POKéDEX', 'POKéMON', 'BAG', 'PokéGEAR', '', 'SAVE', 'OPTION', 'EXIT'
- party_submenu_entries: 'SUMMARY', 'SWITCH', 'ITEM', 'CANCEL'

## Layout BattlePokemon

- species: +0x0 (found by value: u16 152 (anchor))
- attack: +0x2 (found by value: u16 11 (5 consecutive stats))
- stats: +0x2 (found by value: atk, def, spe, spa, spd are consecutive u16)
- defense: +0x4 (found by value: u16 13 (5 consecutive stats))
- speed: +0x6 (found by value: u16 9 (5 consecutive stats))
- spAttack: +0x8 (found by value: u16 12 (5 consecutive stats))
- spDefense: +0xA (found by value: u16 13 (5 consecutive stats))
- moves: +0xC (found by value: 4 x u16 moves [33, 45, 75, 0])
- ivs: +0x14 (found by value: u32 low 30 bits == packed IVs 0x18B8A64A)
- statStages: +0x18 (found by value: 8 x u8 == 6 (neutral stages))
- ability: +0x20 (found by value: u16 65 is one of the species' abilities [65, 102] (1 candidate(s), nearest types))
- types: +0x22 (found by value: u8 13,13 then third byte 0x0A (1 candidate(s)))
- pp: +0x25 (found by value: 4 x u8 pp [29, 40, 25, 0])
- hp: +0x2A (found by value: u16 hp 1)
- level: +0x2C (found by value: u8 level 6 (9 candidate(s), nearest to hp))
- maxHP: +0x2E (found by value: u16 maxHP 22)
- item: +0x30 (inferred (zero at discovery): right after maxHP (header order))
- nickname: +0x32 (found by value: nickname bytes 'A' (2 candidates, first taken))
- personality: +0x4C (found by value: u32 personality 0xF343D2CF)
- status1: +0x50 (inferred (zero at discovery): right after personality (header order))
- status2: +0x54 (inferred (zero at discovery): right after status1 (header order))
- otId: +0x80 (found by value: u32 otId 0x016905BE)

## Layout NamingScreen

- rows: +0x4
- cols: +0x8
- max_chars: +0xC
- buffer_off: +0x1800
- page_off: +0x1E22
- template_off: +0x1E28
- grids.upper: ['ABCDEF .', 'GHIJKL ,', 'MNOPQRS ', 'TUVWXYZ ']
- grids.lower: ['abcdef .', 'ghijkl ,', 'mnopqrs ', 'tuvwxyz ']
- grids.symbols: ['01234   ', '56789   ', '!?♂♀/-  ', "…“”‘'   "]
- grid_addr.upper: 142434864
- grid_addr.lower: 142434832
- grid_addr.symbols: 142434896
- evidence.naming_screen: 'callback2 0x08191BD5, not a known screen, with the ROM keyboard grids found, a live heap block holding a naming template, and A/B typing then deleting one character'
- evidence.cursor: 'u16 x/y at 0x0203A792; 97 cells explored with Left/Right/Up/Down/Select; the keyboard wraps, the button column (x = 8) is shorter, and a page switch lands on a clamped cell'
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
- main_menu_table: +0x8D3C614
- main_menu: 'MOVE POKéMON', 'DEPOSIT POKéMON', 'WITHDRAW POKéMON', 'MOVE ITEMS', 'SEE YA!'
- pc_menu.names_table: 148234716
- pc_menu.names: ["LANETTE'S PC", "'s PC", 'CHALLENGES', 'LOG OFF']
- pc_menu.entries: 4
- areas.box: 0
- areas.title: 2
- areas.party: 1
- evidence.pc_menu: '4 entries, cursor 0, text "A\'s PC" (the player\'s PC name was the last string built); the ROM name list at 0x08D5E1DC is ["LANETTE\'S PC", "\'s PC", \'CHALLENGES\', \'LOG OFF\']: entry 0 is the storage PC'
- evidence.main_menu: "5 entries open; the ROM {text, description} table at 0x08D3C614 lists ['MOVE POKéMON', 'DEPOSIT POKéMON', 'WITHDRAW POKéMON', 'MOVE ITEMS', 'SEE YA!'] in menu order (entry i of the menu = entry i of the table)"
- evidence.pc_storage: 'callback2 0x081D4091 after choosing WITHDRAW POKéMON (the box screen: shared by every mode)'
- evidence.cursor: '0x020349DC position: +1 on Right, +6 on Down; area (sBoxCursorArea) 0 in the box and 2 on the title; on the title Right/Left move the displayed box (storage struct byte 0: 0 -> 1 -> 0)'
- evidence.mon_menu: "open when gWindows[sMenu.windowId] exists and is 2 tiles per entry high; the entries at 0x02017DF0 (a heap struct member: re-verified on every use) are ['STORE', 'SUMMARY', 'MARK', 'RELEASE', 'CANCEL']"
- evidence.chooser: 'opens with STORE; index byte 0x02018FF8 follows Right/Left; closed with B (nothing deposited)'

## Layout PartyMenuInternal

- actions: +0xF

## Layout Mart

- sell_divisor: +0x2
- sell_bag_callback: +0x82113B5
- menu_table: +0x8D62F08
- menu: 'BUY', 'SELL', 'QUIT'
- evidence.clerk: "A opens a 3-entry menu (overworld task); the ROM {text, func} table at 0x08D62F08 lists ['BUY', 'SELL', 'QUIT']"
- evidence.buy_prompt: "A on item 1 opens the quantity window (it overwrites gStringVar4 with its own text); A again: 'POKé BALL? And you wanted 1?\\nThat will be ¥100.': (item, quantity, total) parsed = ('POKé BALL', 1, 100), total = items.json price x quantity"
- evidence.sell: "SELL opens the bag with callback 0x082113B5 (the field bag's is 0x0819A5A1); 1 x Poké Ball (price 100) -> 'I can pay ¥50.\\nWould that be okay?': offer 50 = price / 2"
