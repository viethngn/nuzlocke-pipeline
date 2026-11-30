# Audit 3: the battle preview

Area: the battle preview (damage numbers, turn order, switch-in rows, catch odds).

Read fully: `pipeline/battle/preview.py`, `preview_conditions.py`, `field.py`, `condition_rules.py`, `catching.py`,
`state.py`, `field_screen.py`, `pipeline/calc/calc.mjs`, `pipeline/calc/service.py`, `docs/live-run-notes.md` 440-948.
Read in part: `mechanics.py` (speed, priority, accuracy, crit, act chance, status checks, secondary effects),
`preview_doubles.py` (90-253), `condition_discovery.py` (header), `condition_phrases.py` (grep),
`battle/actor.py` (preview wiring, field tracker feed), `nuzlocke/engine.py` `catch_cap_note`, `run/recorder.py`
`_shot_data`, the `@smogon/calc` base-power code (gen789.js).
Not read: `conditions.py` in full (grepped only), `hits.py`.

Evidence used besides code: the tides-04 event log (`roms/seaglass-3.0-b9f4d332/runs/tides-04/events.jsonl`), which
stores the preview before and after every turn, and a few direct runs of `calc.mjs` (read-only, no game).

Three live-run items turn out NOT to be preview faults (proved below): 203, 230, 167/255. And 283's stated cause
(rain left out of the switch-in rows) is wrong: the rows had the rain. The real cause is finding 1.

---

## Findings

### 1. [must] An ability the calc does not know is dropped in silence (`preview.py:132-133`)
- What this is: `to_calc_pokemon` sends `calc_name(...) or mon.ability`. When the calc has no such ability, it
  gets the raw name and ignores it. No row, warning or note says so.
- Problem (the concrete case, item 283): Lighthouse (Miltank 73/98) switched in against a wild Masquerain whose RAM
  ability was **Water Power** (event e010363, `attacker.ability: "Water Power"`). The switch-in row (e010362) showed
  Bubble Beam 42.8 to 50% **with the rain already in** (it was 27.5 to 33.6% before the rain was seen). The hit did
  73+ HP (74.5%+), past the top roll. Water Power is a Seaglass ability that boosts Water moves; the calc never knew.
  The note's guess "rain left out of the switch-in rows" is wrong; this is the cause.
- Scope on Seaglass: 4 of 195 abilities are unknown to the calc: Water Power, Athletic, Last Survivor, Nasty Surprise
  (from `extracted/species.json` vs `calc/calc_names.json`). Unknown held items and moves already get `fallback`;
  abilities do not.
- Root cause: no "unknown ability" path in `to_calc_pokemon`; `fallback` is set only for species.
- Fix (general rule): when `calc_name("abilities", ...)` is None, (a) put `ability_unmodelled: "<name>"` on every row
  of that side and on the matching switch_ins rows; (b) for the foe's rows add `could_be_up_to` = maxPct x 1.5 (and
  critMaxPct x 1.5), and make `switch_warning`/`_kills` use it. (c) Let the per-ROM data describe the ability once it
  is known: `roms/<rom>/hack_features.yaml` `abilities: {"Water Power": {as: "<calc ability with the same effect>"}
  | {type_boost: {Water: 1.5}}}`; the preview reads it (rule 2: the fact lives in the ROM folder). Model when the
  effect is known; otherwise show the "not modelled: up to X" line.
- Items covered: 283 (real cause); same class as 169 (abilities not shown).
- Size: S. Needs a test run? No for the flag. The real Water Power multiplier needs the Seaglass doc or one logged hit.

### 2. [must] Turn-1 weather is missed: the battle-start lines are not in the phrase list (`field.py:61-68`)
- Problem: the start text is "It is raining." (e010355) and "A sandstorm is raging." (e006984). The list has "rain
  continues to fall" and "the sandstorm is raging" (with "the"), so neither matches. Weather stays null until the
  end-of-turn line on turn 1 ("Rain continues to fall."). So turn 1 shows no rain/sand boost, no Sand Rush or Swift
  Swim speed, no sand chip. Turn 1 is when the player picks a lead's first move or a switch.
