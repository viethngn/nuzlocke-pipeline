# Extraction report

## Needs confirmation

- area order is a heuristic (lowest wild level, then map-section id); confirm or reorder profile.json -> area_order

## Checks

- PASS map anchor Littleroot Town
- PASS map anchor Route 101
- PASS trainer anchor Roxanne is a Leader with a party
- PASS every trainer after id 0 has a party: 0 without
- PASS rival starter variants tagged: 30 rival trainers tagged
- PASS Route 101 land has Zigzagoon and Wurmple: Hoothoot, Poochyena, Sentret, Wurmple, Zigzagoon
- PASS Route 101 land chances sum to 100: 100
- PASS map scan covered every map: 0 maps failed
- PASS Torchic level-up has Scratch and Growl
- PASS Torchic has TM/HM moves
- PASS unplaced boss tabitha-514: trainer 514, Tabitha, Magma Admin, max level 40, no map (rematch)
- PASS unplaced boss roxanne-770: trainer 770, Roxanne, Leader, max level 37, no map (rematch)
- PASS unplaced boss roxanne-771: trainer 771, Roxanne, Leader, max level 42, no map (rematch)
- PASS unplaced boss roxanne-772: trainer 772, Roxanne, Leader, max level 47, no map (rematch)
- PASS unplaced boss roxanne-773: trainer 773, Roxanne, Leader, max level 52, no map (rematch)
- PASS unplaced boss brawly-774: trainer 774, Brawly, Leader, max level 37, no map (rematch)
- PASS unplaced boss brawly-775: trainer 775, Brawly, Leader, max level 42, no map (rematch)
- PASS unplaced boss brawly-776: trainer 776, Brawly, Leader, max level 48, no map (rematch)
- PASS unplaced boss brawly-777: trainer 777, Brawly, Leader, max level 52, no map (rematch)
- PASS unplaced boss wattson-778: trainer 778, Wattson, Leader, max level 40, no map (rematch)
- PASS unplaced boss wattson-779: trainer 779, Wattson, Leader, max level 45, no map (rematch)
- PASS unplaced boss wattson-780: trainer 780, Wattson, Leader, max level 50, no map (rematch)
- PASS unplaced boss wattson-781: trainer 781, Wattson, Leader, max level 55, no map (rematch)
- PASS unplaced boss flannery-782: trainer 782, Flannery, Leader, max level 40, no map (rematch)
- PASS unplaced boss flannery-783: trainer 783, Flannery, Leader, max level 45, no map (rematch)
- PASS unplaced boss flannery-784: trainer 784, Flannery, Leader, max level 50, no map (rematch)
- PASS unplaced boss flannery-785: trainer 785, Flannery, Leader, max level 55, no map (rematch)
- PASS unplaced boss norman-786: trainer 786, Norman, Leader, max level 45, no map (rematch)
- PASS unplaced boss norman-787: trainer 787, Norman, Leader, max level 50, no map (rematch)
- PASS unplaced boss norman-788: trainer 788, Norman, Leader, max level 55, no map (rematch)
- PASS unplaced boss norman-789: trainer 789, Norman, Leader, max level 60, no map (rematch)
- PASS unplaced boss winona-790: trainer 790, Winona, Leader, max level 45, no map (rematch)
- PASS unplaced boss winona-791: trainer 791, Winona, Leader, max level 50, no map (rematch)
- PASS unplaced boss winona-792: trainer 792, Winona, Leader, max level 55, no map (rematch)
- PASS unplaced boss winona-793: trainer 793, Winona, Leader, max level 60, no map (rematch)
- PASS unplaced boss tate-liza-794: trainer 794, Tate&Liza, Leader, max level 50, no map (rematch)
- PASS unplaced boss tate-liza-795: trainer 795, Tate&Liza, Leader, max level 55, no map (rematch)
- PASS unplaced boss tate-liza-796: trainer 796, Tate&Liza, Leader, max level 60, no map (rematch)
- PASS unplaced boss tate-liza-797: trainer 797, Tate&Liza, Leader, max level 65, no map (rematch)
- PASS unplaced boss juan-798: trainer 798, Juan, Leader, max level 51, no map (rematch)
- PASS unplaced boss juan-799: trainer 799, Juan, Leader, max level 56, no map (rematch)
- PASS unplaced boss juan-800: trainer 800, Juan, Leader, max level 61, no map (rematch)
- PASS unplaced boss juan-801: trainer 801, Juan, Leader, max level 66, no map (rematch)
- PASS unplaced boss brendan-853: trainer 853, Brendan, Pkmn Trainer, max level 5, no map
- PASS unplaced boss may-854: trainer 854, May, Pkmn Trainer, max level 5, no map
- PASS caps vs ROM: all badge caps equal the ROM table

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

### maps
- count: 528
- evidence: map headers read through gMapGroups; mapsec name from gRegionMapEntries

### wild_headers
- addr: 0x08A4E8B8
- stride: 24
- count: 137
- evidence: 137 entries of 24 bytes {u8 group, u8 num, u16 0, info* x5} from 0x08a4e8b8, each naming a valid map, ending at a group-0xFF terminator; anchor: Route 101 land pointer is a valid 12-slot info; pointer order land, water, rock_smash, hidden, fishing proven by slot counts (5 water, 5 rock smash, 3 hidden, 10 fishing)
- decoded: 129

### wild variants 24.106
- note: map 24.106 (Altering Cave) has 9 encounter headers; all kept under 'variants', index 0 = default

### scripts
- events: 1466
- events badge: 8
- events gift_item: 283
- events gift_mon: 42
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
- tm_hm_moves: 67
- note: teachableLearnset is one list (TM/HM + tutor); tm = teachable in the TM/HM item moves, tutor = the rest

### level_caps
- addr: 0x08690D08
- width: 4
- evidence: 8 consecutive (u32 flag, level) pairs starting at the badge flags the badge events set (2151..2158)
- entries: 9

### story
- areas: 99
- segments: 13
- bosses: 87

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
