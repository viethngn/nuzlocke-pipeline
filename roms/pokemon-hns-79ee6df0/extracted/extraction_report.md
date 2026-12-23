# Extraction report

## Needs confirmation

- nothing

## Checks

- PASS battle string table found by its reader: the only run of exactly 698 string-or-NULL words (STRINGID_COUNT) read as `lsl #2; ldr [table]`, indexed by the id directly (at 0x0808D97E, 0x08132E10, 0x08132E50, 0x08133750, 0x08133A14)
- PASS every battle string our code reads has a template

## Notes

- battle_text: no single pool string of the table's reader has trainer_intro's placeholders ('B_TRAINER1_CLASS', 'B_TRAINER1_NAME'): its rule keeps the fallback
- battle_text: no single pool string of the table's reader has two_trainers_intro's placeholders ('B_TRAINER1_CLASS', 'B_TRAINER1_NAME', 'B_TRAINER2_CLASS', 'B_TRAINER2_NAME'): its rule keeps the fallback
- phrase field.weather_start.sunlight got bright 'The sunlight got bright!' is in no battle string of this ROM; nowhere in the ROM
- phrase field.weather_start.a sandstorm brewed 'A sandstorm brewed!' is in no battle string of this ROM; nowhere in the ROM
- phrase field.weather_start.mysterious air current is protecting 'A mysterious air current is\nprotecting Flying-type Pokémon!' is in no battle string of this ROM; nowhere in the ROM
- phrase field.weather_continue.the sandstorm rages 'The sandstorm rages.' is in no battle string of this ROM; nowhere in the ROM
- phrase field.weather_continue.it is raining 'It is raining.' is in no battle string of this ROM; nowhere in the ROM
- phrase field.weather_continue.hail continues to fall 'Hail continues to fall.' is in no battle string of this ROM; nowhere in the ROM
- phrase field.weather_suppressed.the effects of weather disappeared 'The effects of weather\ndisappeared.' is in no battle string of this ROM; nowhere in the ROM
- phrase field.weather_end.extreme sunlight faded 'The extreme sunlight faded.' is in no battle string of this ROM; nowhere in the ROM
- phrase field.terrain_start.electric current runs across 'An electric current runs across\nthe battlefield!' is in no battle string of this ROM; nowhere in the ROM
- phrase field.terrain_start.mist swirled about 'Mist swirled about\nthe battlefield!' is in no battle string of this ROM; nowhere in the ROM
- phrase field.terrain_end.the terrain returned to normal 'The terrain returned to\nnormal!' is in no battle string of this ROM; nowhere in the ROM
- phrase field.screen_start.reflect 'raised DEFENSE!' is in no battle string of this ROM; nowhere in the ROM
- phrase field.screen_start.light screen 'raised SP. DEF!' is in no battle string of this ROM; nowhere in the ROM
- phrase field.screen_start.party is covered by a veil 'party is covered\nby a veil!' is in no battle string of this ROM; nowhere in the ROM
- phrase field.screen_end.stopped working 'stopped working!' is in no battle string of this ROM; nowhere in the ROM
- phrase conditions.encore.got an encore! 'got\nan ENCORE!' is in no battle string of this ROM; nowhere in the ROM
- phrase conditions.infatuation.fell in love from the 'fell in love\nfrom the' is in no battle string of this ROM; nowhere in the ROM
- phrase conditions.cant_escape.can't escape now! "can't\nescape now!" is in no battle string of this ROM; nowhere in the ROM
- phrase conditions.cant_escape.can no longer escape because of 'can no longer escape\nbecause of' is in no battle string of this ROM; nowhere in the ROM
- phrase conditions.bound.was trapped in the vortex 'was trapped\nin the vortex!' is in no battle string of this ROM; nowhere in the ROM
- phrase conditions.bound.was trapped by sand tomb 'was trapped\nby SAND TOMB!' is in no battle string of this ROM; nowhere in the ROM
- phrase conditions.curse.laid a curse on 'laid a CURSE on' is in no battle string of this ROM; nowhere in the ROM
- phrase conditions.nightmare.fell into a nightmare! 'fell into\na NIGHTMARE!' is in no battle string of this ROM; nowhere in the ROM
- phrase conditions.substitute.made a substitute! 'made\na SUBSTITUTE!' is in no battle string of this ROM; nowhere in the ROM
- phrase conditions.syrup_bomb.got covered in sticky syrup! 'in sticky syrup!' is in no battle string of this ROM; nowhere in the ROM
- phrase conditions.magnet_rise.levitated on electromagnetism! 'levitated on\nelectromagnetism!' is in no battle string of this ROM; nowhere in the ROM
- phrase conditions.throat_chop.due to throat chop! 'due to Throat Chop!' is in no battle string of this ROM; nowhere in the ROM
- phrase conditions.imprison.sealed the opponent's move(s)! "sealed the\nopponent's move(s)!" is in no battle string of this ROM; nowhere in the ROM
- phrase conditions.destiny_bond.is trying to take its foe with it! 'is trying\nto take its foe with it!' is in no battle string of this ROM; nowhere in the ROM
- phrase conditions.foresight.identified 'identified\n' is in no battle string of this ROM; nowhere in the ROM
- phrase conditions.encore.encore ended! 'ENCORE\nended!' is in no battle string of this ROM; nowhere in the ROM
- phrase conditions.disable.is disabled no more! 'is disabled\nno more!' is in no battle string of this ROM; nowhere in the ROM
- phrase conditions.torment.tormented no more! 'tormented no more!' is in no battle string of this ROM; nowhere in the ROM
- phrase conditions.confusion.snapped out of confusion! 'out of confusion!' is in no battle string of this ROM; nowhere in the ROM
- phrase conditions.bide.unleashed energy! 'unleashed\nenergy!' is in no battle string of this ROM; nowhere in the ROM
- phrase conditions.spikes.spikes were scattered all around 'Spikes were scattered all around' is in no battle string of this ROM; nowhere in the ROM
- phrase conditions.sticky_web.a sticky web spreads out 'A sticky web spreads out on the' is in no battle string of this ROM; nowhere in the ROM
- phrase conditions.steelsurge.sharp-pointed steel floats 'Sharp-pointed steel floats' is in no battle string of this ROM; nowhere in the ROM
- phrase conditions.steelsurge.sharp steel disappeared 'sharp steel disappeared from' is in no battle string of this ROM; nowhere in the ROM
- phrase conditions.gmax_vine_lash.team got trapped with vines! 'team got trapped\nwith vines!' is in no battle string of this ROM; nowhere in the ROM
- phrase conditions.gmax_wildfire.team was surrounded by flames! 'team was surrounded\nby flames!' is in no battle string of this ROM; nowhere in the ROM
- phrase conditions.gmax_volcalith.team was surrounded by rocks! 'team was surrounded\nby rocks!' is in no battle string of this ROM; nowhere in the ROM
- phrase conditions.magic_room.hold items lost their effects 'Hold items lost their effects!' is in no battle string of this ROM; nowhere in the ROM
- phrase conditions.underground.dug a hole! 'dug a hole!' is in no battle string of this ROM; nowhere in the ROM