- Root cause: phrases are hand-written English instead of read from the ROM's battle string table; the battle-start
  weather strings were never added (and the fallback "the sandstorm is raging" has `rom: None`, unverified).
- Fix: S now: add `weather_continue` phrases "it is raining", "sandstorm is raging", "it is hailing", "it is
  snowing" (the sunlight one exists), each with its ROM fragment, so `tests/test_field_phrases_rom.py` checks them.
  Proper fix (ROM independence): read `gBattleWeather` from RAM (the discovery step already lists it as pending in
  `condition_discovery.py`), with text only as a fallback.
- Items covered: 253, 283 (the turn-1 part).
- Size: S. Needs a test run? No (the strings are in the event log).

### 3. [must] Switch-in rows ignore entry hazards, so a KO warning can be missing (`preview.py:731-754`)
- Problem: `switch_ins` judges "one hit can KO it" at the bench HP before Stealth Rock / Spikes. A member at 40% that
  loses 25% to Stealth Rock comes in at 15%; a foe hit of 20% kills it, but the row says no warning. That is less
  damage than the game deals. The docstring admits it ("shortcut: HP is before entry hazards").
- Root cause: hazard damage lives in a separate block (`switch_in`, from `bench_options`), never subtracted.
- Fix: in `switch_ins`, compute `hazard_entry` for the incoming mon and pass `hp - entry_damage` to `switch_warning`
  and as the incoming mon's HP; put `entry_damage` on the row. Then drop the separate `switch_in` key (see Lean).
- Items covered: none logged yet (latent; same class as 246).
- Size: S. Needs a test run? No.

### 4. [must] Moves whose power grows or doubles are shown at base power (`preview.py:292-321`, calc)
- Problem: Rollout showed 8.6 to 10.8% each turn; real hits grew to about 28% (item 114). Same class: Ice Ball,
  Fury Cutter, Echoed Voice (grow per use), Rage Fist; Assurance (x2 if the target was hurt this turn: our
  recoil, Life Orb, confusion self-hit; item 280), Avalanche/Revenge (x2 if hit first), Payback (the calc decides
  "moves last" from raw Speed stats only: gen789.js `calculateBasePowerSMSSSV`), Stomping Tantrum, Lash Out,
  Retaliate. The calc models none of the conditions above.
- Root cause: `to_calc_move` sends the ROM base power; no table of conditional-power effects.
- Fix (general rule, by the ROM's `effect_name`): a small table effect -> power rule. For FOE rows use the worst case
  the game allows this turn: the next step of a tracked chain (the conditions tracker has `last_move`; count
  consecutive uses) or, when the count is unknown, the chain's top power, and the doubled power for the x2 group.
  Mark the row `power_assumed: "x2 (Avalanche: if it is hit first)"` / `grows_to: "<pct> by the 5th hit"`. For OUR
  rows keep base power plus a `grows` note. Rollout's full lock (16x) shown as `grows_to`, not as the row, so warnings
  stay useful.
- Items covered: 114, 280 (Assurance part).
- Size: M. Needs a test run? No.

### 5. [must] Damage our own Pokemon takes from its own move is never shown
- Problem: rows show only damage to the target. Not shown: recoil (Double-Edge, Take Down, Brave Bird, Flare Blitz,
  Wild Charge, Head Smash), Life Orb, crash damage on a miss (High Jump Kick: half max HP), Mind Blown / Steel Beam,
  contact punishment (Rough Skin, Iron Barbs 1/8; Rocky Helmet 1/6; item 169 Carvanha: the HP loss was logged
  "unknown"), the confusion self-hit (item 280: Swagger also raises our Attack, so the self-hit is bigger), Pain Split
  against us. Each is damage against our Pokemon that the preview hides.
- Root cause: `calc.mjs` does not return `result.recoil()`; the preview never uses the ROM's `contact` flag (it is
  read: `tables.py:52`) nor the target's ability/item for contact.
