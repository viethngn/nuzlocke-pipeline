# Extraction report

## Needs confirmation

- area order is a heuristic (first segment reached: highest trainer level on the area's maps (not gym/boss maps), else highest land/cave level; then that level, then map-section id); confirm or reorder profile.json -> area_order

## Checks

- PASS map anchor Littleroot Town
- PASS map anchor Route 101
- PASS trainer anchor Roxanne is a Leader with a party
- PASS every trainer after id 0 has a party: 0 without
- PASS Route 101 land has Zigzagoon and Wurmple: Hoothoot, Poochyena, Sentret, Wurmple, Zigzagoon
- PASS Route 101 land chances sum to 100: 100
- PASS starter table found: sStarterMon at 0x089606c8: species [252, 255, 258], level 5 (prior); gift_mon choices emitted where a script sets FLAG_SYS_POKEMON_GET (0x860); three u16 species after the ball / label coordinate tables of starter_choose.c at 0x089606b8
- PASS flag bases from the profile: trainer flags 0x500, system flags 0x860
- PASS each badge flag set by exactly one script, a trainer battle's: badge 1 0x867 on map 11.3, badge 2 0x868 on map 3.3, badge 3 0x869 on map 10.0, badge 4 0x86a on map 4.1, badge 5 0x86b on map 8.1, badge 6 0x86c on map 12.1, badge 7 0x86d on map 14.0, badge 8 0x86e on map 15.0
- PASS map scan covered every map: 0 maps failed
- PASS Torchic level-up has Scratch and Growl
- PASS Torchic has TM/HM moves
- PASS species.json non-empty
- PASS growth_rate @+0x15 matches 10 known species
- PASS exp_yield @+0xa matches 6 known species
- PASS world graph obstacle scripts found: cut, rock_smash, strength
- PASS field-move rule read from the obstacle scripts: hm_in_bag: every obstacle script (3) makes the check checkitem; taken for every field move (the Surf, Waterfall and Dive checks in game code are not read)
- PASS extra edges (extra_edges.json) placed: 3 of 3 rides added
- PASS league from scripts: Champion [335], Elite Four [261, 262, 263, 264] (Hall of Fame map: the one whose script calls special GameClear)
- PASS rival starter variants tagged: 30 of 30 rival fights name the player's starter
- PASS caps vs ROM: all badge caps equal the ROM table
- PASS Exp. Share kind decoded (flag found for a key item): Exp. Share (item 461) is a key item; field-use function 0x08152d4d calls 0x080d00d0 (IsGen6ExpShareEnabled = FlagGet(0x20) via 0x0810d35c) and later 0x0810d2ac(0x20) (FlagToggle): I_EXP_SHARE_FLAG = 0x20
- PASS field poison decoded: EventScript_FieldPoison at 0x0830faf1 is never loaded by code: OW_POISON_DAMAGE >= GEN_5, no field poison damage
- PASS Exp. Candy exp table known (ROM, or a measured one kept): Exp. Candy field-use function 0x08153B8D stores callback 0x081872B1, which reads 0x0893E718 as a table indexed by hold_param - 1 at 0x0818748A, 0x081874C8: the only such table within 0x600 bytes holding 5 increasing u32 <= 1640000
- PASS Poké Ball price 200 in the balls pocket
- PASS Leftovers hold effect LEFTOVERS
- PASS Choice Band hold effect CHOICE_BAND
- PASS X Attack battle usage equals X Defense and is non-zero
- PASS every shop item has a shop source
- PASS item effect anchor: Potion heals 20 (hold_param, battle_usage 1)
- PASS item effect anchor: Antidote cures poison only (battle_usage 2 + description)
- PASS item effect anchor: Full Heal cures every status (battle_usage 2 + description)
- PASS item effect anchor: Revive is half, Max Revive full (battle_usage 9 + description)
- PASS item effect anchor: X Attack raises Atk (battle_usage 4, hold_param 2, +2 in Gen 7+ else +1)
- PASS item effect anchor: Rare Candy is level_up (description)
- PASS MOVE_TARGET bits match expansion 1.9.3 (anchor moves): Tackle (move 33) target 0, expected 0; Counter (move 68) target 1, expected 1; Acupressure (move 367) target 144, expected 144; Outrage (move 200) target 4, expected 4; Rock Slide (move 157) target 8, expected 8; Swords Dance (move 14) target 16, expected 16; Earthquake (move 89) target 32, expected 32; Spikes (move 191) target 64, expected 64; Helping Hand (move 270) target 128, expected 128; Haze (move 114) target 272, expected 272
- PASS MoveInfo power/type/category/pp/priority offsets (anchor moves): 12 of 12 anchor moves match (need more than half)
- PASS places: pokemon centers found: 18 centers
- PASS places: every center has a PC: 18 PC tiles in 18 centers
- PASS start node found: start = node 0.16:0 (largest land region, 233 tiles) on map 0.16, the first map of area route-101, the first in the level-based order
- PASS every HM gate has an HM item: all located
- PASS fly destinations found
- PASS sb1.vars from the variable functions' literal pools: 4 pool(s) holding gSaveBlock1Ptr 0x030051B8 next to a RAM-pointer table (pools at 0x0810D0F8, 0x0810D140, 0x0810D188, 0x0810D1E0); one table 0x0826DD10 (22 RAM pointers); one negative constant 0xFFFFCA76 in those pools: offset = 2 * (C + VARS_START 0x4000) = 0x14EC; equals the flags' end 0x13C0 + 300 (SaveBlock1 order flags, vars: expansion 1.9.3 include/global.h); size 2 * VARS_COUNT 256 is the 1.9.3 constant (include/constants/vars.h), not read from code
- PASS battle string table found by its reader: the only run of >= 500 string-or-NULL words read as `sub #12; lsl #2; ldr [table]` (at 0x08086FA0, 0x08088138)
- PASS every battle string our code reads has a template
- PASS rotating gate tables and puzzles found by content: config word 0x0201B228 (the one EWRAM literal beside the arm layout's 2 literals); 6 loader pick(s) at 0x081E3A6E, 0x081E3A86, 0x081E4068, 0x081E40A0, 0x081E414A, 0x081E4162; map key 0x010C (group | num << 8) -> 12.1: 8 gates at 0x08955D3C; map key 0x081D (group | num << 8) -> 29.8: 11 gates at 0x08955D7C
- PASS battle prompt commands from the battle script's command table: gBattleScriptingCommandsTable 0x084CE95C: the only table with >= 256 Thumb pointers dispatched as `ldr =X; ldr [X]; ldrb; ldr =table; lsl #2; ldr [rA, rT]` (at 0x08086214, 0x08086684, 0x080866DA, 0x080CA4FE); X = gBattlescriptCurrInstr 0x02000510; opcodes = the table slots in the engine's command order (data/expansion_1_9_3_battle_script_cmds.json): yesnobox 0x67 -> 0x0809A934, yesnoboxlearnmove 0x5A -> 0x08099CF0, yesnoboxstoplearningmove 0x5B -> 0x0809A0C0, trygivecaughtmonnick 0xF3 -> 0x080A7390; endselectionscript 0x44 (the forfeit box: text rule); each prompt handler's pool holds gBattlescriptCurrInstr; gBattleCommunication 0x02000690: the one RAM word both yesnobox and trygivecaughtmonnick read a byte of at +0 (the state), and yesnobox at +1 (the cursor); gBattleScripting 0x020007E8, learnMoveState at +0x1F: the one RAM word and offset both yesnoboxlearnmove and yesnoboxstoplearningmove read a byte at; state 1 = the yes/no input in all four (1.9.3 src/battle_script_commands.c Cmd_yesnobox, Cmd_yesnoboxlearnmove, Cmd_yesnoboxstoplearningmove, Cmd_trygivecaughtmonnick)
- PASS in-game trade table from GetInGameTradeSpeciesInfo's pool: gSpecialVars 0x0826DD10[4] = &gSpecialVar_0x8004 0x020055E0; the only ROM pointer in its literal pools that starts a run of valid entries is 0x08A3DB30 (4 entries); entry layout (expansion 1.9.3 struct InGameTrade as measured on Seaglass): 60 bytes, species +0xE, OT id +0x18, requested species +0x38

## Notes

- wild variants 24.106: map 24.106 (Altering Cave) has 9 encounter headers; all kept under 'variants', index 0 = default
- hidden_item flags are FLAG_HIDDEN_ITEMS_START (0x1f4, a 1.9.3 prior, not anchored in this ROM) + the bg event's id: marked flag_basis "prior"
- script warps: 247 edges from 291 warp commands (gate story), + 4 rides (the player hidden on a map and shown on another); crossing map sections: Slateport City 0.1 -> Pacifidlog Town 0.15; Dewford Town 0.11 -> Route 104 0.19; Dewford Town 0.11 -> Route 109 0.24; Dewford Town 0.11 -> Route 104 17.0; Pacifidlog Town 0.15 -> Slateport City 0.1; Route 101 0.16 -> Littleroot Town 1.4; Route 104 0.19 -> Dewford Town 0.11; Route 109 0.24 -> Dewford Town 0.11; Sootopolis City 0.7 -> Cave Of Origin 24.37; Mauville City 10.6 -> 25.24 25.24; Mauville City 10.6 -> 25.27 25.27; Mauville City 10.6 -> 25.60 25.60; Rustboro City 11.6 -> 25.24 25.24; Rustboro City 11.6 -> 25.27 25.27; Rustboro City 11.6 -> 25.60 25.60; Fortree City 12.3 -> 25.24 25.24; Fortree City 12.3 -> 25.27 25.27; Fortree City 12.3 -> 25.60 25.60; Lilycove City 13.10 -> 25.41 25.41; Lilycove City 13.10 -> Battle Frontier 26.4; Lilycove City 13.10 -> Faraway Island 26.56; Lilycove City 13.10 -> Birth Island 26.59; Lilycove City 13.10 -> Navel Rock 26.67; Lilycove City 13.10 -> Southern Island 26.9; Lilycove City 13.7 -> 25.24 25.24; Lilycove City 13.7 -> 25.27 25.27; Lilycove City 13.7 -> 25.60 25.60; Mossdeep City 14.4 -> 25.24 25.24; Mossdeep City 14.4 -> 25.27 25.27; Mossdeep City 14.4 -> 25.60 25.60; Sootopolis City 15.3 -> 25.24 25.24; Sootopolis City 15.3 -> 25.27 25.27; Sootopolis City 15.3 -> 25.60 25.60; Ever Grande City 16.13 -> 25.24 25.24; Ever Grande City 16.13 -> 25.27 25.27; Ever Grande City 16.13 -> 25.60 25.60; Ever Grande City 16.14 -> 25.24 25.24; Ever Grande City 16.14 -> 25.27 25.27; Ever Grande City 16.14 -> 25.60 25.60; Route 104 17.0 -> Dewford Town 0.11; Route 112 19.0 -> Mt. Chimney 19.1; Mt. Chimney 19.1 -> Route 112 19.0; Oldale Town 2.3 -> 25.24 25.24; Oldale Town 2.3 -> 25.27 25.27; Oldale Town 2.3 -> 25.60 25.60; Route 121 23.0 -> Safari Zone 26.3; Seafloor Cavern 24.36 -> Route 128 0.43; Mirage Tower 24.97 -> Route 111 0.26; 25.28 25.28 -> Verdanturf Town 13.4; 25.35 25.35 -> Verdanturf Town 13.4; 25.36 25.36 -> Verdanturf Town 13.4; 25.37 25.37 -> Verdanturf Town 13.4; 25.38 25.38 -> Verdanturf Town 13.4; 25.39 25.39 -> Verdanturf Town 13.4; 25.41 25.41 -> Lilycove City 13.10; 25.41 25.41 -> Slateport City 9.9; Safari Zone 26.3 -> Route 121 23.0; Battle Frontier 26.4 -> Lilycove City 13.10; Battle Frontier 26.4 -> Slateport City 9.9; Battle Frontier 26.54 -> 25.24 25.24; Battle Frontier 26.54 -> 25.27 25.27; Battle Frontier 26.54 -> 25.60 25.60; Faraway Island 26.56 -> Lilycove City 13.10; Birth Island 26.59 -> Lilycove City 13.10; Navel Rock 26.67 -> Lilycove City 13.10; Southern Island 26.9 -> Lilycove City 13.10; Dewford Town 3.2 -> 25.24 25.24; Dewford Town 3.2 -> 25.27 25.27; Dewford Town 3.2 -> 25.60 25.60; Lavaridge Town 4.6 -> 25.24 25.24; Lavaridge Town 4.6 -> 25.27 25.27; Lavaridge Town 4.6 -> 25.60 25.60; Fallarbor Town 5.5 -> 25.24 25.24; Fallarbor Town 5.5 -> 25.27 25.27; Fallarbor Town 5.5 -> 25.60 25.60; Verdanturf Town 6.5 -> 25.24 25.24; Verdanturf Town 6.5 -> 25.27 25.27; Verdanturf Town 6.5 -> 25.60 25.60; Pacifidlog Town 7.1 -> 25.24 25.24; Pacifidlog Town 7.1 -> 25.27 25.27; Pacifidlog Town 7.1 -> 25.60 25.60; Petalburg City 8.5 -> 25.24 25.24; Petalburg City 8.5 -> 25.27 25.27; Petalburg City 8.5 -> 25.60 25.60; Slateport City 9.12 -> 25.24 25.24; Slateport City 9.12 -> 25.27 25.27; Slateport City 9.12 -> 25.60 25.60; Slateport City 9.9 -> Lilycove City 0.5; Slateport City 9.9 -> 25.41 25.41; Slateport City 9.9 -> Battle Frontier 26.4
- layout swaps (setmaplayoutindex): unconditional, the map built from that layout: Route 131 0.46 layout 319; conditional, base layout plus conditional doors: 0.45 layout 263, 0.45 layout 46, 1.4 layout 432, 15.13 layout 441, 24.46 layout 164, 24.46 layout 168, 24.47 layout 165, 24.47 layout 169, 24.79 layout 433, 24.80 layout 434, 24.81 layout 435, 24.82 layout 436, 24.84 layout 437, 24.85 layout 438
- world graph dropped 1 dive_warp edge(s): destination tile in no region (e.g. Route 117 0.32 at None 0.64 None)
- world graph dropped 8 script_warp edge(s): destination tile in no region (e.g. Lilycove City 13.10 at [8, 10] 0.1 warp; Battle Frontier 26.6 at None 26.15 warp; Battle Frontier 26.6 at None 26.7 warp)
- world graph dropped 12 script_warp edge(s): no source region (e.g.  25.29 at None warp;  25.29 at None warp;  25.30 at None warp)
- world graph dropped 30 warp edge(s): bad_warp_dest (e.g. Oldale Town 2.3 at [1, 6] map 2.2 has 2 warps, warp id 2; Dewford Town 3.2 at [1, 6] map 3.1 has 2 warps, warp id 2; Fallarbor Town 5.5 at [1, 6] map 5.4 has 2 warps, warp id 2)
- world graph dropped 7 warp edge(s): warp tile off the map (e.g. Slateport City 0.1 at [40, 7] ; Slateport City 9.9 at [19, 15] ; Slateport City 9.9 at [20, 15] )
- unplaced (rematch): Tabitha (Magma Admin) 514 L40
- unplaced (rematch): Roxanne (Leader) 770 L37, 771 L42, 772 L47, 773 L52
- unplaced (rematch): Brawly (Leader) 774 L37, 775 L42, 776 L48, 777 L52
- unplaced (rematch): Wattson (Leader) 778 L40, 779 L45, 780 L50, 781 L55
- unplaced (rematch): Flannery (Leader) 782 L40, 783 L45, 784 L50, 785 L55
- unplaced (rematch): Norman (Leader) 786 L45, 787 L50, 788 L55, 789 L60
- unplaced (rematch): Winona (Leader) 790 L45, 791 L50, 792 L55, 793 L60
- unplaced (rematch): Tate&Liza (Leader) 794 L50, 795 L55, 796 L60, 797 L65
- unplaced (rematch): Juan (Leader) 798 L51, 799 L56, 800 L61, 801 L66
- HM badge requirements: Cut 1, Flash 2, Rock Smash 3, Strength 4, Surf 5, Fly 6, Dive 7, Waterfall 8 (profile mechanics.field_moves, which the world_graph step writes after this step: a first extraction uses the base reference's; its evidence says per move what was read)
- areas left on the level basis (no path from the start even with every gate open): inside-of-truck, secret-base, marine-cave, underwater-204, underwater-206, underwater-207, underwater-208, trainer-hill
- ticket-gated area battle-frontier: segment 5; the warp script checks S.S. Ticket, given by object 18 at (42, 10) on Mossdeep City 0.6 (script 0x0827A02A, segment 5)
- ticket-gated area southern-island: segment 5; the warp script checks one of Aurora Ticket, Eon Ticket, Mystic Ticket, Old Sea Map, S.S. Ticket, given by object 18 at (42, 10) on Mossdeep City 0.6 (script 0x0827A02A, segment 5)
- ticket-gated area birth-island: segment 5; the warp script checks one of Aurora Ticket, Eon Ticket, Mystic Ticket, Old Sea Map, S.S. Ticket, given by object 18 at (42, 10) on Mossdeep City 0.6 (script 0x0827A02A, segment 5)
- ticket-gated area faraway-island: segment 5; the warp script checks one of Aurora Ticket, Eon Ticket, Mystic Ticket, Old Sea Map, S.S. Ticket, given by object 18 at (42, 10) on Mossdeep City 0.6 (script 0x0827A02A, segment 5)
- ticket-gated area navel-rock: segment 5; the warp script checks one of Aurora Ticket, Eon Ticket, Mystic Ticket, Old Sea Map, S.S. Ticket, given by object 18 at (42, 10) on Mossdeep City 0.6 (script 0x0827A02A, segment 5)
- reach segment = earliest possible (all warps and connections free; a boat is modelled only as a script that hides the player and shows him on another map; story-only blockers are not modelled); area `order` stays the confirmed/level order, `order_reach` is the reach order
- phrase field.terrain_end.the terrain returned to normal 'The terrain returned to\nnormal!' is in no battle string of this ROM; its bytes are at 0x084C8970, outside the battle strings

## Tables

### map_groups
- addr: 0x08B45148
- evidence: 34 consecutive pointers at 0x08b45148, each to an array of map-header pointers; 528 headers all with a layout pointer (width/height 1..1024) and an events pointer in ROM or 0
- groups: 34
- maps: 528

### region_map_names
- addr: 0x08954EDC
- stride: 8
- count: 213
- evidence: entry 'LITTLEROOT TOWN' at 0x08954edc followed by 'OLDALE TOWN'; table = 213 valid {x,y,w,h,name*} entries from 0x08954edc; Littleroot is index 0

### trainers
- count: 855
- stride: 36
- evidence: ROXANNE@0x0851ee23 BRAWLY@+0x24; entry = name - 0x13; walked back to the all-zero id 0 entry and forward over 855 entries (party pointer in ROM, party size 1..6, clean name)
- evidence: layout differs from 1.9.3: aiFlags u32 @0, party ptr @4, items u16[4] @8, class @0x10, music/gender @0x11, pic @0x12, name @0x13 (11 bytes), flags @0x1E (bit0 doubleBattle), partySize @0x20; party mon 32 bytes

### trainer_class_names
- addr: 0x084C3838
- stride: 16
- count: 66
- evidence: ELITE FOUR@0x084c3a28 (class of SIDNEY = 31) LEADER@0x084c3a38 (class of ROXANNE = 32); stride 0x10 = distance / class-id distance; inline strings, 0xFF terminated

### std_scripts
- addr: 0x0826E614
- count: 11
- evidence: 11 script pointers at 0x0826e614; entries 2-5 decode to the std msgbox NPC/Sign/Default/YesNo scripts

### createmon_native
- addr: 0x081F2175
- count: 49
- evidence: callnative 0x081f2175 followed by inline side=0 slot=6 in 49 places (next most common: 12)

### object_item_native
- addr: 0x0814E205
- item_bound: 828
- evidence: the native bounds the item id at 828 (`item >= bound -> 1`)
- evidence: script at 0x0832e451: callnative 0x0814e205 then setorcopyvar 0x8000<-VAR_RESULT, 0x8001<-0x8009, callstd STD_FIND_ITEM; the native loads u16 @0xE and u8 @0xA of the object template (item, quantity nibble)

### static_mon_special
- addr: 0x000001E1
- evidence: special 0x1e1 follows `setvar 0x8004 species; setvar 0x8005 level; setvar 0x8006 item` in 15 places with 15 distinct species

### tile_attributes
- addr: 0x086994FC
- count: 240
- encounter: [2, 3, 5, 6, 8, 11, 16, 17, 18, 21, 34, 36, 37, 42]
- surfable: [16, 17, 18, 19, 20, 21, 25, 34, 42, 80, 81, 82, 83, 108, 109, 111]
- basis: the one 4-aligned table of bytes 0..7 with MB_NORMAL bits 0-1 clear, tall/long grass bit 0, surfable water bit 1, and a literal-pool word pointing at it (5 words, first at 0x0816be08)

### species
- table size: 1489
- named: 502

### items
- table size: 828
- named: 827
- effects decoded: 104 of 827 items have a non-empty effect; the rest are {} (held items, balls, key items, anything the fields cannot decide)
- effect sources: no per-item effect byte array exists in this ROM: the -0x0c pointer is the shared field-use function. effect = battle_usage (EFFECT_ITEM_*) + hold_param (amounts, X-item stages, 255 = full) + field_use (5 = pick a move) + the item's own description for which status / half or full / which stat; each key's source is in effect_source
- effect anchors: Potion heals 20 (hold_param, battle_usage 1), Antidote cures poison only (battle_usage 2 + description), Full Heal cures every status (battle_usage 2 + description), Revive is half, Max Revive full (battle_usage 9 + description), X Attack raises Atk (battle_usage 4, hold_param 2, +2 in Gen 7+ else +1), Rare Candy is level_up (description)
- items.json entries: 827
- with a source: 348
- struct: anchored on the name; the struct starts 0x14 before it, size 0x54 (D-084)
- field offsets (name-relative): price -0x14, field_use_func -0xc, hold_effect +0x2a, hold_param +0x2b, importance +0x2c, pocket +0x2d, field_use +0x2e, fling_power +0x30, battle_usage +0x2f
- hold effects without a name in hold_effects.py: none
- evidence: price @-0x14: anchors Poké Ball, Great Ball, Master Ball
- evidence: field_use_func @-0xc: anchors Potion, Leftovers, Poké Ball
- evidence: hold_effect @+0x2a: anchors Leftovers, Choice Band, Oran Berry, Potion
- evidence: hold_param @+0x2b: anchors Leftovers, Quick Claw, Sitrus Berry
- evidence: importance @+0x2c: anchors Bicycle, Old Rod, Potion, Poké Ball, Leftovers
- evidence: pocket @+0x2d: anchors Poké Ball, Net Ball, Potion, Tm01, Oran Berry, Bicycle
- evidence: field_use @+0x2e: anchors Potion, Escape Rope, Heart Scale
- evidence: fling_power @+0x30: anchors Quick Claw, Macho Brace, Oran Berry
- evidence: battle_usage @+0x2f: X Attack == X Defense non-zero, Dire Hit differs, Leftovers and Heart Scale 0

### maps
- count: 528
- evidence: map headers read through gMapGroups; mapsec name from gRegionMapEntries

### wild_headers
- addr: 0x08A4E8B8
- stride: 24
- count: 137
- evidence: 137 entries of 24 bytes {u8 group, u8 num, u16 0, info* x5} from 0x08a4e8b8, each naming a valid map, ending at a group-0xFF terminator; anchor: Route 101 land pointer is a valid 12-slot info; pointer order land, water, rock_smash, hidden, fishing proven by slot counts (5 water, 5 rock smash, 3 hidden, 10 fishing)
- decoded: 129

### scripts
- events: 1469
- events badge: 8
- events gift_item: 283
- events gift_mon: 45
- events hidden_item: 111
- events item_ball: 191
- events shop: 141
- events static_mon: 29
- events trainer_battle: 661
- evidence: objects, coord/bg events and map-script tables walked with the event-script decoder

### scripts forbidden
- events tagged cheat_code: 42
- by type: {'gift_mon': 34, 'gift_item': 8}
- maps: ['1.1', '1.3']
- evidence: scripts that open a text-entry screen (special; waitstate; special) and branch on the result in >= 8 compare/goto pairs

### learnsets
- species: 502
- tm_hm_moves: 68
- note: teachableLearnset is one list (TM/HM + tutor); tm = teachable in the TM/HM item moves, tutor = the rest

### species.json
- species: 502
- families: 204
- evidence: growth_rate @+0x15, exp_yield @+0xa: checked against the anchor species above
- evidence: priors (1.9.3 layout, not anchored): types @+6/+7, catch rate @+8, gender @+0x12, abilities @+0x18/+0x1A/+0x1C

### world_graph
- nodes: 7448
- nodes land: 2789
- nodes water: 4659
- edges: 8563
- edges connection: 366
- edges gate: 6865
- edges script_warp: 194
- edges warp: 1138
- gate acro: 44
- gate current: 4757
- gate cut: 70
- gate dive: 90
- gate flag_clear: 168
- gate free (water to land): 471
- gate item: 4
- gate item_ball: 82
- gate ledge: 101
- gate mach: 120
- gate rock_smash: 30
- gate slope: 4
- gate strength: 158
- gate surf: 748
- gate waterfall: 18
- dropped: 58
- objects that never move (solid): 949
- item balls (gate item_ball:<flag>): 191
- step triggers turning back without an item (gate item:<id>): 10
- connections with no walkable edge tile pair: 16
- ledge hops inside one region: 222
- gate clusters mixing gates: 10
- warp events on a tile that takes no warp (landing points only): 62
- warps under a prompt door (the door's edge replaces them): 12
- warps with a dynamic destination (warp id 0xFF or map 127.127): 45
- arrow warps behind a same-way arrow warp to the same map (unreachable): 2
- script warps: 247
- rides: 4
- prompt doors: 20
- dive warps (setdivewarp): 16
- extra edges: 3
- layouts: {'0.46': 319}
- layout swaps behind a condition (base layout, conditional doors): ['0.45 layout 263', '0.45 layout 46', '1.4 layout 432', '15.13 layout 441', '24.46 layout 164', '24.46 layout 168', '24.47 layout 165', '24.47 layout 169', '24.79 layout 433', '24.80 layout 434', '24.81 layout 435', '24.82 layout 436', '24.84 layout 437', '24.85 layout 438']
- script warp commands found: 291
- setdivewarp map scripts: [{'map': '0.7', 'dest': [24, 5], 'warp_id': 255, 'xy': [9, 6], 'on': 5, 'script': '0x0827B353'}, {'map': '0.32', 'dest': [0, 64], 'warp_id': 1, 'xy': None, 'on': 3, 'script': '0x0828C602'}, {'map': '0.49', 'dest': [24, 69], 'warp_id': 255, 'xy': [8, 6], 'on': 5, 'script': '0x08290640'}, {'map': '24.5', 'dest': [0, 7], 'warp_id': 255, 'xy': [29, 53], 'on': 5, 'script': '0x082C8BC6'}, {'map': '24.26', 'dest': [24, 27], 'warp_id': 255, 'xy': [10, 17], 'on': 5, 'script': '0x082CFE4E'}, {'map': '24.27', 'dest': [24, 26], 'warp_id': 255, 'xy': [6, 5], 'on': 5, 'script': '0x082CFEEF'}, {'map': '24.57', 'dest': [24, 60], 'warp_id': 255, 'xy': [5, 4], 'on': 5, 'script': '0x082D3819'}, {'map': '24.58', 'dest': [24, 64], 'warp_id': 255, 'xy': [17, 4], 'on': 5, 'script': '0x082D3A47'}, {'map': '24.60', 'dest': [24, 65], 'warp_id': 255, 'xy': [0, 10], 'on': 5, 'script': '0x082D3B26'}, {'map': '24.64', 'dest': [24, 58], 'warp_id': 255, 'xy': [13, 7], 'on': 5, 'script': '0x082D43ED'}, {'map': '24.65', 'dest': [24, 60], 'warp_id': 255, 'xy': [5, 4], 'on': 5, 'script': '0x082D4401'}, {'map': '24.69', 'dest': [0, 49], 'warp_id': 255, 'xy': [60, 31], 'on': 5, 'script': '0x082D4B4F'}, {'map': '24.70', 'dest': [24, 71], 'warp_id': 255, 'xy': [10, 19], 'on': 6, 'script': '0x082D4B5E'}, {'map': '24.70', 'dest': [0, 49], 'warp_id': 255, 'xy': [60, 31], 'on': 6, 'script': '0x082D4B5E'}, {'map': '24.71', 'dest': [24, 70], 'warp_id': 255, 'xy': [12, 44], 'on': 5, 'script': '0x082D4BAA'}, {'map': '24.101', 'dest': [24, 102], 'warp_id': 255, 'xy': [10, 17], 'on': 5, 'script': '0x082D6E9F'}, {'map': '24.102', 'dest': [24, 101], 'warp_id': 255, 'xy': [9, 6], 'on': 5, 'script': '0x082D6EAE'}]
- item-ball scripts: 1
- objects moved by scripts: {'0.0': [2, 3, 5, 6, 7, 8, 9, 10, 11, 255], '0.1': [1, 2, 3, 5, 6, 7, 8, 9, 10, 11, 18, 19, 26, 27, 28, 29, 30, 31, 33, 35, 37, 255], '0.2': [6, 7, 9, 11, 255], '0.3': [7, 8, 9, 10, 12, 14, 15, 255], '0.4': [6], '0.5': [10, 16, 19, 20, 23, 26], '0.6': [6, 7, 10, 11, 12, 13, 14, 16, 18, 255], '0.7': [1, 2, 3, 4, 5, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 127, 255], '0.9': [1, 4, 7, 8, 9, 255], '0.10': [2, 3, 4, 255], '0.11': [2, 4, 255], '0.12': [7, 8, 255], '0.13': [18], '0.14': [2], '0.15': [5, 6, 7, 9, 10, 11, 255], '0.16': [2, 4, 255], '0.17': [6], '0.18': [2, 13, 14, 15, 20, 255], '0.19': [2, 7, 8, 21, 27, 29, 30, 31, 34, 255], '0.20': [5], '0.21': [5, 6], '0.22': [8], '0.23': [7], '0.24': [1, 2, 10, 14, 15, 23, 255], '0.25': [11, 12, 13, 14, 15, 16, 18, 19, 25, 26], '0.26': [1, 2, 3, 4, 15, 16, 18, 25, 26, 27, 33, 42, 45, 46, 47, 255, 32772, 32773], '0.27': [1, 6, 12], '0.28': [6, 7, 12], '0.29': [9, 10, 11, 18, 19, 20, 21, 26, 28], '0.30': [10, 11, 12, 15, 16, 22, 23, 24], '0.31': [4, 5, 7, 8, 11, 12, 14, 15, 19, 20, 21, 22, 25, 26, 255], '0.32': [3, 14, 15, 16], '0.33': [12, 19, 20, 255, 32772, 32773], '0.34': [16, 17, 18, 19, 20, 21, 22, 23, 24, 25, 32, 35, 36, 41, 42, 43, 44, 45, 255, 32783], '0.35': [16, 21, 22, 28, 29, 30, 31, 32, 33, 36, 37, 38, 39, 40, 41, 44, 255, 32772, 32773, 32783], '0.36': [12, 13, 14, 15, 16, 21, 22, 28, 29, 30], '0.38': [18, 19, 20, 21, 32, 33, 40, 43], '0.39': [6, 7, 8], '0.40': [10], '0.41': [5], '0.42': [3, 4, 11, 12], '0.43': [3, 4, 5, 255], '0.47': [3, 10], '0.48': [4, 5, 10], '0.49': [10, 11], '0.57': [1, 2, 3, 4, 5, 6, 7, 8], '0.58': [1, 2], '0.59': [1, 2], '0.60': [1, 2], '0.61': [1, 2], '0.62': [1], '0.63': [1, 2], '0.64': [1, 2], '1.0': [1, 4, 7, 255, 32772, 32773], '1.1': [1, 255, 32776], '1.2': [1, 4, 7, 255, 32772, 32773], '1.3': [1, 255, 32776], '1.4': [1, 2, 3, 4, 5, 6, 255], '2.2': [32779], '2.3': [1, 3, 255, 32775], '3.1': [32779], '3.2': [1, 3, 255, 32775], '3.4': [4, 5, 7, 8, 255], '4.5': [32779], '4.6': [1, 3, 255, 32775], '5.1': [1, 255], '5.2': [1, 255], '5.3': [1, 2, 3], '5.4': [4, 32779], '5.5': [1, 3, 255, 32775], '5.7': [1], '6.0': [1, 255], '6.1': [1, 255], '6.2': [1, 2, 3, 255], '6.4': [32779], '6.5': [1, 3, 255, 32775], '6.9': [1, 2, 3, 10, 16, 255], '7.0': [32779], '7.1': [1, 3, 255, 32775], '8.1': [1, 10, 11, 255], '8.4': [32779], '8.5': [1, 3, 255, 32775], '9.0': [1], '9.2': [1, 255], '9.3': [1, 255], '9.4': [2, 3], '9.6': [4], '9.7': [13, 255], '9.8': [1, 2, 3, 4, 7, 255], '9.9': [1, 4, 6, 7, 8, 255, 32772], '9.11': [32779], '9.12': [1, 3, 255, 32775], '10.3': [6, 7, 8, 10, 11, 12, 13, 14], '10.4': [1], '10.5': [32779], '10.6': [1, 3, 255, 32775], '11.0': [2], '11.1': [5], '11.2': [1, 2, 3, 255], '11.4': [6], '11.5': [32779], '11.6': [1, 3, 255, 32775], '11.9': [6], '12.2': [32779], '12.3': [1, 3, 255, 32775], '12.6': [3], '12.7': [2, 3], '13.0': [1, 255], '13.2': [2, 8, 255], '13.3': [1, 255], '13.4': [1, 2, 3, 4, 9, 10, 11, 16, 17, 20, 21, 22, 24, 237, 238, 239, 240, 255, 32776], '13.5': [4, 5, 6, 7, 8, 9, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20, 21, 22, 23, 24, 25, 26, 27, 28, 29, 30, 31], '13.6': [4, 5, 32779], '13.7': [1, 3, 255, 32775], '13.9': [1, 2, 3, 4, 5, 6, 7, 8, 255], '13.10': [1, 4, 5, 255, 32772], '13.11': [1], '13.14': [2, 6], '13.16': [2], '13.20': [7], '13.22': [1], '14.2': [3], '14.3': [32779], '14.4': [1, 3, 255, 32775], '14.7': [1, 2], '14.9': [1, 2, 3, 4, 5, 9, 11], '14.10': [1, 2, 3, 4, 5, 6, 7, 8, 9, 255], '14.11': [3, 4, 5, 6, 7], '15.0': [255], '15.2': [32779], '15.3': [1, 3, 255, 32775], '15.13': [1, 255], '15.14': [255], '16.0': [255], '16.1': [255], '16.2': [255], '16.3': [255], '16.4': [1, 2, 3, 255], '16.10': [3, 4, 255, 32779], '16.11': [1, 255], '16.12': [4, 32779], '16.13': [1, 3, 255, 32775], '16.14': [1, 3, 255, 32775], '17.0': [1, 2], '17.1': [1], '18.0': [32776], '19.0': [1, 255], '19.1': [1, 255], '20.1': [1, 255], '20.2': [2], '22.0': [1], '23.0': [255], '24.0': [1, 2, 3, 4, 5, 6, 7, 8, 9, 255], '24.3': [1], '24.4': [1, 2, 3, 4, 5, 6, 7, 8, 10, 11, 255], '24.6': [1, 32783], '24.7': [2], '24.8': [1, 255], '24.9': [1, 2, 3, 4, 5, 6, 7, 8, 9, 10], '24.10': [1, 2, 255], '24.11': [1, 2, 3, 4, 5, 6, 7, 12, 255], '24.12': [1, 2, 3, 22, 29, 255], '24.13': [3, 5], '24.14': [1, 8], '24.16': [2, 255], '24.17': [3], '24.18': [2], '24.19': [2], '24.20': [2], '24.21': [1, 2], '24.22': [2, 3, 4, 5, 6, 7, 8, 9, 255], '24.23': [4], '24.24': [3, 5, 6, 7, 8, 32783], '24.25': [3, 32776, 32777], '24.27': [1], '24.28': [3], '24.29': [6, 7], '24.32': [4, 5], '24.36': [1, 6, 7, 255, 32772, 32773, 32774, 32775], '24.42': [1], '24.43': [4, 5, 6, 255], '24.44': [8, 9, 10, 11, 12, 17, 18, 19], '24.45': [5], '24.46': [1], '24.47': [1], '24.48': [1], '24.52': [255], '24.53': [1, 2, 3, 4, 5, 6, 7, 8, 32783], '24.54': [1], '24.56': [2], '24.58': [2], '24.59': [2], '24.61': [1], '24.62': [3], '24.63': [2], '24.66': [1, 2, 3, 4], '24.67': [1, 32783], '24.68': [1, 32783], '24.73': [1], '24.78': [1, 255], '24.80': [255], '24.82': [255], '24.83': [1, 2, 3], '24.85': [1, 2, 127, 255, 32783], '24.86': [2], '24.88': [3, 6], '24.89': [3], '24.90': [2], '24.91': [1, 2, 3, 4, 5, 6, 7, 8, 255], '24.92': [1], '24.95': [255], '24.96': [1, 2, 255], '24.97': [1, 2, 3], '24.98': [1], '24.99': [1], '24.100': [1], '24.103': [1, 255, 32783], '24.105': [1, 255, 32783], '24.107': [1], '25.0': [255], '25.1': [255], '25.2': [255], '25.3': [255], '25.4': [255], '25.5': [255], '25.6': [255], '25.7': [255], '25.8': [255], '25.9': [255], '25.10': [255], '25.11': [255], '25.12': [255], '25.13': [255], '25.14': [255], '25.15': [255], '25.16': [255], '25.17': [255], '25.18': [255], '25.19': [255], '25.20': [255], '25.21': [255], '25.22': [255], '25.23': [255], '25.28': [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16387, 32779], '25.29': [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16387, 32779], '25.30': [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16387, 32779], '25.31': [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16387, 32779], '25.32': [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16387, 32779], '25.33': [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16387, 32779], '25.34': [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16387, 32779], '25.35': [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16387, 32779], '25.36': [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16387, 32779], '25.37': [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16387, 32779], '25.38': [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16387, 32779], '25.39': [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16387, 32779], '25.41': [1, 5, 255], '25.44': [5, 6, 7], '25.45': [5, 6, 7], '25.46': [5, 6, 7], '25.47': [5, 6, 7], '25.48': [5, 6, 7], '25.49': [5, 6, 7], '25.50': [5, 6, 7], '25.51': [5, 6, 7], '25.52': [5, 6, 7], '25.53': [5, 6, 7], '25.54': [5, 6, 7], '25.55': [5, 6, 7], '25.56': [5, 6, 7], '25.57': [5, 6, 7], '25.58': [5, 6, 7], '25.59': [5, 6, 7], '25.60': [2, 3, 4, 5, 6, 7, 8, 9], '26.0': [2], '26.1': [3, 4, 5, 6, 7, 8, 9], '26.2': [2], '26.3': [1, 255], '26.4': [3, 9, 10, 12, 14, 18, 23, 25, 255, 32772], '26.5': [1, 6, 7, 8, 9, 255, 32783], '26.6': [1, 255], '26.7': [1, 255], '26.8': [1, 2, 3, 255], '26.9': [1, 255, 32772], '26.10': [2, 127, 32783], '26.12': [3, 5, 6, 7, 8, 9], '26.13': [4], '26.14': [14, 32783], '26.15': [1, 2, 3, 4, 5, 6, 7, 8, 9, 255], '26.16': [1, 2, 3, 4], '26.17': [1, 2, 3, 4, 5, 6], '26.18': [1, 6, 255], '26.19': [1, 255], '26.20': [1, 255], '26.21': [1, 2, 6, 9, 13, 15, 255], '26.22': [1, 6, 255, 32783], '26.23': [1, 255], '26.24': [1, 2, 3, 4, 5, 255], '26.25': [1, 2, 255], '26.27': [1, 2, 127, 255], '26.28': [1, 255], '26.29': [1, 255], '26.30': [1, 2, 3, 4, 5, 7, 8, 9, 255], '26.31': [1, 6, 255, 32783], '26.32': [1, 255], '26.33': [1, 2, 3, 4, 5, 6, 7, 8, 255], '26.34': [1, 255], '26.35': [1, 255], '26.36': [2, 255], '26.37': [1, 2, 127, 255], '26.38': [1], '26.39': [255], '26.44': [1, 2, 3, 4], '26.46': [1], '26.50': [1, 2, 4, 255], '26.53': [32779], '26.54': [1, 3, 255, 32775], '26.55': [2], '26.56': [1, 255, 32772], '26.57': [1, 32783], '26.58': [1, 2], '26.59': [1, 255, 32772], '26.60': [255, 32779], '26.67': [1, 255, 32772], '26.75': [1, 127, 32783], '26.87': [1], '26.88': [1, 255], '29.0': [1, 255], '29.1': [1, 255], '29.3': [4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15], '29.4': [4, 5], '29.5': [4, 5, 6, 7], '29.6': [4], '29.7': [1, 2, 3, 4, 5], '29.8': [4], '29.9': [4], '29.10': [4], '29.11': [255], '29.12': [255], '32.0': [5, 6], '32.1': [1, 2, 3, 5, 7, 8, 9, 255]}
- step trigger gates: {'0.26': [[11, 63, 3, 734], [12, 63, 3, 734], [13, 63, 3, 734], [12, 44, 3, 734], [13, 43, 3, 734], [14, 42, 3, 734], [16, 40, 3, 734], [14, 63, 3, 734], [17, 39, 3, 734], [18, 38, 3, 734]]}
- region_rules: 8
- json: indented
- evidence: obstacle script 0x0832DFC9 = strength: used by 59 object events; walked, it checks badge flag 0x86A (badge 4, mechanics.badge_flags) and Strength by checkitem (HM item 685), sets a field-effect argument
- evidence: obstacle script 0x0832DD7D = rock_smash: used by 44 object events; walked, it checks badge flag 0x869 (badge 3, mechanics.badge_flags) and Rock Smash by checkitem (HM item 687), sets a field-effect argument
- evidence: obstacle script 0x0832DC72 = cut: used by 34 object events; walked, it checks badge flag 0x867 (badge 1, mechanics.badge_flags) and Cut by checkitem (HM item 682), sets a field-effect argument
- evidence: field moves (profile mechanics.field_moves): rule hm_in_bag; badges Cut 1, Flash 2, Rock Smash 3, Strength 4, Surf 5, Fly 6, Dive 7, Waterfall 8
- evidence: field move Cut: obstacle script 0x0832DC72 checkflag 0x867 = badge 1 (mechanics.badge_flags)
- evidence: field move Flash: base reference, not read from this ROM
- evidence: field move Rock Smash: obstacle script 0x0832DD7D checkflag 0x869 = badge 3 (mechanics.badge_flags)
- evidence: field move Strength: obstacle script 0x0832DFC9 checkflag 0x86A = badge 4 (mechanics.badge_flags)
- evidence: field move Surf: base reference, not read from this ROM
- evidence: field move Fly: base reference, not read from this ROM
- evidence: field move Dive: base reference, not read from this ROM
- evidence: field move Waterfall: base reference, not read from this ROM
- evidence: field move rule: hm_in_bag: every obstacle script (3) makes the check checkitem; taken for every field move (the Surf, Waterfall and Dive checks in game code are not read)
- evidence: field move unlearned_hm_use: user ruling D-328/D-340: a party member that can learn the HM's move uses it unlearned with the HM in the bag; not yet confirmed by `nuz discover <rom> --only hm_unlearned`
- evidence: gates: surf = land/water adjacency by tile behaviour; waterfall = waterfall-behaviour tiles; ledge = jump tiles (one-way); flag_clear:<n> = non-obstacle object with flagId n on a tile that splits a region; item_ball:<n> = an item ball with flagId n (picked up, it is gone); item:<id> = step triggers whose script pushes the player back unless the bag holds item id (triggers.py); an object with no flagId whose movement type never moves (navigator.STILL_TYPES) is solid unless a script of its map moves or removes it (applymovement / setobjectxy / setobjectxyperm / removeobject, notes 'objects moved by scripts')

### level_caps
- addr: 0x08690D08
- width: 4
- evidence: 8 consecutive (u32 flag, level) pairs starting at the badge flags the badge events set (2151..2158)
- entries: 9

### story
- areas: 99
- segments: 13
- bosses: 85

### places
- pokemon centers: 18
- center PCs: 18
- marts: 42
- signs with text: 309
- centers in: ['Battle Frontier 26.53', 'Dewford Town 3.1', 'Ever Grande City 16.10', 'Ever Grande City 16.12', 'Fallarbor Town 5.4', 'Fortree City 12.2', 'Lavaridge Town 4.5', 'Lilycove City 13.6', 'Mauville City 10.5', 'Mossdeep City 14.3', 'Oldale Town 2.2', 'Pacifidlog Town 7.0', 'Petalburg City 8.4', 'Rustboro City 11.5', 'Slateport City 9.11', 'Sootopolis City 15.2', 'Trainer Hill 26.60', 'Verdanturf Town 6.4']
- nurse call: 0x0830DC85
- maps skipped (unreadable header): []
- marts on an outdoor map (stalls, `outdoor`): 6
- evidence: nurse scripts: 18 object scripts call 0x0830DC85 at their start (18 object events); that script starts field effect 25 and awaits it, then calls special 0 (heal) and counts game stat 15
- evidence: PCs: map tiles whose metatile behaviour is MB_PC (0x83) on the Center maps
- evidence: marts: objects whose script reaches pokemart (script_events shop); `outdoor`: on a map with connections; `when`: the flag / variable / item checks every path to its pokemart passes (a shop open only after a story step)

### reach
- areas: 99
- on reach (free pass or earlier story path): 41
- on level basis (no path): 8
- on reach+levels (story edges only): 45
- event-only: 0
- ticket-gated (script warp whose script checks a ticket given somewhere reachable): 5
- first segment changed: 33
- nodes reached: 339
- of: 7448
- moves usable from segment: Cut 1, Dive None, Flash 5, Fly 6, Mach Bike 5, Rock Smash 5, Strength 4, Surf 5, Waterfall None, flag:1 0, flag:147 0, flag:149 None, flag:158 None, flag:189 5, flag:2 5, flag:2145 0, flag:2175 None, flag:260 None, flag:291 None, flag:307 None, flag:308 None, flag:309 None, flag:338 None, flag:464 None, flag:635 None, flag:636 None, flag:637 None, flag:638 None, flag:93 None, item:734 None, the Acro Bike None
- evidence: start = node 0.16:0 (largest land region, 233 tiles) on map 0.16, the first map of area route-101, the first in the level-based order
- evidence: two passes: free (script_warp and flag_clear edges closed, but a script warp checking only flags that scripts on reachable maps set opens then) and story (open); an area reachable only through story edges gets max(story segment, level estimate) (basis reach+levels); the earlier candidate wins
- evidence: gates: a move is open from the segment where its badge is owned and its HM item is obtainable on a map reachable by then; ledge, water-to-land and flag_clear edges are open (story flags are not simulated: a flag_clear edge may be a harmless NPC or a story blocker)
- evidence: HM badges from profile mechanics.field_moves: Cut 1 (obstacle script 0x0832DC72 checkflag 0x867 = badge 1 (mechanics.badge_flags)); Flash 2 (base reference, not read from this ROM); Rock Smash 3 (obstacle script 0x0832DD7D checkflag 0x869 = badge 3 (mechanics.badge_flags)); Strength 4 (obstacle script 0x0832DFC9 checkflag 0x86A = badge 4 (mechanics.badge_flags)); Surf 5 (base reference, not read from this ROM); Fly 6 (base reference, not read from this ROM); Dive 7 (base reference, not read from this ROM); Waterfall 8 (base reference, not read from this ROM)

### Reach vs levels conflicts
- count: 137
- areas: 44
- methods: 93
- evidence: dewford-town: level 0, reach 5 (no path without Surf among the ways no story event holds closed)
- evidence: granite-cave: level 0, reach 5 (no path without Surf among the ways no story event holds closed)
- evidence: pacifidlog-town: level 0, reach 5 (a story script offered by a hidden object or run behind a game variable (when it runs is not read) may reach it at segment 0)
- evidence: slateport-city: level 0, reach 5 (no path without Surf among the ways no story event holds closed)
- evidence: mauville-city: level 1, reach 5 (no path without Surf among the ways no story event holds closed)
- evidence: fiery-path: level 1, reach 5 (no path without Strength, Surf among the ways no story event holds closed)
- evidence: route-117: level 1, reach 5 (no path without Surf among the ways no story event holds closed)
- evidence: route-112: level 1, reach 5 (no path without Surf among the ways no story event holds closed)
- evidence: route-113: level 2, reach 5 (no path without Surf among the ways no story event holds closed)
- evidence: route-114: level 2, reach 5 (no path without Surf among the ways no story event holds closed)
- evidence: jagged-pass: level 2, reach 5 (a story script offered by a hidden object or run behind a game variable (when it runs is not read) may reach it at segment 3)
- evidence: lavaridge-town: level 2, reach 5 (a story script offered by a hidden object or run behind a game variable (when it runs is not read) may reach it at segment 3)
- evidence: mirage-tower: level 2, reach 5 (a story script offered by a hidden object or run behind a game variable (when it runs is not read) may reach it at segment 3)
- evidence: mt-chimney: level 3, reach 5 (a story script offered by a hidden object or run behind a game variable (when it runs is not read) may reach it at segment 3)
- evidence: route-105: level 3, reach 5 (no path without Surf among the ways no story event holds closed)
- evidence: route-108: level 3, reach 5 (no path without Surf among the ways no story event holds closed)
- evidence: abandoned-ship: level 3, reach 5 (no path without Surf among the ways no story event holds closed)
- evidence: new-mauville: level 3, reach 5 (no path without Surf among the ways no story event holds closed)
- evidence: route-106: level 3, reach 5 (no path without Surf among the ways no story event holds closed)
- evidence: route-107: level 3, reach 5 (no path without Surf among the ways no story event holds closed)
- evidence: route-109: level 3, reach 5 (no path without Surf among the ways no story event holds closed)
- evidence: route-119: level 3, reach 5 (no path without Surf among the ways no story event holds closed)
- evidence: magma-hideout: level 3, reach 5 (a story script offered by a hidden object or run behind a game variable (when it runs is not read) may reach it at segment 3)
- evidence: altering-cave: level 3, reach 5 (no path without Surf among the ways no story event holds closed)
- evidence: route-121: level 5, reach 5 (a story script offered by a hidden object or run behind a game variable (when it runs is not read) may reach it at segment 0)
- evidence: lilycove-city: level 6, reach 6 (a story script offered by a hidden object or run behind a game variable (when it runs is not read) may reach it at segment 0)
- evidence: route-111: level 6, reach 5 (a story script offered by a hidden object or run behind a game variable (when it runs is not read) may reach it at segment 0)
- evidence: route-118: level 6, reach 5 (a story script offered by a hidden object or run behind a game variable (when it runs is not read) may reach it at segment 0)
- evidence: route-120: level 6, reach 6 (a story script offered by a hidden object or run behind a game variable (when it runs is not read) may reach it at segment 0)
- evidence: safari-zone: level 6, reach 6 (a story script offered by a hidden object or run behind a game variable (when it runs is not read) may reach it at segment 0)
- evidence: mapsec-87: level 7, reach 7 (a story script offered by a hidden object or run behind a game variable (when it runs is not read) may reach it at segment 0)
- evidence: desert-underpass: level 7, reach 5 (a story script offered by a hidden object or run behind a game variable (when it runs is not read) may reach it at segment 3)
- evidence: route-110: level 7, reach 5 (a story script offered by a hidden object or run behind a game variable (when it runs is not read) may reach it at segment 0)
- evidence: meteor-falls: level 12, reach 5 (a story script offered by a hidden object or run behind a game variable (when it runs is not read) may reach it at segment 3)
- evidence: fallarbor-town: level 12, reach 5 (a story script offered by a hidden object or run behind a game variable (when it runs is not read) may reach it at segment 3)
- evidence: verdanturf-town: level 12, reach 5 (a story script offered by a hidden object or run behind a game variable (when it runs is not read) may reach it at segment 0)
- evidence: battle-frontier: level 12, reach 5 (a story script offered by a hidden object or run behind a game variable (when it runs is not read) may reach it at segment 0)
- evidence: southern-island: level 12, reach 5 (a story script offered by a hidden object or run behind a game variable (when it runs is not read) may reach it at segment 0)
- evidence: island-cave: level 12, reach 5 (a story script offered by a hidden object or run behind a game variable (when it runs is not read) may reach it at segment 0)
- evidence: desert-ruins: level 12, reach 12 (a story script offered by a hidden object or run behind a game variable (when it runs is not read) may reach it at segment 3)
- evidence: ancient-tomb: level 12, reach 12 (a story script offered by a hidden object or run behind a game variable (when it runs is not read) may reach it at segment 0)
- evidence: birth-island: level 12, reach 5 (a story script offered by a hidden object or run behind a game variable (when it runs is not read) may reach it at segment 0)
- evidence: faraway-island: level 12, reach 5 (a story script offered by a hidden object or run behind a game variable (when it runs is not read) may reach it at segment 0)
- evidence: navel-rock: level 12, reach 5 (a story script offered by a hidden object or run behind a game variable (when it runs is not read) may reach it at segment 0)
- evidence: route-103 old_rod: level 0, reach 5 (a story script offered by a hidden object or run behind a game variable (when it runs is not read) may reach it at segment 0)
- evidence: route-103 good_rod: level 6, reach 5 (a story script offered by a hidden object or run behind a game variable (when it runs is not read) may reach it at segment 0)
- evidence: route-102 old_rod: level 0, reach 5 (a story script offered by a hidden object or run behind a game variable (when it runs is not read) may reach it at segment 0)
- evidence: route-102 good_rod: level 6, reach 5 (a story script offered by a hidden object or run behind a game variable (when it runs is not read) may reach it at segment 0)
- evidence: route-104 water: level 5, reach 5 (a story script offered by a hidden object or run behind a game variable (when it runs is not read) may reach it at segment 0)
- evidence: route-104 old_rod: level 0, reach 5 (a story script offered by a hidden object or run behind a game variable (when it runs is not read) may reach it at segment 0)
- evidence: route-104 good_rod: level 6, reach 5 (a story script offered by a hidden object or run behind a game variable (when it runs is not read) may reach it at segment 0)
- evidence: dewford-town land: level 0, reach 5 (no path without Surf among the ways no story event holds closed)
- evidence: dewford-town water: level 5, reach 5 (a story script offered by a hidden object or run behind a game variable (when it runs is not read) may reach it at segment 0)
- evidence: dewford-town old_rod: level 0, reach 5 (no path without Surf among the ways no story event holds closed)
- evidence: dewford-town good_rod: level 6, reach 5 (a story script offered by a hidden object or run behind a game variable (when it runs is not read) may reach it at segment 0)
- evidence: granite-cave land: level 0, reach 5 (no path without Surf among the ways no story event holds closed)
- evidence: granite-cave rock_smash: level 3, reach 5 (no path without Rock Smash, Surf among the ways no story event holds closed)
- evidence: pacifidlog-town land: level 0, reach 5 (a story script offered by a hidden object or run behind a game variable (when it runs is not read) may reach it at segment 0)
- evidence: pacifidlog-town old_rod: level 0, reach 5 (a story script offered by a hidden object or run behind a game variable (when it runs is not read) may reach it at segment 0)
- evidence: pacifidlog-town good_rod: level 6, reach 6 (a story script offered by a hidden object or run behind a game variable (when it runs is not read) may reach it at segment 0)
- evidence: slateport-city water: level 5, reach 5 (a story script offered by a hidden object or run behind a game variable (when it runs is not read) may reach it at segment 0)
- evidence: slateport-city old_rod: level 0, reach 5 (no path without Surf among the ways no story event holds closed)
- evidence: slateport-city good_rod: level 6, reach 5 (a story script offered by a hidden object or run behind a game variable (when it runs is not read) may reach it at segment 0)
- evidence: fiery-path land: level 1, reach 5 (no path without Strength, Surf among the ways no story event holds closed)
- evidence: route-117 land: level 1, reach 5 (no path without Surf among the ways no story event holds closed)
- evidence: route-117 hidden: level 1, reach 5 (no path without Surf among the ways no story event holds closed)
- evidence: route-117 old_rod: level 1, reach 5 (no path without Surf among the ways no story event holds closed)
- evidence: route-117 good_rod: level 6, reach 5 (a story script offered by a hidden object or run behind a game variable (when it runs is not read) may reach it at segment 0)
- evidence: route-112 land: level 1, reach 5 (no path without Surf among the ways no story event holds closed)
- evidence: route-112 hidden: level 1, reach 5 (no path without Surf among the ways no story event holds closed)
- evidence: route-113 land: level 2, reach 5 (no path without Surf among the ways no story event holds closed)
- evidence: route-113 hidden: level 2, reach 5 (no path without Surf among the ways no story event holds closed)
- evidence: route-114 land: level 2, reach 5 (no path without Surf among the ways no story event holds closed)
- evidence: route-114 rock_smash: level 3, reach 5 (no path without Rock Smash, Surf among the ways no story event holds closed)
- evidence: route-114 hidden: level 2, reach 5 (no path without Surf among the ways no story event holds closed)
- evidence: route-114 old_rod: level 2, reach 5 (no path without Surf among the ways no story event holds closed)
- evidence: route-114 good_rod: level 6, reach 5 (a story script offered by a hidden object or run behind a game variable (when it runs is not read) may reach it at segment 3)
- evidence: jagged-pass land: level 2, reach 5 (a story script offered by a hidden object or run behind a game variable (when it runs is not read) may reach it at segment 3)
- evidence: mirage-tower land: level 2, reach 5 (a story script offered by a hidden object or run behind a game variable (when it runs is not read) may reach it at segment 3)
- evidence: route-105 water: level 5, reach 5 (a story script offered by a hidden object or run behind a game variable (when it runs is not read) may reach it at segment 0)
- evidence: route-105 old_rod: level 3, reach 5 (no path without Surf among the ways no story event holds closed)
- evidence: route-105 good_rod: level 6, reach 5 (a story script offered by a hidden object or run behind a game variable (when it runs is not read) may reach it at segment 0)
- evidence: route-108 water: level 5, reach 5 (a story script offered by a hidden object or run behind a game variable (when it runs is not read) may reach it at segment 0)
- evidence: route-108 old_rod: level 3, reach 5 (no path without Surf among the ways no story event holds closed)
- evidence: route-108 good_rod: level 6, reach 5 (a story script offered by a hidden object or run behind a game variable (when it runs is not read) may reach it at segment 0)
- evidence: abandoned-ship old_rod: level 3, reach 5 (no path without Surf among the ways no story event holds closed)
- evidence: abandoned-ship good_rod: level 6, reach 5 (a story script offered by a hidden object or run behind a game variable (when it runs is not read) may reach it at segment 0)
- evidence: new-mauville land: level 3, reach 5 (no path without Surf among the ways no story event holds closed)
- evidence: route-106 land: level 3, reach 5 (no path without Surf among the ways no story event holds closed)
- evidence: route-106 water: level 5, reach 5 (a story script offered by a hidden object or run behind a game variable (when it runs is not read) may reach it at segment 0)
- evidence: route-106 old_rod: level 3, reach 5 (no path without Surf among the ways no story event holds closed)
- evidence: route-106 good_rod: level 6, reach 5 (a story script offered by a hidden object or run behind a game variable (when it runs is not read) may reach it at segment 0)
- evidence: route-107 water: level 5, reach 5 (a story script offered by a hidden object or run behind a game variable (when it runs is not read) may reach it at segment 0)
- evidence: route-107 old_rod: level 3, reach 5 (no path without Surf among the ways no story event holds closed)
- evidence: route-107 good_rod: level 6, reach 5 (a story script offered by a hidden object or run behind a game variable (when it runs is not read) may reach it at segment 0)
- evidence: route-109 water: level 5, reach 5 (a story script offered by a hidden object or run behind a game variable (when it runs is not read) may reach it at segment 0)
- evidence: route-109 old_rod: level 3, reach 5 (no path without Surf among the ways no story event holds closed)
- evidence: route-109 good_rod: level 6, reach 5 (a story script offered by a hidden object or run behind a game variable (when it runs is not read) may reach it at segment 0)
- evidence: route-115 old_rod: level 3, reach 5 (a story script offered by a hidden object or run behind a game variable (when it runs is not read) may reach it at segment 0)
- evidence: route-115 good_rod: level 6, reach 5 (a story script offered by a hidden object or run behind a game variable (when it runs is not read) may reach it at segment 0)
- evidence: route-119 land: level 3, reach 5 (no path without Surf among the ways no story event holds closed)
- evidence: route-119 hidden: level 3, reach 5 (no path without Surf among the ways no story event holds closed)
- evidence: route-119 old_rod: level 3, reach 5 (no path without Surf among the ways no story event holds closed)
- evidence: magma-hideout land: level 3, reach 5 (a story script offered by a hidden object or run behind a game variable (when it runs is not read) may reach it at segment 3)
- evidence: altering-cave land: level 3, reach 5 (no path without Surf among the ways no story event holds closed)
- evidence: petalburg-city old_rod: level 4, reach 5 (a story script offered by a hidden object or run behind a game variable (when it runs is not read) may reach it at segment 0)
- evidence: petalburg-city good_rod: level 6, reach 5 (a story script offered by a hidden object or run behind a game variable (when it runs is not read) may reach it at segment 0)
- evidence: route-121 land: level 5, reach 5 (a story script offered by a hidden object or run behind a game variable (when it runs is not read) may reach it at segment 0)
- evidence: route-121 hidden: level 5, reach 5 (a story script offered by a hidden object or run behind a game variable (when it runs is not read) may reach it at segment 0)
- evidence: route-121 old_rod: level 5, reach 5 (a story script offered by a hidden object or run behind a game variable (when it runs is not read) may reach it at segment 0)
- evidence: route-121 good_rod: level 6, reach 6 (a story script offered by a hidden object or run behind a game variable (when it runs is not read) may reach it at segment 0)
- evidence: lilycove-city old_rod: level 6, reach 6 (a story script offered by a hidden object or run behind a game variable (when it runs is not read) may reach it at segment 0)
- evidence: lilycove-city good_rod: level 6, reach 6 (a story script offered by a hidden object or run behind a game variable (when it runs is not read) may reach it at segment 0)
- evidence: route-111 land: level 6, reach 5 (a story script offered by a hidden object or run behind a game variable (when it runs is not read) may reach it at segment 0)
- evidence: route-111 rock_smash: level 6, reach 5 (a story script offered by a hidden object or run behind a game variable (when it runs is not read) may reach it at segment 3)
- evidence: route-111 old_rod: level 6, reach 5 (a story script offered by a hidden object or run behind a game variable (when it runs is not read) may reach it at segment 0)
- evidence: route-111 good_rod: level 6, reach 5 (a story script offered by a hidden object or run behind a game variable (when it runs is not read) may reach it at segment 0)
- evidence: route-118 land: level 6, reach 5 (a story script offered by a hidden object or run behind a game variable (when it runs is not read) may reach it at segment 0)
- evidence: route-118 hidden: level 6, reach 5 (a story script offered by a hidden object or run behind a game variable (when it runs is not read) may reach it at segment 0)
- evidence: route-118 old_rod: level 6, reach 5 (a story script offered by a hidden object or run behind a game variable (when it runs is not read) may reach it at segment 0)
- evidence: route-118 good_rod: level 6, reach 5 (a story script offered by a hidden object or run behind a game variable (when it runs is not read) may reach it at segment 0)
- evidence: route-120 land: level 6, reach 6 (a story script offered by a hidden object or run behind a game variable (when it runs is not read) may reach it at segment 0)
- evidence: route-120 hidden: level 6, reach 6 (a story script offered by a hidden object or run behind a game variable (when it runs is not read) may reach it at segment 0)
- evidence: route-120 old_rod: level 6, reach 6 (a story script offered by a hidden object or run behind a game variable (when it runs is not read) may reach it at segment 0)
- evidence: route-120 good_rod: level 6, reach 6 (a story script offered by a hidden object or run behind a game variable (when it runs is not read) may reach it at segment 0)
- evidence: safari-zone land: level 6, reach 6 (a story script offered by a hidden object or run behind a game variable (when it runs is not read) may reach it at segment 0)
- evidence: safari-zone old_rod: level 6, reach 6 (a story script offered by a hidden object or run behind a game variable (when it runs is not read) may reach it at segment 0)
- evidence: safari-zone good_rod: level 6, reach 6 (a story script offered by a hidden object or run behind a game variable (when it runs is not read) may reach it at segment 0)
- evidence: safari-zone rock_smash: level 6, reach 6 (a story script offered by a hidden object or run behind a game variable (when it runs is not read) may reach it at segment 3)
- evidence: desert-underpass land: level 7, reach 5 (a story script offered by a hidden object or run behind a game variable (when it runs is not read) may reach it at segment 3)
- evidence: route-110 land: level 7, reach 5 (a story script offered by a hidden object or run behind a game variable (when it runs is not read) may reach it at segment 0)
- evidence: route-110 hidden: level 7, reach 5 (a story script offered by a hidden object or run behind a game variable (when it runs is not read) may reach it at segment 0)
- evidence: route-110 old_rod: level 7, reach 5 (a story script offered by a hidden object or run behind a game variable (when it runs is not read) may reach it at segment 0)
- evidence: route-110 good_rod: level 7, reach 5 (a story script offered by a hidden object or run behind a game variable (when it runs is not read) may reach it at segment 0)
- evidence: meteor-falls land: level 12, reach 5 (a story script offered by a hidden object or run behind a game variable (when it runs is not read) may reach it at segment 3)
- evidence: meteor-falls old_rod: level 12, reach 5 (a story script offered by a hidden object or run behind a game variable (when it runs is not read) may reach it at segment 3)
- evidence: meteor-falls good_rod: level 12, reach 5 (a story script offered by a hidden object or run behind a game variable (when it runs is not read) may reach it at segment 3)

### flag_setters
- flags with a setter: 894
- flags with a clearer: 225
- hide flags: 528
- hide flags with no setter found: 46
- evidence: object, coord, bg and map scripts walked (std scripts followed); setflag <f>, and removeobject / removeobject_map of an object whose template has hide flag <f>; the last-talked variable is the calling object in its own script; needs = checkflag / checkitem whose branch to the command needs it set (sScriptConditionTable). A flag set inside a special or native is not seen: its flag shows no setter

### fly
- destinations: 16
- evidence: sMapHealLocations at 0x08955848: 50 u8[3] {group, num, heal location} entries, entry i's map has mapsec i (maps.json); the 16 with a heal location are the towns
- evidence: visited flags 0x86f..0x87e: flag 0x86f + i is set only on town i's map (flag_setters.json, map script or coord event)
- evidence: square/size: gRegionMapEntries at 0x08954EDC {x, y, width, height}, from the Fly map grid's top-left square (expansion 1.9.3 region_map.c GetMapSecIdAt)

### triggers
- coord events: 373
- kind push_back: 34
- kind map_change: 24
- kind unknown_effect: 76
- kind unknown: 0
- kind scene: 118
- kind ambient: 121
- item-gated push-backs: 10
- evidence: coord events read x@0 y@2 elevation@4 var@6 value@8 script@12; each path of the script walked (std scripts and calls followed, values the script setvars itself followed); push_back = applymovement of object 0xFF on a path that leaves the trigger's var at its value; specials and natives are kept by number, their effect is not guessed

### battle_text
- addr: 0x084C9A44
- start: 12
- count: 701
- strings: 51
- other: 42
- evidence: the only run of >= 500 string-or-NULL words read as `sub #12; lsl #2; ldr [table]` (at 0x08086FA0, 0x08088138)

## Undecoded

- script opcode @ 0x082a2e21: opcode 0xfe: 1 places; first on map 9.3
- script native @ 0x0830e459: callnative 0x0810f20d: 25 places; first on map 1.0 (inline data, if any, is not decoded)
- script native @ 0x082dab17: callnative 0x0810f3b9: 9 places; first on map 26.5 (inline data, if any, is not decoded)
- script native @ 0x0832de0a: callnative 0x0811591d: 1 places; first on map 0.9 (inline data, if any, is not decoded)
- script native @ 0x0832dcb4: callnative 0x081159e1: 2 places; first on map 0.9 (inline data, if any, is not decoded)
- script native @ 0x0828c60d: callnative 0x0811e13d: 1 places; first on map 0.32 (inline data, if any, is not decoded)
- script native @ 0x082bf53e: callnative 0x0818b665: 1 places; first on map 10.3 (inline data, if any, is not decoded)
- script native @ 0x082bf583: callnative 0x0818b69d: 1 places; first on map 10.3 (inline data, if any, is not decoded)
- script native @ 0x082bf5c8: callnative 0x0818b6d5: 1 places; first on map 10.3 (inline data, if any, is not decoded)
- script native @ 0x082bf60d: callnative 0x0818b70d: 1 places; first on map 10.3 (inline data, if any, is not decoded)
- script native @ 0x082b55e8: callnative 0x081ef30d: 1 places; first on map 13.4 (inline data, if any, is not decoded)
- script value @ 0x082765c3: map 0.3: createmon species/level from unresolved var 0x800d: more than 40 possible values
- script value @ 0x082808cb: map 0.11: item/quantity from unresolved var 0x800d: no setter within reach (set on another path)
- script value @ 0x082809c5: map 0.11: item/quantity from unresolved var 0x800d: no setter within reach (set on another path)
- script value @ 0x08283623: map 0.15: item/quantity from unresolved var 0x800d: no setter within reach (set on another path)
- script value @ 0x082833e4: map 0.15: item/quantity from unresolved var 0x800d: no setter within reach (set on another path)
- script value @ 0x08283296: map 0.15: item/quantity from unresolved var 0x800d: no setter within reach (set on another path)
- script value @ 0x082aa440: map 10.3: item/quantity from unresolved var 0x800d: no setter within reach (set on another path)
- script value @ 0x083455c5: map 13.6: item/quantity from unresolved var 0x8004: set by specialvar 0x177
- script value @ 0x082b9b14: map 13.16: item/quantity from unresolved var 0x8005: no setter within reach (set on another path)
- script value @ 0x082b9bb8: map 13.16: item/quantity from unresolved var 0x4045: no setter within reach (set on another path)
- script value @ 0x082bf482: map 14.11: item/quantity from unresolved var 0x800d: no setter within reach (set on another path)
- script value @ 0x0830b305: map 30.0: item/quantity from unresolved var 0x8008: subroutine entered by call
- script value @ 0x00000000: map 1.1: 17 gifts in the cheat-code dispatcher have a species/item chosen by a compare chain on the typed code (forbidden in challenge runs, not decoded)
- script value @ 0x00000000: map 1.3: 17 gifts in the cheat-code dispatcher have a species/item chosen by a compare chain on the typed code (forbidden in challenge runs, not decoded)
- flag setter @ 0x0828d12d: map 0.34: removeobject of var 0x800F on map 0.34: the object (and its hide flag) is not known
- flag setter @ 0x0828e323: map 0.35: removeobject of var 0x800F on map 0.35: the object (and its hide flag) is not known
- flag setter @ 0x0832f6b1: map 1.1: removeobject of var 0x8008 on map 1.1: the object (and its hide flag) is not known
- flag setter @ 0x0832f6bd: map 1.3: removeobject of var 0x8008 on map 1.3: the object (and its hide flag) is not known
- flag setter @ 0x082c8bdf: map 24.6: removeobject of var 0x800F on map 24.6: the object (and its hide flag) is not known
- flag setter @ 0x082cf423: map 24.24: removeobject of var 0x800F on map 24.24: the object (and its hide flag) is not known
- flag setter @ 0x082cf884: map 24.25: removeobject of var 0x8009 on map 24.25: the object (and its hide flag) is not known
- flag setter @ 0x082d2e62: map 24.53: removeobject of var 0x800F on map 24.53: the object (and its hide flag) is not known
- flag setter @ 0x082d48c4: map 24.67: removeobject of var 0x800F on map 24.67: the object (and its hide flag) is not known
- flag setter @ 0x082d4a52: map 24.68: removeobject of var 0x800F on map 24.68: the object (and its hide flag) is not known
- flag setter @ 0x082d556f: map 24.85: removeobject of var 0x800F on map 24.85: the object (and its hide flag) is not known
- flag setter @ 0x082d6ef3: map 24.103: removeobject of var 0x800F on map 24.103: the object (and its hide flag) is not known
- flag setter @ 0x082d6ef3: map 24.103: removeobject of var 0x800F on map 24.103: the object (and its hide flag) is not known
- flag setter @ 0x082d6fc9: map 24.105: removeobject of var 0x800F on map 24.105: the object (and its hide flag) is not known
- flag setter @ 0x082d6fc9: map 24.105: removeobject of var 0x800F on map 24.105: the object (and its hide flag) is not known
- flag setter @ 0x082dec10: map 26.10: removeobject of var 0x800F on map 26.10: the object (and its hide flag) is not known
- flag setter @ 0x082ded5b: map 26.14: removeobject of var 0x800F on map 26.14: the object (and its hide flag) is not known
- flag setter @ 0x08303ff8: map 26.57: removeobject of var 0x800F on map 26.57: the object (and its hide flag) is not known
- flag setter @ 0x0830541f: map 26.75: removeobject of var 0x800F on map 26.75: the object (and its hide flag) is not known
- script opcode @ 0x082a2e21: flag setters: opcode 0xfe unknown to the command table stops 2 walk(s): a flag set past it is not seen
- script opcode @ 0x0830fe2f: flag setters: opcode 0xff unknown to the command table stops 2 walk(s): a flag set past it is not seen
- script opcode @ 0x0830fe7e: flag setters: opcode 0xff unknown to the command table stops 2 walk(s): a flag set past it is not seen
