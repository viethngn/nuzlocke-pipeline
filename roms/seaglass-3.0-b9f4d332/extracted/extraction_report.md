# Extraction report

## Needs confirmation

- nothing

## Checks

- PASS map anchor Littleroot Town
- PASS map anchor Route 101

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

### maps
- count: 528
- evidence: map headers read through gMapGroups; mapsec name from gRegionMapEntries

## Undecoded

- nothing
