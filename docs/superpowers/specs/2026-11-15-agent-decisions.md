# Agent Decision-Making — Model and Caveats

Date: 2026-11-15
Companion to: `2026-11-14-nuzlocke-pipeline-design.md`
Status: Draft. Section 6 holds the user's decisions.

## 1. What the research says about LLMs playing Pokémon

| Finding | Source | What it means for us |
|---|---|---|
| Without a harness, agents "wander aimlessly, repeat failed actions", and get close to 0% progress. With one, CLI agents still "make erroneous assumptions about their game progress." | PokéAgent paper (arXiv 2603.15563) | Progress and state always come from memory, never from the model's belief. |
| Reasoning gets worse when the party is low on HP or PP ("agent panic"): forgetting tools, fixating on items that don't exist ("Tea"), thinking Full Heal restores HP, not using Revives it had. | DeepMind Gemini 2.5 report; Gemini Plays Pokémon | Low-HP moments are when we need the most structure. Item effects come from extracted data, never from memory. Code should offer the options (heal, switch, item) on screen, so the model isn't relying on recall. |
| Small tactical errors compound; weaker models don't recover. | PokéAgent (battle track) | Plan before each boss; switch with a reason after any surprise; cap retries. |
| The model can level up or make progress, but not both at once. | Claude Plays Pokémon analysis | Explicit grind and progress goals with exit conditions, set by the planner and enforced by code. |
| Retried the same losing battle 40 times without changing the team; used a 0-PP move with no error. | ClaudeUnbound | Count retries per boss; code rejects illegal actions loudly. (In a Nuzlocke there are no retries, but the same failure shows up as stubbornly repeating a plan that isn't working.) |
| Agents report success more often than failure. | LessWrong commentary | The goal result comes from code checking memory; the model can't mark a goal done itself. |
| Type-matchup slips; JSON format failures; thinking mode improves win rate. | LLM battle-agent paper (arXiv 2512.17308) | Code supplies effectiveness and damage numbers for every option; output is a fixed structure; thinking is on for battles that matter. |
| A second instance acting as a critic helps avoid common failure modes. | Gemini Plays Pokémon comparison | A pre-mortem or critic pass on high-stakes decisions only. |

## 2. Decision model: four tiers

Claude never makes a decision from scratch. Code always builds a **decision packet**: the situation, the legal options, the numbers (calc, speed order, KO odds, cap headroom), risk flags, and the relevant wiki lines. Claude picks an option and writes a 1–3 sentence reason, which goes to the event log. Code checks the choice before carrying it out.

| Tier | Who | Used for | Cost |
|---|---|---|---|
| **0. Rules and legality** | Code | Nuzlocke rules, level caps, illegal actions (0 PP, banned items, a dead Pokémon), "don't KO the first encounter" | 0 tokens |
| **1. Autopilot policies** | Code (configured per run in `policy.yaml`) | Routine fights, healing thresholds, restocking, repels, dialogue, overworld status cures, inventory housekeeping | 0 tokens |
| **2. Tactical** | Claude with a decision packet | Risky battle turns, catch attempts, move learning, evolution, swapping party members, held items, using healing items in battle | ~1 call per decision |
| **3. Strategic** | Claude as **planner**, once per segment and on events | Segment plan (boss prep, target level, team for the gym, shopping list, HM plan, grind budget) written to `run.md` and checked by code | A few calls per segment |
| **4. Escalation** | The user | Puzzles, unclear rules, and any situation the planner marks "unsure" | — |

**What moves a turn from Tier 1 to Tier 2:**
- Any party Pokémon could faint this turn: the calc's maximum roll, including a crit, is at least its current HP.
- A boss, gym, rival or double battle.
- The first encounter on a route.
- An unexpected event: a miss, a crit, a status, an ability triggering, a switch-in.
- Any action Tier 1 doesn't cover.

**Critic pass:** for boss battles, the start-of-battle plan and any turn where a death is possible get a second "what could kill us here?" check before the action is committed.

## 3. Decision areas and their caveats

Owner: R = rules (code), A = autopilot (code), T = tactical (Claude), S = strategic (Claude planner), U = user.

### 3.1 Battle turns
| Caveat | Owner | Handling |
|---|---|---|
| Damage is a range (85–100%), crits in Gen 3 are 1/16 at 2× and ignore stat drops, and accuracy isn't guaranteed (Sand Attack, Double Team, 70%-accuracy moves). "Usually safe" isn't safe. | A/T | The packet shows the worst case including a crit, and the chance of a KO. Safety is judged on the worst case for our side, not the average. |
| In Gen 3, physical or special depends on the move's **type**, not the move (Shadow Ball is physical; Crunch is special). Hacks with the split change this. | R | Taken from the ROM profile; the calc is set to match. The model never decides this. |
| Abilities: Intimidate, Sturdy, Levitate, Wonder Guard, Truant, Static/Flame Body/Effect Spore on contact, Swift Swim/Chlorophyll, Pressure (extra PP drain), Shed Skin, Synchronize, Arena Trap/Shadow Tag (can't switch), Huge/Pure Power. | A/T | The ability comes from memory; the packet notes its effect. |
| Weather (sun, rain, sand, hail), Spikes, Leech Seed, Toxic counters, Perish Song, trapping moves (Wrap, Whirlpool), Destiny Bond, Self-Destruct/Explosion users (Gym 2–4 rock and ghost trainers). | T | The packet flags these hazards each turn. |
| **Hidden information:** memory exposes the opponent's moves, held item, ability, EVs and IVs, and sometimes its chosen action and the next random numbers. | **U** | Needs a policy (6.1). Reading the next random numbers or the opponent's chosen action is banned in every case: that's cheating, not information. |
| Trainer AI: Gen 3 vanilla AI has flags (checks for bad moves, tries to KO, uses items such as Hyper Potion and Full Restore on bosses). Hack AIs (CFRU, expansion) switch and predict. | T | The wiki trainer page notes AI behaviour; the packet allows for the opponent healing. |
| Double battles (Emerald has many, including Tate & Liza): choosing targets, moves that hit both sides (Earthquake hits your partner, Explosion hits everyone), partner abilities (Lightning Rod). | T | The calc runs in doubles mode; the packet lists the target for every option. |
| Switching takes a hit. Shift mode (the Emerald default) gives a free switch after a KO, which also reveals the next opponent. Set mode removes that. | R/T | A rules setting (6.4). With Shift, the packet offers the free switch with calcs against the incoming Pokémon. |
| PP running out, Struggle; Pressure drains extra PP. | R | PP is tracked; Tier 1 warns when PP is low. |
| Running from wild battles can fail; Smoke Ball; trapping abilities. | A | Chance to flee calculated in code. |
| "Panic" when low on HP. | T | The packet always lists switch, heal, sacrifice and run with numbers, so the model chooses rather than recalls. |

### 3.2 Catching (encounter decisions)
| Caveat | Owner | Handling |
|---|---|---|
| A first encounter can be killed by our own attack (crits, Sturdy breaking, burn or poison chip) and is then lost forever. | R/T | Tier 0 blocks a move whose minimum roll would KO, unless Claude explicitly says it's fine to let the encounter go. False Swipe is preferred. |
| Wild Pokémon that flee or end the battle themselves: Abra's Teleport, Roar or Whirlwind, Self-Destruct (Geodude in Granite Cave), Memento, Perish Song. | T | The packet flags these; the move order puts sleep or paralysis first. |
| Wild Pokémon can kill our lead (a Geodude Self-Destruct, a high-level cave Pokémon). | T | Sending out a sturdy lead is part of `find_encounter`. |
| Catch odds depend on ball type, status (sleep or freeze ×2; paralysis, poison or burn ×1.5 in Gen 3) and HP. | A | Code works out the catch chance; the packet shows the chance per ball. |
| Ball supply and money. | S | The segment shopping list includes balls. |
| Encounter rules: dupes clause, shinies, static and gift Pokémon, Safari Zone, fishing as separate encounters, Repel's effect on the encounter, eggs. | U/R | Rules settings (6.3). |
| Synchronize lead to influence nature; Intimidate or Keen Eye leads reduce low-level encounters. | S | Optional; allowed or not per run. |

### 3.3 Healing and survival
| Caveat | Owner | Handling |
|---|---|---|
| **Gen 3 overworld poison can faint a Pokémon** (from Gen 5 on it stops at 1 HP). A poisoned Pokémon walking around = a death. | **A (hard rule)** | Code cures poison immediately on the overworld (Antidote, Pecha Berry or a Pokémon Center), or blocks movement until it's cured. The poisoned Pokémon is never left in the party while travelling. |
| When to go back to a Pokémon Center versus pushing on: distance, which trainers are left, unavoidable trainers on the way back. | A/S | Autopilot: heal if the party's total HP falls below X%, or any Pokémon is below Y%, or before a boss. The planner sets X and Y per segment. |
| Using healing items in battle versus switching. Item use costs a turn and the opponent still attacks: healing that just gets KO'd again wastes the item and the turn. | T | The packet shows whether healing outpaces the damage taken. |
| Whiting out. | R/U | Usually means the run is over (6.2). |
| Revive and Max Revive are effectively useless (fainted = dead). Sacred Ash, the same. | R | Blocked. They can be sold for money. |
| Status cures: Full Heal does **not** restore HP. Lum, Chesto and Cheri berries as held items. | A | Item effects come from extracted data. |
| Sleep (2–5 turns in Gen 3), freeze, confusion and attraction are risky in a boss fight. | T | Flagged. Lum or Chesto suggested as held items before bosses. |

### 3.4 Experience and levels
| Caveat | Owner | Handling |
|---|---|---|
| **Level caps:** Gen 3 can't refuse experience. A Pokémon at the cap still gains EXP from any fight it takes part in, including when it's holding Exp. Share. | R/A | Over-cap Pokémon are benched (box or rear slots with no Exp. Share). A forced overflow is logged as `rule_note`. Grinding stops at the cap. |
| Gen 3 EXP doesn't scale with level difference, so early grinding is efficient and over-levelling is easy. | S | The planner targets "cap − 0..2" by the boss. |
| EXP is split between everyone who took part; the Exp. Share holder takes half. Switch-training (lead, then switch out) to raise weak Pokémon. | A | Grind policy uses switch-training for underlevelled members. |
| Rare Candies: they push past the cap and skip moves learned on the way (in Gen 3, Rare Candy still triggers the moves). | R/S | Rare Candy use is checked against the cap. |
| EVs: Gen 3 has no way to reduce EVs (Pomeg and the other berries only do this from Gen 4 on; some hacks add it). Usually ignored. | — | Out of scope for decisions, but tracked in state. |
| Grinding is risky in a Nuzlocke (crits from wild Pokémon), costs time, and runs into the "level or progress, not both" problem. | S/A | The planner sets a grind budget (minutes or EXP) and an exit condition; autopilot grinds against easy targets only and stops on any danger flag. |

### 3.5 Moves, TMs, HMs
| Caveat | Owner | Handling |
|---|---|---|
| **TMs are single-use in Gen 3** (reusable in some hacks). | T/S | The planner assigns each TM to a Pokémon explicitly; code refuses to use one without that assignment. |
| HM moves can't be forgotten without the Move Deleter (Lilycove in Emerald, Fuchsia in FRLG). An HM user can lose its slot when it dies. | S | HM plan per segment: who holds Cut, Strength, Surf, Rock Smash, Flash, Waterfall, Dive and Fly. Prefer a spare "HM slave" in the box or rear slots. Check that the HMs needed for progress are always covered by a living Pokémon (softlock guard). |
| Learning a move means forgetting one; the in-game screen requires the right button sequence. | T/A | Claude chooses from a packet comparing old and new moves (power, coverage, PP). The menu itself is handled by code. |
| Move Tutors (Emerald has many, single-use) and the Move Relearner. | S | Noted in the wiki and in the plan. |

### 3.6 Evolution
| Caveat | Owner | Handling |
|---|---|---|
| Evolving can be delayed with B to learn moves earlier (e.g. Lombre, Pupitar, Kirlia) or to keep a type matchup. | T | Code pauses at the evolution and gives Claude the trade-off (move list before and after, stat gain). |
| Evolution stones are single-use. Trade evolutions need a trade in vanilla; hacks often replace them with an item or level. | S | Taken from extracted evolution data. |
| Everstone. | T | Optional held item. |
| Nincada: Shedinja appears only if there's a free party slot and a Poké Ball in the bag. Does Shedinja count as a free Pokémon? | U | Rules question (6.3). |

### 3.7 Held items
| Caveat | Owner | Handling |
|---|---|---|
| Leftovers, Shell Bell, type boosters (Charcoal, Mystic Water), Quick Claw, King's Rock, BrightPowder, Scope Lens, Focus Band, Choice Band; berries (Oran, Sitrus, Lum, Chesto, Cheri, Pecha). Gen 3 has no Focus Sash and no Life Orb. | S/T | Assigned by the planner per segment; swapped before bosses through a code step. |
| Berries are used up: they need restocking (Emerald has berry trees and a berry-growing timer). | A | Inventory housekeeping tracks berry stock. |
| Pickup Zigzagoon and Pickup items. | A | Collected automatically after battles. |
| Held items lost to Thief or Knock Off. | T | Logged. |

### 3.8 Inventory, money and shopping
| Caveat | Owner | Handling |
|---|---|---|
| Money is limited (and halves on a white-out, though that's usually game over). | S | The segment shopping list is costed against current money. |
| Bag pocket limits; the PC item box. | A | Housekeeping moves extras to the PC. |
| Repels: they avoid danger on dangerous routes, but they can also stop us getting a route's encounter. | S/A | The planner chooses where repels are used. Code keeps the encounter goal ("encounter first, then repel"). |
| Escape Rope out of caves; Fly; access to a Pokémon Center. | A | Part of the healing route planner. |
| X items in boss fights (often allowed). | T | Only if the rules allow battle items (6.3). |
| Rare and limited items (Master Ball, single TMs, Lucky Egg). | S | Kept until the planner allocates them. |

### 3.9 Team and box management
| Caveat | Owner | Handling |
|---|---|---|
| Choosing the six from the box against the next boss (types, the calc against the boss team, speed, recovery). | S | The pre-boss plan runs the calc of every box member against every boss Pokémon (extracted team) and proposes a six. |
| Lead order and shift switching. | T | Part of the boss plan. |
| Graveyard box: dead Pokémon must never be withdrawn. | R | Blocked by Tier 0. |
| HM coverage and the softlock guard (also 3.5). | R/S | Code checks before every box operation. |
| Box limits, and keeping a clean box. | A | Housekeeping. |

### 3.10 Exploration and progress
| Caveat | Owner | Handling |
|---|---|---|
| "Level or progress, not both": the agent drifts. | S | `run.md` always holds one current objective plus its exit condition. The watchdog checks progress flags. |
| Wrong beliefs about progress (thinking a gym is done when it isn't). | R | Progress comes only from badge flags, story flags and map ids in memory. |
| Optional areas, hidden items, side trainers: worth the risk? | S | Planner settings (`explore_optional: on/off`, `fight_optional_trainers`). |
| Story-blocked paths; NPCs blocking until a flag is set. | A/U | The wiki's story-flag map, otherwise escalate. |
| Puzzles (Sootopolis ice, braille, strength boulders, Mossdeep gym, Trick House). | U | Escalate. The answer is written to the wiki. |

### 3.11 Hack-specific caveats
- **Moves and abilities the calc doesn't know:** custom hack moves or abilities missing from Showdown's data. Fallback: our own Gen 3 damage formula in Python with an "uncertain" flag, plus a note in the wiki.
- **Smarter hack AI** (it switches, predicts, uses items): the packet's worst case should assume the opponent makes the best reply.
- **Difficulty modes** (hard mode, level scaling, fixed trainer EVs): stored in the profile.
- **Expanded mechanics:** the physical/special split, Fairy, newer abilities and items (Focus Sash, Life Orb, Assault Vest), mega evolution, Z-moves (CFRU): the mechanics generation set in the profile switches the calc and the packet hints.
- **Changed evolution methods, wild tables and items:** extracted, never assumed from vanilla.

## 4. Things the model must never do (enforced in code)
- Act on a belief about state that contradicts memory.
- Use item, move or mechanic knowledge from a different generation. Effects always come from extracted data and the wiki.
- Call a goal done without code confirming it.
- Read random-number state or the opponent's pending action.
- Load a save state.
- Exceed a step, grind or retry budget without escalating.

## 5. Model choice and cost
- **Tier 2 everyday decisions:** a fast, cheap model is enough when the packet is good. ClaudeUnbound ran its whole player on Haiku for about $6.
- **Tier 3 planning and boss critic:** a strong model (Opus or Sonnet) with thinking on.
- If you play inside a Claude Code session you started, the session's model is the player. Planner and critic calls can go to a different model through the MCP server. Implementation detail; the default is the session model for everything.

## 6. Decisions (user, 2026-11-16)
All of these are **per-run settings** in `rules.yaml`; these are the defaults.
1. **Hidden information: wiki-fair.** Trainer data from extraction (team, moves, items, abilities) is fair game, as is exact HP from memory. No wild Pokémon IVs, natures or abilities before catching, beyond what the battle screen shows. Reading random-number state or the opponent's pending action is always banned.
2. **White-out ends the run.**
3. **Encounters:** dupes clause on; shiny clause on; static and gift Pokémon count as the area's encounter; Shedinja counts as a standard encounter; fishing and surf aren't separate encounters; repel manipulation is allowed.
4. **Battle items are allowed.**
5. **Battle style: always Set.** Onboarding sets the in-game option; a state check confirms it at the start of every session.
6. **Over-cap Pokémon are benched.** On hacks with an always-on party-wide EXP Share, benched means boxed.
7. **Grinding is allowed up to the cap.**

## 7. Seaglass 3.0 notes (primary test ROM; to confirm at onboarding)
These change several of the Gen 3 caveats above. Section 3 lists vanilla behaviour; the ROM profile decides which version applies.
- **Physical/special split:** set per move, not per type. The calc runs in expansion mechanics mode.
- **Fairy type and Gen 4+ abilities:** the calc and the packet hints use modern data (Focus Sash, Life Orb and similar items may exist; check the extracted item table).
- **Reusable TMs:** the "single-use TM" planning rule is off.
- **Reworked HM system:** the HM softlock guard depends on how it works (field moves might not need a party slot). To verify.
- **Party-wide EXP Share:** every party member gains EXP, so the level-cap rule means boxing over-cap Pokémon, and switch-training doesn't apply.
- **Soft level caps (toggle on by default):** Rare Candies and EXP items can't go past the next gym leader's level, but battle EXP still can. The pipeline's own cap rule stays in force, and the in-game cap is checked against the extracted gym teams.
- **Smarter AI and Challenge mode:** the worst case in the packet assumes the opponent's best reply. The difficulty setting goes in the run's `rules.yaml`.
- **Type effectiveness shown in the battle UI and an IV/EV summary viewer:** both are fine under wiki-fair, since the player can see them. The IV viewer is used only on caught Pokémon.
- **GameCube cheat codes and Mystery Gift codes:** forbidden in challenge runs (`cheats_and_codes: forbidden`).
- **Following Pokémon:** the navigator must not treat the follower as a blocking NPC.
- **Minigames** (Scuba Safari, Pinball): whether their rewards or encounters count is a per-run rule. Default: Pokémon from minigames count as that area's encounter.

## Sources
- PokéAgent Challenge: arXiv 2603.15563 — https://arxiv.org/html/2603.15563
- LLMs as Pokémon battle agents: arXiv 2512.17308 — https://arxiv.org/html/2512.17308v1
- Gemini "agent panic": https://techcrunch.com/2025/06/17/googles-gemini-panicked-when-playing-pokemon ; item and team mistakes: https://www.greaterwrong.com/posts/7mqp8uRnnPdbBzJZE/is-gemini-now-better-than-claude-at-pokemon
- Claude Plays Pokémon analysis: https://www.lesswrong.com/posts/HyD3khBjnBhvsp8Gb/so-how-well-is-claude-playing-pokemon
- ClaudeUnbound write-up: https://scotscottmca.com/posts/claude-played-pokemon-unbound/
