# Extraction report

## Needs confirmation

- area order is a heuristic (first segment reached: highest trainer level on the area's maps (not gym/boss maps), else highest land/cave level; then that level, then map-section id); confirm or reorder profile.json -> area_order

## Checks

- PASS map anchor Littleroot Town
- PASS map anchor Route 101
- PASS trainer anchor Roxanne is a Leader with a party
- PASS every trainer after id 0 has a party: 0 without
- PASS Route 101 land has Zigzagoon and Wurmple: POOCHYENA, WURMPLE, ZIGZAGOON
- PASS Route 101 land chances sum to 100: 100
- PASS starter table found: sStarterMon at 0x085b1df8: species [277, 280, 283], level 5 (prior); gift_mon choices emitted where a script sets FLAG_SYS_POKEMON_GET (0x860); three u16 species after the ball / label coordinate tables of starter_choose.c at 0x085b1dec
- PASS flag bases from the profile: trainer flags 0x500, system flags 0x860
- PASS each badge flag set by exactly one script, a trainer battle's: badge 1 0x867 on map 11.3, badge 2 0x868 on map 3.3, badge 3 0x869 on map 10.0, badge 4 0x86a on map 4.1, badge 5 0x86b on map 8.1, badge 6 0x86c on map 12.1, badge 7 0x86d on map 14.0, badge 8 0x86e on map 15.0
- PASS map scan covered every map: 0 maps failed
- PASS Torchic level-up has Scratch and Growl
- PASS Torchic has TM/HM moves
- PASS species.json non-empty
- PASS growth_rate @+0x13 matches 10 known species
- PASS exp_yield @+0x9 matches 7 known species
- PASS world graph obstacle scripts found: cut, rock_smash, strength
- PASS field-move rule read from the obstacle scripts: party_knows: every obstacle script (3) makes the check checkpartymove; taken for every field move (the Surf, Waterfall and Dive checks in game code are not read)
- PASS league from scripts: Champion [335], Elite Four [261, 262, 263, 264] (Hall of Fame map: the one whose script calls special GameClear)
- PASS rival starter variants tagged: 30 of 30 rival fights name the player's starter
- PASS caps vs ROM trainer data (no level-cap table in vanilla): badge-1 15, badge-2 19, badge-3 24, badge-4 29, badge-5 31, badge-6 33, badge-7 42, badge-8 46, elite-four-1 49, elite-four-2 51, elite-four-3 53, elite-four-4 55, champion 58: each segment's cap equals its boss's highest level in trainers.json
- PASS Exp. Share kind decoded (flag found for a key item): Exp. Share (item 182) is in pocket Items, not Key Items: a held item
- PASS field poison decoded: EventScript_FieldPoison at 0x082736bc is loaded from 0x0809ca44: the step code is compiled (OW_POISON_DAMAGE < GEN_5)
- PASS POKé BALL price 200 in the balls pocket
- PASS POTION price 300, hold_param 20
- PASS LEFTOVERS hold effect LEFTOVERS
- PASS TM01 teaches FOCUS PUNCH, HM08 DIVE
- PASS MOVE_TARGET bits match pokeemerald (anchor moves): Tackle (move 33) target 0, expected 0; Counter (move 68) target 1, expected 1; Outrage (move 200) target 4, expected 4; Rock Slide (move 157) target 8, expected 8; Swords Dance (move 14) target 16, expected 16; Earthquake (move 89) target 32, expected 32; Spikes (move 191) target 64, expected 64; Helping Hand (move 270) target 16, expected 16; Haze (move 114) target 16, expected 16
- PASS MoveInfo power/type/category/pp/priority offsets (anchor moves): 11 of 11 anchor moves match (need more than half)
- PASS places: pokemon centers found: 18 centers
- PASS places: every center has a PC: 18 PC tiles in 18 centers
- PASS start node found: start = node 0.16:0 (largest land region, 233 tiles) on map 0.16, the first map of area route-101, the first in the level-based order
- PASS every HM gate has an HM item: all located
- PASS fly destinations found
- PASS sb1.vars from the variable functions' literal pools: 1 pool(s) holding gSaveBlock1Ptr 0x03005D8C next to a RAM-pointer table (pools at 0x0809D68C); one table 0x081DBA0C (22 RAM pointers); one negative constant 0xFFFF939C in those pools: offset = K + 2 * VARS_START 0x4000 = 0x139C; equals the flags' end 0x1270 + 300 (SaveBlock1 order flags, vars: expansion 1.9.3 include/global.h); size 2 * VARS_COUNT 256 is the 1.9.3 constant (include/constants/vars.h), not read from code
- PASS battle string table found by its reader: the only run of >= 300 string-or-NULL words read as `sub #12; lsl #2; ldr [table]` (at 0x0814E6D0, 0x0814F6B8)
- PASS every battle string our code reads has a template
- PASS rotating gate tables and puzzles found by content: config word 0x0203A044 (the one EWRAM literal beside the arm layout's 2 literals); 2 loader pick(s) at 0x080FB8E2, 0x080FB8FA; puzzle type 1 = map key 0x010C in the type function 0x080FB7E8 (`ldrh [location]; cmp; b{eq,ne}; mov r0, #type`); puzzle type 2 = map key 0x081D in the type function 0x080FB7E8 (`ldrh [location]; cmp; b{eq,ne}; mov r0, #type`); map key 0x010C (group | num << 8) -> 12.1: 8 gates at 0x0858E8B0; map key 0x081D (group | num << 8) -> 29.8: 11 gates at 0x0858E8F0
- PASS battle prompt commands from the battle script's command table: gBattleScriptingCommandsTable 0x0831BD10: the only table with >= 248 Thumb pointers dispatched as `ldr =X; ldr [X]; ldrb; ldr =table; lsl #2; ldr [rA, rT]` (at 0x0803DE18, 0x0803E068, 0x0803E096, 0x080458BE); X = gBattlescriptCurrInstr 0x02024214; opcodes = the table slots in the engine's command order (data/pokeemerald_battle_script_cmds.json): yesnobox 0x67 -> 0x0804EBC0, yesnoboxlearnmove 0x5A -> 0x0804E038, yesnoboxstoplearningmove 0x5B -> 0x0804E3C8, trygivecaughtmonnick 0xF3 -> 0x08056BEC; endselectionscript 0x44 (the forfeit box: text rule); each prompt handler's pool holds gBattlescriptCurrInstr; gBattleCommunication 0x02024332: the one RAM word both yesnobox and trygivecaughtmonnick read a byte of at +0 (the state), and yesnobox at +1 (the cursor); gBattleScripting 0x02024474, learnMoveState at +0x1F: the one RAM word and offset both yesnoboxlearnmove and yesnoboxstoplearningmove read a byte at; state 1 = the yes/no input in all four (pokeemerald src/battle_script_commands.c Cmd_yesnobox, Cmd_yesnoboxlearnmove, Cmd_yesnoboxstoplearningmove, Cmd_trygivecaughtmonnick)
- PASS in-game trade table sIngameTrades: pret symbols f3ae088181bf583e55daf962a92bb46f4f1d07b7: sIngameTrades; entry 0 nickname DOTS, OT KOBE; 4 entries; entry layout pokeemerald struct InGameTrade: 60 bytes, nickname 11 bytes, species +0xC, OT id +0x18, requested species +0x38

## Notes

- wild variants 24.106: map 24.106 (Altering Cave) has 9 encounter headers; all kept under 'variants', index 0 = default
- hidden_item flags are FLAG_HIDDEN_ITEMS_START (0x1f4, a 1.9.3 prior, not anchored in this ROM) + the bg event's id: marked flag_basis "prior"
- static_missing: SUDOWOODO Lv40 (setwildbattle at 0x08242D28): a `setwildbattle` found by its bytes, followed by `setflag` then `dowildbattle` or `special`, that no map script reaches (game code runs it, e.g. a field effect): not extracted, its area unknown
- script warps: 241 edges from 284 warp commands (gate story), + 4 rides (the player hidden on a map and shown on another); crossing map sections: Dewford Town 0.11 -> Route 104 0.19; Dewford Town 0.11 -> Route 109 0.24; Dewford Town 0.11 -> Route 104 17.0; Route 101 0.16 -> Littleroot Town 1.4; Route 104 0.19 -> Dewford Town 0.11; Route 109 0.24 -> Dewford Town 0.11; Sootopolis City 0.7 -> Cave Of Origin 24.37; Mauville City 10.6 -> 25.24 25.24; Mauville City 10.6 -> 25.27 25.27; Mauville City 10.6 -> 25.60 25.60; Rustboro City 11.6 -> 25.24 25.24; Rustboro City 11.6 -> 25.27 25.27; Rustboro City 11.6 -> 25.60 25.60; Fortree City 12.3 -> 25.24 25.24; Fortree City 12.3 -> 25.27 25.27; Fortree City 12.3 -> 25.60 25.60; Lilycove City 13.10 -> 25.41 25.41; Lilycove City 13.10 -> Battle Frontier 26.4; Lilycove City 13.10 -> Faraway Island 26.56; Lilycove City 13.10 -> Birth Island 26.59; Lilycove City 13.10 -> Navel Rock 26.67; Lilycove City 13.10 -> Southern Island 26.9; Lilycove City 13.7 -> 25.24 25.24; Lilycove City 13.7 -> 25.27 25.27; Lilycove City 13.7 -> 25.60 25.60; Mossdeep City 14.4 -> 25.24 25.24; Mossdeep City 14.4 -> 25.27 25.27; Mossdeep City 14.4 -> 25.60 25.60; Sootopolis City 15.3 -> 25.24 25.24; Sootopolis City 15.3 -> 25.27 25.27; Sootopolis City 15.3 -> 25.60 25.60; Ever Grande City 16.13 -> 25.24 25.24; Ever Grande City 16.13 -> 25.27 25.27; Ever Grande City 16.13 -> 25.60 25.60; Ever Grande City 16.14 -> 25.24 25.24; Ever Grande City 16.14 -> 25.27 25.27; Ever Grande City 16.14 -> 25.60 25.60; Oldale Town 2.3 -> 25.24 25.24; Oldale Town 2.3 -> 25.27 25.27; Oldale Town 2.3 -> 25.60 25.60; Route 121 23.0 -> Safari Zone 26.3; Seafloor Cavern 24.36 -> Route 128 0.43; Mirage Tower 24.97 -> Route 111 0.26; 25.28 25.28 -> Lilycove City 13.4; 25.35 25.35 -> Lilycove City 13.4; 25.36 25.36 -> Lilycove City 13.4; 25.37 25.37 -> Lilycove City 13.4; 25.38 25.38 -> Lilycove City 13.4; 25.39 25.39 -> Lilycove City 13.4; 25.41 25.41 -> Lilycove City 13.10; 25.41 25.41 -> Slateport City 9.9; Safari Zone 26.3 -> Route 121 23.0; Battle Frontier 26.4 -> Lilycove City 13.10; Battle Frontier 26.4 -> Slateport City 9.9; Battle Frontier 26.54 -> 25.24 25.24; Battle Frontier 26.54 -> 25.27 25.27; Battle Frontier 26.54 -> 25.60 25.60; Faraway Island 26.56 -> Lilycove City 13.10; Birth Island 26.59 -> Lilycove City 13.10; Navel Rock 26.67 -> Lilycove City 13.10; Southern Island 26.9 -> Lilycove City 13.10; Dewford Town 3.2 -> 25.24 25.24; Dewford Town 3.2 -> 25.27 25.27; Dewford Town 3.2 -> 25.60 25.60; Lavaridge Town 4.6 -> 25.24 25.24; Lavaridge Town 4.6 -> 25.27 25.27; Lavaridge Town 4.6 -> 25.60 25.60; Fallarbor Town 5.5 -> 25.24 25.24; Fallarbor Town 5.5 -> 25.27 25.27; Fallarbor Town 5.5 -> 25.60 25.60; Verdanturf Town 6.5 -> 25.24 25.24; Verdanturf Town 6.5 -> 25.27 25.27; Verdanturf Town 6.5 -> 25.60 25.60; Pacifidlog Town 7.1 -> 25.24 25.24; Pacifidlog Town 7.1 -> 25.27 25.27; Pacifidlog Town 7.1 -> 25.60 25.60; Petalburg City 8.5 -> 25.24 25.24; Petalburg City 8.5 -> 25.27 25.27; Petalburg City 8.5 -> 25.60 25.60; Slateport City 9.12 -> 25.24 25.24; Slateport City 9.12 -> 25.27 25.27; Slateport City 9.12 -> 25.60 25.60; Slateport City 9.9 -> 25.41 25.41; Slateport City 9.9 -> Battle Frontier 26.4
- layout swaps (setmaplayoutindex): unconditional, the map built from that layout: Route 131 0.46 layout 319; conditional, base layout plus conditional doors: 0.26 layout 392, 0.45 layout 263, 0.45 layout 46, 0.7 layout 357, 1.4 layout 432, 15.13 layout 441, 24.46 layout 164, 24.46 layout 168, 24.47 layout 165, 24.47 layout 169, 24.79 layout 433, 24.80 layout 434, 24.81 layout 435, 24.82 layout 436, 24.84 layout 437, 24.85 layout 438
- world graph dropped 7 script_warp edge(s): destination tile in no region (e.g. Battle Frontier 26.6 at None 26.15 warp; Battle Frontier 26.6 at None 26.7 warp; Battle Frontier 26.23 at None 26.24 warp)
- world graph dropped 12 script_warp edge(s): no source region (e.g.  25.29 at None warp;  25.29 at None warp;  25.30 at None warp)
- world graph dropped 7 warp edge(s): warp tile off the map (e.g. Slateport City 0.1 at [40, 7] ; Slateport City 9.9 at [19, 15] ; Slateport City 9.9 at [20, 15] )
- team leaders and admins: boss_classes of the vanilla reference (pret trainers.h class ids, not read from this ROM): vanilla engine seed, not read from any ROM: pret/pokeemerald include/constants/trainers.h TRAINER_CLASS_AQUA_ADMIN 0xb, TRAINER_CLASS_AQUA_LEADER 0xd, TRAINER_CLASS_MAGMA_ADMIN 0x31, TRAINER_CLASS_MAGMA_LEADER 0x35 (the grunt classes TEAM_AQUA 0x3 and TEAM_MAGMA 0x9 are not bosses)
- unplaced (rematch): Tabitha (Magma Admin) 514 L40
- unplaced (rematch): Maxie (Magma Leader) 734 L44
- unplaced (rematch): Roxanne (Leader) 770 L37, 771 L42, 772 L47, 773 L52
- unplaced (rematch): Brawly (Leader) 774 L37, 775 L42, 776 L47, 777 L52
- unplaced (rematch): Wattson (Leader) 778 L40, 779 L45, 780 L50, 781 L55
- unplaced (rematch): Flannery (Leader) 782 L40, 783 L45, 784 L50, 785 L55
- unplaced (rematch): Norman (Leader) 786 L45, 787 L50, 788 L55, 789 L60
- unplaced (rematch): Winona (Leader) 790 L45, 791 L50, 792 L55, 793 L60
- unplaced (rematch): Tate&Liza (Leader) 794 L50, 795 L55, 796 L60, 797 L65
- unplaced (rematch): Juan (Leader) 798 L51, 799 L56, 800 L61, 801 L66
- HM badge requirements: Cut 1, Flash 2, Rock Smash 3, Strength 4, Surf 5, Fly 6, Dive 7, Waterfall 8 (profile mechanics.field_moves, which the world_graph step writes after this step: a first extraction uses the base reference's; its evidence says per move what was read)
- areas left on the level basis (no path from the start even with every gate open): jagged-pass, lavaridge-town, mt-chimney, new-mauville, magma-hideout, mossdeep-city, shoal-cave, aqua-hideout, route-124, route-126, route-129, route-130, route-133, route-125, route-127, route-131, route-132, route-128, seafloor-cavern, cave-of-origin, sky-pillar, sootopolis-city, victory-road, ever-grande-city, pacifidlog-town, underwater, underwater-51, underwater-52, underwater-53, underwater-54, underwater-69, sealed-chamber, underwater-79, inside-of-truck, secret-base, marine-cave, underwater-204, underwater-206, underwater-207, underwater-208
- ticket-gated area battle-frontier: segment 5; the warp script checks EON TICKET, given by object 4 at (1, 2) on Oldale Town 2.3 (script 0x08276B03, segment 0)
- ticket-gated area southern-island: segment 5; the warp script checks EON TICKET, given by object 4 at (1, 2) on Oldale Town 2.3 (script 0x08276B03, segment 0)
- ticket-gated area birth-island: segment 5; the warp script checks EON TICKET, given by object 4 at (1, 2) on Oldale Town 2.3 (script 0x08276B03, segment 0)
- ticket-gated area faraway-island: segment 5; the warp script checks EON TICKET, given by object 4 at (1, 2) on Oldale Town 2.3 (script 0x08276B03, segment 0)
- ticket-gated area navel-rock: segment 5; the warp script checks EON TICKET, given by object 4 at (1, 2) on Oldale Town 2.3 (script 0x08276B03, segment 0)
- reach segment = earliest possible (all warps and connections free; a boat is modelled only as a script that hides the player and shows him on another map; story-only blockers are not modelled); area `order` stays the confirmed/level order, `order_reach` is the reach order
- battle_text: no single pool string of the table's reader has trainer_intro's placeholders ('B_TRAINER1_CLASS', 'B_TRAINER1_NAME'): its rule keeps the fallback
- battle_text: no single pool string of the table's reader has two_trainers_intro's placeholders ('B_TRAINER1_CLASS', 'B_TRAINER1_NAME', 'B_TRAINER2_CLASS', 'B_TRAINER2_NAME'): its rule keeps the fallback
- phrase field.weather_start.a sandstorm kicked up 'A sandstorm kicked up!' is in no battle string of this ROM; nowhere in the ROM
- phrase field.weather_start.started to snow 'It started to snow!' is in no battle string of this ROM; nowhere in the ROM
- phrase field.weather_start.sunlight turned extremely harsh 'The sunlight turned\nextremely harsh!' is in no battle string of this ROM; nowhere in the ROM
- phrase field.weather_start.heavy rain began to fall 'A heavy rain began to fall!' is in no battle string of this ROM; nowhere in the ROM
- phrase field.weather_start.mysterious air current is protecting 'A mysterious air current is\nprotecting Flying-type Pokémon!' is in no battle string of this ROM; nowhere in the ROM
- phrase field.weather_continue.snow continues to fall 'Snow continues to fall.' is in no battle string of this ROM; nowhere in the ROM
- phrase field.weather_suppressed.the effects of weather disappeared 'The effects of weather\ndisappeared.' is in no battle string of this ROM; nowhere in the ROM
- phrase field.weather_end.the snow stopped 'The snow stopped.' is in no battle string of this ROM; nowhere in the ROM
- phrase field.weather_end.extreme sunlight faded 'The extreme sunlight faded.' is in no battle string of this ROM; nowhere in the ROM
- phrase field.weather_end.heavy rain has lifted 'The heavy rain has lifted!' is in no battle string of this ROM; nowhere in the ROM
- phrase field.weather_end.strong winds have dissipated 'The mysterious strong winds\nhave dissipated!' is in no battle string of this ROM; nowhere in the ROM
- phrase field.terrain_start.electric current runs across 'An electric current runs across\nthe battlefield!' is in no battle string of this ROM; nowhere in the ROM
- phrase field.terrain_start.grass grew to cover 'Grass grew to cover\nthe battlefield!' is in no battle string of this ROM; nowhere in the ROM
- phrase field.terrain_start.mist swirled about 'Mist swirled about\nthe battlefield!' is in no battle string of this ROM; nowhere in the ROM
- phrase field.terrain_start.the battlefield got weird 'The battlefield got weird!' is in no battle string of this ROM; nowhere in the ROM
- phrase field.terrain_end.the electricity disappeared 'The electricity disappeared\nfrom the battlefield.' is in no battle string of this ROM; nowhere in the ROM
- phrase field.terrain_end.the grass disappeared 'The grass disappeared\nfrom the battlefield.' is in no battle string of this ROM; nowhere in the ROM
- phrase field.terrain_end.the mist disappeared 'The mist disappeared\nfrom the battlefield.' is in no battle string of this ROM; nowhere in the ROM
- phrase field.terrain_end.the weirdness disappeared 'The weirdness disappeared\nfrom the battlefield.' is in no battle string of this ROM; nowhere in the ROM
- phrase field.terrain_end.the terrain returned to normal 'The terrain returned to\nnormal!' is in no battle string of this ROM; nowhere in the ROM
- phrase field.screen_start.tailwind blew from behind 'The tailwind blew from\nbehind' is in no battle string of this ROM; nowhere in the ROM
- phrase field.screen_end.tailwind petered out "team's tailwind\npetered out!" is in no battle string of this ROM; nowhere in the ROM
- phrase field.clear_screens.all screens on the field were cleansed 'All screens on the field were\ncleansed!' is in no battle string of this ROM; nowhere in the ROM
- phrase field.trick_start.twisted the dimensions 'twisted\nthe dimensions!' is in no battle string of this ROM; nowhere in the ROM
- phrase field.trick_start.the dimensions were twisted 'The dimensions were\ntwisted!' is in no battle string of this ROM; nowhere in the ROM
- phrase field.trick_end.twisted dimensions returned to normal 'The twisted dimensions returned to\nnormal!' is in no battle string of this ROM; nowhere in the ROM
- phrase conditions.torment.is tormented! 'is tormented!' is in no battle string of this ROM; nowhere in the ROM
- phrase conditions.infatuation.fell in love from the 'fell in love\nfrom the' is in no battle string of this ROM; nowhere in the ROM
- phrase conditions.octolock.can no longer escape because of 'can no longer escape\nbecause of' is in no battle string of this ROM; nowhere in the ROM
- phrase conditions.cant_escape.can no longer escape because of 'can no longer escape\nbecause of' is in no battle string of this ROM; nowhere in the ROM
- phrase conditions.no_retreat.can no longer escape because it used 'can no longer escape\nbecause it used' is in no battle string of this ROM; nowhere in the ROM
- phrase conditions.bound.got trapped by a snap trap 'got trapped\nby a snap trap!' is in no battle string of this ROM; nowhere in the ROM
- phrase conditions.bound.has been afflicted with an infestation 'has been afflicted\nwith an infestation by' is in no battle string of this ROM; nowhere in the ROM
- phrase conditions.bound.became trapped by swirling magma 'became\ntrapped by swirling magma!' is in no battle string of this ROM; nowhere in the ROM
- phrase conditions.aqua_ring.veil of water! 'veil of water!' is in no battle string of this ROM; nowhere in the ROM
- phrase conditions.salt_cure.is being salt cured! 'is being salt cured!' is in no battle string of this ROM; nowhere in the ROM
- phrase conditions.syrup_bomb.got covered in sticky syrup! 'in sticky syrup!' is in no battle string of this ROM; nowhere in the ROM
- phrase conditions.gastro_acid.ability was suppressed! 'ability\nwas suppressed!' is in no battle string of this ROM; nowhere in the ROM
- phrase conditions.smack_down.fell straight down! 'fell\nstraight down!' is in no battle string of this ROM; nowhere in the ROM
- phrase conditions.magnet_rise.levitated on electromagnetism! 'levitated on\nelectromagnetism!' is in no battle string of this ROM; nowhere in the ROM
- phrase conditions.telekinesis.was hurled into the air! 'was hurled\ninto the air!' is in no battle string of this ROM; nowhere in the ROM
- phrase conditions.heal_block.was prevented from healing! 'prevented from healing!' is in no battle string of this ROM; nowhere in the ROM
- phrase conditions.embargo.can't use items anymore! "can't use\nitems anymore!" is in no battle string of this ROM; nowhere in the ROM
- phrase conditions.laser_focus.concentrated intensely! 'concentrated intensely!' is in no battle string of this ROM; nowhere in the ROM
- phrase conditions.throat_chop.due to throat chop! 'due to Throat Chop!' is in no battle string of this ROM; nowhere in the ROM
- phrase conditions.power_trick.switched its attack and defense! 'Attack and Defense!' is in no battle string of this ROM; nowhere in the ROM
- phrase conditions.tar_shot.became weaker to fire! 'weaker to fire!' is in no battle string of this ROM; nowhere in the ROM
- phrase conditions.foresight.was identified! 'was\nidentified!' is in no battle string of this ROM; nowhere in the ROM
- phrase conditions.taunt.shook off the taunt! 'shook off\nthe taunt!' is in no battle string of this ROM; nowhere in the ROM
- phrase conditions.torment.tormented no more! 'tormented no more!' is in no battle string of this ROM; nowhere in the ROM
- phrase conditions.infatuation.got over its infatuation! 'its infatuation!' is in no battle string of this ROM; nowhere in the ROM
- phrase conditions.heal_block.cured of its heal block! 'its heal block!' is in no battle string of this ROM; nowhere in the ROM
- phrase conditions.embargo.can use items again! 'use items again!' is in no battle string of this ROM; nowhere in the ROM
- phrase conditions.throat_chop.can use sound-based moves again! 'sound-based moves again!' is in no battle string of this ROM; nowhere in the ROM
- phrase conditions.telekinesis.freed from the telekinesis! 'from the telekinesis!' is in no battle string of this ROM; nowhere in the ROM
- phrase conditions.toxic_spikes.poison spikes were scattered 'Poison Spikes were scattered all' is in no battle string of this ROM; nowhere in the ROM
- phrase conditions.stealth_rock.pointed stones float in the air 'Pointed stones float in the air' is in no battle string of this ROM; nowhere in the ROM
- phrase conditions.sticky_web.a sticky web spreads out 'A sticky web spreads out on the' is in no battle string of this ROM; nowhere in the ROM
- phrase conditions.steelsurge.sharp-pointed steel floats 'Sharp-pointed steel floats' is in no battle string of this ROM; nowhere in the ROM
- phrase conditions.spikes.spikes disappeared from the ground 'spikes disappeared from\nthe ground' is in no battle string of this ROM; nowhere in the ROM
- phrase conditions.toxic_spikes.poison spikes disappeared 'poison spikes disappeared' is in no battle string of this ROM; nowhere in the ROM
- phrase conditions.stealth_rock.pointed stones disappeared 'pointed stones disappeared' is in no battle string of this ROM; nowhere in the ROM
- phrase conditions.sticky_web.sticky web has disappeared 'sticky web has disappeared from' is in no battle string of this ROM; nowhere in the ROM
- phrase conditions.steelsurge.sharp steel disappeared 'sharp steel disappeared from' is in no battle string of this ROM; nowhere in the ROM
- phrase conditions.toxic_spikes.blew away toxic spikes! 'blew away\nToxic Spikes!' is in no battle string of this ROM; nowhere in the ROM
- phrase conditions.sticky_web.blew away sticky web! 'blew away\nSticky Web!' is in no battle string of this ROM; nowhere in the ROM
- phrase conditions.stealth_rock.blew away stealth rock! 'blew away\nStealth Rock!' is in no battle string of this ROM; nowhere in the ROM
- phrase conditions.steelsurge.blew away sharp steel! 'blew away\nsharp steel!' is in no battle string of this ROM; nowhere in the ROM
- phrase conditions.lucky_chant.from critical hits! 'from critical hits!' is in no battle string of this ROM; nowhere in the ROM
- phrase conditions.lucky_chant.lucky chant wore off! 'Lucky Chant\nwore off!' is in no battle string of this ROM; nowhere in the ROM
- phrase conditions.rainbow.a rainbow appeared in the sky 'A rainbow appeared in the sky' is in no battle string of this ROM; nowhere in the ROM
- phrase conditions.rainbow.rainbow on 'The rainbow on' is in no battle string of this ROM; nowhere in the ROM
- phrase conditions.sea_of_fire.a sea of fire enveloped 'A sea of fire enveloped' is in no battle string of this ROM; nowhere in the ROM
- phrase conditions.sea_of_fire.sea of fire around 'The sea of fire around' is in no battle string of this ROM; nowhere in the ROM
- phrase conditions.swamp.a swamp enveloped 'A swamp enveloped' is in no battle string of this ROM; nowhere in the ROM
- phrase conditions.swamp.swamp around 'The swamp around' is in no battle string of this ROM; nowhere in the ROM
- phrase conditions.gmax_vine_lash.team got trapped with vines! 'team got trapped\nwith vines!' is in no battle string of this ROM; nowhere in the ROM
- phrase conditions.gmax_cannonade.caught in a vortex of water! 'caught\nin a vortex of water!' is in no battle string of this ROM; nowhere in the ROM
- phrase conditions.gmax_wildfire.team was surrounded by flames! 'team was surrounded\nby flames!' is in no battle string of this ROM; nowhere in the ROM
- phrase conditions.gmax_volcalith.team was surrounded by rocks! 'team was surrounded\nby rocks!' is in no battle string of this ROM; nowhere in the ROM
- phrase conditions.gravity.gravity intensified! 'Gravity intensified!' is in no battle string of this ROM; nowhere in the ROM
- phrase conditions.gravity.gravity returned to normal! 'Gravity returned to normal!' is in no battle string of this ROM; nowhere in the ROM
- phrase conditions.wonder_room.defense and sp. def stats are swapped 'Defense and Sp. Def stats are swapped!' is in no battle string of this ROM; nowhere in the ROM
- phrase conditions.wonder_room.wonder room wore off 'Wonder Room wore off' is in no battle string of this ROM; nowhere in the ROM
- phrase conditions.magic_room.held items lose their effects 'held items lose their effects!' is in no battle string of this ROM; nowhere in the ROM
- phrase conditions.magic_room.hold items lost their effects 'Hold items lost their effects!' is in no battle string of this ROM; nowhere in the ROM
- phrase conditions.magic_room.magic room wore off 'Magic Room wore off' is in no battle string of this ROM; nowhere in the ROM
- phrase conditions.ion_deluge.a deluge of ions showers the battlefield! 'deluge of ions showers' is in no battle string of this ROM; nowhere in the ROM
- phrase conditions.fairy_lock.no one will be able to run away during the next turn! 'No one will be able to run away' is in no battle string of this ROM; nowhere in the ROM
- phrase conditions.water_sport.the effects of water sport have faded. 'The effects of Water Sport have faded.' is in no battle string of this ROM; nowhere in the ROM
- phrase conditions.mud_sport.the effects of mud sport have faded. 'The effects of Mud Sport have faded.' is in no battle string of this ROM; nowhere in the ROM
- phrase conditions.vanished.vanished instantly! 'vanished\ninstantly!' is in no battle string of this ROM; nowhere in the ROM
- phrase conditions.switch_in.sent out 'sent\nout' is in no battle string of this ROM; its bytes are at 0x085CBBED, outside the battle strings
- phrase conditions.switch_in.go for it, 'Go for it,' is in no battle string of this ROM; its bytes are at 0x081E6936, outside the battle strings
- phrase conditions.switch_in.get 'em, "Get 'em," is in no battle string of this ROM; its bytes are at 0x085CBCD8, outside the battle strings
- phrase conditions.switch_out.withdrew 'withdrew' is in no battle string of this ROM; its bytes are at 0x085CBD58, outside the battle strings
- phrase conditions.switch_out.come back! 'come back!' is in no battle string of this ROM; its bytes are at 0x082525F7, outside the battle strings

## Tables

### map_groups
- addr: 0x08486578
- evidence: 34 consecutive pointers at 0x08486578, each to an array of map-header pointers; 518 headers all with a layout pointer (width/height 1..1024) and an events pointer in ROM or 0
- groups: 34
- maps: 518

### region_map_names
- addr: 0x085A147C
- stride: 8
- count: 213
- evidence: entry 'LITTLEROOT TOWN' at 0x085a147c followed by 'OLDALE TOWN'; table = 213 valid {x,y,w,h,name*} entries from 0x085a147c; Littleroot is index 0

### trainers
- count: 855
- stride: 40
- evidence: pret symbols f3ae088181bf583e55daf962a92bb46f4f1d07b7: gTrainers
- evidence: pokeemerald struct Trainer (40 bytes, layout_pokeemerald.json); party mon 8 or 16 bytes by partyFlags; count 855 = TRAINERS_COUNT

### trainer_class_names
- addr: 0x0830FCD4
- stride: 13
- count: 66
- evidence: pret symbols f3ae088181bf583e55daf962a92bb46f4f1d07b7: gTrainerClassNames
- evidence: class 31 (SIDNEY's) = ELITE FOUR, class 32 (ROXANNE's) = LEADER; inline 13-byte names

### std_scripts
- addr: 0x081DC2A0
- count: 11
- evidence: 11 script pointers at 0x081dc2a0; entries 2-5 decode to the std msgbox NPC/Sign/Default/YesNo scripts

### static_mon_special
- addr: 0x000001E2
- evidence: special 0x1e2 follows `setvar 0x8004 species; setvar 0x8005 level; setvar 0x8006 item` in 6 places with 6 distinct species

### tile_attributes
- addr: 0x08486EFC
- count: 240
- encounter: [2, 3, 5, 6, 8, 11, 16, 17, 18, 21, 34, 36, 37, 42]
- surfable: [16, 17, 18, 19, 20, 21, 25, 34, 42, 80, 81, 82, 83, 108, 109, 111]
- basis: the one 4-aligned table of bytes 0..7 with MB_NORMAL bits 0-1 clear, tall/long grass bit 0, surfable water bit 1, and a literal-pool word pointing at it (2 words, first at 0x08088e08)

### maps
- count: 518
- evidence: map headers read through gMapGroups; mapsec name from gRegionMapEntries

### wild_headers
- addr: 0x08552D48
- stride: 20
- count: 124
- evidence: pret symbols f3ae088181bf583e55daf962a92bb46f4f1d07b7: gWildMonHeaders; 124 entries of 20 bytes naming valid maps up to the group-0xFF terminator, Route 101 land a valid 12-slot info; fields land, water, rock_smash, fishing (pokeemerald include/wild_encounter.h:19)
- decoded: 116

### scripts
- events: 1262
- events badge: 8
- events gift_item: 254
- events gift_mon: 11
- events hidden_item: 112
- events item_ball: 162
- events shop: 27
- events static_mon: 20
- events trainer_battle: 668
- evidence: objects, coord/bg events and map-script tables walked with the event-script decoder

### learnsets
- species: 411
- tm_hm_moves: 58
- note: gTMHMLearnsets bits -> sTMHMMoves, sTutorLearnsets bits -> gTutorMoves; teachable = tm + tutor

### species.json
- species: 386
- families: 202
- evidence: growth_rate @+0x13, exp_yield @+0x9: checked against the anchor species above
- evidence: priors (layout_pokeemerald.json, not anchored): types, catch rate, gender, abilities

### world_graph
- nodes: 7390
- nodes land: 2739
- nodes water: 4651
- edges: 8512
- edges connection: 344
- edges gate: 6796
- edges script_warp: 185
- edges warp: 1187
- gate acro: 44
- gate current: 4757
- gate cut: 68
- gate dive: 90
- gate flag_clear: 218
- gate free (water to land): 453
- gate item: 4
- gate ledge: 102
- gate mach: 120
- gate rock_smash: 30
- gate slope: 4
- gate strength: 158
- gate surf: 730
- gate waterfall: 18
- dropped: 26
- objects that never move (solid): 928
- item balls (gate item_ball:<flag>): 0
- step triggers turning back without an item (gate item:<id>): 10
- connections with no walkable edge tile pair: 10
- ledge hops inside one region: 221
- gate clusters mixing gates: 8
- warp events on a tile that takes no warp (landing points only): 62
- warps under a prompt door (the door's edge replaces them): 12
- warps with a dynamic destination (warp id 0xFF or map 127.127): 45
- script warps: 241
- rides: 4
- prompt doors: 20
- dive warps (setdivewarp): 16
- layouts: {'0.46': 319}
- layout swaps behind a condition (base layout, conditional doors): ['0.26 layout 392', '0.45 layout 263', '0.45 layout 46', '0.7 layout 357', '1.4 layout 432', '15.13 layout 441', '24.46 layout 164', '24.46 layout 168', '24.47 layout 165', '24.47 layout 169', '24.79 layout 433', '24.80 layout 434', '24.81 layout 435', '24.82 layout 436', '24.84 layout 437', '24.85 layout 438']
- script warp commands found: 284
- setdivewarp map scripts: [{'map': '0.7', 'dest': [24, 5], 'warp_id': 255, 'xy': [9, 6], 'on': 5, 'script': '0x081E590B'}, {'map': '0.49', 'dest': [24, 69], 'warp_id': 255, 'xy': [8, 6], 'on': 5, 'script': '0x081F764A'}, {'map': '24.5', 'dest': [0, 7], 'warp_id': 255, 'xy': [29, 53], 'on': 5, 'script': '0x0822D952'}, {'map': '24.26', 'dest': [24, 27], 'warp_id': 255, 'xy': [10, 17], 'on': 5, 'script': '0x082343D3'}, {'map': '24.27', 'dest': [24, 26], 'warp_id': 255, 'xy': [6, 5], 'on': 5, 'script': '0x08234474'}, {'map': '24.57', 'dest': [24, 60], 'warp_id': 255, 'xy': [5, 4], 'on': 5, 'script': '0x08237D8F'}, {'map': '24.58', 'dest': [24, 64], 'warp_id': 255, 'xy': [17, 4], 'on': 5, 'script': '0x08237FBD'}, {'map': '24.60', 'dest': [24, 65], 'warp_id': 255, 'xy': [0, 10], 'on': 5, 'script': '0x0823809C'}, {'map': '24.64', 'dest': [24, 58], 'warp_id': 255, 'xy': [13, 7], 'on': 5, 'script': '0x08238963'}, {'map': '24.65', 'dest': [24, 60], 'warp_id': 255, 'xy': [5, 4], 'on': 5, 'script': '0x08238977'}, {'map': '24.69', 'dest': [0, 49], 'warp_id': 255, 'xy': [60, 31], 'on': 5, 'script': '0x082390BB'}, {'map': '24.70', 'dest': [24, 71], 'warp_id': 255, 'xy': [10, 19], 'on': 6, 'script': '0x082390CA'}, {'map': '24.70', 'dest': [0, 49], 'warp_id': 255, 'xy': [60, 31], 'on': 6, 'script': '0x082390CA'}, {'map': '24.71', 'dest': [24, 70], 'warp_id': 255, 'xy': [12, 44], 'on': 5, 'script': '0x08239116'}, {'map': '24.101', 'dest': [24, 102], 'warp_id': 255, 'xy': [10, 17], 'on': 5, 'script': '0x0823AFC7'}, {'map': '24.102', 'dest': [24, 101], 'warp_id': 255, 'xy': [9, 6], 'on': 5, 'script': '0x0823AFD6'}]
- item-ball scripts: 0
- objects moved by scripts: {'0.0': [2, 3, 5, 6, 7, 8, 9, 255], '0.1': [1, 2, 3, 5, 6, 7, 8, 9, 10, 11, 18, 19, 26, 27, 28, 29, 30, 31, 33, 35, 255], '0.2': [6, 7, 9, 11, 255], '0.3': [7, 8, 9, 10, 12, 14, 15, 255], '0.4': [7], '0.5': [10, 11, 17, 19, 20], '0.6': [6, 7, 10, 11, 12, 13, 14, 16, 255], '0.7': [1, 2, 3, 4, 5, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 127, 255], '0.9': [1, 4, 7, 8, 255], '0.10': [2, 3, 4, 255], '0.11': [2, 4, 255], '0.12': [7, 8, 255], '0.14': [2], '0.16': [2, 4, 255], '0.17': [6], '0.18': [2, 13, 14, 15, 20, 255], '0.19': [2, 7, 8, 21, 27, 29, 30, 31, 34, 255], '0.20': [5], '0.21': [5], '0.23': [7], '0.24': [1, 2, 10, 14, 15, 23, 255], '0.25': [19, 20, 21, 22, 23, 24, 25, 28, 29, 35, 36], '0.26': [1, 2, 3, 4, 15, 16, 18, 25, 26, 27, 33, 42, 45, 46, 255, 32772, 32773], '0.27': [1, 6, 12], '0.28': [6, 7, 12], '0.29': [9, 10, 11, 18, 19, 20, 21, 26], '0.30': [10, 11, 12, 15, 16, 22, 23], '0.31': [4, 5, 7, 8, 11, 12, 14, 15, 19, 20, 21, 22, 25, 26, 255], '0.32': [3, 14, 15, 16], '0.33': [12, 19, 20, 255, 32772, 32773], '0.34': [16, 17, 18, 19, 20, 21, 22, 23, 24, 25, 32, 35, 36, 41, 42, 43, 255, 32783], '0.35': [16, 21, 22, 28, 29, 30, 31, 32, 33, 36, 37, 38, 39, 40, 41, 44, 255, 32772, 32773, 32783], '0.36': [12, 13, 14, 15, 16, 21, 22, 28, 29], '0.38': [18, 19, 20, 21, 32, 33, 40, 43], '0.39': [6, 7, 8], '0.40': [10], '0.41': [5], '0.42': [3, 4, 11], '0.43': [3, 4, 5, 255], '0.47': [3, 10], '0.48': [4, 5, 10], '0.49': [10, 11], '1.0': [1, 4, 7, 255, 32772, 32773, 32777, 32778], '1.1': [1, 255, 32776], '1.2': [1, 4, 7, 255, 32772, 32773, 32777, 32778], '1.3': [1, 255, 32776], '1.4': [1, 2, 3, 4, 5, 6, 255], '2.2': [32779], '2.3': [1, 3, 255, 32775], '3.1': [32779], '3.2': [1, 3, 255, 32775], '3.4': [4, 5, 7, 8, 255], '4.5': [32779], '4.6': [1, 3, 255, 32775], '5.1': [1, 255], '5.2': [1, 255], '5.3': [1, 2, 3], '5.4': [4, 32779], '5.5': [1, 3, 255, 32775], '5.7': [1], '6.0': [1, 255], '6.1': [1, 255], '6.2': [1, 2, 3, 255], '6.4': [32779], '6.5': [1, 3, 255, 32775], '7.0': [32779], '7.1': [1, 3, 255, 32775], '8.1': [1, 10, 11, 255], '8.4': [32779], '8.5': [1, 3, 255, 32775], '9.0': [1], '9.2': [1, 255], '9.3': [1, 255], '9.4': [2, 3], '9.6': [4], '9.7': [13, 255], '9.8': [1, 2, 3, 4, 7, 255], '9.9': [1, 4, 6, 7, 8, 255, 32772], '9.11': [32779], '9.12': [1, 3, 255, 32775], '10.3': [6, 7, 8, 10, 11, 12], '10.4': [1], '10.5': [32779], '10.6': [1, 3, 255, 32775], '11.0': [2], '11.1': [5], '11.2': [1, 2, 3, 255], '11.4': [6], '11.5': [32779], '11.6': [1, 3, 255, 32775], '11.9': [6], '12.2': [32779], '12.3': [1, 3, 255, 32775], '12.7': [2, 3], '13.0': [1, 255], '13.2': [2, 8, 255], '13.3': [1, 255], '13.4': [1, 2, 3, 4, 9, 10, 11, 16, 17, 20, 21, 22, 24, 237, 238, 239, 240, 255, 32776], '13.5': [4, 5, 6, 7, 8, 9, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20, 21, 22, 23, 24, 25, 26, 27, 28, 29, 30, 31], '13.6': [4, 5, 32779], '13.7': [1, 3, 255, 32775], '13.9': [1, 2, 3, 4, 5, 6, 7, 8, 255], '13.10': [1, 4, 5, 255, 32772], '13.11': [1], '13.14': [2, 6], '13.16': [2], '13.20': [7], '13.22': [1], '14.2': [3], '14.3': [32779], '14.4': [1, 3, 255, 32775], '14.7': [1, 2], '14.9': [1, 2, 3, 4, 5, 9, 11], '14.10': [1, 2, 3, 4, 5, 6, 7, 8, 9, 255], '14.11': [1, 255, 32775], '15.0': [255], '15.2': [32779], '15.3': [1, 3, 255, 32775], '15.13': [1, 255], '15.14': [255], '16.0': [255], '16.1': [255], '16.2': [255], '16.3': [255], '16.4': [1, 2, 3, 255], '16.10': [3, 4, 255, 32779], '16.11': [1, 255], '16.12': [4, 32779], '16.13': [1, 3, 255, 32775], '16.14': [1, 3, 255, 32775], '17.0': [1, 2], '17.1': [1], '18.0': [32776], '19.0': [1, 255], '19.1': [1, 255], '20.1': [1, 255], '22.0': [1], '23.0': [255], '24.0': [1, 2, 3, 4, 5, 6, 7, 8, 9, 255], '24.3': [1], '24.4': [1, 2, 3, 4, 5, 6, 7, 8, 10, 255], '24.6': [1, 32783], '24.7': [2], '24.8': [1, 255], '24.9': [1, 2, 3, 4, 5, 6, 7, 8, 9], '24.10': [1, 255], '24.11': [1, 2, 3, 4, 5, 6, 7, 12, 255], '24.12': [1, 2, 3, 22, 29, 255], '24.13': [3, 5], '24.14': [1, 8], '24.16': [2, 255], '24.17': [3], '24.18': [2], '24.19': [2], '24.20': [2], '24.21': [1, 2], '24.22': [2, 3, 4, 5, 6, 7, 8, 255], '24.24': [3, 5, 6, 7, 8, 32783], '24.25': [3, 32776, 32777], '24.27': [1], '24.28': [3], '24.29': [6, 7], '24.32': [4, 5], '24.36': [1, 6, 7, 255, 32772, 32773, 32774, 32775], '24.42': [1], '24.43': [4, 5, 6, 255], '24.44': [8, 9, 10, 11, 12, 17, 18, 19], '24.45': [5], '24.46': [1], '24.47': [1], '24.48': [1], '24.52': [255], '24.53': [1, 2, 3, 4, 5, 6, 7, 8, 32783], '24.56': [2], '24.58': [2], '24.59': [2], '24.61': [1], '24.62': [3], '24.63': [2], '24.66': [1, 2, 3, 4], '24.67': [1, 32783], '24.68': [1, 32783], '24.73': [1], '24.78': [1, 255], '24.80': [255], '24.82': [255], '24.83': [1, 2], '24.85': [1, 2, 127, 255, 32783], '24.86': [2], '24.88': [3, 6], '24.89': [3], '24.90': [2], '24.91': [1, 2, 3, 4, 5, 6, 7, 8, 255], '24.92': [1], '24.95': [255], '24.96': [1, 2, 255], '24.97': [1, 2, 3], '24.98': [1], '24.99': [1], '24.100': [1], '24.103': [1, 255, 32783], '24.105': [1, 255, 32783], '24.107': [1], '25.0': [255], '25.1': [255], '25.2': [255], '25.3': [255], '25.4': [255], '25.5': [255], '25.6': [255], '25.7': [255], '25.8': [255], '25.9': [255], '25.10': [255], '25.11': [255], '25.12': [255], '25.13': [255], '25.14': [255], '25.15': [255], '25.16': [255], '25.17': [255], '25.18': [255], '25.19': [255], '25.20': [255], '25.21': [255], '25.22': [255], '25.23': [255], '25.28': [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16387, 32779], '25.29': [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16387, 32779], '25.30': [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16387, 32779], '25.31': [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16387, 32779], '25.32': [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16387, 32779], '25.33': [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16387, 32779], '25.34': [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16387, 32779], '25.35': [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16387, 32779], '25.36': [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16387, 32779], '25.37': [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16387, 32779], '25.38': [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16387, 32779], '25.39': [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16387, 32779], '25.41': [1, 5, 255], '25.44': [5, 6, 7], '25.45': [5, 6, 7], '25.46': [5, 6, 7], '25.47': [5, 6, 7], '25.48': [5, 6, 7], '25.49': [5, 6, 7], '25.50': [5, 6, 7], '25.51': [5, 6, 7], '25.52': [5, 6, 7], '25.53': [5, 6, 7], '25.54': [5, 6, 7], '25.55': [5, 6, 7], '25.56': [5, 6, 7], '25.57': [5, 6, 7], '25.58': [5, 6, 7], '25.59': [5, 6, 7], '25.60': [2, 3, 4, 5, 6, 7, 8, 9], '26.0': [2], '26.1': [3, 4, 5, 6, 7, 8, 9], '26.2': [2], '26.3': [1, 255], '26.4': [3, 9, 10, 12, 14, 18, 23, 255, 32772], '26.5': [1, 6, 7, 8, 9, 255, 32783], '26.6': [1, 255], '26.7': [1, 255], '26.8': [1, 2, 3, 255], '26.9': [1, 255, 32772], '26.10': [2, 127, 32783], '26.12': [3, 5, 6, 7, 8, 9], '26.13': [4], '26.14': [14, 32783], '26.15': [1, 2, 3, 4, 5, 6, 7, 8, 9, 255], '26.16': [1, 2, 3, 4], '26.17': [1, 2, 3, 4, 5, 6], '26.18': [1, 6, 255], '26.19': [1, 255], '26.20': [1, 255], '26.21': [1, 2, 6, 9, 13, 15, 255], '26.22': [1, 6, 255, 32783], '26.23': [1, 255], '26.24': [1, 2, 3, 4, 5, 255], '26.25': [1, 2, 255], '26.27': [1, 2, 127, 255], '26.28': [1, 255], '26.29': [1, 255], '26.30': [1, 2, 3, 4, 5, 7, 8, 9, 255], '26.31': [1, 6, 255, 32783], '26.32': [1, 255], '26.33': [1, 2, 3, 4, 5, 6, 7, 8, 255], '26.34': [1, 255], '26.35': [1, 255], '26.36': [2, 255], '26.37': [1, 2, 127, 255], '26.38': [1], '26.39': [255], '26.44': [1, 2, 3, 4], '26.46': [1], '26.50': [1, 2, 4, 255], '26.53': [32779], '26.54': [1, 3, 255, 32775], '26.55': [2], '26.56': [1, 255, 32772], '26.57': [1, 32783], '26.58': [1, 2], '26.59': [1, 255, 32772], '26.60': [255, 32779], '26.67': [1, 255, 32772], '26.75': [1, 127, 32783], '26.87': [1], '26.88': [1, 255], '29.0': [1, 255], '29.1': [1, 255], '29.3': [4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15], '29.4': [4, 5], '29.5': [4, 5, 6, 7], '29.6': [4], '29.7': [1, 2, 3, 4, 5], '29.8': [4], '29.9': [4], '29.10': [4], '29.11': [255], '29.12': [255], '32.0': [5], '32.1': [1, 2, 3, 5, 7, 8, 255]}
- step trigger gates: {'0.26': [[11, 61, 3, 279], [12, 61, 3, 279], [13, 61, 3, 279], [12, 44, 3, 279], [13, 43, 3, 279], [14, 42, 3, 279], [16, 40, 3, 279], [14, 61, 3, 279], [17, 39, 3, 279], [18, 38, 3, 279]]}
- region_rules: 8
- json: indented
- evidence: obstacle script 0x082908BA = strength: used by 59 object events; walked, it checks badge flag 0x86A (badge 4, mechanics.badge_flags) and Strength by checkpartymove, sets a field-effect argument
- evidence: obstacle script 0x082907A6 = rock_smash: used by 44 object events; walked, it checks badge flag 0x869 (badge 3, mechanics.badge_flags) and Rock Smash by checkpartymove, sets a field-effect argument
- evidence: obstacle script 0x082906BB = cut: used by 33 object events; walked, it checks badge flag 0x867 (badge 1, mechanics.badge_flags) and Cut by checkpartymove, sets a field-effect argument
- evidence: field moves (profile mechanics.field_moves): rule party_knows; badges Cut 1, Flash 2, Rock Smash 3, Strength 4, Surf 5, Fly 6, Dive 7, Waterfall 8
- evidence: field move Cut: obstacle script 0x082906BB checkflag 0x867 = badge 1 (mechanics.badge_flags)
- evidence: field move Flash: base reference, not read from this ROM
- evidence: field move Rock Smash: obstacle script 0x082907A6 checkflag 0x869 = badge 3 (mechanics.badge_flags)
- evidence: field move Strength: obstacle script 0x082908BA checkflag 0x86A = badge 4 (mechanics.badge_flags)
- evidence: field move Surf: base reference, not read from this ROM
- evidence: field move Fly: base reference, not read from this ROM
- evidence: field move Dive: base reference, not read from this ROM
- evidence: field move Waterfall: base reference, not read from this ROM
- evidence: field move rule: party_knows: every obstacle script (3) makes the check checkpartymove; taken for every field move (the Surf, Waterfall and Dive checks in game code are not read)
- evidence: gates: surf = land/water adjacency by tile behaviour; waterfall = waterfall-behaviour tiles; ledge = jump tiles (one-way); flag_clear:<n> = non-obstacle object with flagId n on a tile that splits a region; item_ball:<n> = an item ball with flagId n (picked up, it is gone); item:<id> = step triggers whose script pushes the player back unless the bag holds item id (triggers.py); an object with no flagId whose movement type never moves (navigator.STILL_TYPES) is solid unless a script of its map moves or removes it (applymovement / setobjectxy / setobjectxyperm / removeobject, notes 'objects moved by scripts')

### story
- areas: 99
- segments: 13
- bosses: 85

### items
- items.json entries: 376
- with a source: 238
- struct: vanilla struct Item, 44 bytes, offsets from layout_pokeemerald.json
- effects decoded: none: vanilla item effects live in gItemEffectTable (not read); effect is {} for every item
- tm moves: sTMHMMoves, the TM/HM pocket items in id order

### places
- pokemon centers: 18
- center PCs: 18
- marts: 23
- signs with text: 369
- centers in: ['Battle Frontier 26.53', 'Dewford Town 3.1', 'Ever Grande City 16.10', 'Ever Grande City 16.12', 'Fallarbor Town 5.4', 'Fortree City 12.2', 'Lavaridge Town 4.5', 'Lilycove City 13.6', 'Mauville City 10.5', 'Mossdeep City 14.3', 'Oldale Town 2.2', 'Pacifidlog Town 7.0', 'Petalburg City 8.4', 'Rustboro City 11.5', 'Slateport City 9.11', 'Sootopolis City 15.2', 'Trainer Hill 26.60', 'Verdanturf Town 6.4']
- nurse call: 0x0827191E
- maps skipped (unreadable header): []
- marts on an outdoor map (stalls, `outdoor`): 2
- evidence: nurse scripts: 18 object scripts call 0x0827191E at their start (18 object events); that script starts field effect 25 and awaits it, then calls special 0 (heal) and counts game stat 15
- evidence: PCs: map tiles whose metatile behaviour is MB_PC (0x83) on the Center maps
- evidence: marts: objects whose script reaches pokemart (script_events shop); `outdoor`: on a map with connections; `when`: the flag / variable / item checks every path to its pokemart passes (a shop open only after a story step)

### reach
- areas: 99
- on reach (free pass or earlier story path): 41
- on level basis (no path): 40
- on reach+levels (story edges only): 13
- event-only: 0
- ticket-gated (script warp whose script checks a ticket given somewhere reachable): 5
- first segment changed: 34
- nodes reached: 339
- of: 7390
- moves usable from segment: Cut 1, Dive None, Flash 5, Fly 6, Mach Bike 5, Rock Smash 5, Strength 4, Surf 5, Waterfall None, flag:1 0, flag:147 0, flag:149 None, flag:158 None, flag:189 5, flag:2 5, flag:2145 0, flag:260 None, flag:307 None, flag:308 None, flag:309 None, flag:338 None, flag:93 None, item:279 None, the Acro Bike None
- evidence: start = node 0.16:0 (largest land region, 233 tiles) on map 0.16, the first map of area route-101, the first in the level-based order
- evidence: two passes: free (script_warp and flag_clear edges closed, but a script warp checking only flags that scripts on reachable maps set opens then) and story (open); an area reachable only through story edges gets max(story segment, level estimate) (basis reach+levels); the earlier candidate wins
- evidence: gates: a move is open from the segment where its badge is owned and its HM item is obtainable on a map reachable by then; ledge, water-to-land and flag_clear edges are open (story flags are not simulated: a flag_clear edge may be a harmless NPC or a story blocker)
- evidence: HM badges from profile mechanics.field_moves: Cut 1 (obstacle script 0x082906BB checkflag 0x867 = badge 1 (mechanics.badge_flags)); Flash 2 (base reference, not read from this ROM); Rock Smash 3 (obstacle script 0x082907A6 checkflag 0x869 = badge 3 (mechanics.badge_flags)); Strength 4 (obstacle script 0x082908BA checkflag 0x86A = badge 4 (mechanics.badge_flags)); Surf 5 (base reference, not read from this ROM); Fly 6 (base reference, not read from this ROM); Dive 7 (base reference, not read from this ROM); Waterfall 8 (base reference, not read from this ROM)

### Reach vs levels conflicts
- count: 111
- areas: 39
- methods: 72
- evidence: granite-cave: level 0, reach 5 (no path without Surf among the ways no story event holds closed)
- evidence: slateport-city: level 0, reach 5 (no path without Surf among the ways no story event holds closed)
- evidence: mauville-city: level 1, reach 5 (no path without Surf among the ways no story event holds closed)
- evidence: fiery-path: level 1, reach 5 (no path without Strength, Surf among the ways no story event holds closed)
- evidence: route-117: level 1, reach 5 (no path without Surf among the ways no story event holds closed)
- evidence: route-112: level 1, reach 5 (no path without Surf among the ways no story event holds closed)
- evidence: dewford-town: level 1, reach 5 (no path without Surf among the ways no story event holds closed)
- evidence: route-113: level 1, reach 5 (no path without Surf among the ways no story event holds closed)
- evidence: route-114: level 2, reach 5 (no path without Surf among the ways no story event holds closed)
- evidence: mirage-tower: level 2, reach 5 (every way is closed by item:279, whose opening is not placed: no earlier than segment 5, where that way is first reached)
- evidence: route-105: level 3, reach 5 (no path without Surf among the ways no story event holds closed)
- evidence: route-106: level 3, reach 5 (no path without Surf among the ways no story event holds closed)
- evidence: route-108: level 3, reach 5 (no path without Surf among the ways no story event holds closed)
- evidence: abandoned-ship: level 3, reach 5 (no path without Surf among the ways no story event holds closed)
- evidence: route-107: level 3, reach 5 (no path without Surf among the ways no story event holds closed)
- evidence: route-109: level 3, reach 5 (no path without Surf among the ways no story event holds closed)
- evidence: route-119: level 3, reach 5 (no path without Surf among the ways no story event holds closed)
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
- evidence: artisan-cave: level 9, reach 5 (every way is closed by waterfall, whose opening is not placed: no earlier than segment 5, where that way is first reached)
- evidence: meteor-falls: level 12, reach 5 (a story script offered by a hidden object or run behind a game variable (when it runs is not read) may reach it at segment 3)
- evidence: fallarbor-town: level 12, reach 5 (a story script offered by a hidden object or run behind a game variable (when it runs is not read) may reach it at segment 3)
- evidence: verdanturf-town: level 12, reach 5 (a story script offered by a hidden object or run behind a game variable (when it runs is not read) may reach it at segment 0)
- evidence: battle-frontier: level 12, reach 5 (a story script offered by a hidden object or run behind a game variable (when it runs is not read) may reach it at segment 0)
- evidence: southern-island: level 12, reach 5 (a story script offered by a hidden object or run behind a game variable (when it runs is not read) may reach it at segment 0)
- evidence: desert-ruins: level 12, reach 5 (every way is closed by item:279, whose opening is not placed: no earlier than segment 5, where that way is first reached)
- evidence: ancient-tomb: level 12, reach 12 (a story script offered by a hidden object or run behind a game variable (when it runs is not read) may reach it at segment 0)
- evidence: birth-island: level 12, reach 5 (a story script offered by a hidden object or run behind a game variable (when it runs is not read) may reach it at segment 0)
- evidence: faraway-island: level 12, reach 5 (a story script offered by a hidden object or run behind a game variable (when it runs is not read) may reach it at segment 0)
- evidence: navel-rock: level 12, reach 5 (a story script offered by a hidden object or run behind a game variable (when it runs is not read) may reach it at segment 0)
- evidence: trainer-hill: level 12, reach 5 (a story script offered by a hidden object or run behind a game variable (when it runs is not read) may reach it at segment 0)
- evidence: route-103 old_rod: level 1, reach 5 (a story script offered by a hidden object or run behind a game variable (when it runs is not read) may reach it at segment 0)
- evidence: route-103 good_rod: level 6, reach 5 (a story script offered by a hidden object or run behind a game variable (when it runs is not read) may reach it at segment 0)
- evidence: route-102 old_rod: level 1, reach 5 (a story script offered by a hidden object or run behind a game variable (when it runs is not read) may reach it at segment 0)
- evidence: route-102 good_rod: level 6, reach 5 (a story script offered by a hidden object or run behind a game variable (when it runs is not read) may reach it at segment 0)
- evidence: route-104 old_rod: level 1, reach 5 (a story script offered by a hidden object or run behind a game variable (when it runs is not read) may reach it at segment 0)
- evidence: route-104 good_rod: level 6, reach 5 (a story script offered by a hidden object or run behind a game variable (when it runs is not read) may reach it at segment 0)
- evidence: granite-cave land: level 0, reach 5 (no path without Surf among the ways no story event holds closed)
- evidence: granite-cave rock_smash: level 3, reach 5 (no path without Rock Smash, Surf among the ways no story event holds closed)
- evidence: slateport-city old_rod: level 1, reach 5 (no path without Surf among the ways no story event holds closed)
- evidence: slateport-city good_rod: level 6, reach 5 (a story script offered by a hidden object or run behind a game variable (when it runs is not read) may reach it at segment 0)
- evidence: fiery-path land: level 1, reach 5 (no path without Strength, Surf among the ways no story event holds closed)
- evidence: route-117 land: level 1, reach 5 (no path without Surf among the ways no story event holds closed)
- evidence: route-117 old_rod: level 1, reach 5 (no path without Surf among the ways no story event holds closed)
- evidence: route-117 good_rod: level 6, reach 5 (a story script offered by a hidden object or run behind a game variable (when it runs is not read) may reach it at segment 0)
- evidence: route-112 land: level 1, reach 5 (no path without Surf among the ways no story event holds closed)
- evidence: dewford-town old_rod: level 1, reach 5 (no path without Surf among the ways no story event holds closed)
- evidence: dewford-town good_rod: level 6, reach 5 (a story script offered by a hidden object or run behind a game variable (when it runs is not read) may reach it at segment 0)
- evidence: route-113 land: level 1, reach 5 (no path without Surf among the ways no story event holds closed)
- evidence: route-114 land: level 2, reach 5 (no path without Surf among the ways no story event holds closed)
- evidence: route-114 rock_smash: level 3, reach 5 (no path without Rock Smash, Surf among the ways no story event holds closed)
- evidence: route-114 old_rod: level 2, reach 5 (no path without Surf among the ways no story event holds closed)
- evidence: route-114 good_rod: level 6, reach 5 (a story script offered by a hidden object or run behind a game variable (when it runs is not read) may reach it at segment 3)
- evidence: route-114 super_rod: level 5, reach 5 (every way is closed by waterfall, whose opening is not placed: no earlier than segment 5, where that way is first reached)
- evidence: mirage-tower land: level 2, reach 5 (every way is closed by item:279, whose opening is not placed: no earlier than segment 5, where that way is first reached)
- evidence: route-105 old_rod: level 3, reach 5 (no path without Surf among the ways no story event holds closed)
- evidence: route-106 old_rod: level 3, reach 5 (no path without Surf among the ways no story event holds closed)
- evidence: route-106 good_rod: level 6, reach 5 (a story script offered by a hidden object or run behind a game variable (when it runs is not read) may reach it at segment 0)
- evidence: route-108 old_rod: level 3, reach 5 (no path without Surf among the ways no story event holds closed)
- evidence: abandoned-ship old_rod: level 3, reach 5 (no path without Surf among the ways no story event holds closed)
- evidence: abandoned-ship super_rod: level 5, reach 5 (every way is closed by dive, whose opening is not placed: no earlier than segment 5, where that way is first reached)
- evidence: route-107 old_rod: level 3, reach 5 (no path without Surf among the ways no story event holds closed)
- evidence: route-107 good_rod: level 6, reach 5 (a story script offered by a hidden object or run behind a game variable (when it runs is not read) may reach it at segment 0)
- evidence: route-109 old_rod: level 3, reach 5 (no path without Surf among the ways no story event holds closed)
- evidence: route-109 good_rod: level 6, reach 5 (a story script offered by a hidden object or run behind a game variable (when it runs is not read) may reach it at segment 0)
- evidence: route-115 old_rod: level 3, reach 5 (a story script offered by a hidden object or run behind a game variable (when it runs is not read) may reach it at segment 0)
- evidence: route-115 good_rod: level 6, reach 5 (a story script offered by a hidden object or run behind a game variable (when it runs is not read) may reach it at segment 0)
- evidence: route-119 land: level 3, reach 5 (no path without Surf among the ways no story event holds closed)
- evidence: route-119 old_rod: level 3, reach 5 (no path without Surf among the ways no story event holds closed)
- evidence: route-119 super_rod: level 5, reach 5 (every way is closed by an Acro Bike way (the tools ride only the Mach Bike), waterfall, whose opening is not placed: no earlier than segment 5, where that way is first reached)
- evidence: altering-cave land: level 3, reach 5 (no path without Surf among the ways no story event holds closed)
- evidence: petalburg-city old_rod: level 4, reach 5 (a story script offered by a hidden object or run behind a game variable (when it runs is not read) may reach it at segment 0)
- evidence: petalburg-city good_rod: level 6, reach 5 (a story script offered by a hidden object or run behind a game variable (when it runs is not read) may reach it at segment 0)
- evidence: route-121 land: level 5, reach 5 (a story script offered by a hidden object or run behind a game variable (when it runs is not read) may reach it at segment 0)
- evidence: route-121 old_rod: level 5, reach 5 (a story script offered by a hidden object or run behind a game variable (when it runs is not read) may reach it at segment 0)
- evidence: route-121 good_rod: level 6, reach 6 (a story script offered by a hidden object or run behind a game variable (when it runs is not read) may reach it at segment 0)
- evidence: lilycove-city old_rod: level 6, reach 6 (a story script offered by a hidden object or run behind a game variable (when it runs is not read) may reach it at segment 0)
- evidence: lilycove-city good_rod: level 6, reach 6 (a story script offered by a hidden object or run behind a game variable (when it runs is not read) may reach it at segment 0)
- evidence: route-111 land: level 6, reach 5 (a story script offered by a hidden object or run behind a game variable (when it runs is not read) may reach it at segment 0)
- evidence: route-111 rock_smash: level 6, reach 5 (a story script offered by a hidden object or run behind a game variable (when it runs is not read) may reach it at segment 3)
- evidence: route-111 old_rod: level 6, reach 5 (a story script offered by a hidden object or run behind a game variable (when it runs is not read) may reach it at segment 0)
- evidence: route-111 good_rod: level 6, reach 5 (a story script offered by a hidden object or run behind a game variable (when it runs is not read) may reach it at segment 0)
- evidence: route-111 super_rod: level 6, reach 5 (every way is closed by item:279, whose opening is not placed: no earlier than segment 5, where that way is first reached)
- evidence: route-118 land: level 6, reach 5 (a story script offered by a hidden object or run behind a game variable (when it runs is not read) may reach it at segment 0)
- evidence: route-118 old_rod: level 6, reach 5 (a story script offered by a hidden object or run behind a game variable (when it runs is not read) may reach it at segment 0)
- evidence: route-118 good_rod: level 6, reach 5 (a story script offered by a hidden object or run behind a game variable (when it runs is not read) may reach it at segment 0)
- evidence: route-120 land: level 6, reach 6 (a story script offered by a hidden object or run behind a game variable (when it runs is not read) may reach it at segment 0)
- evidence: route-120 old_rod: level 6, reach 6 (a story script offered by a hidden object or run behind a game variable (when it runs is not read) may reach it at segment 0)
- evidence: route-120 good_rod: level 6, reach 6 (a story script offered by a hidden object or run behind a game variable (when it runs is not read) may reach it at segment 0)
- evidence: safari-zone land: level 6, reach 6 (a story script offered by a hidden object or run behind a game variable (when it runs is not read) may reach it at segment 0)
- evidence: safari-zone old_rod: level 6, reach 6 (a story script offered by a hidden object or run behind a game variable (when it runs is not read) may reach it at segment 0)
- evidence: safari-zone good_rod: level 6, reach 6 (a story script offered by a hidden object or run behind a game variable (when it runs is not read) may reach it at segment 0)
- evidence: safari-zone super_rod: level 6, reach 5 (every way is closed by an Acro Bike way (the tools ride only the Mach Bike), whose opening is not placed: no earlier than segment 5, where that way is first reached)
- evidence: safari-zone rock_smash: level 6, reach 6 (a story script offered by a hidden object or run behind a game variable (when it runs is not read) may reach it at segment 3)
- evidence: desert-underpass land: level 7, reach 5 (a story script offered by a hidden object or run behind a game variable (when it runs is not read) may reach it at segment 3)
- evidence: route-110 land: level 7, reach 5 (a story script offered by a hidden object or run behind a game variable (when it runs is not read) may reach it at segment 0)
- evidence: route-110 old_rod: level 7, reach 5 (a story script offered by a hidden object or run behind a game variable (when it runs is not read) may reach it at segment 0)
- evidence: route-110 good_rod: level 7, reach 5 (a story script offered by a hidden object or run behind a game variable (when it runs is not read) may reach it at segment 0)
- evidence: artisan-cave land: level 9, reach 5 (every way is closed by waterfall, whose opening is not placed: no earlier than segment 5, where that way is first reached)
- evidence: meteor-falls land: level 12, reach 5 (a story script offered by a hidden object or run behind a game variable (when it runs is not read) may reach it at segment 3)
- evidence: meteor-falls old_rod: level 12, reach 5 (a story script offered by a hidden object or run behind a game variable (when it runs is not read) may reach it at segment 3)
- evidence: meteor-falls good_rod: level 12, reach 5 (a story script offered by a hidden object or run behind a game variable (when it runs is not read) may reach it at segment 3)
- evidence: meteor-falls super_rod: level 12, reach 5 (every way is closed by waterfall, whose opening is not placed: no earlier than segment 5, where that way is first reached)

### flag_setters
- flags with a setter: 814
- flags with a clearer: 194
- hide flags: 480
- hide flags with no setter found: 45
- evidence: object, coord, bg and map scripts walked (std scripts followed); setflag <f>, and removeobject / removeobject_map of an object whose template has hide flag <f>; the last-talked variable is the calling object in its own script; needs = checkflag / checkitem whose branch to the command needs it set (sScriptConditionTable). A flag set inside a special or native is not seen: its flag shows no setter

### fly
- destinations: 16
- evidence: sMapHealLocations at 0x085a1e3c: 50 u8[3] {group, num, heal location} entries, entry i's map has mapsec i (maps.json); the 16 with a heal location are the towns
- evidence: visited flags 0x86f..0x87e: flag 0x86f + i is set only on town i's map (flag_setters.json, map script or coord event)
- evidence: square/size: gRegionMapEntries at 0x085A147C {x, y, width, height}, from the Fly map grid's top-left square (expansion 1.9.3 region_map.c GetMapSecIdAt)

### triggers
- coord events: 375
- kind push_back: 34
- kind map_change: 24
- kind unknown_effect: 78
- kind unknown: 0
- kind scene: 118
- kind ambient: 121
- item-gated push-backs: 10
- evidence: coord events read x@0 y@2 elevation@4 var@6 value@8 script@12; each path of the script walked (std scripts and calls followed, values the script setvars itself followed); push_back = applymovement of object 0xFF on a path that leaves the trigger's var at its value; specials and natives are kept by number, their effect is not guessed

### battle_text
- addr: 0x085CC270
- start: 12
- count: 369
- strings: 41
- other: 0
- evidence: the only run of >= 300 string-or-NULL words read as `sub #12; lsl #2; ldr [table]` (at 0x0814E6D0, 0x0814F6B8)

## Undecoded

- script opcode @ 0x08209a9d: opcode 0xfe: 1 places; first on map 9.3
- script value @ 0x082a852c: map 13.6: item/quantity from unresolved var 0x8004: set by specialvar 0x177
- script value @ 0x0821f765: map 13.16: item/quantity from unresolved var 0x8005: no setter within reach (set on another path)
- script value @ 0x0821f809: map 13.16: item/quantity from unresolved var 0x4045: no setter within reach (set on another path)
- script value @ 0x0826f051: map 30.0: item/quantity from unresolved var 0x8008: subroutine entered by call
- flag setter @ 0x081f442f: map 0.34: removeobject of var 0x800F on map 0.34: the object (and its hide flag) is not known
- flag setter @ 0x081f53fc: map 0.35: removeobject of var 0x800F on map 0.35: the object (and its hide flag) is not known
- flag setter @ 0x08292af2: map 1.0: removeobject of var 0x8009 on map 1.0: the object (and its hide flag) is not known
- flag setter @ 0x08292781: map 1.1: removeobject of var 0x8008 on map 1.1: the object (and its hide flag) is not known
- flag setter @ 0x08292af2: map 1.2: removeobject of var 0x8009 on map 1.2: the object (and its hide flag) is not known
- flag setter @ 0x0829278d: map 1.3: removeobject of var 0x8008 on map 1.3: the object (and its hide flag) is not known
- flag setter @ 0x0822d96b: map 24.6: removeobject of var 0x800F on map 24.6: the object (and its hide flag) is not known
- flag setter @ 0x082339b2: map 24.24: removeobject of var 0x800F on map 24.24: the object (and its hide flag) is not known
- flag setter @ 0x08233e09: map 24.25: removeobject of var 0x8009 on map 24.25: the object (and its hide flag) is not known
- flag setter @ 0x082373e7: map 24.53: removeobject of var 0x800F on map 24.53: the object (and its hide flag) is not known
- flag setter @ 0x08238e3a: map 24.67: removeobject of var 0x800F on map 24.67: the object (and its hide flag) is not known
- flag setter @ 0x08238fc3: map 24.68: removeobject of var 0x800F on map 24.68: the object (and its hide flag) is not known
- flag setter @ 0x082396c8: map 24.85: removeobject of var 0x800F on map 24.85: the object (and its hide flag) is not known
- flag setter @ 0x0823b01b: map 24.103: removeobject of var 0x800F on map 24.103: the object (and its hide flag) is not known
- flag setter @ 0x0823b01b: map 24.103: removeobject of var 0x800F on map 24.103: the object (and its hide flag) is not known
- flag setter @ 0x0823b0ec: map 24.105: removeobject of var 0x800F on map 24.105: the object (and its hide flag) is not known
- flag setter @ 0x0823b0ec: map 24.105: removeobject of var 0x800F on map 24.105: the object (and its hide flag) is not known
- flag setter @ 0x08242ac4: map 26.10: removeobject of var 0x800F on map 26.10: the object (and its hide flag) is not known
- flag setter @ 0x08242c0f: map 26.14: removeobject of var 0x800F on map 26.14: the object (and its hide flag) is not known
- flag setter @ 0x08267d54: map 26.57: removeobject of var 0x800F on map 26.57: the object (and its hide flag) is not known
- flag setter @ 0x0826916f: map 26.75: removeobject of var 0x800F on map 26.75: the object (and its hide flag) is not known
- script opcode @ 0x08209a9d: flag setters: opcode 0xfe unknown to the command table stops 2 walk(s): a flag set past it is not seen