- Fix: return `recoil` from calc.mjs (the library already computes recoil, Life Orb, Struggle); Python adds
  `self_damage_pct` to our rows (% of OUR max HP). Contact: if the move has `contact` and the target's RAM ability is
  Rough Skin / Iron Barbs or item Rocky Helmet, add the chip. When confused, add a `confusion_self_hit` row (40-power
  typeless physical, own Atk vs own Def with current stages, through the same calc). Static/Flame Body/Poison Point/
  Effect Spore go into `effects` as status chances on us.
- Items covered: 169, 280.
- Size: M. Needs a test run? No.

### 6. [must] "Damage unknown" for moves whose range is known (`preview.py:153-167, 310-311`)
- Problem: Magnitude (power 10 to 150), Present (40/80/120), Spit Up (100 per Stockpile, up to 300), Trump Card
  (40 to 200), Beat Up show `damage: "unknown"`. Item 171 (Magnitude, every time) and item 251 (grind stopped
  "Dune is in danger" at 94/99 because of a foe Magnitude of unknown power). For the active Pokemon there is no
  warning at all for an unknown foe move (only switch_ins warn).
- Root cause: `NOT_MODELLED` lists them as unknown; `damage_bound` does not cover them.
- Fix: in `damage_bound`, for effects with a known power range, run the calc at the lowest and highest power
  (min from the lowest, max/critMax from the highest), with `why: "power rolls 10-150"`. Also add a warning line
  when any foe move against the active Pokemon is `damage: "unknown"` (as switch_warning does).
- Items covered: 171, 251.
- Size: S. Needs a test run? No.

### 7. [must] Nature Power and other "call" moves count as harmless status moves (`preview.py:585, 768`)
- Problem: Nature Power is status category in the data, so its row is `status: true`, `works: "unknown"`.
  `switch_warning` skips status rows when listing unknown damage, so a switch-in gets NO warning, though Nature
  Power can be a strong STAB hit (item 202). Same for Metronome, Assist, Copycat, Mirror Move, Me First, Sleep Talk.
- Root cause: the "status" test uses the category only, not what the move does.
- Fix: a set of call effects (EFFECT_NATURE_POWER, EFFECT_METRONOME, EFFECT_ASSIST, EFFECT_COPYCAT,
  EFFECT_MIRROR_MOVE, EFFECT_ME_FIRST, EFFECT_SLEEP_TALK) gives `damage: "unknown"` instead of `status`. For Nature
  Power, better: read the ROM's environment-to-move table (the expansion's `sNaturePowerMoves`) and show the worst of
  those moves as `could_be_up_to`, or the exact one when the battle environment is read.
- Items covered: 202.
- Size: S. Needs a test run? No.

### 8. [must] No "next turn" numbers after a foe setup move (`mechanics.py:30-41, 516-522`)
- Problem: Brawly's team used Bulk Up on turn 1; the row said "works: unknown, EFFECT_BULK_UP is not modelled", and
  Knock Off on Harpoon jumped from 44-52% to 64-76% (item 135). Winona's Altaria used Dragon Dance to +2 Speed and
  swept (run lost, item 300 stretch). `EFFECT_MAP` knows only single-stat UP/UP_2; Bulk Up, Calm Mind, Dragon Dance,
  Quiver Dance, Coil, Shell Smash, Shift Gear and the like are "unknown". Contrary/Simple on the user are not applied
  to raises.
- Root cause: no table of multi-stat raise effects; nothing projects the foe's rows after a raise.
- Fix: add the multi-stat raises to `EFFECT_MAP` (with Contrary inverting and Simple doubling). For each foe raise
  move, add `if_used`: the foe's best damaging row against us at the raised stages (one more calc per move) and the
  new speed order. A number, not a guess of what the foe will do.
- Items covered: 135, the Winona loss (306 context).
- Size: M. Needs a test run? No.

### 9. [must] Semi-invulnerable turns are not tracked (`mechanics.py:320-370`)
- Problem: a foe underground (Dig) kept normal hit chance and OHKO text on our moves; the move missed (item 254).
  Also the foe's Dig/Fly/Dive/Bounce lands next turn, which the preview does not say.
