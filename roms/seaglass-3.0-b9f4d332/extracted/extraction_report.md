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

## Undecoded

- nothing