## Tables

### map_groups
- addr: 0x092DF5A4
- evidence: 31 consecutive pointers at 0x092df5a4, each to an array of map-header pointers; 544 headers all with a layout pointer (width/height 1..1024) and an events pointer in ROM or 0
- groups: 31
- maps: 544

### region_map_names
- addr: 0x08D55DEC
- stride: 8
- count: 125
- evidence: entry 'NEW BARK TOWN' at 0x08d55fe4 followed by 'CHERRYGROVE CITY'; table = 125 valid {x,y,w,h,name*} entries from 0x08d55dec; 'NEW BARK TOWN' is index 63

### trainers
- addr: 0x084C9C8C
- stride: 52
- count: 653
- evidence: FALKNER@0x084cee53 = trainer 402 of the Normal row (anchors.json); row = entry - 402 x 52
- evidence: gTrainers[3][653] at 0x084c17e8 (layout: Trainer 52 bytes, TRAINERS_COUNT 653, Normal = row 1); all 1959 entries have party size 0..6 and a party pointer 0 or in ROM; party mon 36 bytes

### trainer_class_names
- addr: 0x08474F14
- stride: 16
- count: 172
- evidence: LEADER@0x084757f4 = class 142 of FALKNER (anchors.json); TrainerClass 16 bytes x TRAINER_CLASS_COUNT 172 (layout), every name inline and 0xFF terminated

### std_scripts
- addr: 0x08294B00
- count: 13
- evidence: 13 script pointers at 0x08294b00; entries 2-5 decode to the std msgbox NPC/Sign/Default/YesNo scripts

### createmon_native
- addr: 0x0820B30D
- count: 43
- evidence: callnative 0x0820b30d followed by inline side=0 slot=6 in 43 places (next most common: 6)

### object_item_native
- addr: 0x0816799D
- item_bound: 900
- evidence: the native bounds the item id at 900 (`item >= bound -> 1`)
- evidence: script at 0x08350dc4: callnative 0x0816799d then setorcopyvar 0x8000<-VAR_RESULT, 0x8001<-0x8009, callstd STD_FIND_ITEM; the native loads u16 @0xE and u8 @0xA of the object template (item, quantity nibble)

### static_mon_special
- addr: 0x000001EB
- evidence: special 0x1eb follows `setvar 0x8004 species; setvar 0x8005 level; setvar 0x8006 item` in 35 places with 26 distinct species

### tile_attributes
- addr: 0x087B3CB4
- count: 244
- encounter: [2, 3, 5, 6, 8, 11, 12, 16, 17, 18, 21, 34, 36, 37, 42, 201, 215, 216]
- surfable: [16, 17, 18, 19, 20, 21, 25, 34, 42, 44, 45, 80, 81, 82, 83, 108, 109, 111, 241]
- basis: the one 4-aligned table of bytes 0..7 with MB_NORMAL bits 0-1 clear, tall/long grass bit 0, surfable water bit 1, and a literal-pool word pointing at it (5 words, first at 0x08188370)

### species
- table size: 1524
- named: 1427

### items
- table size: 901
- named: 900

### battle_text
- addr: 0x08477838
- start: 0
- count: 698
- strings: 51
- other: 58
- evidence: the only run of exactly 698 string-or-NULL words (STRINGID_COUNT) read as `lsl #2; ldr [table]`, indexed by the id directly (at 0x0808D97E, 0x08132E10, 0x08132E50, 0x08133750, 0x08133A14)

## Undecoded

- nothing