- Root cause: no condition for "underground / in the air / underwater / vanished"; `hit_chance` has no branch.
- Fix: phrases ("dug a hole", "flew up high", "sprang up", "hid underwater", "vanished instantly") set a volatile
  until the move lands (or read STATUS3 bits once discovered). `hit_chance` returns 0 except the moves that reach
  it (Earthquake/Magnitude/Fissure vs Dig, x2; Gust/Twister/Thunder/Hurricane/Sky Uppercut/Smack Down vs Fly; Surf/
  Whirlpool vs Dive, x2), and a warning "the foe's Dig hits next turn: X-Y%".
- Items covered: 254.
- Size: S-M. Needs a test run? No.

### 10. [should] Multi-hit KO text uses the most hits only (`calc.mjs:158-179`)
- Problem: Arm Thrust "guaranteed OHKO" with min 56.6%: real 3 hits, target lived (150). Pin Missile (172), Fury
  Swipes on a 22/35 Whismur (183), Bullet Seed "95.7% to OHKO" when only 5 hits KO (147). Overstating foe damage is
  the safe side, but it made a survivable switch look impossible, and on OUR rows it says a KO will happen when it
  usually will not.
- Root cause: `koChance` is taken from the calc run at the most hits.
- Fix: in calc.mjs, for a rolled hit count, run the calc for each count and weight the KO chance by the game's
  odds (2 and 3 hits 35% each, 4 and 5 hits 15% each; Skill Link 5; Loaded Dice 4-5). Keep maxPct as the worst case
  (warnings stay risk averse); `ko` becomes e.g. "OHKO only on 4 or 5 hits (30%)".
- Not a bug: 183's Double Kick "hit once for 16" (the first hit knocked out the Poochyena; Double Kick is a fixed
  2-hit move and the calc treats it so).
- Items covered: 147, 150, 172, 183.
- Size: S. Needs a test run? No.

### 11. [should] The preview never shows either side's types, ability or held item
- Problem: all three are read from RAM (`state.py:130-158`) and used in the maths, but the output has none of them.
  So the player cannot see Rough Skin (169), held Oran/Sitrus Berries (151, 170, 268), a Choice item or Gorilla
  Tactics before the lock (204), Tyrogue's typing (232), Color Change (242), Shell Armor (244: crit 0.0 with no
  reason), Contrary (268), Gale Wings (302: "priority +1" with no ability named). Berries also break `end_of_turn`:
  a Sitrus Berry fires when HP drops to half, not at the end of the turn (151).
- Root cause: `battle_preview`'s output dict (`preview.py:675-691`) has no per-side facts block.
- Fix: add `you`/`foe`: {types, ability, item} (and the same on each switch_ins row for the incoming mon), plus a
  short `item_notes` line for heal berries ("Sitrus Berry: heals 25% when it falls to half or less") and for
  Color Change / Contrary. The numbers do not change; the player sees the facts behind them.
- Items covered: 151, 169, 170, 204, 232, 242, 244, 268, 302.
- Size: S. Needs a test run? No. Note on 302: the Flying Gem was probably modelled: the calc applies "<Type> Gem"
  from the RAM item (gen789.js:914) and the logged Aerial Ace hit (56 of 123) was under the shown max (53.6%).

### 12. [should] The foe trainer's healing items are known but never shown
- Problem: Brawly's two Super Potions came after "guaranteed OHKO" rows (152); Maxie's (231); Hyper Potions of every
  Petalburg trainer and Norman's two (268); Shelly (280). `extracted/trainers.json` already holds `items` for 141
  trainers (Norman: 2 Hyper Potions; rematches: 3 Full Restores), and the recorder already knows the trainer of the
  battle (`recorder.py:767`, `sd["trainer"]`).
