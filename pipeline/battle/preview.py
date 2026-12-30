"""Battle preview and decision packets: numbers laid out for the LLM, never a recommendation.

`battle_preview` runs the damage calc for every known move on both sides and adds hit chance,
secondary effects, turn order and chance to act (pipeline.battle.mechanics). `move_learn_packet`
and `evolution_packet` lay out what a 5th-move or evolution choice changes. Everything here is
pure given a `tables` (RomTables-like) and a `calc` object with `.calc(attacker, defender, move,
field=None)`.
"""

from __future__ import annotations

import json
import math
import re
from dataclasses import replace
from functools import lru_cache
from pathlib import Path
from types import SimpleNamespace

from pipeline.battle.condition_rules import (choice_lock, end_of_turn, field_overlay, hazard_entry, move_block, move_lock,
                                             overlay, warnings)
from pipeline.battle.conditions import SIDES, conditions_from_state, status2_confirmed
from pipeline.battle.field import normalize
from pipeline.battle.hits import SELF_EFFECTS
from pipeline.battle.mechanics import (BADGE_BOOST_SAFE_SIDE, BADGES_UNREAD, FIRST_TURN_ONLY, FOE_WORST_RAISE, MOVE_EFFECT_NAMES,
                                       SPEED_BOOST_UNREAD, _ab, _item, act_chance, breaks_abilities, crit_chance, effect_names, effective_speed, first_chance,
                                       flinch_chance, hidden_reach, hit_chance, last_resort, misses_hidden, move_priority,
                                       crit_ratio, ghost_curse, norm_move, priority_blocked, raised, roost_types, rules_for, run_odds, setup_stages,
                                       secondary_summary, speed_rules, status_move_check, switch_trap, target_of, turn_order)
from pipeline.battle.orders import LOCKED
from pipeline.battle.power_rules import CALC_SELF_DOUBLES, CALLS_A_MOVE, POWER_RANGE, chain_power, shown_power
from pipeline.battle.preview_conditions import (_mem, ability_specs, calc_field,  # noqa: F401
                                                condition_notes, crit_into, crit_pct, gendered, ko_text,
                                                CRIT_SLACK_HP, DOUBLED_KEYS, WIDE_CRIT_SLACK_HP, other_chain,
                                                row_adjust)
from pipeline.battle.state import BOOST_KEYS, NATURES, BattleMon, _gender, decode_status
from pipeline.calc.service import CalcError
from pipeline.rom.evo_methods import method_name, method_names
from pipeline.rom.hold_effects import hold_effect_name, hold_effect_names
from pipeline.rom.tables import CATEGORIES, TYPE_NAMES, TablesError, type_list, type_name
from pipeline.state.storage import calc_stats as storage_calc_stats

NAMES_JSON = Path(__file__).resolve().parent.parent / "calc" / "calc_names.json"
STAT_KEYS = ("hp", "atk", "def", "spe", "spa", "spd")
# aliases applied to the normalised id before the calc-name lookup
_ALIASES = {"nidoran♀": "nidoranf", "nidoran♂": "nidoranm"}
_CALC_STATUS = {"slp", "psn", "brn", "frz", "par", "tox"}
SCREENS = ("reflect", "light_screen", "aurora_veil", "tailwind", "safeguard", "mist")


# -- names ---------------------------------------------------------------------------------------

def _id(s: str) -> str:
    s = (s or "").lower()
    if s in _ALIASES:
        return _ALIASES[s]
    return re.sub(r"[^a-z0-9]", "", s)


@lru_cache(maxsize=1)
def _calc_names() -> dict[str, dict[str, str]]:
    raw = json.loads(NAMES_JSON.read_text())
    return {k: {_id(n): n for n in v} for k, v in raw.items()}


def calc_name(kind: str, name: str, known: dict | None = None) -> str | None:
    """Canonical @smogon/calc name for a ROM display name, or None when calc doesn't know it.
    `known` ({id: name}) overrides the bundled Gen 9 name list (tests)."""
    return (known if known is not None else _calc_names()[kind]).get(_id(name))


# -- stats ---------------------------------------------------------------------------------------

def calc_stats(base: dict, level: int, ivs: dict, evs: dict, nature: str) -> dict:
    """storage.calc_stats for a nature name (unknown = neutral) and IV/EV dicts that may omit stats (= 0)."""
    zero = dict.fromkeys(STAT_KEYS, 0)
    return storage_calc_stats(base, {**zero, **ivs}, {**zero, **evs}, level,
                              NATURES.index(nature) if nature in NATURES else 0)


def _stat_diffs(mon, spec_ivs, evs, tables, nature) -> dict:
    base = tables.species(mon.species_id).base
    calc = calc_stats(base, mon.level, spec_ivs, evs, nature)
    ram = {**mon.stats, "hp": mon.max_hp}
    return {k: (calc[k], ram[k]) for k in STAT_KEYS if k in ram and calc[k] != ram[k]}


def infer_evs(mon, tables) -> tuple[dict | None, str | None]:
    """Foe EVs are not in RAM. With EVs 0 the calc stats may differ from the RAM stats; solve each
    stat's smallest EV (steps of 4, 0-252) that reproduces it. A stat no EV reproduces takes the smallest
    EV whose stat is at least the RAM one (252 when none is); solved stats keep theirs. Returns (evs, note)."""
    ivs = mon.ivs or {k: 31 for k in STAT_KEYS}
    zero = {k: 0 for k in STAT_KEYS}
    diff = _stat_diffs(mon, ivs, zero, tables, mon.nature)
    if not diff:
        return None, None
    base = tables.species(mon.species_id).base
    ram = {**mon.stats, "hp": mon.max_hp}
    solved, bad = dict(zero), []
    for k in diff:
        stat = lambda ev: calc_stats(base, mon.level, ivs, {**zero, k: ev}, mon.nature)[k]  # noqa: E731
        # higher is the safe side for every stat: foe atk/spa never understate its damage to us,
        # def/spd/hp never overstate ours to it, spe never wrongly puts us first
        solved[k] = next((ev for ev in range(0, 253, 4) if stat(ev) >= ram[k]), 252)
        if stat(solved[k]) != ram[k]:
            bad.append(f"{k} (RAM {ram[k]}, assumed EV {solved[k]} = {stat(solved[k])})")
    txt = ", ".join(f"{k} {c} vs {r}" for k, (c, r) in diff.items())
    inferred = ", ".join(f"{k} {solved[k]}" for k in diff)
    note = f"foe stats differ from RAM at EV 0 ({txt}); inferred EVs: {inferred}"
    if bad:
        note += (f"; no EV solves {', '.join(bad)}: the nearest higher-or-equal EV is assumed, so the preview "
                 "shows no less foe damage, no more of ours and no slower foe than the game")
    return solved, note


def stat_ivs(mon, tables) -> tuple[dict | None, str | None]:
    """A foe whose RAM stats are below what its IVs give at EV 0: the IVs that give them, for the calc only, and the note.
    A game script may fill the stats before it rolls the IVs (a static legendary); the RAM stats are the battle's."""
    if not mon.ivs:
        return None, None
    ivs, zero = mon.ivs, dict.fromkeys(STAT_KEYS, 0)
    low = {k: d for k, d in _stat_diffs(mon, ivs, zero, tables, mon.nature).items() if d[1] < d[0]}
    base, out = tables.species(mon.species_id).base, dict(ivs)
    for k, (_, ram) in list(low.items()):
        iv = next((i for i in range(ivs[k]) if calc_stats(base, mon.level, {**ivs, k: i}, zero, mon.nature)[k] == ram), None)
        if iv is None:
            low.pop(k)          # not from IVs: infer_evs takes the safe side and says so
        else:
            out[k] = iv
    if not low:
        return None, None
    return out, (f"foe stats in battle are below what its IVs give ({', '.join(f'{k} {r}, not {c}' for k, (c, r) in low.items())}): "
                 "the numbers use the battle's own; the game may recalculate them once it is caught")


def stats_note(side: str, mon, spec: dict, tables) -> str | None:
    diff = _stat_diffs(mon, spec["ivs"], spec["evs"], tables, spec["nature"])
    if not diff:
        return None
    return f"{side} stats differ from RAM (EVs?): " + ", ".join(f"{k} {c} vs {r}" for k, (c, r) in diff.items())


# -- bridge: mon / move -> calc request ----------------------------------------------------------

def ability_effect(name: str, tables) -> dict | None:
    """The ROM profile's description of an ability the calc does not know (`mechanics.ability_effects`):
    {"as": "<calc ability>"} or {"type_boost": {"<Type>": mult}}; None when it has none."""
    prof = getattr(tables, "profile", None)
    return ((getattr(prof, "mechanics", None) or {}).get("ability_effects") or {}).get(name)


# shortcut: an ability the calc does not know is assumed to boost a foe's hit by at most 2x (D-180, D-191: a hack's
# Water Power measured 2x); a stronger one, or one that acts another way (multi-hit, crit, priority), slips past;
# describe it in the profile
UNMODELLED_ABILITY_BOUND = 2.0


def _scale(x: float, k: float, foe: bool) -> float:
    """A foe's number rounds up, ours to nearest: neither shows less of theirs."""
    return math.ceil(round(x * k * 10, 6)) / 10 if foe else round(x * k, 1)


def _ohko(nums: dict, target) -> str | None:
    """The one-hit KO judgement of {minPct, maxPct, critMaxPct} against `target`'s current HP (`_kills`' rule)."""
    def kills(k):
        return nums.get(k, 0) * target.max_hp / 100 >= target.hp - 0.5
    return ("guaranteed OHKO" if kills("minPct") else "possible OHKO" if kills("maxPct")
            else "OHKO only with a critical hit" if kills("critMaxPct") else None)


def bound_ko(row: dict, target) -> None:
    """A row whose bounds (crit_could_be_up_to, could_be_up_to: an other-chain modifier or a wide spread) reach a KO
    its plain numbers do not: the `ko` text adds the bound's judgement, the one `_kills` decides by. An unmodelled
    ability's bounds have their own tail (ability_rows)."""
    up = {k: upper_pct(row, k) for k in ("minPct", "maxPct", "critMaxPct") if k in row}
    if "ability_unmodelled" not in row and (ko := _ohko(up, target)) != _ohko(row, target):
        row["ko"] = f"{row.get('ko') or 'no OHKO'}; at its bound (an unread or other damage modifier): {ko}"


def hidden_x2(row: dict, foe: bool, why: str, target) -> None:
    """A damage row whose move hits a semi-invulnerable target for double (`hidden_reach` 2): every number x2, and
    the KO text judged again on them against `target`."""
    for key in (*DOUBLED_KEYS, "grows_to"):
        if key in row:
            row[key] = _scale(row[key], 2, foe)
    if "next_hit" in row:
        row["next_hit"] = [_scale(x, 2, foe) for x in row["next_hit"]]
    if "ko" in row:
        row["ko"] = _ohko(row, target)
    row["hidden_x2"] = why
    row.pop("kills_on_rolls", None)     # the rolls are the plain hit's


def rolls_ko(row: dict, res: dict, hp: int) -> None:
    """`kills_on_rolls` "n of 16" on a row whose `ko` is a chance: the calc's one-hit `rolls` (`res`) at or above the
    target's current `hp`. Only while the row still shows `res`'s numbers (nothing scaled it) and n is not 0."""
    rolls, ko = res.get("rolls"), row.get("ko")
    if not rolls or not ko or ko.startswith("guaranteed") or (row["minPct"], row["maxPct"]) != (res["minPct"],
                                                                                                 res["maxPct"]):
        return
    if n := sum(r >= hp for r in rolls):
        row["kills_on_rolls"] = f"{n} of {len(rolls)}"


def ability_rows(row: dict, spec: dict, move_type: str | None, foe: bool) -> None:
    """Apply the user's ability that the calc does not model to one row: the profile's `type_boost` multiplies a damage
    row of that type (`ability_applied`); otherwise every row says `ability_unmodelled`, and a foe damage row gets
    `could_be_up_to` / `crit_could_be_up_to` at UNMODELLED_ABILITY_BOUND times its max (our rows are never raised)."""
    def scale(x: float, k: float) -> float:
        return _scale(x, k, foe)
    boost = spec.get("ability_boost")
    if boost:
        k = boost["type_boost"].get(move_type)
        if k and "critMaxPct" in row:
            for key in (*DOUBLED_KEYS, "grows_to"):
                if key in row:
                    row[key] = scale(row[key], k)
            if "next_hit" in row:
                row["next_hit"] = [scale(x, k) for x in row["next_hit"]]
            row["ability_applied"] = boost["name"]
            row["ko"] = f"not recomputed for {boost['name']}'s boost: judge by minPct/maxPct"
        return
    name = spec.get("ability_unmodelled")
    if not name:
        return
    row["ability_unmodelled"] = name
    if foe and "critMaxPct" in row:     # on crit_into's wide bound where it set one
        for key, bound in _UPPER.items():
            row[bound] = scale(row.get(bound, row[key]), UNMODELLED_ABILITY_BOUND)
        if "grows_to" in row:
            row["grows_to"] = scale(row["grows_to"], UNMODELLED_ABILITY_BOUND)


# what hurts the attacker when it makes contact (expansion 1.9.3, battle_util.c): the target's ability or held item
# -> (name, 1/n of the attacker's max HP). Keyed by the read name: an unread one gives no chip and no claim of safety.
CONTACT_CHIP = {"roughskin": ("Rough Skin", 8), "ironbarbs": ("Iron Barbs", 8), "rockyhelmet": ("Rocky Helmet", 6)}


def _pct_up(hp: float, max_hp: int) -> float:
    """`hp` as % of `max_hp`, rounded up to 0.1: damage against us is never rounded down."""
    return math.ceil(round(1000 * hp / max_hp, 6)) / 10


