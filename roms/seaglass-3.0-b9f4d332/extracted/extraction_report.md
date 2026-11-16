# Extraction report

## Needs confirmation

- nothing

## Checks

- PASS map anchor Littleroot Town
- PASS map anchor Route 101
- PASS trainer anchor Roxanne is a Leader with a party
- PASS every trainer after id 0 has a party: 0 without
- PASS rival starter variants tagged: 30 rival trainers tagged
- PASS Route 101 land has Zigzagoon and Wurmple: Hoothoot, Poochyena, Sentret, Wurmple, Zigzagoon
- PASS Route 101 land chances sum to 100: 100
- PASS map scan covered every map: 0 maps failed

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
- events: 1406
- events badge: 8
- events gift_item: 209
- events gift_mon: 71
- events hidden_item: 111
- events item_ball: 191
- events shop: 141
- events static_mon: 14
- events trainer_battle: 661
- evidence: objects, coord/bg events and map-script tables walked with the event-script decoder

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
- script value @ 0x00000000: item/quantity given through unresolved var 0x4045: 1
- script value @ 0x00000000: item/quantity given through unresolved var 0x8005: 1
- script value @ 0x00000000: item/quantity given through unresolved var 0x8008: 2
- script value @ 0x00000000: item/quantity given through unresolved var 0x8009: 1
- script value @ 0x00000000: item/quantity given through unresolved var 0x800d: 7