- Root cause: the preview has no trainer context.
- Fix: pass the battle's trainer id/name into the preview; add `trainer_items`: the extracted list minus uses seen
  in the battle text ("used a Hyper Potion"). ROM independent (read from the ROM's trainer table).
- Items covered: 152, 231, 268, 280.
- Size: S-M. Needs a test run? No.

### 13. [should] 0-PP moves and moves that will fail are still "assumed"; our 0-PP moves are not blocked (`preview.py:624-630`)
- Problem: `assumed()` takes the highest `expected_pct`, PP ignored. Our 0-PP move was the assumed one and
  `battle_turn {"move": 2}` failed illegal_action (153). Torkoal's Overheat at pp 0 was the foe's assumed move (245).
  Fake Out stayed assumed after the foe's first turn (145), although `priority_facts` already knows it fails.
- Root cause: `assumed` runs before `priority_facts` and does not read `pp`.
- Fix: our row with pp 0 gets `blocked: "no PP left"`; a foe row with pp 0 gets `no_pp: true` (rows kept: safe
  side) and is skipped by `assumed`; a FIRST_TURN_ONLY move past its turn gets `fails` and is skipped. If every foe
  move has 0 PP, say "Struggle".
- Items covered: 145, 153, 245.
- Size: S. Needs a test run? No.

### 14. [should] `assumed_moves` picks one foe move for turn order (rule 1) (`preview.py:624-639, 647-648`)
- What it does: `theirs` still lists every foe move with its worst case, so damage is NOT hidden. But `order`,
  `switch_ins[].first`, and the flinch/act inputs are built on ONE foe move picked by highest average damage. A foe
  with Quick Attack and a stronger Bite shows "order: you first". The `priority` lines and the flinch worst case
  cover part of this, but `first` on switch-in rows does not.
- Root cause: the per-row first-move chance is computed (`fc`, line 647) and then thrown away.
- Fix: keep `goes_first` (1, 0 or the chance) on every row of both sides, and give `order` as "foe first with: X, Y;
  you first against: Z". Drop `assumed_moves` (or rename it `highest_expected` and use it for nothing). Our move is the
  player's choice; the tool should not pick it either.
- Items covered: 145 (and the rule-1 check asked for).
- Size: S. Needs a test run? No.

### 15. [should] Exp past the level cap is warned only in wild battles with balls (`actor.py:366`, `engine.py:756`)
- Problem: `catch_level_cap` is added only when the preview has a `catch` list, and `catch_cap_note` returns None
  unless `battle_kind == "wild"`. In Winona's gym doubles every member sent out gained exp; Dune and Squall passed
  the cap and were benched before the leader; the run was lost (300, 306). Also `catch_cap_note` uses
  `enemy_party[0]` only (wrong in doubles) and, with the share off, counts only the battler in front.
- Fix: compute the note in every battle: for each foe on the field (doubles: both), every member that has been sent
  out against it (doubles: both seats) plus everyone when the share is on. Before a boss: `boss_info` (or finding 16)
  shows the whole team's exp against each member's exp to the cap.
- Items covered: 300, 306.
- Size: S-M. Needs a test run? No.

### 16. [should] No damage numbers against a boss before the battle (item 134)
- Problem: the player entered Brawly's gym on type guesses and lost four Pokemon. `boss_info` lists team, moves,
  items, abilities; the calc runs only inside a battle.
- Fix: a read-only `boss_preview(boss, party?)` that builds BattleMons from the trainer data (species, level, moves,
  item, ability; IVs/EVs as the trainer table gives them, else shown with an "up to" at 252 EVs in the attacking
  stat) and runs the same `battle_preview` pairwise: each boss mon's moves vs each party member, and back. Numbers
  only, no "who should lead".
- Items covered: 134.
- Size: M. Needs a test run? No.

### 17. [should] Every turn carries the full switch-in rows (8 to 15k tokens a turn)
- Problem: `_turn_summary` returns the whole preview after every `battle_turn`, with full `theirs` rows (effects,
  crit, hit, expected) for each of five bench members (263, 282); this helped cut a player's context mid-stretch (292).
- Fix: in turn results, give each switch-in row only {slot, name, hp after hazards, worst foe hit (move, maxPct,
  critMaxPct), goes_first, warning}; full rows from `battle_preview()` itself. Same data, about a fifth of the size.
- Items covered: 263, 282, 292.
- Size: S. Needs a test run? No.

### 18. [should] Truant phase is always "unknown" (`mechanics.py:447-448`)
- Problem: Slaking stayed "phase unknown" all fight (268). The tracker knows whether the foe acted last turn
  (`last_move`, turn count) and the text "is loafing around".
- Fix: loafs this turn if it used a move on the previous turn; `act.p = 0` then. Unknown only after a switch-in
  restore with no log.
- Items covered: 268.
- Size: S. Needs a test run? No.

### 19. [nice] Run odds are shown nowhere
- Problem: after Scary Face drops, the player could not judge running (281).
- Fix: in wild battles add `run`: the game's escape chance from both Speeds and the attempt count (expansion
  formula; always when ours is not lower), plus blockers (Shadow Tag, Arena Trap, Mean Look, trapped) and Run Away /
  Smoke Ball.
