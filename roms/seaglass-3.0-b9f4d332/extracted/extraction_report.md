# Extraction report

## Needs confirmation

- area order is a heuristic (first segment reached: highest trainer level on the area's maps (not gym/boss maps), else highest land/cave level; then that level, then map-section id); confirm or reorder profile.json -> area_order

## Checks

- PASS map anchor Littleroot Town
- PASS map anchor Route 101
- PASS trainer anchor Roxanne is a Leader with a party
- PASS every trainer after id 0 has a party: 0 without
- PASS rival starter variants tagged: 30 rival trainers tagged
- PASS Route 101 land has Zigzagoon and Wurmple: Hoothoot, Poochyena, Sentret, Wurmple, Zigzagoon
- PASS Route 101 land chances sum to 100: 100
- PASS starter table found: sStarterMon at 0x089606c8: species [252, 255, 258], level 5 (prior); gift_mon choices emitted where a script sets FLAG_SYS_POKEMON_GET (0x860); three u16 species after the ball / label coordinate tables of starter_choose.c at 0x089606b8
- PASS map scan covered every map: 0 maps failed
- PASS Torchic level-up has Scratch and Growl
- PASS Torchic has TM/HM moves
- PASS species.json non-empty
- PASS growth_rate @+0x15 matches 10 known species
- PASS exp_yield @+0xa matches 6 known species
- PASS caps vs ROM: all badge caps equal the ROM table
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
- PASS world graph obstacle scripts found: cut, rock_smash, strength
- PASS places: pokemon centers found: 18 centers
- PASS places: every center has a PC: 18 PC tiles in 18 centers
- PASS start node found: start = node 0.16:0 (largest land region, 234 tiles) on map 0.16, the first map of area route-101, the first in the level-based order
- PASS every HM gate has an HM item: all located

## Notes

- wild variants 24.106: map 24.106 (Altering Cave) has 9 encounter headers; all kept under 'variants', index 0 = default
- hidden_item flags are FLAG_HIDDEN_ITEMS_START (0x1f4, a 1.9.3 prior, not anchored in this ROM) + the bg event's id: marked flag_basis "prior"
- unplaced: Brendan (Pkmn Trainer) 853 L5, no map
- unplaced: May (Pkmn Trainer) 854 L5, no map
- unplaced (rematch): Tabitha (Magma Admin) 514 L40
- unplaced (rematch): Roxanne (Leader) 770 L37, 771 L42, 772 L47, 773 L52
- unplaced (rematch): Brawly (Leader) 774 L37, 775 L42, 776 L48, 777 L52
- unplaced (rematch): Wattson (Leader) 778 L40, 779 L45, 780 L50, 781 L55
- unplaced (rematch): Flannery (Leader) 782 L40, 783 L45, 784 L50, 785 L55
- unplaced (rematch): Norman (Leader) 786 L45, 787 L50, 788 L55, 789 L60
- unplaced (rematch): Winona (Leader) 790 L45, 791 L50, 792 L55, 793 L60
- unplaced (rematch): Tate&Liza (Leader) 794 L50, 795 L55, 796 L60, 797 L65
- unplaced (rematch): Juan (Leader) 798 L51, 799 L56, 800 L61, 801 L66
- HM badge requirements are the Gen 3 rule, not verified in the ROM
- script warps: 257 edges from 287 warp commands (gate story); crossing map sections: Slateport City 0.1 -> Pacifidlog Town 0.15; Dewford Town 0.11 -> Route 104 17.0; Pacifidlog Town 0.15 -> Slateport City 0.1; Route 101 0.16 -> Littleroot Town 1.4; Sootopolis City 0.7 -> Cave Of Origin 24.37; Mauville City 10.6 -> 25.24 25.24; Mauville City 10.6 -> 25.27 25.27; Mauville City 10.6 -> 25.60 25.60; Rustboro City 11.6 -> 25.24 25.24; Rustboro City 11.6 -> 25.27 25.27; Rustboro City 11.6 -> 25.60 25.60; Fortree City 12.3 -> 25.24 25.24; Fortree City 12.3 -> 25.27 25.27; Fortree City 12.3 -> 25.60 25.60; Lilycove City 13.10 -> 25.41 25.41; Lilycove City 13.10 -> Battle Frontier 26.4; Lilycove City 13.10 -> Faraway Island 26.56; Lilycove City 13.10 -> Birth Island 26.59; Lilycove City 13.10 -> Navel Rock 26.67; Lilycove City 13.10 -> Southern Island 26.9; Lilycove City 13.7 -> 25.24 25.24; Lilycove City 13.7 -> 25.27 25.27; Lilycove City 13.7 -> 25.60 25.60; Mossdeep City 14.4 -> 25.24 25.24; Mossdeep City 14.4 -> 25.27 25.27; Mossdeep City 14.4 -> 25.60 25.60; Sootopolis City 15.3 -> 25.24 25.24; Sootopolis City 15.3 -> 25.27 25.27; Sootopolis City 15.3 -> 25.60 25.60; Ever Grande City 16.13 -> 25.24 25.24; Ever Grande City 16.13 -> 25.27 25.27; Ever Grande City 16.13 -> 25.60 25.60; Ever Grande City 16.14 -> 25.24 25.24; Ever Grande City 16.14 -> 25.27 25.27; Ever Grande City 16.14 -> 25.60 25.60; Oldale Town 2.3 -> 25.24 25.24; Oldale Town 2.3 -> 25.27 25.27; Oldale Town 2.3 -> 25.60 25.60; Route 121 23.0 -> Safari Zone 26.3; Seafloor Cavern 24.36 -> Route 128 0.43; Mirage Tower 24.97 -> Route 111 0.26; 25.28 25.28 -> Verdanturf Town 13.4; 25.35 25.35 -> Verdanturf Town 13.4; 25.36 25.36 -> Verdanturf Town 13.4; 25.37 25.37 -> Verdanturf Town 13.4; 25.38 25.38 -> Verdanturf Town 13.4; 25.39 25.39 -> Verdanturf Town 13.4; 25.41 25.41 -> Lilycove City 13.10; 25.41 25.41 -> Slateport City 9.9; Safari Zone 26.3 -> Route 121 23.0; Battle Frontier 26.4 -> Lilycove City 13.10; Battle Frontier 26.4 -> Slateport City 9.9; Battle Frontier 26.54 -> 25.24 25.24; Battle Frontier 26.54 -> 25.27 25.27; Battle Frontier 26.54 -> 25.60 25.60; Faraway Island 26.56 -> Lilycove City 13.10; Birth Island 26.59 -> Lilycove City 13.10; Navel Rock 26.67 -> Lilycove City 13.10; Southern Island 26.9 -> Lilycove City 13.10; Dewford Town 3.2 -> 25.24 25.24; Dewford Town 3.2 -> 25.27 25.27; Dewford Town 3.2 -> 25.60 25.60; Lavaridge Town 4.6 -> 25.24 25.24; Lavaridge Town 4.6 -> 25.27 25.27; Lavaridge Town 4.6 -> 25.60 25.60; Fallarbor Town 5.5 -> 25.24 25.24; Fallarbor Town 5.5 -> 25.27 25.27; Fallarbor Town 5.5 -> 25.60 25.60; Verdanturf Town 6.5 -> 25.24 25.24; Verdanturf Town 6.5 -> 25.27 25.27; Verdanturf Town 6.5 -> 25.60 25.60; Pacifidlog Town 7.1 -> 25.24 25.24; Pacifidlog Town 7.1 -> 25.27 25.27; Pacifidlog Town 7.1 -> 25.60 25.60; Petalburg City 8.5 -> 25.24 25.24; Petalburg City 8.5 -> 25.27 25.27; Petalburg City 8.5 -> 25.60 25.60; Slateport City 9.12 -> 25.24 25.24; Slateport City 9.12 -> 25.27 25.27; Slateport City 9.12 -> 25.60 25.60; Slateport City 9.9 -> Lilycove City 0.5; Slateport City 9.9 -> 25.41 25.41; Slateport City 9.9 -> Battle Frontier 26.4
- world graph dropped 18 script_warp edge(s): destination tile in no region (e.g. Petalburg City 8.1 at [1, 105] 8.1 warpdoor; Petalburg City 8.1 at [7, 105] 8.1 warpdoor; Petalburg City 8.1 at [1, 79] 8.1 warpdoor)
- world graph dropped 12 script_warp edge(s): no source region (e.g.  25.29 at None warp;  25.29 at None warp;  25.30 at None warp)
- world graph dropped 30 warp edge(s): bad_warp_dest (e.g. Oldale Town 2.3 at [1, 6] map 2.2 has 2 warps, warp id 2; Dewford Town 3.2 at [1, 6] map 3.1 has 2 warps, warp id 2; Fallarbor Town 5.5 at [1, 6] map 5.4 has 2 warps, warp id 2)
- world graph dropped 7 warp edge(s): warp tile off the map (e.g. Slateport City 0.1 at [40, 7] ; Slateport City 9.9 at [19, 15] ; Slateport City 9.9 at [20, 15] )
- areas left on the level basis (no path from the start even with every gate open): jagged-pass, lavaridge-town, mt-chimney, magma-hideout, seafloor-cavern, cave-of-origin, sootopolis-city, underwater-53, underwater-69, sealed-chamber, underwater-79, inside-of-truck, secret-base, marine-cave, trainer-hill
- ticket-gated area battle-frontier: segment 5; the warp script checks S.S. Ticket, given by object 18 at (42, 10) on Mossdeep City 0.6 (script 0x0827A02A, segment 5)
- ticket-gated area southern-island: segment 5; the warp script checks one of Aurora Ticket, Eon Ticket, Mystic Ticket, Old Sea Map, S.S. Ticket, given by object 18 at (42, 10) on Mossdeep City 0.6 (script 0x0827A02A, segment 5)
- ticket-gated area birth-island: segment 5; the warp script checks one of Aurora Ticket, Eon Ticket, Mystic Ticket, Old Sea Map, S.S. Ticket, given by object 18 at (42, 10) on Mossdeep City 0.6 (script 0x0827A02A, segment 5)
- ticket-gated area faraway-island: segment 5; the warp script checks one of Aurora Ticket, Eon Ticket, Mystic Ticket, Old Sea Map, S.S. Ticket, given by object 18 at (42, 10) on Mossdeep City 0.6 (script 0x0827A02A, segment 5)
- ticket-gated area navel-rock: segment 5; the warp script checks one of Aurora Ticket, Eon Ticket, Mystic Ticket, Old Sea Map, S.S. Ticket, given by object 18 at (42, 10) on Mossdeep City 0.6 (script 0x0827A02A, segment 5)
- reach segment = earliest possible (all warps and connections free; boats and story-only blockers are not modelled); area `order` stays the confirmed/level order, `order_reach` is the reach order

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

### level_caps
- addr: 0x08690D08
- width: 4
- evidence: 8 consecutive (u32 flag, level) pairs starting at the badge flags the badge events set (2151..2158)
- entries: 9

### story
- areas: 99
- segments: 13
- bosses: 87

### world_graph
- nodes: 7479
- nodes land: 2747
- nodes water: 4732
- edges: 8704
- edges connection: 370
- edges gate: 6944
- edges script_warp: 176
- edges warp: 1214
- gate current: 4756
- gate cut: 64
- gate dive: 116
- gate flag_clear: 198
- gate free (water to land): 621
- gate ledge: 88
- gate rock_smash: 30
- gate strength: 158
- gate surf: 895
- gate waterfall: 18
- dropped: 67
- connections with no walkable edge tile pair: 16
- ledge hops inside one region: 272
- gate clusters mixing gates: 8
- warps with a dynamic destination (warp id 0xFF or map 127.127): 45
- script warps: 257
- script warp commands found: 287
- item-ball scripts ignored as blockers: 1
- json: indented
- evidence: obstacle script 0x0832DFC9 = strength: used by 59 object events; walked, it checks badge flag 0x86A (badge 4) and HM item 685 (Strength), sets a field-effect argument; the badge equals the move's badge in story.HM_BADGE
- evidence: obstacle script 0x0832DD7D = rock_smash: used by 44 object events; walked, it checks badge flag 0x869 (badge 3) and HM item 687 (Rock Smash), sets a field-effect argument; the badge equals the move's badge in story.HM_BADGE
- evidence: obstacle script 0x0832DC72 = cut: used by 34 object events; walked, it checks badge flag 0x867 (badge 1) and HM item 682 (Cut), sets a field-effect argument; the badge equals the move's badge in story.HM_BADGE
- evidence: gates: surf = land/water adjacency by tile behaviour; waterfall = waterfall-behaviour tiles; ledge = jump tiles (one-way); flag_clear:<n> = non-obstacle object with flagId n on a tile that splits a region; item-ball objects are not blockers

### places
- pokemon centers: 18
- center PCs: 18
- marts: 36
- centers in: ['Battle Frontier 26.53', 'Dewford Town 3.1', 'Ever Grande City 16.10', 'Ever Grande City 16.12', 'Fallarbor Town 5.4', 'Fortree City 12.2', 'Lavaridge Town 4.5', 'Lilycove City 13.6', 'Mauville City 10.5', 'Mossdeep City 14.3', 'Oldale Town 2.2', 'Pacifidlog Town 7.0', 'Petalburg City 8.4', 'Rustboro City 11.5', 'Slateport City 9.11', 'Sootopolis City 15.2', 'Trainer Hill 26.60', 'Verdanturf Town 6.4']
- nurse call: 0x0830DC85
- maps skipped (unreadable header): []
- marts skipped (shop object on an outdoor map): 6
- evidence: nurse scripts: 18 object scripts call 0x0830DC85 at their start (18 object events); that script starts field effect 25 and awaits it, then calls special 0 (heal) and counts game stat 15
- evidence: PCs: map tiles whose metatile behaviour is MB_PC (0x83) on the Center maps
- evidence: marts: objects whose script reaches pokemart (script_events shop) on a map with no connections

### reach
- areas: 99
- on reach (free pass or earlier story path): 43
- on level basis (no path): 15
- on reach+levels (story edges only): 36
- event-only: 0
- ticket-gated (script warp whose script checks a ticket given somewhere reachable): 5
- first segment changed: 35
- nodes reached: 311
- of: 7479
- moves usable from segment: Cut 1, Dive None, Flash 5, Fly 6, Rock Smash 5, Strength 4, Surf 5, Waterfall None
- evidence: start = node 0.16:0 (largest land region, 234 tiles) on map 0.16, the first map of area route-101, the first in the level-based order
- evidence: two passes: free (script_warp and flag_clear edges closed) and story (open); an area reachable only through story edges gets max(story segment, level estimate) (basis reach+levels); the earlier candidate wins
- evidence: gates: a move is open from the segment where its badge is owned and its HM item is obtainable on a map reachable by then; ledge, water-to-land and flag_clear edges are open (story flags are not simulated: a flag_clear edge may be a harmless NPC or a story blocker)
- evidence: HM badges are story.HM_BADGE, the Gen 3 rule (not verified in the ROM)

### Reach vs levels conflicts
- count: 49
- areas: 19
- methods: 30
- evidence: dewford-town: level 0, reach 5 (no path without Surf)
- evidence: granite-cave: level 0, reach 5 (no path without Surf)
- evidence: slateport-city: level 0, reach 5 (no path without Surf)
- evidence: mauville-city: level 1, reach 5 (no path without Surf)
- evidence: fiery-path: level 1, reach 5 (no path without Strength, Surf)
- evidence: route-117: level 1, reach 5 (no path without Surf)
- evidence: route-112: level 1, reach 5 (no path without Surf)
- evidence: route-113: level 2, reach 5 (no path without Surf)
- evidence: route-114: level 2, reach 5 (no path without Surf)
- evidence: mirage-tower: level 2, reach 5 (no path without Surf)
- evidence: route-105: level 3, reach 5 (no path without Surf)
- evidence: route-108: level 3, reach 5 (no path without Surf)
- evidence: abandoned-ship: level 3, reach 5 (no path without Surf)
- evidence: new-mauville: level 3, reach 5 (no path without Surf)
- evidence: route-106: level 3, reach 5 (no path without Surf)
- evidence: route-107: level 3, reach 5 (no path without Surf)
- evidence: route-109: level 3, reach 5 (no path without Surf)
- evidence: route-119: level 3, reach 5 (no path without Surf)
- evidence: altering-cave: level 3, reach 5 (no path without Surf)
- evidence: dewford-town land: level 0, reach 5 (no path without Surf)
- evidence: dewford-town old_rod: level 0, reach 5 (no path without Surf)
- evidence: granite-cave land: level 0, reach 5 (no path without Surf)
- evidence: granite-cave rock_smash: level 3, reach 5 (no path without Rock Smash, Surf)
- evidence: slateport-city old_rod: level 0, reach 5 (no path without Surf)
- evidence: fiery-path land: level 1, reach 5 (no path without Strength, Surf)
- evidence: route-117 land: level 1, reach 5 (no path without Surf)
- evidence: route-117 hidden: level 1, reach 5 (no path without Surf)
- evidence: route-117 old_rod: level 1, reach 5 (no path without Surf)
- evidence: route-112 land: level 1, reach 5 (no path without Surf)
- evidence: route-112 hidden: level 1, reach 5 (no path without Surf)
- evidence: route-113 land: level 2, reach 5 (no path without Surf)
- evidence: route-113 hidden: level 2, reach 5 (no path without Surf)
- evidence: route-114 land: level 2, reach 5 (no path without Surf)
- evidence: route-114 rock_smash: level 3, reach 5 (no path without Rock Smash, Surf)
- evidence: route-114 hidden: level 2, reach 5 (no path without Surf)
- evidence: route-114 old_rod: level 2, reach 5 (no path without Surf)
- evidence: mirage-tower land: level 2, reach 5 (no path without Surf)
- evidence: route-105 old_rod: level 3, reach 5 (no path without Surf)
- evidence: route-108 old_rod: level 3, reach 5 (no path without Surf)
- evidence: abandoned-ship old_rod: level 3, reach 5 (no path without Surf)
- evidence: new-mauville land: level 3, reach 5 (no path without Surf)
- evidence: route-106 land: level 3, reach 5 (no path without Surf)
- evidence: route-106 old_rod: level 3, reach 5 (no path without Surf)
- evidence: route-107 old_rod: level 3, reach 5 (no path without Surf)
- evidence: route-109 old_rod: level 3, reach 5 (no path without Surf)
- evidence: route-119 land: level 3, reach 5 (no path without Surf)
- evidence: route-119 hidden: level 3, reach 5 (no path without Surf)
- evidence: route-119 old_rod: level 3, reach 5 (no path without Surf)
- evidence: altering-cave land: level 3, reach 5 (no path without Surf)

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