def self_damage(row: dict, recoil: list | None, mv: dict, user, target, rules: dict) -> None:
    """Our row: `self_damage_pct` (all its HP for a move that faints its user, half its max for a Ghost's Curse; else
    recoil, a critical hit's counted, plus contact chip; as % of OUR max HP rounded up) and `self_damage_why`;
    `recoil` None: the calc gave no numbers, so only the chip is known. A move that crashes on a miss gets `self_damage_on_miss_pct` by the generation's rule (rules `crash_half_max_hp`)."""
    eff = mv.get("effect_name")
    kind = "sacrifice" if eff == "EFFECT_LUNAR_DANCE" else SELF_EFFECTS.get(eff)
    if kind == "sacrifice":
        row.update(self_damage_pct=_pct_up(user.hp, user.max_hp), self_damage_why="it makes its user faint")
        return
    if ghost_curse(eff, user.types):      # a cost, not damage: Magic Guard does not stop it
        row.update(self_damage_pct=_pct_up(max(1, user.max_hp // 2), user.max_hp),
                   self_damage_why="a Ghost's Curse costs half its max HP")
        return
    if row.get("status") or _ab(user) == "magicguard":
        return
    hp, why = (recoil or [0, 0])[1], []
    if kind == "hp_cost":        # also on a miss or an immune target, where the calc gives no recoil
        hp = max(hp, (user.max_hp + 1) // 2)
    if hp:
        why.append(f"recoil up to {hp} HP")
    if ("contact" in (mv.get("flags") or ()) and row.get("maxPct") != 0
            and _ab(user) != "longreach" and _item(user) != "protectivepads"):
        for key in (_ab(target), _item(target)):
            if key in CONTACT_CHIP:
                name, n = CONTACT_CHIP[key]
                hp += max(1, user.max_hp // n)
                why.append(f"{name}: 1/{n} of our max HP on contact")
        if hp and recoil is None:
            why.append("damage not calculated: any recoil is not counted, only the contact chip")
    if hp:
        row.update(self_damage_pct=_pct_up(hp, user.max_hp), self_damage_why="; ".join(why))
    if mv.get("effect_name") == "EFFECT_RECOIL_IF_MISS":
        if rules["crash_half_max_hp"]:
            row["self_damage_on_miss_pct"] = _pct_up(max(1, user.max_hp // 2), user.max_hp)
        elif "maxPct" in row:      # half the damage it would have dealt: its max, rounded up
            row["self_damage_on_miss_pct"] = _pct_up(math.ceil(row["maxPct"] * target.max_hp / 100) / 2,
                                                     user.max_hp)
        else:
            row["self_damage_on_miss_pct"] = None
            row["self_damage_on_miss_why"] = "half the damage it would deal, which is unknown"


def recoil_with_crit(crit: dict, k: float, wide: bool) -> list | None:
    """The calc's recoil [min, max] HP on its crit result (`crit`): the most a use may cost. At this ROM's multiplier
    (`k`, crit_pct) the max is scaled with half that slack (no recoil is over half the damage), never over
    `recoilMost`, the recoil of a hit for all the HP the target has left."""
    r = crit.get("recoil")
    if not r or k == 1 or not r[1]:
        return r
    slack = (WIDE_CRIT_SLACK_HP if wide else CRIT_SLACK_HP) // 2 + 2      # 2: the calc's own rounding down, scaled
    return [r[0], max(r[1], min(crit.get("recoilMost", r[1]), math.ceil(r[1] * k) + slack))]


def self_ko_warnings(rows: list, user, target, label: str, rules: dict) -> list[str]:
    """Our usable moves whose own cost (`self_damage`) can faint their user at its current HP, and Struggle when no
    move has PP left (its recoil ignores Rock Head and Magic Guard; Gen 3: a quarter of the damage dealt)."""
    at = f"{user.hp}/{user.max_hp} HP"
    out = []
    for r in rows:
        if r.keys() & {"blocked", "fails"}:
            continue
        for key, why in (("self_damage_pct", r.get("self_damage_why")),
                         ("self_damage_on_miss_pct", "the crash if it misses or is blocked")):
            if r.get(key) and r[key] * user.max_hp / 100 >= user.hp - 0.5:
                out.append(f"{label}'s own {r['move']} can faint it at {at}: {why}")
                break
    cost = max(1, (target.hp if rules.get("gen") == 3 else user.max_hp) // 4)
    if rows and all(r["pp"] == 0 for r in rows) and cost >= user.hp:
        out.append(f"{label} has no PP left: Struggle's recoil (up to {cost} HP) can faint it at {at}")
    return out


def to_calc_pokemon(mon, tables, *, ivs=None, evs=None, nature=None, known_species=None,
                    known_abilities=None, known_items=None) -> dict:
    """PokemonSpec for calc.mjs from a BattleMon. Overrides carry the ROM base stats and the
    current battle types (D-052); the species-table types are only a fallback."""
    sp = tables.species(mon.species_id)
    types = list(mon.types) or type_list(tables, sp.types)
    cname = calc_name("species", sp.name, known_species)
    spec = {
        "species": cname or "Mew", "level": mon.level,
        "nature": nature or mon.nature or "Hardy",
        "ivs": dict(ivs if ivs is not None else (mon.ivs or {k: 31 for k in STAT_KEYS})),
        "evs": dict(evs) if evs else {k: 0 for k in STAT_KEYS},
        "boosts": {k: mon.boosts.get(k, 0) for k in ("atk", "def", "spa", "spd", "spe")},
        "curHP": mon.hp,
        "overrides": {"types": types, "baseStats": dict(sp.base)},
    }
    if _ab(mon) == "suppressed":      # left out, the calc would take the species' own first ability
        spec["ability"] = "Ball Fetch"
    elif mon.ability:
        eff = ability_effect(mon.ability, tables) or {}
        # a name the calc does not know is never sent (it would be ignored): neither the ROM's nor the profile's "as"
        cab = calc_name("abilities", mon.ability, known_abilities) or \
            ("as" in eff and calc_name("abilities", eff["as"], known_abilities))
        if cab:
            spec["ability"] = cab
        elif "type_boost" in eff:
            spec["ability_boost"] = {"name": mon.ability, "type_boost": eff["type_boost"]}
        else:
            spec["ability_unmodelled"] = mon.ability
    if mon.item:
        # an item the calc's generation lacks (Life Orb on Gen 3) would be ignored: flagged on the rows instead
        # the calc has no Embargo: an inert item stands in for one that grounds or lifts (Acrobatics, Knock Off: still held)
        inert = (mon.volatile or {}).get("embargo") and _item(mon) in ("ironball", "airballoon")
        if cit := calc_name("items", "Destiny Knot" if inert else mon.item, known_items):
            spec["item"] = cit
        else:
            spec["item_unmodelled"] = mon.item
    st = (mon.status or {}).get("name")
    if st in _CALC_STATUS:
        spec["status"] = st
    gender = getattr(mon, "gender", None) or ("N" if getattr(sp, "gender_ratio", None) == 255 else None)
    if gender:               # the calc's default is "M"; an unread one is set per attack by `gendered`
        spec["gender"] = gender
    if not cname:
        spec["fallback"] = True
    return spec


# The ROM stores power 1 for moves whose power the game works out at use time (expansion 1.9.3).
# @smogon/calc works these out by name from inputs we already send (weight, HP, speed, level, item).
CALC_COMPUTES = {"Low Kick", "Grass Knot", "Heavy Slam", "Heat Crash", "Seismic Toss", "Night Shade",
                 "Sonic Boom", "Dragon Rage", "Flail", "Reversal", "Gyro Ball", "Electro Ball", "Crush Grip",
                 "Wring Out", "Hard Press", "Final Gambit", "Nature's Madness", "Fling", "Natural Gift"}
# what the calc cannot model: the row shows no damage and says why
NOT_MODELLED = {
    "EFFECT_OHKO": "one-hit KO if it hits (fails on a higher-level foe)",
    "EFFECT_COUNTER": "returns 2x the physical damage taken this turn",
    "EFFECT_MIRROR_COAT": "returns 2x the special damage taken this turn",
    "EFFECT_METAL_BURST": "returns 1.5x the damage taken this turn",
    "EFFECT_BIDE": "returns 2x the damage taken over 2 turns",
    "EFFECT_PSYWAVE": "random damage, 0.5x-1.5x the user's level",
    "EFFECT_SUPER_FANG": "halves the target's current HP",
    "EFFECT_ENDEAVOR": "cuts the target's HP down to the user's",
    "EFFECT_BEAT_UP": "one hit per able party member",
}
# a foe move that returns our hit: (the category of hit it returns, None for both; the factor)
_RETURNS = {"EFFECT_COUNTER": ("physical", 2), "EFFECT_MIRROR_COAT": ("special", 2), "EFFECT_METAL_BURST": (None, 1.5)}
_EITHER_CATEGORY = ("EFFECT_SHELL_SIDE_ARM", "EFFECT_PHOTON_GEYSER")     # the category is picked in battle
# what a POWER_RANGE row's numbers leave out, added to its `why`
_RANGE_WHY = {"EFFECT_PRESENT": "or it heals the target instead (minPct 0)",
              "EFFECT_SPIT_UP": "fails with no Stockpile; the Stockpile count is not tracked, so the top is shown"}
_FRIENDSHIP_POWER = {"EFFECT_RETURN": lambda f: f, "EFFECT_FRUSTRATION": lambda f: 255 - f}


def damp_stops(user, mv: dict, battlers: list) -> str | None:
    """Why `user`'s explosion fails: a living battler of `battlers` (all on the field, `user` included) has Damp
    (expansion CancelerExplodingDamp: 1.15.2 the move's dampBanned flag, 1.9.3 its effect; the user pays nothing).
    None when none has, or when it is not sure: Mold Breaker or Neutralizing Gas may be behind an unread ability."""
    if "damp_banned" not in (mv.get("flags") or ()) and mv.get("effect_name") not in ("EFFECT_EXPLOSION",
                                                                                      "EFFECT_MIND_BLOWN"):
        return None
    up = [m for m in battlers if m.hp > 0]
    ignored = breaks_abilities(user, mv) is not False or any(_ab(m) in ("", "neutralizinggas") for m in up)
    holder = next((m for m in up if _ab(m) == "damp" and (not ignored or _item(m) == "abilityshield")), None)
    return holder and f"the Damp of {holder.nickname or holder.name} on the field stops explosions"


def one_hit_floor(mv: dict, user, target, hits=None) -> tuple[str, bool] | None:
    """What leaves `target` at 1 HP after one hit that would KO it (expansion 1.9.3): (why, sure). Sturdy (not past a
    breaker) and a Focus Sash only from full HP and only for a single hit (a second hit of a multi-hit move or
    Parental Bond KOs); a Focus Band at any HP, 10% chance. `sure` only when every fact is read; never for the Band.
    shortcut: Klutz, Embargo, Magic Room and Neutralizing Gas are not read; add them if they show up."""
    full_single = (target.hp == target.max_hp and not (hits and hits[0] > 1)
                   and (mv.get("strike_count") or 1) <= 1 and _ab(user) != "parentalbond")
    brk = breaks_abilities(user, mv, target)
    if full_single and _ab(target) == "sturdy" and brk is False:
        return "Sturdy", True
    if full_single and _item(target) == "focussash":
        return "Focus Sash", True
    if full_single and _ab(target) == "sturdy" and brk is None:
        return "Sturdy, unless the attacker's unread ability is Mold Breaker, Teravolt or Turboblaze", False
    if _item(target) == "focusband":
        return "Focus Band (10% chance)", False
    return None


def floor_ko(row: dict, mv: dict, user, target) -> None:
    """A damage row whose hit (or crit) can KO `target` but `one_hit_floor` leaves it at 1 HP: `survives_at_1` (sure:
    this hit cannot KO, and the ko text says so) or `may_survive_at_1` (the ko text adds "unless"; still a KO for
    every can-it-KO check)."""
    if "maxPct" not in row or row.get("bound"):
        return

    def kills(key):     # as switch_warning: within half an HP of the current HP is a KO
        return row.get(key, 0) * target.max_hp / 100 >= target.hp - 0.5
    f = one_hit_floor(mv, user, target, row.get("hit_count"))
    if not f or not (kills("maxPct") or kills("critMaxPct")):
        return
    why, sure = f
    row["survives_at_1" if sure else "may_survive_at_1"] = why
    if kills("maxPct") and sure:
        two = "guaranteed" if row.get("minPct", 0) >= 50 else "possible"
        row["ko"] = f"no OHKO: {why} leaves it at 1 HP; {two} 2HKO"
        row.pop("kills_on_rolls", None)
    elif kills("maxPct"):
        row["ko"] = f"{row.get('ko') or 'possible OHKO'}, unless {why} leaves it at 1 HP"


# the calc's own fixed damage (Seismic Toss, Dragon Rage, Sonic Boom): a crit does not change it
_FIXED_DAMAGE = {"EFFECT_LEVEL_DAMAGE", "EFFECT_FIXED_HP_DAMAGE", "EFFECT_FIXED_DAMAGE_ARG", "EFFECT_SONICBOOM",
                 "EFFECT_DRAGON_RAGE"}


def damage_bound(mv: dict, user, target) -> dict | None:
    """Row numbers for a move the calc cannot compute but whose damage the game's rule fixes or bounds
    (expansion 1.9.3, src/battle_script_commands.c), as % of the target's max HP rounded up. Exact: minPct and
    maxPct. Bounded (it returns damage taken, which the preview does not know): maxPct only, with `bound: True`
    (at most). `why` names the rule. None: truly unknown. Type immunity is not applied (numbers stay an upper bound)."""
    eff, mx = mv.get("effect_name"), target.max_hp

    def pct(hp: int) -> float:
        return math.ceil(1000 * max(0, hp) / mx) / 10

    def exact(lo: int, hi: int, why: str) -> dict:
        return {"minPct": pct(lo), "maxPct": pct(hi), "why": why}

    def bound(hp: int, why: str) -> dict:
        return {"maxPct": pct(hp), "bound": True, "why": why}

    if eff == "EFFECT_OHKO":                          # Cmd_tryKO
        if user.level < target.level:
            return exact(0, 0, "fails: the user's level is below the target's")
        if _ab(target) == "sturdy" and breaks_abilities(user, mv, target) is False:   # unread ability: it may break Sturdy
            return exact(0, 0, "fails: Sturdy")
        hp = target.hp - 1 if _item(target) == "focussash" and target.hp == mx else target.hp
        return exact(hp, hp, "one-hit KO when it hits (a Focus Sash at full HP leaves 1 HP)")
    if eff == "EFFECT_SUPER_FANG":                    # Cmd_damagetohalftargethp
        hp = max(1, target.hp // 2)
        return exact(hp, hp, "half the target's current HP")
    if eff == "EFFECT_ENDEAVOR":                      # Cmd_setdamagetohealthdifference
        # the user may be hurt before it moves, so its HP now is no floor: all but 1 HP is the most it can take
        return bound(target.hp - 1, "brings the target's HP down to the user's: never a KO, at most all but 1 HP")
    if eff == "EFFECT_PSYWAVE":                       # Cmd_psywavedamageeffect (B_PSYWAVE_DMG Gen 6+)
        return exact(user.level * 50 // 100, user.level * 150 // 100, "0.5x to 1.5x the user's level")
    # Counter / Mirror Coat / Metal Burst return the HP the user lost to the last hit this turn (gHpDealt, never more
    # than it had: it survived): Cmd_counterdamagecalculator, Cmd_mirrorcoatdamagecalculator, BS_CalcMetalBurstDmg
    if eff in ("EFFECT_COUNTER", "EFFECT_MIRROR_COAT"):
        return bound(2 * user.hp, "returns 2x the damage taken this turn: at most 2x the user's current HP")
    if eff == "EFFECT_METAL_BURST":
        return bound(user.hp * 3 // 2, "returns 1.5x the damage taken this turn: at most 1.5x the user's current HP")
    if eff == "EFFECT_BIDE":
        # 2x gBideDmg (CANCELLER_BIDE), summed in Cmd_datahpupdate over the turns it stores and survives. Not storing
        # yet: what it can still take, HP - 1. Storing: what it stored is unread, so from full HP, max HP - 1.
        # shortcut: a heal while it stores lets it store more (2x the HP healed); track gBideDmg if that bites.
        storing = bool((user.volatile or {}).get("bide_turns"))
        return bound(2 * ((user.max_hp if storing else user.hp) - 1),
                     "returns 2x the damage it takes while storing: at most 2x "
                     + ("its max HP - 1 (already storing)" if storing else "its current HP - 1"))
    return None


def hidden_power_type(ivs: dict) -> str:
    """battle_main.c (1.9.3): the low bit of each IV picks one of the 16 types between Fighting and Dark."""
    bits = sum((ivs[k] & 1) << i for i, k in enumerate(STAT_KEYS))
    t = 15 * bits // 63 + 2
    return TYPE_NAMES[t + 1 if t >= 10 else t]      # skips TYPE_MYSTERY (10)


UNVERIFIED_MOVES = "move data not verified on this ROM (`nuz extract --only battle_facts`): damage unknown"


def move_fields_verified(tables) -> bool:
    """The profile says the MoveInfo power/type/category/PP/priority offsets passed their anchor check (battle_facts).
    shortcut: tables with no profile (test fakes, never RomTables) count as verified; give them a profile if one
    ever reads a ROM."""
    prof = getattr(tables, "profile", None)
    if prof is None:
        return True
    return ((getattr(prof, "mechanics", None) or {}).get("move_fields") or {}).get("kind") == "verified"


def to_calc_move(move: dict, known_moves=None, *, mon=None, foe: bool = False) -> dict:
    """MoveSpec: calc name plus ROM overrides (base power when the ROM has one, type, category).
    Unknown to calc -> Tackle with the overrides and fallback true. `mon` is the user (friendship, IVs);
    `foe` makes an unreadable friendship count at max power. May carry `note` (for the row),
    `unknown: True` (do not calc: the damage is not modelled) and `power_range` (POWER_RANGE: sent at the
    top power, the caller adds the low end); the caller pops them."""
    cname = calc_name("moves", move["name"], known_moves)
    ov = {"type": move["type"], "category": move["category"]}
    spec = {"name": cname or "Tackle", "overrides": ov}
    eff, power = move.get("effect_name", ""), move.get("power")
    if eff in _FRIENDSHIP_POWER:
        f = getattr(mon, "friendship", None)
        if f is not None:
            ov["basePower"] = max(1, 10 * _FRIENDSHIP_POWER[eff](f) // 25)   # CalcMoveBasePower; 0 becomes 1
        elif foe:
            ov["basePower"] = 102
            spec["note"] = "friendship unknown: shown at max power 102"
        else:
            spec.update(unknown=True, note="friendship unreadable: power unknown")
    elif eff in POWER_RANGE:
        ov["basePower"] = POWER_RANGE[eff][1]
        spec["power_range"] = POWER_RANGE[eff]
    elif power == 1 and cname not in CALC_COMPUTES:      # the ROM's placeholder, never a real power
        spec.update(unknown=True, note=f"damage not calculated: {NOT_MODELLED.get(eff, 'power set in battle')}")
    elif power and power != 1:
        ov["basePower"] = power
    if eff == "EFFECT_HIDDEN_POWER":
        if getattr(mon, "ivs", None):
            ov["type"] = hidden_power_type(mon.ivs)
        else:
            spec["note"] = "IVs unknown: Hidden Power's type assumed Normal"
    if not cname:
        spec["fallback"] = True
    return spec


def type_chart_patch(tables, gen: int = 9) -> dict:
    """{Attacker: {Defender: mult}} cells where the ROM chart differs from Gen 9 (empty for
    Seaglass); pass to CalcService(type_chart=...). Another calc generation (`gen`) gets the whole ROM chart: its own
    chart differs from Gen 9 and lacks newer types."""
    if gen != 9:
        return tables.type_chart()
    patch: dict[str, dict] = {}
    for c in tables.type_chart_diff_vs_gen9():
        patch.setdefault(c["attacker"], {})[c["defender"]] = c["rom"]
    return patch


# -- field ---------------------------------------------------------------------------------------

def field_source(f: dict | None) -> str:
    f = f or {}
    return f.get("source") or ("ram" if f.get("known") else "none")


def mechanics_field(f: dict | None) -> dict:
    """Field as `mechanics` wants it: `known` is true for any source but "none"."""
    d = dict(f or {})
    d["side"] = {"you": dict((d.get("side") or {}).get("you") or {}),
                 "foe": dict((d.get("side") or {}).get("foe") or {})}
    d["known"] = field_source(f) != "none"
    return d


def _field_summary(f: dict | None) -> dict:
    f = f or {}
    side = f.get("side") or {}
    src = field_source(f)
    out = {"weather": f.get("weather"), "terrain": f.get("terrain"),
           "screens": {w: [k for k in SCREENS if (side.get(w) or {}).get(k)] for w in ("you", "foe")},
           "source": src}
    if f.get("trick_room"):
        out["trick_room"] = True
    if over := {w: v for w, v in (f.get("screens_may_be_over") or {}).items() if v}:
        out["screens_may_be_over"] = over
        out["screens_note"] = ("no end line was seen, but the shortest length has passed: the numbers take your side's "
                               "as over and the foe's as still up")
    if src == "none":
        out["note"] = "field unknown"
    return out


# -- types, ability, item -----------------------------------------------------------------------

# abilities that turn stat changes or the holder's type: game mechanics, not hack facts. shortcut: kept here while
# mechanics.py was owned by another task, move it there with the other ability rules when that file is free
ABILITY_NOTES = {"contrary": "Contrary: stat drops raise its stats", "simple": "Simple: stat changes doubled",
                 "colorchange": "Color Change: its type becomes the type of the move that hits it"}
# the healing berries by their extracted hold effect: {name: the heal, formatted with hold_param}
_HEAL_BERRIES = {"RESTORE_HP": "heals {} HP when its holder falls to half HP or less",
                 "RESTORE_PCT_HP": "heals {}% of max HP when its holder falls to half HP or less",
                 **{f"CONFUSE_{t}": "heals when its holder's HP is low; may confuse it"
                    for t in ("SPICY", "DRY", "SWEET", "BITTER", "SOUR")}}


def facts(mon) -> dict:
    """A battler's types, ability and held item as the preview holds them (None when none or unread)."""
    out = {"types": list(mon.types or []), "ability": mon.ability or None, "item": mon.item or None}
    if getattr(mon, "moves_from_party", False):
        out["moves_from_party"] = True
    return out


def _layout(tables, names) -> str | dict | None:
    """The key hold_effect_name / method_name take: "vanilla" for a pret pokeemerald ROM, the engine's names (`names`:
    hold_effect_names / method_names) on 1.15.2 on, else None (1.9.3)."""
    if getattr(tables, "vanilla", False):
        return "vanilla"
    return names(tables.profile) if getattr(tables, "from_layout", False) else None


def item_notes(f: dict, tables) -> list[str]:
    """One side's `facts`: a line for a held healing berry (from the item's hold effect in the ROM tables) and one for
    an ability in ABILITY_NOTES."""
    out = []
    try:
        iid = tables.item_id(f["item"]) if f["item"] and hasattr(tables, "item_id") else None
        it = tables.item(iid) if iid is not None else None
    except TablesError:       # no items table: the berry is not known
        it = None
    if it and (how := _HEAL_BERRIES.get(hold_effect_name(it.hold_effect, _layout(tables, hold_effect_names)))):
        ripen = _id(f["ability"]) == "ripen"
        out.append(f"{f['item']}: {how.format(it.hold_param * (2 if ripen else 1))}" + (" (doubled: Ripen)" if ripen
                                                                                         else ""))
    if line := ABILITY_NOTES.get(_id(f["ability"])):
        out.append(line)
    return out


# -- readable status -----------------------------------------------------------------------------

def status_text(mon) -> str:
    st, vol = mon.status or {}, mon.volatile or {}
    parts = []
    name = st.get("name")
    if name == "slp":
        parts.append(f"SLP {st.get('sleep_turns', 0)} turns")
    elif name == "tox":
        parts.append(f"TOX {st.get('toxic_counter', 0)}" if st.get("toxic_counter") else "TOX")
    elif name:
        parts.append(name.upper())
    if vol.get("confusion_turns"):
        parts.append("confused (1–4 turns)")
    if vol.get("infatuated"):
        parts.append("infatuated")
    return ", ".join(parts)


# -- preview -------------------------------------------------------------------------------------

def _enrich(move: dict, tables) -> dict:
    out = dict(move)
    if move.get("id"):
        m = tables.move(move["id"])
        out.update(priority=m.priority, effect_name=m.effect_name, flags=set(m.flags),
                   secondary=list(m.secondary), crit_stage=m.crit_stage, strike_count=m.strike_count,
                   target=target_of(m))
    return out


CATCH_ASSUMES = "first turn; no critical capture; a ball whose bonus needs a fact not read says so in `note`"


def _turn(state) -> int | None:
    """The battle's turn from the actor's conditions tracker; None when not tracked (then turn 1 is assumed)."""
    return getattr(getattr(state, "conditions", None), "turn", None)


def _moon_stone_line(tables, species_id: int) -> bool | None:
    """Whether `species_id` evolves by a Moon Stone (Moon Ball); None when the tables cannot tell."""
    try:
        stone = tables.item_id("moon stone")
        return None if stone is None else any(
            method_name(e["method"], _layout(tables, method_names)) == "ITEM" and e["param"] == stone for e in tables.evolutions(species_id))
    except Exception:  # noqa: BLE001 - tables without evolutions/items: unknown
        return None


def catch_block(state, tables, rules: dict, balls: list, ledger=None) -> list | None:
    """`[{ball, count, chance, note?}]` for a wild foe, or None (trainer battle, no balls, no catch rate known).
    `balls` = [(ball name, count)] from the bag; `ledger` is the run's RunLedger (None outside a run). The turn comes
    from the conditions tracker; fishing/surfing from the open encounter's method; the Repeat Ball from the species
    the run caught or was given. Time of day, cave, weight and Ultra Beast are not read: those balls carry a `note`
    and their base chance."""
    if not balls or getattr(state, "is_trainer", None) is not False:
        return None
    from pipeline.battle.catching import CatchContext, catch_options
    foe, me = state.foe, state.player
    try:
        sp = tables.species(foe.species_id)
        rate = int(sp.catch_rate)
    except Exception:  # noqa: BLE001 - a species the tables cannot give: no catch numbers
        return None
    unknown = {"is_night", "in_cave", "target_weight", "ultra_beast"}
    enc = getattr(ledger, "open_encounter", None) or {}
    method = enc.get("method") if enc.get("species") == foe.species_id else None
    if method not in ("land", "rod", "water"):      # static/unknown/no encounter: not known how the battle began
        unknown |= {"fishing", "surfing_or_fishing"}
    repeat = False
    if ledger is None:
        unknown.add("family_caught")
    elif any((m or {}).get("species") == foe.species_id for m in ledger.party_mons.values()):
        repeat = True
    elif ledger.families.get(foe.species_id, foe.species_id) in ledger.families_caught:
        unknown.add("family_caught")      # caught as another member: this species' dex flag (evolved into?) unread
    speed = (getattr(sp, "base", None) or {}).get("spe")
    if speed is None:
        unknown.add("target_base_speed")
    moon = _moon_stone_line(tables, foe.species_id)
    if moon is None:
        unknown.add("moon_stone_line")
    genders = (getattr(foe, "gender", None), getattr(me, "gender", None))
    status = (foe.status or {}).get("name")
    ctx = CatchContext(target_types=list(foe.types or []), target_level=foe.level,
                       player_level=getattr(me, "level", 1) or 1, turn=_turn(state) or 1,
                       fishing=method == "rod", surfing_or_fishing=method in ("rod", "water"), family_caught=repeat,
                       target_base_speed=speed, moon_stone_line=bool(moon),
                       opposite_gender_same_species=foe.species_id == getattr(me, "species_id", None)
                       and None not in genders and genders[0] != genders[1],
                       target_asleep=str(status or "").lower() in ("slp", "sleep")
                       or str(getattr(foe, "ability", "") or "").lower() == "comatose",
                       badges=getattr(ledger, "badges", None), unknown=unknown)
    return catch_options(balls, catch_rate=rate, max_hp=foe.max_hp, hp=foe.hp, status=status, ctx=ctx,
                         gen=int(rules.get("gen", 9)), ball_gens=rules.get("ball_gens"),
                         catch_configs=rules.get("catch_configs"))


# expansion 1.9.3, Gen 5+ rule: a 2-5-hit move hits 2 or 3 times 35% each, 4 or 5 times 15% each; Loaded Dice 4 or 5
AVG_HITS = {(2, 5): 3.1, (4, 5): 4.5}


def mean_pct(row: dict) -> float:
    """A damage row's average %: the middle roll, at the average hit count when the game rolls it (`hit_count`:
    minPct assumes the fewest hits, maxPct the most)."""
    lo, hi = row.get("hit_count") or (1, 1)
    if lo == hi:
        return (row["minPct"] + row["maxPct"]) / 2
    return (row["minPct"] / lo + row["maxPct"] / hi) / 2 * AVG_HITS.get((lo, hi), (lo + hi) / 2)


_PLAIN = {"name": "", "category": "physical"}       # a priority-0 move, for a side with no move to assume
GOES_FIRST_KO = " goes first and can KO "           # the priority warnings switch_ins repeats
SETUP_LINE = " (setup move), "                       # the after-setup warnings switch_ins repeats


SWITCH_OUT = " switches out, the foe's "             # the Pursuit warning: doubles leaves it out for a partner's
# what `if_you_switch` keeps of the doubled Pursuit's row
_SWITCH_KEYS = ("minPct", "maxPct", "critMaxPct", "could_be_up_to", "crit_could_be_up_to", "survives_at_1",
                "may_survive_at_1", "damage", "error")
_UPPER = {"maxPct": "could_be_up_to", "critMaxPct": "crit_could_be_up_to"}


def upper_pct(r: dict, key: str, default: float = 0) -> float:
    """A row's maxPct / critMaxPct, or its unmodelled-ability bound when it has one (ability_rows)."""
    return r.get(_UPPER.get(key, key), r.get(key, default))


def _kills(r: dict, key: str, hp: int, max_hp: int) -> bool:
    """% of max HP rounded to 0.1: within half an HP of the current HP is a KO. A bound for an unmodelled ability
    counts."""
    return not r.keys() & {"blocked", "fails", "survives_at_1"} and upper_pct(r, key) * max_hp / 100 >= hp - 0.5


def _first_turn(cond, side: str, mon, singles: bool) -> bool:
    """Whether `mon` may be on its first turn out (Fake Out and First Impression work only then): in singles no move
    used since it came in (the tracker is side-level), and the hit memory saw it come in this turn or the last one (a
    switch or replacement during the last turn). Unknown counts as yes."""
    if singles and (cond.first_move or {}).get(side):
        return False
    b = _mem(cond, mon)
    return b is None or b["since"] is None or b["since"] >= (cond.turn or 1) - 1


def _where(state: str) -> str:
    return "in the air" if state == "air" else state


def landing_line(move: str, rows: list, mvs: list, foe, me, label: str, fld: dict, rules: dict) -> str:
    """The hidden foe's move (`move`, as the tracker read it) lands this turn: its own row's numbers, whether it goes
    before a priority-0 move of ours, and a KO by `_kills`."""
    i = next((i for i, r in enumerate(rows) if _id(r["move"]) == _id(move)), None)
    if i is None:
        return f"the foe's {move} lands this turn: damage unknown (move unread)"
    r = rows[i]
    fc = first_chance(foe, mvs[i], "foe", me, _PLAIN, fld, rules)
    when = "first" if fc == 1 else "second" if fc == 0 else f"first {fc:.0%} of the time"
    top = upper_pct(r, "maxPct", None)
    dmg = (f"{r['minPct']}-{top}%" if "minPct" in r else f"up to {top}%" if top is not None else "damage unknown")
    line = f"the foe's {r['move']} lands this turn: {dmg} (it goes {when})"
    for key, tail in (("maxPct", ""), ("critMaxPct", " with a critical hit")):
        if _kills(r, key, me.hp, me.max_hp):
            return f"{line} and can KO {label} at {me.hp}/{me.max_hp} HP{tail}"
    return line


DELAYED = "EFFECT_FUTURE_SIGHT"       # Doom Desire has it too
DELAYED_LINE = " lands at the end of "


def delay(row: dict, target, gen: int) -> dict:
    """A Future Sight / Doom Desire row: its numbers go to `delayed`, this turn it does 0. The counter is set to 3 and hits at
    the end of the second turn after its use, on whoever is there (hns src/battle_script_commands.c:9588,
    src/battle_end_turn.c:226); Gen 3 fixes the damage at use and never crits (vanilla Cmd_trysetfutureattack)."""
    if not row.keys() & {"maxPct", "error"}:
        return row
    late = {k: row.pop(k) for k in ("minPct", "maxPct", "critMaxPct", *_UPPER.values(), "error") if k in row}
    if gen == 3:
        late = {k: v for k, v in late.items() if not k.startswith("crit")}
    if ko := _ohko({k: upper_pct(late, k) for k in ("minPct", "maxPct", "critMaxPct") if k in late}, target):
        late["ko"] = ko
    for k in ("kills_on_rolls", "expected_pct"):
        row.pop(k, None)
    row.update(minPct=0.0, maxPct=0.0, critMaxPct=0.0, expected_pct=0.0, ko=None, delayed=late,
               why="no damage this turn: it lands at the end of the second turn after this one, on whoever is in the target's "
                   "place then; `delayed` is its damage " + ("on the current target, fixed when it is used" if gen == 3 else
                                                             "if that is the current target, as things stand now"))
    return row


def pending_hit(e, rows: list, foe, me, label: str, gen: int) -> tuple[dict, str]:
    """(`delayed_hit`, its warning) of the foe's Future Sight / Doom Desire on its way to our side (`e`, its conditions
    entry). Its numbers only while its user is out: a user that left hits by its raw stats alone (hns src/battle_util.c:7905)."""
    r = next((r for r in rows if "delayed" in r and _id(r["move"]) == _id(e.move or "")), None)
    here = e.by is not None and e.by == normalize(getattr(foe, "nickname", "") or foe.name)
    why = "it was fixed when the move was used" if gen == 3 else "its user is not on the field" if not here else \
        "the move is not read" if r is None else r["delayed"].get("error")
    out = {"move": r["move"] if r else e.move, "by": e.by, "turns": e.turns}
    line = f"the foe's {out['move'] or 'delayed move'}{DELAYED_LINE}" \
           f"{ {1: 'this turn', 2: 'the next turn'}.get(e.turns, 'the turn after next')}, after the moves, on whichever of yours is out then: "
    if why:
        out.update(damage="unknown", why=why)
        return out, f"{line}damage unknown ({why}): not known to be safe"
    late = r["delayed"]
    out.update({k: v for k, v in late.items() if k != "ko"})
    line += f"{late['minPct']}-{upper_pct(late, 'maxPct')}% of {label}'s max HP, up to {upper_pct(late, 'critMaxPct')}% " \
            "with a critical hit"
    if ko := late.get("ko"):
        line += f" ({ko} at {me.hp}/{me.max_hp} HP)"
    return out, line


def move_fails(user, mv: dict, target, fld: dict, rules: dict, cond, side: str, singles: bool) -> str | None:
    """Why `user`'s move fails now: `priority_blocked`, or a first-turn-only move (Fake Out) past its user's first
    turn out, or a Future Sight while one is on its way. The pick of the assumed move and `priority_facts` both read it from the row's `fails`."""
    why = priority_blocked(user, mv, target, fld, rules)
    if why is None and norm_move(mv)["effect"] == FIRST_TURN_ONLY and not _first_turn(cond, side, user, singles):
        why = "it works only on its user's first turn out"
    if why is None and norm_move(mv)["effect"] == DELAYED and "future_sight" in cond.side["foe" if side == "you" else "you"]:
        why = "one is already on its way to that side"
    return why


def priority_facts(mons, rows, mvs, mv_of, labels, fld, rules, can=None) -> dict:
    """Turn order per move. `lines` (order.priority): each move of either side outside priority 0 (Prankster, Gale
    Wings, Triage, Grassy Glide included), with the other side's moves it goes before and after, or why it fails
    (Psychic Terrain, Queenly Majesty and the like, Fake Out after its user's first turn); such a row gets `priority`.
    `flinch` {side: [(chance, reason)]}: the other side's moves that go before this side's assumed move (the foe's:
    before any of our usable moves in `can`; ours: before the foe's slowest usable move) and can flinch it.
    `warnings`: a foe move that outprioritises one of our usable moves, goes first and flinches us or can KO us."""
    can = can or {}
    other = {"you": "foe", "foe": "you"}
    out = {"lines": [], "warnings": [], "flinch": {"you": [], "foe": []}}
    for side in SIDES:
        o = other[side]
        user, target = mons[side], mons[o]
        for mv, row in zip(mvs[side], rows[side]):
            pr = move_priority(user, mv, rules, fld)
            if pr:
                row["priority"] = pr
            if "blocked" in row:
                continue
            name = f"{labels[side]}'s {row['move']}"
            why = row.get("fails")
            if pr and why:
                out["lines"].append(f"{name} (priority {pr:+d}) fails: {why}")
            elif pr:
                fc = [(r["move"], first_chance(user, mv, side, target, m, fld, rules)) for m, r in zip(mvs[o], rows[o])]
                before = [n for n, c in fc if c == 1]
                after = [n for n, c in fc if c == 0]
                parts = [f"before {labels[o]}'s {', '.join(before)}" if before else "",
                         f"after {labels[o]}'s {', '.join(after)}" if after else ""]
                out["lines"].append(f"{name} (priority {pr:+d}) goes " + "; ".join(p for p in parts if p)
                                    if before or after else f"{name} (priority {pr:+d}): {labels[o]}'s moves unread")
            if why:
                continue
            first = first_chance(user, mv, side, target, mv_of[o] or _PLAIN, fld, rules)
            if can.get(o):     # the other side may pick any usable move: the foe's best chance first, ours the worst
                first = (max if side == "foe" else min)(first_chance(user, mv, side, target, m, fld, rules)
                                                        for m in can[o])
            # the foe's moves unread: whether ours goes first is unknown, so no flinch is claimed
            fl = flinch_chance(user, mv, target) * first if side == "foe" or rows[o] else 0
            if fl:
                you = side == "foe"
                out["flinch"][o].append((fl, (
                    f"{name} goes first and flinches: you will not act this turn if it uses it" if fl == 1 and you
                    else f"{name} may go first and flinch ({fl:.0%}) if it uses it" if you
                    else f"{name} goes first and flinches it: it will not act if you use it" if fl == 1
                    else f"{name} may go first and flinch it ({fl:.0%}) if you use it")))
            # a priority move warns when it beats any of our usable moves; one at priority 0 or less only when it beats
            # all of them (our only Focus Punch or Counter), not whenever we carry one; unread ours count as priority 0
            ours = [move_priority(target, m, rules, fld) for m in can.get("you") or ()] or [0]
            if side != "foe" or not first or pr <= (min(ours) if pr > 0 else max(ours)):
                continue
            head = f"{name} (priority {pr:+d}) goes first and"
            if fl:
                out["warnings"].append(f"{head} flinches: you will not act this turn if it uses it" if fl == 1 else
                                       f"{head} flinches {fl:.0%} of the time: you may not act this turn")
            hp, max_hp = target.hp, target.max_hp
            if _kills(row, "maxPct", hp, max_hp):
                out["warnings"].append(f"{name} (priority {pr:+d}){GOES_FIRST_KO}{labels[o]} at {hp}/{max_hp} HP "
                                       "before it acts")
            elif _kills(row, "critMaxPct", hp, max_hp):
                out["warnings"].append(f"{name} (priority {pr:+d}){GOES_FIRST_KO}{labels[o]} at {hp}/{max_hp} HP "
                                       "with a critical hit, before it acts")
    return out


_FIRST_RANK = {"foe first": 0, "tie": 1, "you first": 2}     # worst for us first
# the numbers a suppressed weather can move: a foe's take the larger run, ours the smaller
_WEATHER_KEYS = ("minPct", "maxPct", "critMaxPct", "could_be_up_to", "crit_could_be_up_to", "grows_to", "next_hit",
                 "expected_pct", "hit")


def worse_row(side: str, a: dict, b: dict, note: str,
              runs: tuple = ("with the weather", "without the weather")) -> dict:
    """One damage row from its run in the field shown (`a`) and in another state the field may be in (`b`; `runs`
    names the two in an error): a foe row takes the larger of each number, ours the smaller (our self-damage the
    larger); the rest (`ko`, `why`...) comes from the run whose maxPct was kept. `note` says why both were run."""
    if "maxPct" not in a or "maxPct" not in b:     # one run's calc failed: its numbers, the failure kept (unknown)
        good, bad = (a, b) if "maxPct" in a else (b, a)
        err = {"error": f"{runs[0] if bad is a else runs[1]}: {bad['error']}"} if "error" in bad else {}
        return {**good, **err, "weather_uncertain": note}
    foe = side == "foe"
    pick = max if foe else min
    out = dict(a if (a["maxPct"] >= b["maxPct"]) == foe else b)
    for k in _WEATHER_KEYS:
        vals = [r[k] for r in (a, b) if r.get(k) is not None]
        if len(vals) == 2:
            out[k] = [pick(x, y) for x, y in zip(*vals)] if k == "next_hit" else pick(vals)
        elif foe and vals:      # a bound only one run has still bounds the foe
            out[k] = vals[0]
    for k in ("self_damage_pct", "self_damage_on_miss_pct"):
        if vals := [r[k] for r in (a, b) if r.get(k) is not None]:
            out[k] = max(vals)
    out["weather_uncertain"] = note
    return out


def battle_preview(state, tables, calc, *, rules: dict | None = None, player_evs: dict | None = None,
                   player_ivs: dict | None = None, bench: list | None = None, balls: list | None = None,
                   ledger=None, game_type: str = "Singles", run_tries: int | None = 0) -> dict:
    """Numbers for both sides' known moves. `run_tries`: this wild battle's earlier tries to run (None: unknown). `player_evs` come from the party Mon (matched by
    personality); foe EVs are inferred from its RAM stats (infer_evs), its IVs/nature come from RAM.
    `bench` = [(slot, Mon)] of the party's other Pokemon, for the `switch_ins` rows. `ledger` (the run's RunLedger) feeds the catch block.
    `game_type` other than "Singles" goes to the calc's Field (spread moves at 0.75 in "Doubles")."""
    rules = rules or rules_for(getattr(tables, "profile", None))
    ck = crit_ratio(rules)      # the ROM's crit multiplier over the calc's (B_CRIT_MULTIPLIER set apart from the gen)
    cond = getattr(state, "conditions", None) or conditions_from_state(state)
    me, foe = overlay(state.player, cond, "you"), overlay(state.foe, cond, "foe")
    fld = field_overlay(mechanics_field(state.field), cond)
    # every state the field may be in, the shown one first; each number that depends on it is taken from whichever is
    # worse for us. Cloud Nine / Air Lock: the weather is up with its effects off until the holder leaves. A weather or
    # terrain phrase this ROM does not confirm (the tracker's `*_may_be`): another state may be up unseen
    suppressed = bool(fld.get("weather_suppressed") and fld.get("weather"))
    weathers = list(dict.fromkeys([fld.get("weather"), *(fld.get("weather_may_be") or []), *([None] * suppressed)]))
    terrains = list(dict.fromkeys([fld.get("terrain"), *(fld.get("terrain_may_be") or [])]))
    # shortcut: product of states, collapse to per-axis extremes if a ROM shows many unconfirmed phrases
    flds = [{**fld, "weather": w, "terrain": t} for w in weathers for t in terrains]
    doubt = [f"{fld['weather']} is up but suppressed (Cloud Nine / Air Lock)"] if suppressed else []
    w_alts = [w for w in weathers[1:] if w is not None or not suppressed]     # Cloud Nine names its own "none"
    doubt += [f"the {k} may also be {', '.join(v or 'none' for v in alts)} ({fld.get('source')})"
              for k, alts in (("weather", w_alts), ("terrain", terrains[1:])) if alts]
    tail = "with and without it" if doubt == doubt[:suppressed] else "these"
    uncertain = "; ".join(doubt) + f": shown as the worse of {tail}"
    runs = ("with the weather", "without the weather") if len(flds) == 2 and suppressed else \
        ("in the field shown", "in another state the field may be in")
    chart = tables.type_chart()
    foe_ivs, iv_note = stat_ivs(foe, tables)
    foe_evs, foe_note = infer_evs(replace(foe, ivs=foe_ivs) if foe_ivs else foe, tables)
    # the names the calc's generation knows (CalcService.names); a fake or Gen 9 calc: the bundled Gen 9 list
    known = getattr(calc, "names", None)
    known = known if isinstance(known, dict) else {}
    kn = {f"known_{k}": known.get(k) for k in ("species", "abilities", "items")}
    specs = {"you": to_calc_pokemon(me, tables, ivs=player_ivs, evs=player_evs, **kn),
             "foe": to_calc_pokemon(foe, tables, ivs=foe_ivs, evs=foe_evs, **kn)}
    notes = [n for n in (iv_note, foe_note, stats_note("you", me, specs["you"], tables)) if n]
    mons = {"you": me, "foe": foe}
    other = {"you": "foe", "foe": "you"}
    allies = getattr(state, "allies", None) or {}
    ability_specs(specs, mons, allies, cond, tables)
    # Gen 3 badge boosts (rules["badge_boost"]): our Attack / Sp. Atk / Speed x1.1 in the calc (Speed: Gyro Ball,
    # Electro Ball) where its badge is owned; where the badges are unread, only the could_be_up_to bounds carry it (move_row)
    boost, owned, unread_boost = rules.get("badge_boost"), getattr(state, "badges", None), {}
    # against our own ally both Speeds are boosted, so the order is the unboosted one
    vs_ally = state.foe is not None and allies.get("you") is state.foe
    rules, speed_unread = speed_rules(rules, [] if vs_ally else owned, fld)
    for stat in (("atk", "spa") if vs_ally else ("atk", "spa", "spe")) if boost else ():
        if owned is None or boost.get(stat) is None:
            unread_boost[stat] = boost["mod"]
        elif boost[stat] in owned:
            specs["you"].setdefault("stat_mods", {})[stat] = boost["mod"]
    # each side's semi-invulnerable state. Ours is taken off our overlay: a foe move that cannot reach us is shown
    # hitting (the safe side; a note says so), one that can is doubled where its flag says (hidden_x2)
    hidden = {"you": me.volatile.pop("semi_invulnerable", None), "foe": (foe.volatile or {}).get("semi_invulnerable")}

    rows: dict[str, list[dict]] = {"you": [], "foe": []}
    fields_ok = move_fields_verified(tables)
    my_lock = move_lock(state.player, cond, "you", state.foe)

    def lock_block(name: str) -> str | None:
        """Why our lock (rampage, Bide, recharge, a two-turn move ...) rules out move `name` (None: it does not)."""
        if not my_lock or "by" not in my_lock:
            return None
        if my_lock.get("skips_turn"):
            return f"{my_lock['by']}: no move this turn"
        f = my_lock.get("forced")
        return f"{my_lock['by']}: must use {f}" if f and _id(f) != _id(name) else None

    def busy(side: str) -> bool:
        """`side` picks no move this turn: the game plays on its chain, rampage or two-turn move, or its recharge."""
        return cond.has(side, "semi_invulnerable") or any((mons[side].volatile or {}).get(k) for k in LOCKED)

    def locked_in(side: str, name: str) -> bool:
        """The game plays `side`'s move `name` on without its PP."""
        if not busy(side):
            return False
        last = cond.last_move.get(side)
        return not last or _id(last) == _id(name)      # which move is not known: any of them

    bystanders = getattr(state, "bystanders", None) or []

    def one_row(side: str, raw: dict, sp: dict, cfield: dict, mons: dict, curl: bool, f: dict) -> dict:
        """One row of `side`'s move `raw` (with `_mv`, the enriched move). `sp` / `mons` are the calc specs and the
        battlers; the foe-setup pass passes them with the foe's stages raised (and `curl` after Defense Curl). `f` is the
        mechanics field of this run (`cfield` its calc field)."""
        mv = _enrich(raw, tables)
        row = {"move": raw["name"], "pp": raw["pp"], "_mv": mv}
        why = move_block(side, mons[side], mv, cond, mons[other[side]], f) or (lock_block(raw["name"]) if side == "you"
                                                                                else None)
        if side == "foe" and raw["pp"] == 0:
            row["no_pp"] = True
        if why or (raw["pp"] == 0 and not locked_in(side, raw["name"])):
            row["blocked"] = why or "no PP left"
        cm = None if norm_move(mv)["category"] == "status" else \
            to_calc_move(mv, known.get("moves"), mon=mons[side], foe=side == "foe")
        if cm and "note" in cm:
            row["note"] = cm.pop("note")
        rng = cm.pop("power_range", None) if cm else None
        # whether this use surely crits (True), surely does not (False: an unread ability may break the armor) or may
        # (None): a sure crit's numbers are the row's own, so every calc of it below is told
        lucky = f["side"][other[side]].get("lucky_chant")
        cc = crit_chance(mons[side], mons[other[side]], mv, rules, f["side"][other[side]])
        sure = True if cc == 1 else False if cc == 0 and (lucky or breaks_abilities(mons[side], mv, mons[other[side]]) is False) else None
        k = 1 if sure is False or mv.get("effect_name") in _FIXED_DAMAGE else ck
        if cm and (sure is not None or "flags" in mv):      # the ROM's flags, not the calc's own always-crit list
            cm["isCrit"] = bool(sure)
        recoil = plain = damp = None
        streak, curled = cond.streak.get(side), curl or cond.has(side, "defense_curl")
        # Rollout's count lives only while its user is locked in (a miss or the fifth hit ends both): RAM over the text,
        # whose miss page can be skipped
        why_not = cond.streak_why.get(side)
        sure_lock = status2_confirmed(getattr(tables, "profile", None))
        # Fury Cutter has no lock or count to check the text against, on any ROM
        rollout, fury = (mv.get("effect_name") == e for e in ("EFFECT_ROLLOUT", "EFFECT_FURY_CUTTER"))
        if side != "foe" and (fury or rollout and not sure_lock) \
                and streak and streak[1] and _id(streak[0]) == _id(raw["name"]):
            streak, why_not = None, "a miss that ended its run may not have been read" \
                                    + (", and the game's lock is not confirmed on this ROM" if rollout else "")
        elif mv.get("effect_name") == "EFFECT_ROLLOUT" and sure_lock:
            on = (mons[side].volatile or {}).get("multiple_turns")
            if on is False:
                streak = ("", 0)
            elif (n := (mons[side].volatile or {}).get("rollout_timer")) is not None:      # 1.15.2: the game's own count
                streak = (raw["name"], n)
            elif on and side == "foe" and streak and not (streak[1] and _id(streak[0]) == _id(raw["name"])):
                streak, why_not = None, "the game has it locked in, but no hit of it was read"
        rule = shown_power(mv, side, streak, curled=curled, unknown_why=why_not) \
            if cm and "basePower" in cm["overrides"] else None
        grows = {}         # {row key: power} to fill with one more calc each: how far a chain grows
        if rule:
            cm["overrides"]["basePower"], keys = rule
            if side == "foe" and mv.get("effect_name") in CALC_SELF_DOUBLES:
                cm["name"] = "Tackle"      # the calc's own x2 on top of ours would count it twice
            if "grows_to" in keys:
                grows = {"grows_to": keys.pop("grows_to")}
            if side != "foe" and (cp := chain_power(mv, streak, curled=curled)):
                grows = {"grows_to": cp[1], **({"next_hit": cp[0]} if cp[0] is not None else {})}
            row.update(keys)
        unused = None
        if mv.get("effect_name") == "EFFECT_LAST_RESORT":
            unused, maybe = last_resort(mons[side], lambda m: _enrich(m, tables).get("effect_name"),
                                        (mons[side].volatile or {}).get("used_moves") if sure_lock else None)
            if maybe:
                row["may_fail"] = maybe
        if not fields_ok:      # power/type/category may be garbage: no numbers, not even "status"
            row.update(damage="unknown", note=UNVERIFIED_MOVES)
        elif damp := damp_stops(mons[side], mv, [mons[side], mons[other[side]], *bystanders]) or unused:
            row.update(minPct=0.0, maxPct=0.0, critMaxPct=0.0, ko=None, fails=damp)
        elif mv.get("effect_name") in CALLS_A_MOVE:
            row.update(damage="unknown", why="calls another move")
        elif cm is None:
            row["status"] = True
        elif cm.pop("unknown", False):
            b = damage_bound(mv, mons[side], mons[other[side]])
            if b:
                row.pop("note", None)
                row.update(b)
            else:
                row["damage"] = "unknown"
        else:
            try:
                res = plain = calc.calc(sp[side], sp[other[side]], cm, cfield)
                row.update(minPct=res["minPct"], maxPct=res["maxPct"], ko=ko_text(res.get("koChance")))
                if rng:      # the true range on either side: min at the low power, max and crit at the high
                    eff = mv.get("effect_name")
                    row["minPct"] = 0.0 if eff == "EFFECT_PRESENT" else calc.calc(
                        sp[side], sp[other[side]], {**cm, "overrides": {**cm["overrides"], "basePower": rng[0]}},
                        cfield)["minPct"]
                    row["why"] = f"power rolls {rng[0]}-{rng[1]}" + (f"; {_RANGE_WHY[eff]}" if eff in _RANGE_WHY
                                                                      else "")
                    if row["ko"]:
                        row["ko"] = f"at power {rng[1]}: {row['ko']}"
                if res.get("hits"):
                    row["hit_count"] = res["hits"]
                if res.get("noEffect"):
                    row["no_effect"] = res["noEffect"]
                crit = res if sure is not None else calc.calc(sp[side], sp[other[side]], {**cm, "isCrit": True}, cfield)
                wide = k != 1 and other_chain(mons[side], mons[other[side]], mv.get("effect_name"))
                recoil = recoil_with_crit(crit, k, wide)
                crit_into(row, crit["maxPct"], k, mons[other[side]], wide, sure)
                row_adjust(row, side, mons[other[side]], mv, cm, sp, other[side], calc, cfield, f, crit_k=k,
                           wide=wide, sure=sure)
                for key, power in grows.items():
                    res = calc.calc(sp[side], sp[other[side]],
                                    {**cm, "overrides": {**cm["overrides"], "basePower": power}}, cfield)
                    top = crit_pct(res["maxPct"], k if sure else 1, mons[other[side]].max_hp)
                    row[key] = top if key == "grows_to" else [res["minPct"], top]
                if side == "foe" and "grows_to" in row:   # the extra calc skips row_adjust: never below the row
                    row["grows_to"] = max(row["grows_to"], row["maxPct"])
                # ours is doubled in the order loop, only when we move first (moving second, the foe has surfaced)
                if side == "foe" and hidden_reach(mv, st := hidden["you"]) == 2:
                    hidden_x2(row, True, f"x2: your Pokemon is {_where(st)}", mons[other[side]])
            except CalcError as e:
                row["error"] = str(e)
                row_adjust(row, side, mons[other[side]], mv, cm, sp, other[side], calc, cfield, f,
                           errored=True, crit_k=k, sure=sure,
                           wide=k != 1 and other_chain(mons[side], mons[other[side]], mv.get("effect_name")))
            if "fallback" in cm or "fallback" in sp[side] or "fallback" in sp[other[side]]:
                row["fallback"] = True
            if items := [s["item_unmodelled"] for s in (sp[side], sp[other[side]]) if s.get("item_unmodelled")]:
                row["item_unmodelled"] = items      # the damage leaves out these held items' effects
        if side == "you" and fields_ok and not damp and mv.get("effect_name") not in CALLS_A_MOVE:
            self_damage(row, recoil, mv, mons[side], mons[other[side]], rules)
            row["_recoil"] = recoil     # for the order loop, should the hit be doubled
        if not damp:
            ability_rows(row, specs[side], cm["overrides"]["type"] if cm else None, side == "foe")
        # a foe's unmodelled ability may add rolls to its hit, or cut ours
        if plain and "could_be_up_to" not in row and not (side == "you" and specs["foe"].get("ability_unmodelled")):
            rolls_ko(row, plain, mons[other[side]].hp)
        hit = hit_chance(mons[side], mons[other[side]], mv, f, rules)
        act = act_chance(mons[side], rules, mv, cond, side)
        row["hit"] = round(hit, 3)
        if "minPct" in row:
            row["expected_pct"] = round(mean_pct(row) * hit * act["p"], 1)
        return row

    def field_row(side: str, raw: dict, sp: dict, cfield: dict, mons: dict, curl: bool = False) -> dict:
        """`one_row`; while the field may be in more than one state, the worse of its runs in each."""
        row = one_row(side, raw, sp, cfield, mons, curl, fld)
        if len(flds) == 1 or "blocked" in row or not row.keys() & {"maxPct", "error"}:
            return row
        for f in flds[1:]:
            alt = one_row(side, raw, sp, {**cfield, "weather": f["weather"], "terrain": f["terrain"]}, mons, curl, f)
            row = worse_row(side, row, alt, uncertain, runs)
        return row

    def move_row(side: str, raw: dict, sp: dict, cfield: dict, mons: dict, curl: bool = False) -> dict:
        """`field_row`; badges unread: the lowest numbers a boost of ours leaves, could_be_up_to at the highest."""
        low, high = {}, unread_boost if side == "you" else {}
        if "spe" in unread_boost and _enrich(raw, tables).get("effect_name") == "EFFECT_GYRO_BALL":
            spe = {"spe": unread_boost["spe"]}      # our own Speed weakens ours and strengthens the foe's
            low, high = (spe, {k: v for k, v in high.items() if k != "spe"}) if side == "you" else ({}, spe)

        def run(mods: dict) -> dict:
            you = {**sp["you"], "stat_mods": {**sp["you"].get("stat_mods", {}), **mods}} if mods else sp["you"]
            return field_row(side, raw, {**sp, "you": you}, cfield, mons, curl)
        row = run(low)
        if low != high and "maxPct" in row:
            alt = run(high)
            for key, bound in _UPPER.items():
                if upper_pct(alt, key) > upper_pct(row, key):
                    row[bound] = upper_pct(alt, key)
                    row.pop("kills_on_rolls", None)     # the plain hit's rolls
        if row["_mv"].get("effect_name") == DELAYED:
            delay(row, mons[other[side]], rules.get("gen", 9))
        return row

    def side_ctx(side: str) -> tuple[dict, dict]:
        """(calc specs, calc field) with `side` attacking."""
        cfield = calc_field(state.field, side, cond, mons, allies)
        if game_type != "Singles":
            cfield["gameType"] = game_type
        return gendered(specs, side), cfield

    for side in ("you", "foe"):
        rows[side] = [move_row(side, raw, *side_ctx(side), mons) for raw in mons[side].moves]
    struggling = bool(rows["foe"]) and not busy("foe") and all("blocked" in r for r in rows["foe"])
    if struggling and (sid := getattr(tables, "move_id", lambda _: None)("struggle")):
        m = tables.move(sid)        # the move the game uses when it can pick none: the same row code
        # typeless in the game (hits a Ghost, never resisted, no STAB): the calc's "???" type is neutral to every type
        raw = {"id": sid, "name": m.name, "pp": None, "type": "???",
               "category": CATEGORIES.get(m.category, "Status"), "power": m.power, "accuracy": m.accuracy}
        rows["foe"].append({**move_row("foe", raw, *side_ctx("foe"), mons), "struggle": True})
    unreached = [r["move"] for r in rows["foe"] if not hidden_reach(r["_mv"], hidden["you"])] if hidden["you"] else []

    setups: list[tuple[str, dict, list]] = []     # (the foe's setup move, {key: its moves that KO after it}, unknown moves)
    me_name = getattr(state.player, "nickname", "") or state.player.name

    def who_first(a, b, f: dict, rules: dict = rules) -> str:
        sa, sb = effective_speed(a, "you", f, rules), effective_speed(b, "foe", f, rules)
        return "tie" if sa == sb else ("you first" if (sa > sb) != bool(f.get("trick_room")) else "foe first")

    def if_used(setup: str, eff: str, slot: int) -> dict:
        """The foe's damaging rows against us after its setup move `eff` (the same row code at the raised stages, and
        curled after Defense Curl, charged after Charge): `best` by its top, the speed order then, and a warning when
        a move can KO or its damage is unknown. Not a guess that it will use it."""
        sp, cfield = side_ctx("foe")
        b = raised(foe.boosts or {}, eff, _ab(foe), rules.get("gen", 9))
        vol = foe.volatile or {}
        up = replace(foe, boosts=b, volatile={**vol, "used_moves": vol["used_moves"] | 1 << slot}
                     if vol.get("used_moves") is not None else vol)       # Last Resort counts the setup move
        spu = {**sp, "foe": {**sp["foe"], "boosts": {k: b.get(k, 0) for k in sp["foe"]["boosts"]}}}
        if eff == "EFFECT_CHARGE":      # the calc doubles an Electric move for a charged attacker (isCharge)
            cfield = {**cfield, "attackerSide": {**cfield["attackerSide"], "charge": True}}
        rs = [r for raw in foe.moves
              if not (r := move_row("foe", raw, spu, cfield, {**mons, "foe": up},
                                    curl=eff == "EFFECT_DEFENSE_CURL")).get("status") and "blocked" not in r]
        out = {"boosts": {k: v for k, v in b.items() if v},
               "speed": min((who_first(me, up, f) for f in flds), key=_FIRST_RANK.get)}
        if eff in FOE_WORST_RAISE:
            out["assumed"] = FOE_WORST_RAISE[eff][1]
        if errs := [f"{r['move']}: {r['error']}" for r in rs if "error" in r]:
            out["error"] = "; ".join(errs)
        if unknown := [r["move"] for r in rs if "maxPct" not in r and "error" not in r]:
            out["unknown"] = unknown        # damage not modelled: the best below may not be the foe's strongest
        # a row with numbers counts even with an error (one suppressed-weather run failed): it is still unknown below
        # a bound (Counter and kin: at most what it could return) is not a hit the setup move raises
        known = sorted((r for r in rs if "maxPct" in r and not r.keys() & {"bound", "delayed"}), reverse=True,
                       key=lambda r: (upper_pct(r, "maxPct"), upper_pct(r, "critMaxPct")))
        if known:
            out["best"] = {k: known[0][k] for k in ("move", "maxPct", "critMaxPct", "could_be_up_to",
                                                    "crit_could_be_up_to", "bound", "grows_to") if k in known[0]}
        for r in known:
            floor_ko(r, r["_mv"], up, me)
        setups.append((setup, {key: [r["move"] for r in known if _kills(r, key, me.hp, me.max_hp)] for key in _UPPER},
                       [r["move"] for r in rs if "error" in r] + out.get("unknown", [])))
        return out

    def setup_line(setup: str, kos: dict, dark: list, told: list[str]) -> str | None:
        """The warning of one `setups` entry: a KO that `told` (the warnings without it) does not name, best one the
        setup move adds; its unknown damage when nothing can KO."""
        for key, tail in (("maxPct", ""), ("critMaxPct", " with a critical hit")):
            if new := [m for m in kos[key] if not ko_told(told, m, key)]:
                had = {r["move"] for r in rows["foe"] if _kills(r, key, me.hp, me.max_hp)}
                move = next((m for m in new if told and m not in had), new[0])
                return f"after {setup}{SETUP_LINE}the foe's {move} can KO {me_name}{tail}"
        if dark and not any(kos.values()):       # unknown is never safe
            return f"after {setup}{SETUP_LINE}the damage of the foe's {', '.join(dark)} against {me_name} is unknown: " \
                   "not known to be safe"
        return None

    for slot, row in enumerate(rows["foe"]):
        if "blocked" not in row and (eff := row["_mv"].get("effect_name")) in {*setup_stages(rules.get("gen", 9), foe.types), *FOE_WORST_RAISE}:
            row["if_used"] = if_used(row["move"], eff, slot)

    for side in SIDES:
        for row in rows[side]:
            if "blocked" in row:
                continue
            whys = [move_fails(mons[side], row["_mv"], mons[other[side]], f, rules, cond, side, game_type == "Singles")
                    for f in flds]
            # the foe's fails only if it fails in every state the field may be in, ours if in any
            if why := (whys[0] if all(whys) else None) if side == "foe" else next(filter(None, whys), None):
                row["fails"] = why

    def assumed(side: str):
        if (e := cond.get(side, "semi_invulnerable")) and (r := next(
                (r for r in rows[side] if _id(r["move"]) == _id(e.move or "")), None)):
            return r      # hidden: its move is locked in and lands this turn
        rs = [r for r in rows[side] if not r.keys() & {"blocked", "fails"}]
        dmg = [r for r in rs if "expected_pct" in r]
        return max(dmg, key=lambda r: r["expected_pct"]) if dmg else (rs or [None])[0]

    pick = {s: assumed(s) for s in ("you", "foe")}
    sfld = min(flds, key=lambda f: _FIRST_RANK[who_first(me, foe, f)])     # the field the foe is fastest in
    order = turn_order(me, pick["you"]["_mv"] if pick["you"] else None,
                       foe, pick["foe"]["_mv"] if pick["foe"] else None, sfld, rules)
    speed, speed_unsure = who_first(me, foe, sfld), False
    if speed_unread:
        flip = {**rules, "speed_boost": None if rules["speed_boost"] else boost["mod"]}
        speed_unsure = any(who_first(me, foe, f) != who_first(me, foe, f, flip) for f in flds)
        # the order's own note only where the assumed moves leave it to Speed (not priority, Lagging Tail)
        mm, fm = (pick[s]["_mv"] if pick[s] else None for s in SIDES)
        if any(len({turn_order(me, mm, foe, fm, f, r)["first"] for r in (rules, flip)}) > 1 for f in flds):
            order["uncertain"].append(SPEED_BOOST_UNREAD)
    order["basis"] = {s: (pick[s]["move"] if pick[s] else None) for s in ("you", "foe")}

    mv_of = {s: (pick[s]["_mv"] if pick[s] else None) for s in ("you", "foe")}
    labels = {"you": f"your {getattr(state.player, 'nickname', '') or state.player.name}",
              "foe": f"the foe's {getattr(state.foe, 'nickname', '') or state.foe.name}"}
    mvs = {s: [r["_mv"] for r in rows[s]] for s in SIDES}

    def usable(side: str) -> list:
        """The moves `side` can use this turn: only its locked move when it is locked (hidden or Choice), else
        every row not blocked (at 0 PP too) or failing; [] when none is known."""
        lk = (e.move if (e := cond.get(side, "semi_invulnerable")) else None) or choice_lock(mons[side], cond, side)
        if lk and (m := [mv for mv, r in zip(mvs[side], rows[side]) if _id(r["move"]) == _id(lk)]):
            return m
        return [mv for mv, r in zip(mvs[side], rows[side]) if not r.keys() & {"blocked", "fails"}]
    can = {s: usable(s) for s in SIDES}
    move_warns: list[str] = []       # the foe's Pursuit on our switch, its Ghost's Curse
    for raw, row in zip(foe.moves, rows["foe"]):
        # every generation doubles it on a target that switches out, and it hits before the target leaves (hns
        # src/battle_util.c:10007 SetTargetToNextPursuiter, :6391); a foe locked into another move cannot pick it
        if row["_mv"].get("effect_name") != "EFFECT_PURSUIT" or row.keys() & {"blocked", "fails"} or me.hp <= 0 \
                or busy("foe") and not locked_in("foe", row["move"]):
            continue
        out = move_row("foe", {**raw, "power": 2 * raw["power"]}, *side_ctx("foe"), mons)
        top = upper_pct(out, "maxPct", None)
        if top == 0:
            continue
        floor_ko(out, out["_mv"], foe, me)
        row["if_you_switch"] = {k: out[k] for k in _SWITCH_KEYS if k in out}
        tail = next((f" and can KO it at {me.hp}/{me.max_hp} HP{t}" for key, t in (
            ("maxPct", ""), ("critMaxPct", " with a critical hit")) if _kills(out, key, me.hp, me.max_hp)), "")
        dmg = "damage unknown: not known to be safe" if top is None or "error" in out else \
            f"{out['minPct']}-{top}% of its max HP"
        move_warns.append(f"if {labels['you']}{SWITCH_OUT}{row['move']} can hit it at double power "
                          f"before it leaves: {dmg}{tail}")
    roosts: list[tuple[str, dict]] = []     # (side, row) of a Roost that takes its user's Flying type
    bound_warns: list[str] = []      # a foe hit the plain numbers say cannot KO us, its unmodelled ability's bound can
    bare = min(reversed(flds), key=lambda f: bool(f["weather"]) + bool(f["terrain"]))
    covered = max(flds, key=lambda f: bool(f["weather"]) + bool(f["terrain"]))
    for side in ("you", "foe"):
        user, target = mons[side], mons[other[side]]
        for row in rows[side]:
            mv = row.pop("_mv")
            fc = first_chance(user, mv, side, target, mv_of[other[side]] or _PLAIN, sfld, rules)
            moves_first = True if fc == 1 else False if fc == 0 else None
            if side == "you" and not rows["foe"]:      # the foe's moves unread: our order is unknown
                moves_first = None
            # ours the worst over the foe's usable moves, the foe's the best over ours; the basis when none is known
            ends = sorted({first_chance(user, mv, side, target, m, sfld, rules) for m in can[other[side]]} or {fc})
            row["goes_first"] = round(ends[0] if side == "you" else ends[-1], 3)
            if len(ends) > 1:
                row["goes_first_range"] = [round(ends[0], 3), round(ends[-1], 3)]
            if side == "you" and can["foe"]:
                plain = first_chance(user, mv, side, target, _PLAIN, sfld, rules)
                chances = [(m, first_chance(user, mv, side, target, m, sfld, rules)) for m in can["foe"]]
                rest = [c for _, c in chances if c >= plain]
                names = ", ".join(f"{m['name']} (priority {move_priority(target, m, rules, sfld):+d})"
                                  for m, c in chances if c < plain)
                if names and rest:      # a 0 here would read as "we are slower"
                    row.update(goes_first=round(min(rest), 3), goes_first_unless=f"the foe uses {names}")
                elif names and speed == "you first":
                    row["goes_first_why"] = f"the foe's {names}"
            if side == "you" and not rows["foe"]:      # the foe's moves are unread: unknown is never "we go first"
                row.update(goes_first=0, goes_first_unknown=True)
            row["hit"] = round((max if side == "foe" else min)(
                hit_chance(user, target, mv, f, rules, moves_second=(None if moves_first is None else not moves_first))
                for f in flds), 3)
            if "critMaxPct" in row:
                row["crit_chance"] = round(crit_chance(user, target, mv, rules, fld["side"][other[side]]), 3)
            recoil = row.pop("_recoil", None)
            if (side == "you" and "maxPct" in row and moves_first is not False
                    and hidden_reach(mv, st := hidden["foe"]) == 2):
                # on the merged numbers (worse_row), before expected_pct, the KO text and floor_ko
                if moves_first:
                    hidden_x2(row, False, f"x2: the target is {_where(st)} and you move first", target)
                else:
                    x2 = {k: _scale(row[k], 2, False) for k in DOUBLED_KEYS if k in row}
                    row["x2_if_you_move_first"] = x2
                    if (ko := _ohko(x2, target)) != _ohko(row, target):
                        row["ko"] = f"{row.get('ko') or 'no OHKO'}; if you move first it is doubled: {ko or 'no OHKO'}"
                # self-damage against us is never understated: at the doubled hit, the larger kept
                more = {"maxPct": row.get("x2_if_you_move_first", row)["maxPct"]}
                self_damage(more, recoil and [2 * x for x in recoil], mv, user, target, rules)
                for k, why in (("self_damage_pct", "self_damage_why"), ("self_damage_on_miss_pct", None)):
                    if (more.get(k) or 0) > (row.get(k) or 0):
                        row[k] = more[k]
                        if why:
                            row[why] = more[why]
            if "minPct" in row:
                act = act_chance(user, rules, mv, cond, side)
                row["expected_pct"] = round(mean_pct(row) * row["hit"] * act["p"], 1)
            floor_ko(row, mv, user, target)
            if (side == "you" and ("maxPct" in row or row.get("damage") == "unknown" or "error" in row)
                    and (cat := norm_move(mv)["category"]) != "status"):
                # our top hit in HP, a critical hit counted (the calc floors its %, so ceil restores it), never more
                # than the foe has left; all it has left when our hit is unknown (or its calc failed), our ability
                # is not modelled, or our row was lowered on purpose (suppressed weather, an unsure ability fact, an
                # unread gender under Rivalry)
                top = row.get("critMaxPct", row.get("maxPct"))
                lowered = row.get("weather_uncertain") or (unread_boost and "could_be_up_to" in row) or specs["you"].get("_lowered") or (
                    _ab(user) == "rivalry" and not (specs["you"].get("gender") and specs["foe"].get("gender")))
                dealt = 0 if row.keys() & {"fails", "delayed"} and top == 0 else target.hp if top is None or row.get("ability_unmodelled") or lowered else \
                    min(math.ceil(round(top * target.max_hp / 100, 6)), target.hp)
                cats = ("physical", "special") if mv.get("effect_name") in _EITHER_CATEGORY else (cat,)
                back = [(norm_move(m)["name"], _RETURNS[e][1]) for m, r in zip(mvs["foe"], rows["foe"])
                        if "blocked" not in r and (e := m.get("effect_name")) in _RETURNS and _RETURNS[e][0] in (None, *cats)]
                # a sure KO the foe cannot survive returns nothing; an unmodelled ability on either side may let it
                sure = (row.get("minPct", 0) * target.max_hp / 100 >= target.hp - 0.5
                        and not row.keys() & {"survives_at_1", "may_survive_at_1", "ability_unmodelled"}
                        and not specs[other[side]].get("ability_unmodelled"))
                if back and dealt > 0 and not sure:
                    name, k = max(back, key=lambda b: b[1])
                    row["countered"] = {"move": name, "maxPct": _pct_up(math.floor(k * dealt), user.max_hp)}
            if side == "foe" and "could_be_up_to" in row and "ability_unmodelled" in row and "survives_at_1" not in row:
                name = row["ability_unmodelled"]
                up = {"minPct": row.get("minPct", 0), "maxPct": row["could_be_up_to"],
                      "critMaxPct": row["crit_could_be_up_to"]}
                if (ko := _ohko(up, target)) != _ohko(row, target):
                    row["ko"] = f"{row.get('ko') or 'no OHKO'}; if its ability {name} boosts it (not modelled): " \
                                f"{ko or 'no OHKO'}"
                plain = {k: v for k, v in row.items() if k not in _UPPER.values()}
                for key, tail in (("maxPct", ""), ("critMaxPct", " with a critical hit")):
                    if _kills(row, key, target.hp, target.max_hp):
                        if not _kills(plain, key, target.hp, target.max_hp):
                            bound_warns.append(f"the foe's {row['move']} can KO {labels['you']} at {target.hp}/"
                                               f"{target.max_hp} HP{tail} if its ability {name} boosts it (not "
                                               f"modelled: up to {upper_pct(row, key)}%)")
                        break
            bound_ko(row, target)
            if side == "you" and moves_first is not False and (st := misses_hidden(user, target, mv, rules)):
                row["misses"] = f"the target is {_where(st)}" + ("" if moves_first else " if you move first")
                if moves_first and row.get("ko"):
                    row["ko"] = None
                    row.pop("kills_on_rolls", None)
            if row.get("status"):
                chks = [status_move_check(user, target, mv, f, rules, target_side=other[side], chart=chart,
                                          ally=allies.get(side), others=bystanders) for f in flds]   # a foe's works if it works in either, ours only if in both
                chk = next((c for c in chks if bool(c["works"]) == (side == "foe")), chks[0])
                row["works"], row["why"] = chk["works"], chk["why"]
                if mv.get("effect_name") == "EFFECT_ROOST" and chk["works"] is True and "Flying" in user.types \
                        and ends[-1] > 0 and not row.keys() & {"blocked", "fails"}:
                    roosts.append((side, row))
                if side == "foe" and ghost_curse(mv.get("effect_name"), user.types) and chk["works"] is True \
                        and _ab(target) != "magicguard" and not row.keys() & {"blocked", "fails"}:
                    move_warns.append(f"the foe's {row['move']} (used by a Ghost) would cost {labels['you']} 1/4 of its max "
                                      f"HP ({max(1, target.max_hp // 4)} HP) at the end of every turn until it switches "
                                      f"out; the foe pays half its own max HP")
            # the weather and terrain only ever protect the target (no freeze in sun, Leaf Guard, Misty Terrain): the
            # foe's in the field with the fewest of them, ours with the most
            eff = secondary_summary(user, target, mv, rules, bare if side == "foe" else covered,
                                    user_first=moves_first, target_side=other[side])
            if eff:
                row["effects"] = eff
    for side, row in roosts:      # the other side's moves that come after it, where its types or HP then change them
        o, user = other[side], mons[side]
        up = replace(user, types=roost_types(user.types), hp=min(user.max_hp, user.hp + max(1, user.max_hp // 2)))
        sp, cfield = side_ctx(o)
        sp = {**sp, side: {**sp[side], "curHP": up.hp, "overrides": {**sp[side]["overrides"], "types": up.types}}}
        after = []
        for raw, mv, now in zip(mons[o].moves, mvs[o], rows[o]):
            if now.keys() & {"blocked", "fails", "status"}:
                continue
            r = move_row(o, raw, sp, cfield, {**mons, side: up})
            if any(r.get(k) != now.get(k) for k in _SWITCH_KEYS):
                floor_ko(r, mv, mons[o], up)
                after.append({k: r[k] for k in ("move", "ko", *_SWITCH_KEYS) if k in r})
        if after:
            row["hits_after"] = after
        if side == "you" and (hit := next(((r, t) for key, t in (("maxPct", ""), ("critMaxPct", " with a critical hit"))
                                           for r in after if _kills(r, key, up.hp, up.max_hp)), None)):
            move_warns.append(f"after {labels['you']}'s {row['move']}, not Flying until the turn ends, the foe's {hit[0]['move']} "
                              f"can KO it at {up.hp}/{up.max_hp} HP{hit[1]}")
    prio = priority_facts(mons, rows, mvs, mv_of, labels, sfld, rules, can)

    # ours: the lower HP after (weather damage happens, its heal does not); the foe's: the higher
    eot = {s: (min if s == "you" else max)((end_of_turn(s, mons[s], mons[other[s]], cond, f, rules) for f in flds),
                                           key=lambda e: e["hp_after"]) for s in SIDES}
    lock = {s: choice_lock(mons[s], cond, s) for s in SIDES}
    if prio["lines"]:
        order["priority"] = prio["lines"]
    act = {s: act_chance(mons[s], rules, mv_of[s], cond, s) for s in ("you", "foe")}
    for s in SIDES:
        act[s]["reasons"] += [reason for _, reason in prio["flinch"][s]]
        if s == "you" and prio["flinch"][s]:    # the foe's choice is unknown: the worst of its moves
            act[s]["p"] *= 1 - max(c for c, _ in prio["flinch"][s])
    out = {
        "mine": rows["you"], "theirs": rows["foe"], "speed": speed,
        "hp": {"you": f"{me.hp}/{me.max_hp}", "foe": f"{foe.hp}/{foe.max_hp}"},
        "order": order,
        "act": act,
        "status": {"you": status_text(me), "foe": status_text(foe)},
        "field": _field_summary(state.field),
        "field_known": field_source(state.field) != "none",
        "boosts": {s: {k: v for k, v in (mons[s].boosts or {}).items() if v} for s in ("you", "foe")
                   if any((mons[s].boosts or {}).values())},
        "conditions": cond.compact({s: m for s, m in lock.items() if m}),
        "end_of_turn": {"note": "HP after end-of-turn effects only, before this turn's attacks",
                        **{s: {"lines": eot[s]["lines"], "hp_after": eot[s]["hp_after"],
                               "max_hp": mons[s].max_hp} for s in SIDES}},
        "warnings": warnings(cond, labels, eot),
    }
    if speed_unsure:
        out["speed_uncertain"] = SPEED_BOOST_UNREAD
    if my_lock:
        out["lock"] = my_lock
    # doubles warns a bound KO per foe itself (switch_warning reads the bound), so only singles adds it here
    out["warnings"] += self_ko_warnings(rows["you"], me, foe, labels["you"], rules)
    # doubles warns a one-hit KO per foe itself; a hidden foe can only land (landing_line); a KO by an unmodelled ability's
    # bound alone is bound_warns'
    plain = [{k: v for k, v in r.items() if k not in _UPPER.values()} if "ability_unmodelled" in r else r for r in rows["foe"]]
    told = [w for w in prio["warnings"] if GOES_FIRST_KO in w]
    if game_type == "Singles" and me.hp > 0 and not cond.has("foe", "semi_invulnerable") \
            and (line := one_hit_ko_line(plain, labels["you"], me.hp, me.max_hp, told)):
        out["warnings"].append(line)
        told.append(line)
    # without a bench (matchup, a doubles pair) the caller drops the plain line, so every setup line stays
    setup_warns = [w for s in setups if (w := setup_line(*s, told if bench is not None else []))]
    if e := cond.side["you"].get("future_sight"):
        out["delayed_hit"], line = pending_hit(e, rows["foe"], foe, me, labels["you"], rules.get("gen", 9))
        out["warnings"].append(line)
    out["warnings"] += prio["warnings"] + setup_warns + move_warns + (bound_warns if game_type == "Singles" else [])
    if suppressed:
        out["warnings"].append(f"{fld['weather']} is up but its effects may be off (Cloud Nine / Air Lock): the "
                               "numbers show the worse case of with and without it")
    if len(flds) > 1 and doubt[suppressed:]:
        out["warnings"].append("; ".join(doubt[suppressed:]) + ": the numbers show the worse case of these")
    if struggling:
        out["foe_struggle"] = True
        if not any(r.get("struggle") for r in rows["foe"]):
            out["warnings"].append("the foe has no move it can use and will use Struggle: its damage is not shown (the "
                                   "tables do not give the move)")
    if e := cond.get("foe", "semi_invulnerable"):
        out["warnings"].append(landing_line(e.move or "move", rows["foe"], mvs["foe"], foe, me, labels["you"], sfld,
                                            rules))
    # doubles names unknown foe damage per foe itself (switch_warning), so only singles adds it here
    if game_type == "Singles" and (line := unknown_damage_line(rows["foe"], labels["you"])):
        out["warnings"].append(line)
    if (me.volatile or {}).get("confusion_turns", 0) > 0:
        out["confusion_self_hit"] = confusion_self_hit(specs["you"], me, calc, rules)
    cnotes = condition_notes(cond) + ([f"your {getattr(state.player, 'nickname', '') or state.player.name} is "
                                       f"{_where(hidden['you'])}: the foe's {', '.join(unreached)} cannot reach it "
                                       "before it lands but is shown hitting (the safe side)"] if unreached else [])
    # with no badge owned (read, not unread) there is no boost to leave out
    cnotes += [n for n in rules.get("not_modelled") or [] if n != BADGE_BOOST_SAFE_SIDE or owned is None or owned]
    if unread_boost:
        cnotes.append(BADGES_UNREAD)
    if cnotes:
        out["notes"] = cnotes
    if bench is not None:
        out["switch_ins"] = switch_ins(state, tables, calc, bench, rules, cond)
        if bench and (trap := switch_trap(me, [foe], rules, trap_field(state, cond))):
            out.update(trap)
            out["warnings"].append(switch_trap_line(labels["you"], trap, me, tables, rules))
    if notes:
        out["stats_note"] = "; ".join(notes)
    out["facts"] = {s: facts(mons[s]) for s in SIDES}
    if inotes := {s: n for s in SIDES if (n := item_notes({**out["facts"][s], "ability": _ab(mons[s])}, tables))}:
        out["item_notes"] = inotes
    chances = catch_block(state, tables, rules, balls or [], ledger)
    if chances:
        out["catch"] = chances
        out["catch_assumes"] = CATCH_ASSUMES if _turn(state) is None else \
            f"turn {_turn(state)}; " + CATCH_ASSUMES.removeprefix("first turn; ")
    if getattr(state, "is_trainer", None) is False:
        out["run"] = wild_run(state, rules, run_tries)
    elif getattr(state, "is_trainer", None) is None:
        out["run"] = {"unknown": "battle type unread"}
    return out


def wild_run(state, rules: dict, tries: int | None) -> dict:
    """mechanics.run_odds for a single battle's state, with the tracked traps and the field."""
    cond = getattr(state, "conditions", None) or conditions_from_state(state)
    return run_odds(overlay(state.player, cond, "you"), overlay(state.foe, cond, "foe"), tries, rules,
                    trap_field(state, cond))


# moves that switch their user out past a trap (SWITCH_IGNORE_ESCAPE_PREVENTION, data/battle_scripts_1.s)
_LEAVES = {"EFFECT_HIT_ESCAPE", "EFFECT_BATON_PASS", "EFFECT_PARTING_SHOT", "EFFECT_SHED_TAIL", "EFFECT_CHILLY_RECEPTION",
           "EFFECT_WEATHER_AND_SWITCH"}


def switch_held(state, rules: dict) -> dict:
    """mechanics.switch_trap for a single battle's state, with the tracked traps and the field."""
    cond = getattr(state, "conditions", None) or conditions_from_state(state)
    return switch_trap(overlay(state.player, cond, "you"), [overlay(state.foe, cond, "foe")], rules, trap_field(state, cond))


def switch_trap_line(label: str, trap: dict, mon, tables, rules: dict) -> str:
    """The warning for a `mechanics.switch_trap` answer that is not {}, with the moves of `mon` that still switch it."""
    line = f"{label} cannot switch out: {trap['switch_blocked']}" if "switch_blocked" in trap else \
        f"unknown whether {label} can switch out: {trap['switch_unknown']}"
    leaves = _LEAVES | ({"EFFECT_TELEPORT"} if rules.get("teleport_switches") else set())
    out = [m["name"] for m in mon.moves if m["pp"] and _enrich(m, tables).get("effect_name") in leaves]
    return line + (f". A trap does not stop the switch of its {' or '.join(out)}, if the move works" if out else "")


def trap_field(state, cond) -> dict:
    """The field with what traps a battler (Fairy Lock) or stops RUN."""
    f = field_overlay(mechanics_field(state.field), cond)
    for k in ("fairy_lock", "first_battle"):     # read from memory (BattleActor._ram_traps): over the text
        if k in (state.field or {}):
            f[k] = state.field[k]
    return f


# the confusion self-hit: a 40-power typeless physical hit of its own Attack on its own Defense (current stages)
_CONFUSION_HIT = {"name": "Tackle", "overrides": {"basePower": 40, "type": "???", "category": "Physical"}}


def confusion_self_hit(spec: dict, me, calc, rules: dict) -> dict:
    """{chance (rules), minPct, maxPct}: % of our max HP, rounded up. The defending copy has no ability (Ball Fetch:
    no effect) and no item: the game's self-hit skips them (Wonder Guard, Fluffy, Eviolite would show less)."""
    out: dict = {"chance": rules["confusion_self_hit"]}
    neutral = {k: v for k, v in spec.items() if k not in ("item", "abilityOn")} | {"ability": "Ball Fetch"}
    try:
        res = calc.calc(spec, neutral, _CONFUSION_HIT, {})
    except CalcError as e:
        return {**out, "error": str(e)}
    out.update(minPct=_pct_up(res["min"], me.max_hp), maxPct=_pct_up(res["max"], me.max_hp))
    return out


def _incoming(m, tables) -> BattleMon:
    """A party Mon as it would come in: stat stages zero, no volatiles."""
    sp = tables.species(m.species)
    ab = sp.abilities[m.ability_slot] if m.ability_slot < len(sp.abilities) else 0
    moves = []
    for mid, pp in zip(m.moves, m.pp):
        if mid:
            mv = tables.move(mid)
            moves.append({"id": mid, "name": mv.name, "pp": pp, "type": type_name(tables, mv.type),
                          "category": CATEGORIES.get(mv.category, "Status"), "power": mv.power,
                          "accuracy": mv.accuracy})
    return BattleMon(
        species_id=m.species, name=sp.name, level=m.level, hp=m.hp, max_hp=m.max_hp,
        status=decode_status(getattr(m, "status", 0) or 0),
        types=type_list(tables, dict.fromkeys(sp.types)),
        ability=getattr(m, "ability_name", None) or (tables.ability(ab).name if ab else ""), stats=dict(m.stats),
        boosts={k: 0 for k in BOOST_KEYS}, moves=moves, item=tables.item(m.held_item).name if m.held_item else None,
        gender=_gender(m.personality, sp.gender_ratio), nature=NATURES[m.nature], ivs=dict(m.ivs),
        nickname=m.nickname, personality=m.personality, friendship=m.friendship)


def switch_ins(state, tables, calc, bench, rules, cond) -> list[dict]:
    """For each [(slot, Mon)] of the bench: the foe's known moves against it as it comes in (the same rows as
    `theirs`, each with its `goes_first`), and a `warning` when one foe hit can KO it. With hazards on our
    side `entry` is what coming in costs it and `hp`, the rows and the warning are after it (HP, poison, Speed -1)."""
    # a switch clears the outgoing side's volatiles and move memory; screens, hazards and the foe's stages stay
    cond = replace(cond, vol={**cond.vol, "you": {}}, last_move={**cond.last_move, "you": None},
                   first_move={**cond.first_move, "you": None}, streak={**cond.streak, "you": ("", 0)})
    fld = field_overlay(mechanics_field(state.field), cond)
    out = []
    for slot, m in bench:
        try:
            mon = _incoming(m, tables)
            name = m.nickname or mon.name
            # the worse entry over every terrain the field may be in (Misty Terrain may be gone unseen)
            e = max((hazard_entry(mon, cond.hazards("you"), tables.type_chart(), terrain=t,
                                  gravity=bool(fld.get("gravity")), magic_room=bool(fld.get("magic_room")))
                     for t in dict.fromkeys([fld.get("terrain"), *(fld.get("terrain_may_be") or [])])),
                    key=lambda h: (h["status"] is not None, h["damage"]))
            mon.hp -= e["damage"]
            if e["status"]:
                mon.status = {"name": e["status"], "sleep_turns": 0, "toxic_counter": 0}
            mon.boosts["spe"] += e["speed"]
            row = {"slot": slot, "name": name, "hp": f"{mon.hp}/{m.max_hp}", "facts": facts(mon)}
            if e["lines"]:
                row["entry"] = {k: e[k] for k in ("damage", "lines", "status", "speed")}
            if mon.hp <= 0:
                row.update(theirs=[], warning=f"{name} faints on entry: {'; '.join(e['lines'])}")
                out.append(row)
                continue
            p = battle_preview(replace(state, player=mon, conditions=cond), tables, calc, rules=rules,
                               player_evs=m.evs, bench=[])
            row["theirs"] = p["theirs"]
            for r in row["theirs"]:       # about its leaving later, not about this switch
                r.pop("if_you_switch", None)
            warning = "; ".join([w for w in [switch_warning(p["theirs"], name, mon.hp, m.max_hp, p["warnings"])] if w]
                                + [w for w in p["warnings"] if GOES_FIRST_KO in w or SETUP_LINE in w or DELAYED_LINE in w])
            if warning:
                row["warning"] = warning
        except Exception as e:  # noqa: BLE001 - one odd party Pokemon must not hide the rest
            row = {"slot": slot, "error": f"{type(e).__name__}: {e}"}
        out.append(row)
    return out


PREDICTION_KEYS = ("move", "maxPct", "critMaxPct", "ko", "could_be_up_to", "crit_could_be_up_to", "bound",
                   "damage", "grows_to", "x2_if_you_move_first", "fullPct", "fullPct_x2_if_you_move_first",
                   "goes_first", "no_effect", "blocked", "fails", "may_fail", "if_you_switch")
# what a compact row also keeps: a danger or an unknown (never shows less danger than the full row)
DANGER_KEYS = ("delayed", "ability_unmodelled", "item_unmodelled", "kills_on_rolls", "weather_uncertain", "why", "error", "status", "works",
               "fallback")
_COMPACT_ROW = ("slot", "name", "hp", "entry", "warning")
_SELF_EFFECT = re.compile(r"\S+ self ")       # "100% self Sp. Atk -2": an effect on the foe itself


def compact_row(r: dict) -> dict:
    """A foe row cut to PREDICTION_KEYS and DANGER_KEYS, its `effects` but a pure drop of its own stats (a raise, as
    Flame Charge's Speed, can make it outspeed the incoming Pokemon), and its `crit_chance` when 0.5 or more."""
    c = {k: r[k] for k in PREDICTION_KEYS + DANGER_KEYS if k in r}
    if eff := [e for e in r.get("effects") or []
               if not (_SELF_EFFECT.match(e) and " -" in e and "+" not in e and "raises" not in e)]:
        c["effects"] = eff
    if (r.get("crit_chance") or 0) >= 0.5:
        c["crit_chance"] = r["crit_chance"]
    return c


def compact_switch_ins(rows: list[dict]) -> list[dict]:
    """switch_ins for a turn result: each row's slot, name, hp, entry and warning, and `worst_hit`: the one foe move
    that hits it hardest (a KO first, then the highest maxPct or could_be_up_to), cut by compact_row; a doubles row's
    adds `foe` (the position). The warning already names every KO and unknown. An `error` row is kept whole. The other
    moves, `facts` and `minPct` are in battle_preview."""
    def pct(r):
        return max(r.get("could_be_up_to") or 0, r.get("maxPct") or 0) if isinstance(r, dict) else -1

    out = []
    for row in rows:
        if "error" in row:
            out.append(row)
            continue
        c = {k: row[k] for k in _COMPACT_ROW if k in row}
        t = row.get("theirs")
        hits = [(None, r) for r in t] if isinstance(t, list) else \
            [(p, r) for p, rs in t.items() if isinstance(rs, list) for r in rs] if isinstance(t, dict) else []
        hits = [h for h in hits if "blocked" not in h[1]]
        if hits:
            p, r = max(hits, key=lambda h: (bool(h[1].get("ko")), pct(h[1])))
            if pct(r) > 0:
                c["worst_hit"] = {**({"foe": p} if p else {}), **compact_row(r)}
        out.append(c)
    return out


# keys of a doubles per-target row that only refine a number: dropped from a turn result (pp is on the move's row)
_REFINES = ("minPct", "hit", "expected_pct")


def _cut_vs(rows, drop: tuple) -> object:
    """A doubles `mine` / `theirs` position's rows with each per-target `vs` row cut: no repeated `pp`, none of
    `drop`, `crit_chance` only when 0.5 or more. Every other key (a danger, an unknown, a bound) stays."""
    if not isinstance(rows, list):
        return rows
    out = []
    for r in rows:
        if isinstance(r, dict) and isinstance(r.get("vs"), dict):
            r = {**r, "vs": {t: {k: v for k, v in x.items() if k not in ("pp", *drop)
                                 and not (k == "crit_chance" and (v or 0) < 0.5)} if isinstance(x, dict) else x
                             for t, x in r["vs"].items()}}
        out.append(r)
    return out


def compact_turn(summary: dict) -> dict:
    """A turn result's summary: switch_ins compacted, with a pointer to battle_preview for the full rows. A double
    battle's per-target rows are cut too: the foes' rows against us by _REFINES, ours keep minPct, hit and
    expected_pct (the log's decision options read them)."""
    if isinstance(summary.get("switch_ins"), list):
        summary["switch_ins"] = compact_switch_ins(summary["switch_ins"])
        summary["switch_ins_full"] = "battle_preview"
    for key, drop in (("mine", ()), ("theirs", _REFINES)):
        if isinstance(summary.get(key), dict):      # doubles: {position: rows}
            summary[key] = {p: _cut_vs(rs, drop) for p, rs in summary[key].items()}
    return summary


def switch_warning(theirs: list[dict], name: str, hp: int, max_hp: int, told: list = ()) -> str | None:
    """A switch_ins `warning`: a one-hit or crit KO first, then any foe move whose damage is unknown (a calc
    error, `damage: "unknown"`, no numbers), or unread foe moves. Unknown is never safe; blocked, status and
    no_effect rows are known."""
    if not theirs:
        return f"the foe's moves are unread: nothing is known about what it can do to {name}"

    return "; ".join(filter(None, (one_hit_ko_line(theirs, name, hp, max_hp, told), unknown_damage_line(theirs, name)))) or None


CRIT_KO, ONE_HIT = "a critical hit from the foe's ", " in one hit at "


def ko_told(lines: list, move: str, key: str) -> bool:
    """One of `lines` (one_hit_ko_line's, priority_facts') says the foe's `move` can KO: for `key` maxPct without a crit."""
    return any((f"'s {move} can KO " in w or f"'s {move} (priority " in w and GOES_FIRST_KO in w)
               and (key == "critMaxPct" or not (w.startswith(CRIT_KO) or "with a critical hit" in w)) for w in lines)


def one_hit_ko_line(theirs: list[dict], name: str, hp: int, max_hp: int, told: list = ()) -> str | None:
    """The first foe move that can KO `name` in one hit, else the first that can with a critical hit, else None. A move
    whose priority warning in `told` says so is left out, but for a bound, which that warning does not name."""
    first = [w for w in told if GOES_FIRST_KO in w]
    theirs = [r for r in theirs if "could_be_up_to" in r or not ko_told(first, r["move"], "critMaxPct")]
    def kills(r, key):
        return _kills(r, key, hp, max_hp)
    ko = next((r for r in theirs if kills(r, "maxPct")), None)
    crit = next((r["move"] for r in theirs if kills(r, "critMaxPct")), None)
    if ko:
        most = (f" (at most {ko['maxPct']}% of its max HP: {ko['why']})" if ko.get("bound") else
                f" (up to {ko['could_be_up_to']}%: its ability {ko['ability_unmodelled']} is not modelled)"
                if "could_be_up_to" in ko and "ability_unmodelled" in ko else
                f" (up to {ko['could_be_up_to']}%: an unread damage modifier)" if "could_be_up_to" in ko else "")
        return f"the foe's {ko['move']} can KO {name}{ONE_HIT}{hp}/{max_hp} HP{most}"
    return f"{CRIT_KO}{crit} can KO {name} at {hp}/{max_hp} HP" if crit else None


def unknown_damage_line(theirs: list[dict], name: str) -> str | None:
    """The foe moves whose damage against `name` is unknown (a calc error, `damage: "unknown"`, no numbers), or None.
    Blocked, status and no_effect rows are known."""
    unknown = [r["move"] for r in theirs if "blocked" not in r and not r.get("status")
               and ("error" in r or "maxPct" not in r)]
    return f"damage of the foe's {', '.join(unknown)} against {name} is unknown: not known to be safe" if unknown \
        else None


# -- move-learn and evolution packets --------------------------------------------------------------

DEFENDING_TYPES = [n for i, n in TYPE_NAMES.items() if i not in (10, 20)]


def defending_types(tables) -> list[str]:
    """The ROM's types a foe can have (its type names but ??? and Stellar): DEFENDING_TYPES on expansion, the 17 Gen 3
    types on vanilla."""
    return [n for n in getattr(tables, "type_names", TYPE_NAMES).values() if n not in ("???", "Stellar")]


def _type_of(m) -> str:
    """A tables.Move's type name (a vanilla Move carries its own: its ids are not TYPE_NAMES')."""
    return getattr(m, "type_name", "") or TYPE_NAMES.get(m.type, "???")
_SETUP_RE = re.compile(r"^EFFECT_(ATTACK|DEFENSE|SPEED|SPECIAL_ATTACK|SPECIAL_DEFENSE|ACCURACY|EVASION)_UP(_\d)?$")
_SETUP_NAMES = {"EFFECT_BELLY_DRUM", "EFFECT_BULK_UP", "EFFECT_CALM_MIND", "EFFECT_DRAGON_DANCE",
                "EFFECT_QUIVER_DANCE", "EFFECT_COIL", "EFFECT_GROWTH", "EFFECT_SHELL_SMASH",
                "EFFECT_SHIFT_GEAR", "EFFECT_AUTOTOMIZE", "EFFECT_ACUPRESSURE", "EFFECT_GEAR_UP",
                "EFFECT_GEOMANCY", "EFFECT_NO_RETREAT", "EFFECT_ATTACK_SPATK_UP",
                "EFFECT_ATTACK_ACCURACY_UP", "EFFECT_CURSE", "EFFECT_SPECIAL_ATTACK_UP_3",
                "EFFECT_DEFENSE_UP_3"}
_RANK = {"immune": 0, "resisted": 1, "neutral": 2, "super_effective": 3}


def _view(mon, tables):
    """BattleMon or party Mon -> {species_id, level, types, stats, moves:[{id, pp}]}."""
    if hasattr(mon, "species_id"):
        return SimpleNamespace(species_id=mon.species_id, level=mon.level, types=list(mon.types),
                               stats=dict(mon.stats), moves=[(m["id"], m["pp"]) for m in mon.moves])
    sp = tables.species(mon.species)
    return SimpleNamespace(
        species_id=mon.species, level=mon.level,
        types=type_list(tables, sp.types),
        stats=dict(mon.stats),
        moves=[(m, p) for m, p in zip(mon.moves, mon.pp) if m])


def _sec_text(sec: list, names: dict = MOVE_EFFECT_NAMES) -> list[str]:
    """`names`: MOVE_EFFECT id -> words for the ROM's engine (mechanics.effect_names)."""
    out = []
    for s in sec:
        name = names.get(s["effect"], f"unknown effect {s['effect']}")
        who = "self " if s.get("self") else ""
        out.append(f"{s.get('chance') or 100}% {who}{name}")
    return out


def _move_summary(m, view, pp_cur=None, names: dict = MOVE_EFFECT_NAMES) -> dict:
    cat = CATEGORIES.get(m.category, "Status")
    tname = _type_of(m)
    return {"id": m.id, "name": m.name, "type": tname, "category": cat, "power": m.power,
            "accuracy": m.accuracy, "pp": f"{m.pp if pp_cur is None else pp_cur}/{m.pp}",
            "priority": m.priority, "effect": m.effect_name, "secondary": _sec_text(m.secondary, names),
            "flags": sorted(m.flags),
            "stab": cat != "Status" and m.power > 0 and tname in view.types,
            "uses_stat": {"Physical": "atk", "Special": "spa"}.get(cat)}


def coverage(moves: list, chart: dict, types: list = DEFENDING_TYPES) -> dict:
    """Best damaging move per defending type (`types`: defending_types(tables)) -> buckets of type names (ROM chart)."""
    dmg = [m for m in moves if m.category != 2 and m.power > 0]
    out = {"super_effective": [], "neutral": [], "resisted": [], "immune": []}
    if not dmg:
        out["note"] = "no damaging moves"
        return out
    for d in types:
        best = max(chart.get(_type_of(m), {}).get(d, 1.0) for m in dmg)
        bucket = "immune" if best == 0 else "resisted" if best < 1 else \
            "super_effective" if best > 1 else "neutral"
        out[bucket].append(d)
    return out


def _bucket_of(cov: dict, t: str) -> str:
    return next(b for b in _RANK if t in cov[b])


def _redundant(moves: list) -> list[dict]:
    out = []
    for a in moves:
        for b in moves:
            if a is not b and a.category != 2 and a.power and a.type == b.type \
                    and a.category == b.category and a.power < b.power:
                out.append({"move": a.name, "with": b.name})
    return out


def _is_setup(m, types) -> bool:
    return not ghost_curse(m.effect_name, types) and bool(_SETUP_RE.match(m.effect_name) or m.effect_name in _SETUP_NAMES) and m.category == 2


def _evo_text(e: dict, tables, names=None) -> dict:
    """`names`: method_name's key (_layout); 1.15.2 on, the evolution's conditions [{condition: IF_*, args}] too."""
    const = f"EVO_{method_name(e['method'], names)}"
    out = {"to": tables.species(e["target"]).name, "method": const, "param": e["param"]}
    if e.get("conditions"):
        out["conditions"] = [dict(c) for c in e["conditions"]]
        for c in out["conditions"]:       # an item or move argument by name, as EVO_ITEM's item
            if (look := {"IF_HOLD_ITEM": ("item", tables.item), "IF_KNOWS_MOVE": ("move", tables.move)}
                    .get(c["condition"])):
                try:
                    c[look[0]] = look[1](c["args"][0]).name
                except Exception:  # noqa: BLE001 - an id the tables cannot name: the raw args stay
                    pass
    if const.startswith("EVO_LEVEL") and (e["param"] or not e.get("conditions")):   # 1.15.2: LEVEL 0 = any level
        out["level"] = e["param"]
    elif "ITEM" in const or const == "EVO_TRADE_ITEM":
        try:
            out["item"] = tables.item(e["param"]).name
        except Exception:
            pass
    elif const in ("EVO_MOVE", "EVO_MOVE_TWO_SEGMENT", "EVO_MOVE_THREE_SEGMENT"):
        try:
            out["move"] = tables.move(e["param"]).name
        except Exception:
            pass
    return out


def hm_moves(items: dict) -> set[int]:
    """The move ids the HMs of an extracted items table teach."""
    return {v["tm_move"] for v in items.values() if str(v.get("name", "")).lower().startswith("hm") and v.get("tm_move")}


def move_learn_packet(mon, new_move_id: int, tables, rules: dict | None = None, *,
                      level_cap: int | None = None, notes: list | None = None) -> dict:
    """Everything needed to choose which move to forget (or skip) when learning `new_move_id`."""
    v = _view(mon, tables)
    sec_names = effect_names(getattr(tables, "profile", None))[0]
    chart = tables.type_chart()
    cur = [(tables.move(i), pp) for i, pp in v.moves]
    new = tables.move(new_move_id)
    cur_moves = [m for m, _ in cur]
    defending = defending_types(tables)
    base_cov = coverage(cur_moves, chart, defending)
    hms, profile = set(), getattr(tables, "profile", None)
    if (getattr(profile, "mechanics", None) or {}).get("can_forget_hm") is False:   # unknown: nothing is said
        from pipeline import paths
        from pipeline.nuzlocke.lookups import Extracted

        hms = hm_moves(Extracted(paths.rom_dir(profile.rom_id) / "extracted").items)

    options = []
    for label, kept in [(f"forget slot {i}", cur_moves[:i] + [new] + cur_moves[i + 1:])
                        for i in range(len(cur_moves))] + [("skip", cur_moves)]:
        cov = coverage(kept, chart, defending)
        gains, loses = [], []
        if "note" not in cov and "note" not in base_cov:
            for t in defending:
                b0, b1 = _bucket_of(base_cov, t), _bucket_of(cov, t)
                if _RANK[b1] > _RANK[b0]:
                    gains.append(f"{t}: {b0}→{b1}")
                elif _RANK[b1] < _RANK[b0]:
                    loses.append(f"{t}: {b0}→{b1}")
        opt = {"option": label, "result": [m.name for m in kept], "coverage": cov,
               "gains": gains, "loses": loses, "redundant_with": _redundant(kept),
               "keeps": {"status": any(m.category == 2 and not _is_setup(m, v.types) for m in kept),
                         "setup": any(_is_setup(m, v.types) for m in kept),
                         "priority": any(m.priority > 0 and m.category != 2 for m in kept)}}
        if label != "skip":
            slot = int(label.split()[-1])
            opt["forgets"] = cur_moves[slot].name
            if v.moves[slot][0] in hms:
                opt["not_possible"] = "an HM move: this game does not let it be forgotten"
        options.append(opt)

    ls = tables.learnset(v.species_id)
    upcoming = [{"level": lv, "move": tables.move(mid).name} for lv, mid in ls if lv > v.level][:8]
    on_evo = [tables.move(mid).name for lv, mid in ls if lv == 0]
    evo_names = _layout(tables, method_names)
    evos = [_evo_text(e, tables, evo_names) for e in tables.evolutions(v.species_id)]
    if level_cap is not None:
        for e in evos:
            if "level" in e:
                e["within_level_cap"] = e["level"] <= level_cap
    return {
        "mon": {"species": tables.species(v.species_id).name, "level": v.level, "types": v.types,
                "atk": v.stats.get("atk"), "spa": v.stats.get("spa")},
        "new": _move_summary(new, v, names=sec_names),
        "current": [_move_summary(m, v, pp, sec_names) for m, pp in cur],
        "options": options,
        "upcoming": {"moves": upcoming, "evolutions": evos, "level_cap": level_cap,
                     **({"on_evolution": on_evo} if on_evo else {})},
        "notes": notes if notes is not None else ["relearner: unknown"],
    }


def evolution_packet(mon, from_species: int, to_species: int, tables) -> dict:
    """Before/after for evolving (`allow`) vs `cancel`: stats, types, abilities, moves."""
    v = _view(mon, tables)
    a, b = tables.species(from_species), tables.species(to_species)
    names = lambda ids: [tables.move(i).name for i in ids]  # noqa: E731
    now = [i for i, _ in v.moves]
    pre = tables.learnset(from_species)
    post = tables.learnset(to_species)
    post_level = {}
    for lv, mid in post:
        if lv == 0 or lv >= v.level:    # a level already passed is never reached again by level-up
            post_level.setdefault(mid, lv)
    delayed = []
    for lv, mid in pre:
        if lv > v.level and (mid not in post_level or post_level[mid] > lv):
            delayed.append({"move": tables.move(mid).name, "pre_evo_level": lv,
                            "evolved_level": post_level.get(mid, "never")})
    on_evo = [tables.move(mid).name for lv, mid in post if lv == 0 and mid not in now]
    at_level = [tables.move(mid).name for lv, mid in post if lv == v.level and mid not in now]
    return {
        "mon": {"level": v.level},
        "from": a.name, "to": b.name,
        "base_stats": {"before": a.base, "after": b.base,
                       "delta": {k: b.base[k] - a.base[k] for k in a.base},
                       "bst": [sum(a.base.values()), sum(b.base.values())]},
        "types": {"before": type_list(tables, a.types), "after": type_list(tables, b.types)},
        "abilities": {"before": [tables.ability(i).name for i in a.abilities if i],
                      "after": [tables.ability(i).name for i in b.abilities if i]},
        "moves": {
            "now": names(now),
            "pre_evo_learns_later": [{"level": lv, "move": tables.move(mid).name}
                                     for lv, mid in pre if lv > v.level][:8],
            "pre_evo_moves_delayed_or_lost": delayed,
            "on_evolution": on_evo,
            "evolved_learns_at_current_level": at_level,
            "evolved_learns_next": [{"level": lv, "move": tables.move(mid).name}
                                    for lv, mid in post if lv > v.level][:6],
        },
    }


def match_trainers(enemy_party, trainers: list[dict]) -> list[dict]:
    """The trainers (extracted/trainers.json rows) whose party matches `enemy_party` in species and level per slot
    (RAM holds no trainer id); none for an unread party."""
    if any(not hasattr(m, "species") for m in enemy_party or []):     # a {"bad_checksum": True} slot: unread
        return []
    party = [(m.species, m.level) for m in enemy_party or []]
    return [t for t in trainers if party and [(m.get("species"), m.get("level")) for m in t.get("party") or []] == party]


def trainer_items(enemy_party, trainers: list[dict], used: list[str], used_unknown: bool = False,
                  two: bool = False) -> dict | None:
    """The foe trainer's bag items (extracted/trainers.json), matched by its party (species and level per slot: RAM
    holds no trainer id), minus one per item in `used` (this battle's item lines naming someone other than the player). Several
    matches with different items: {"items_unknown": [names]}. {"unknown": why}: the party is unread or no trainer has it.
    None: a matched trainer with no items. `used_unknown`: an item
    line's owner or some of this battle's lines are unread: `items` is then an upper bound (never fewer than it has).
    `two`: two opponents, each matched by its own half of the party (the second trainer's starts at enemy slot 3, as
    the game builds it); their items are listed together, as an item line cannot always tell the two apart."""
    if two:
        if not enemy_party or any(getattr(m, "slot", None) is None for m in enemy_party):
            return {"unknown": "the foe's party is unread" if not enemy_party else "the foes' party slots are unread"}
        parts = [trainer_items([m for m in enemy_party if (m.slot >= 3) == second], trainers, []) for second in (False, True)]
        if bad := [p for p in parts if p and "items" not in p]:
            return {"unknown": "; ".join(p.get("unknown") or f"several trainers have one foe's party: {p['items_unknown']}"
                                         for p in bad)}
        hits = [p for p in parts if p]
        if not hits:
            return None
        lists, names = [[i for p in hits for i in p["items"]]], [" and ".join(p["trainer"] for p in hits)]
    else:
        hits = match_trainers(enemy_party, trainers)
        if not hits:
            unread = not enemy_party or any(not hasattr(m, "species") for m in enemy_party)
            return {"unknown": "the foe's party is unread" if unread else "no trainer in the ROM's data has this party"}
        lists = [[i["item_name"] for i in t.get("items") or [] if i.get("item_name")] for t in hits]
        if not any(lists):
            return None
        names = list(dict.fromkeys(" ".join(x for x in (t.get("class_name"), t.get("name")) if x) for t in hits))
    if any(x != lists[0] for x in lists):
        return {"items_unknown": names}
    left = list(lists[0])
    for u in used:
        if (k := next((i for i, x in enumerate(left) if x.casefold() == u.casefold()), None)) is not None:
            left.pop(k)
    return {"trainer": " or ".join(names), "items": left} | ({"used_unknown": True} if used_unknown else {})