- Items covered: 281.
- Size: S. Needs a test run? One run to confirm the attempt counter address.

### 20. [nice] min/max hides lumpy rolls (230 and 203 are NOT faults)
- 230: Camerupt 30/82, Water Gun 34.1-43.9%, "6.3% chance to OHKO". Rerun in `calc.mjs`: at 4x effectiveness on a
  small base the 16 rolls are `[28 x15, 36]`, so exactly one roll in 16 KOs. The text is right; the range misleads.
  Gligar "guaranteed 2HKO" at 42/74 with max 51.3% is also right.
- 203: Water Gun showed 22.8-34.2% at -1 and at -2 Sp. Atk because the target (Shuckle) had 35 HP: both stages round
  to the same 8-12 HP. At -3 it fell to 17.1-22.8% (e004643-e004653). Stages are applied on both sides.
- Fix: add `kills_on_rolls: "1 of 16"` (or `needs: "30 HP"`) to rows whose `ko` is a chance.
- Items covered: 203, 230.
- Size: S.

### 21. [nice] Catch odds checked: they follow the game (`catching.py:155-172`)
- 167 (33.7% full HP, 78.5% half HP) and 255 (Great Ball 1.0 on Baltoy/Trapinch) match the game's integer maths:
  catch rate 255 makes both 1.0; the jump in 167 comes from the game's integer `Sqrt` steps (odds 172 -> shake
  61680/65536 -> 78.5%). No change. One live check of a 190-rate catch would settle it.
- Items covered: 167, 255.

### 22. [nice] A death records no prediction, so preview misses are not found (`recorder.py:756-758`)
- Problem: `_shot_data` looks the move up in `mine` only. When our Pokemon dies to a foe move, `prediction` is null
  (e010363), so the Water Power miss was found only by hand.
- Fix: also look in `theirs` and, after a switch, in the incoming member's `switch_ins` row. A `check-log` line "hit
  above the preview's max" then finds unmodelled effects by itself (rule 3).
- Items covered: 283 (how it was found), 243.
- Size: S.

### 23. [nice] Secondary effects print as "effect 24" (`mechanics.py:21-22, 663-664`)
- Problem: `MOVE_EFFECT_NAMES` names only statuses, confusion and flinch; stat drops show as "100% effect 24".
  On a Contrary target (Spinda, 268) a drop is a rise, and nothing says so.
- Fix: name the stat-change MOVE_EFFECT ids from the expansion constants (or the profile), and add "Contrary: raises"
  / "Simple: doubled" from the target's ability.
- Items covered: 268 (part).
- Size: S.

### 24. [nice] Counter's bound is not tied to our hit
- Problem: foe Counter returned 76 to Dune (268). The row shows "at most 2x its current HP", which is not what the
  player needs.
- Fix: on our physical rows against a foe with Counter (special: Mirror Coat), add `countered: "returns 2x: up to
  X% of your HP"` from our own max damage (capped at its HP).
