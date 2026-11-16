# Profile report: seaglass-3.0-b9f4d332

base `pokeemerald-expansion`, layout `expansion`, verified: True

| symbol | address | vanilla | diff | evidence |
|---|---|---|---|---|
| gPlayerParty | 0x02019C20 | 0x020244EC | -0xa8cc | 1 consecutive structs pass checksum; slot 1 species 255 confirmed; 1 candidate(s) ['0x2019c20']; confirmed by user |
| gPlayerPartyCount | 0x02019C1D | 0x020244E9 | -0xa8cc | byte at party-3 equals 1, matches the party screen |
| gEnemyParty | 0x02019E78 | 0x02024744 | -0xa8cc | valid struct during battle (species 265, level 2), outside gPlayerParty; candidates ['0x200cbf0', '0x2019e78', '0x201acd8', '0x201af30', '0x201c2d4', '0x201c550', '0x201ca54', '0x201ccd0'] |
| gSaveBlock1Ptr | 0x030051B8 | 0x03005D8C | -0xbd4 | IWRAM pointer to 0x0200C9A0, = player x addr 0x0200C9A0 - 0; x candidates ['0x200565c', '0x2005660', '0x200c9a0', '0x3001186', '0x3005728'], y candidates ['0x200565e', '0x2005662', '0x200c9a2', '0x2039886', '0x3001146', '0x300572a']; vanilla 0x03005D8C |
| gSaveBlock2Ptr | 0x030051BC | 0x03005D90 | -0xbd4 | gSaveBlock1Ptr+4 holds EWRAM pointer 0x0200B9C8 |
| gMain | 0x030014B4 | 0x030022C0 | -0xe0c | live 2026-11-16: vblankCounter2 (+0x24) advanced 63 over 60 frames; callback2 (+4) 0x08179791 in overworld, 0x08080549 in wild battle (Wurmple Lv2, Route 101); discovery first picked 0x030014B8 (savedCallback misread as callback2), corrected |
| gBattleTypeFlags | pending — discover during first trainer battle (expect BATTLE_TYPE_TRAINER 0x8 set) | 0x02022FEC | | |
| gObjectEvents | 0x0200564C | 0x02037350 | -0x31d04 | player ObjectEvent (active+isPlayer, currentCoords (8,10)) at 0x0200564C is slot 0; all 16 slots well-formed (active or cleared), unique array; 2 active; follower slot (localId 0xFE) at [1]; vanilla 0x02037350 |
| gMapHeader | 0x0200B04C | 0x02037318 | -0x2c2cc | u32 @0 is a ROM layout pointer with 9x8 (grid 24x22), u32 @4 is a ROM pointer; 1 candidate; warp re-check skipped (--only path); vanilla 0x02037318 |
| gBackupMapLayout | 0x03002464 | 0x03005DC0 | -0x395c | IWRAM (w=24, h=22, ptr in EWRAM) = layout 9x8 + MAP_OFFSET margins (+15, +14); 1 matching candidate of 1 triples; vanilla 0x03005DC0 |
| sb1.pos | 0x00000000 | 0x00000000 | +0x0 | x u16 at 0x0200C9A0 +1 on Right, -1 on Left; y at x+2 on Down/Up |
| sb1.location | 0x00000004 | 0x00000004 | +0x0 | map group/num at SaveBlock1+0x4 changed across warp (0,9 -> 1,0); SaveBlock1 relocated 0x0200C9A0 -> 0x0200C978 across the warp; all candidate offsets ['0x4', '0x5', '0x6', '0x27', '0x28', '0x2d', '0x2e', '0x31', '0x32'] |
| sb2.playerName | 0x00000000 | 0x00000000 | +0x0 | text at SaveBlock2+0x0 decodes to 'Berlioz', matches typed name |
| sb2.playerTrainerId | 0x0000000A | 0x0000000A | +0x0 | u16 at SaveBlock2+0xA = 14218, matches trainer card |
| gStringVar4 | 0x0203B124 | | | live 2026-11-16 PC probe: encoded player name followed by "booted up the PC" within 40 bytes; 1 candidate; TV probe decodes "MOM might like this program..."; vanilla prior 0x02021FC4 |
| sMenu | 0x02018AD4 | | | live PC menu: cursorPos byte at +2 (0x02018AD6) goes x -> x+1 on Down -> x on Up; 1 candidate; vanilla prior 0x0203CD90 |
| gWindows | 0x0203B9C0 | | | live PC menu: entry 1 (= sMenu.windowId) bg != 0xFF while open, 0xFF after close; all 32 bg values plausible; 1 candidate; vanilla prior 0x02020004 |
| sLockFieldControls | 0x03005644 | | | live: 0 when free and while walking, 1 during the PC message+menu and the TV message, 0 after close (2 independent scripts); 4 candidates behaved identically: 0x02005671 (inside gObjectEvents: follower frozen flag, excluded), 0x0201F3D0, 0x0201F510 (EWRAM alternates), 0x03005644 (IWRAM, chosen: vanilla keeps it in IWRAM) |

## Mode signatures (callback2)

- overworld: 0x08179791
- battle: 0x08080549