- Items covered: 268 (part).
- Size: S.

---

## Tools-stay-tools
- `assumed_moves` (finding 14): it does not hide foe moves (every row is in `theirs`, worst case in each), but it picks
  one foe move for `order`, `switch_ins[].first` and part of the flinch logic, and picks OUR move too. Expose the
  per-row first-move chance instead and drop the pick.
- Nothing else in the preview makes a play decision: no lead choice, no "use this move". The guide line "never send in
  one with a warning" (`guide.py:74`) is advice in the guide, not tool logic; fine.
- `grind` (other area) acts on the preview's warnings; its errors there come from findings 3, 6, 7.

## ROM independence
- `field.py` PHRASES and `condition_phrases.py` are hand-written English, checked only against Seaglass. Item 253 is
  this rule failing: a missing wording. General fix: weather/terrain from RAM (`gBattleWeather` and friends via the
  discovery step), phrases from the ROM's battle string table; text as a fallback only (finding 2).
- Custom abilities (Water Power and three others) need per-ROM meaning: put it in `roms/<rom>/hack_features.yaml`,
  never in code (finding 1).
- `mechanics.py` comments name Seaglass but the constants are expansion facts; no map numbers, species or flags found
  in the preview files. `actor.py:59` has a Seaglass text ("Belch cannot be used") in a refusal list (other area).
- Nature Power's move table, trainer items and catch formulas should all be read from the ROM / extracted data
  (findings 7, 12), not written into code.

## Knowledge and notes
- What exists: the event log stores the preview before and after every turn and each hit with HP before/after; the
  `trainers.json` extraction holds trainer items, moves, abilities. RAM gives the exact ability and item of every
  battler, so the preview does not need written-back abilities or items for ordinary species.
- What is missing: (a) a place for the MEANING of a hack's custom ability once the run learns it (finding 1:
  `hack_features.yaml` `abilities:`); (b) an automatic "real hit above the preview's max" check (finding 22: record
  the prediction for foe hits, add one `check-log` rule). With those two, a new agent reads the fact from the ROM
  folder and the preview applies it.
- No new store is needed.

## Items in my area I could not explain
- 243: Rock Slide on Flareon: logged 38 (net of a Sitrus heal; real about 56 to 59), preview 72-85% of 85 HP (61 to
  72). If the real hit was 59, the preview overstated OUR damage by a little. Possible causes: foe EV inference
  (`infer_evs` takes the higher Def when no EV solves), or the heal amount. Settle with one logged hit where the
  foe's RAM stats and the hit are both saved.
- 244 (part): "Misty Terrain was up every battle with no field source shown". The field block shows `source: text`;
  whether Seaglass sets a battle-start terrain (and with what text) needs one battle start read.
- 232: where the text "TYPE/Poison" came from (battle UI or the player's reading). Finding 11 shows types anyway.
- 302 (gem part): probably modelled (see finding 11); confirm by reading the foe's RAM item on a gem turn.

## Lean
- `preview.py:617-621`: hit and `expected_pct` are computed in the first loop only to feed `assumed()`, then computed
  again at 649-655. With finding 14 the first pass goes: about 5 lines.
- `SCREENS` is defined twice (`preview.py:39`, `field.py:21`): import one. 1 line.
- `switch_in` (`bench_options`, `preview_conditions.py:179-197`, about 20 lines) and `switch_ins` both walk the bench;
  fold the entry damage into `switch_ins` (finding 3) and delete the separate key and the guide text for it.
- `NOT_MODELLED` entries that `damage_bound` already handles (OHKO, Counter, Mirror Coat, Metal Burst, Bide, Psywave,
  Super Fang, Endeavor) are only fallback text; after finding 6 most of the dict can go (about 10 lines).

Not checked: `hits.py` (hit logging, items 144/194/243 belong there), `conditions.py` line by line, doubles warnings
beyond `_switch_ins`. Risk: findings 1, 4, 5, 6, 7, 8, 9 are all ways the preview can still show less damage against
our Pokemon than the game deals.
