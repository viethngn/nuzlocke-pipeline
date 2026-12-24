"""Condition effects inside `battle_preview` (split out of preview.py to keep it under ~600 lines).

  calc_field    the calc's Field with Gravity / Magic Room / Wonder Room and per-battler flags (no hazards)
  row_adjust    effects the calc cannot model: Ground immunity changes (Magnet Rise, Telekinesis, Smack Down,
                Gravity, Ingrain), Minimize and Tar Shot doubling
  ability_specs / gendered  the calc's told-only ability facts and an unread gender, risk-averse
  condition_notes  active conditions the calc does not model at all (they go to the preview `notes`)
"""

from __future__ import annotations

import math

from pipeline.battle.condition_rules import ground_changes
from pipeline.battle.mechanics import MINIMIZE_MOVES, _n, norm_move
from pipeline.calc.service import CalcError
from pipeline.rom.tables import type_name

_SIDE_VOLATILES = {"charge": "charge", "foresight": "foresight", "power_trick": "power_trick",
                   "salt_cure": "salt_cure", "nightmare": "nightmare", "leech_seed": "seeded"}
NOT_IN_CALC = {"ion_deluge": "Ion Deluge", "water_sport": "Water Sport", "mud_sport": "Mud Sport"}
SIDE_NOT_IN_CALC = ("sea_of_fire", "swamp", "rainbow", "lucky_chant", "gmax_vine_lash", "gmax_cannonade",
                    "gmax_wildfire", "gmax_volcalith")


def ko_text(ko) -> str | None:
    if isinstance(ko, dict):
        return ko.get("text") or None
    return ko or None


def _mem(cond, mon) -> dict | None:
    """`mon`'s hit memory (HitMemory: since, hit_by, overlord), or None when it is not in it."""
    return ((getattr(cond, "hits", None) or {}).get("battlers") or {}).get(getattr(mon, "personality", None))


def _move_type(tables, name: str) -> str | None:
    try:
        mid = tables.move_id(name)
        return type_name(tables, tables.move(mid).type, None) if mid else None
    except Exception:  # noqa: BLE001 - an unknown move counts as no type
        return None


def ability_specs(specs: dict, mons: dict, allies: dict, cond, tables) -> None:
    """The calc's told-only ability facts on each side's spec (expansion 1.9.3 battle_util.c), from the battlers'
    RAM abilities and the hit memory. Unsure (memory missing, target unknown): a foe's boost is on, ours off."""
    turn = getattr(cond, "turn", 1) or 1
    for side, other in (("you", "foe"), ("foe", "you")):
        spec, ab, foe = specs[side], _n(mons[side].ability or ""), side == "foe"
        b, tb = _mem(cond, mons[side]), _mem(cond, mons[other])
        known = b is not None and b["since"] is not None
        on = unsure = False
        if ab == "flashfire":      # a Fire move hit it since it came in
            fire = [sure for mv, sure in (b or {}).get("hit_by", []) if _move_type(tables, mv) == "Fire"]
            on = any(fire) or (foe and (bool(fire) or not known))
            unsure = not any(fire) and (bool(fire) or not known)
        elif ab == "stakeout":     # x2 vs a target on its switch-in turn: before the turn never sure, so a foe's only
            unsure = tb is None or tb["since"] is None or tb["since"] >= turn - 1
            on = foe and unsure
        elif ab == "slowstart":    # halves Attack for 5 turns from its switch-in: a foe's only when sure, ours unless
            fresh = known and turn - b["since"] < 5
            on = fresh if foe else (fresh or not known)
            unsure = not known
        elif ab == "supremeoverlord":
            unsure = not known
        elif ab in ("plus", "minus"):
            on = _n(getattr(allies.get(side), "ability", "") or "") in ("plus", "minus")
        if unsure and not foe:     # our hit may be lowered here: a number against us built from it must not trust it
            spec["_lowered"] = ab
        if on:
            spec["abilityOn"] = True
        if ab == "supremeoverlord":  # its side's faints when it came in, at most 5
            n = b["overlord"] if known else (5 if foe else 0)
            if n:
                spec["alliesFainted"] = n
        if ab in ("protosynthesis", "quarkdrive"):
            spec["boostedStat"] = "auto"   # the calc then boosts in sun / Electric Terrain / with Booster Energy


# partner abilities (doubles) the calc takes as side flags; field abilities it takes as Field flags
ALLY_ATTACK = {"battery": "battery", "powerspot": "power_spot", "steelyspirit": "steely_spirit",
               "flowergift": "flower_gift"}
ALLY_DEFENSE = {"friendguard": "friend_guard", "flowergift": "flower_gift"}
FIELD_ABILITIES = {"fairyaura": "isFairyAura", "darkaura": "isDarkAura", "aurabreak": "isAuraBreak",
                   "swordofruin": "isSwordOfRuin", "beadsofruin": "isBeadsOfRuin", "tabletsofruin": "isTabletsOfRuin",
                   "vesselofruin": "isVesselOfRuin"}


def gendered(specs: dict, side: str) -> dict:
    """`specs` for `side` attacking. An unread gender (no "gender" key) takes the Rivalry risk-averse value: the
    foe's attack sees the same gender as ours (x1.25), ours sees the opposite (x0.75)."""
    other = "foe" if side == "you" else "you"
    a, d = specs[side], specs[other]
    if a.get("gender") and d.get("gender"):
        return specs
    flip = {"M": "F", "F": "M"}
    ga = a.get("gender") or (d.get("gender") if side == "foe" else flip.get(d.get("gender"), "M"))
    gd = d.get("gender") or (ga if side == "foe" else flip.get(ga, "F"))
    return {side: {**a, "gender": ga}, other: {**d, "gender": gd}}


def calc_field(f: dict | None, attacker_side: str, cond=None, mons: dict | None = None,
               allies: dict | None = None) -> dict:
    """The calc's Field: weather, terrain, per-side screens, plus (from `cond`) Gravity, Magic/Wonder Room,
    the per-battler flags the calc knows (charge, foresight, power trick, salt cure,
    nightmare, leech seed). Ion Deluge and the sports have no calc option (see `condition_notes`). `allies`
    (doubles) = {side: its partner or None}: partner abilities and field abilities (auras, Ruin)."""
    f = f or {}
    side = f.get("side") or {}
    other = "foe" if attacker_side == "you" else "you"
    out = {"weather": f.get("weather"), "terrain": f.get("terrain"),
           "attackerSide": dict(side.get(attacker_side) or {}),
           "defenderSide": dict(side.get(other) or {})}
    aa, da = (allies or {}).get(attacker_side), (allies or {}).get(other)
    for key, m, table in (("attackerSide", aa, ALLY_ATTACK), ("defenderSide", da, ALLY_DEFENSE)):
        if m is not None and (flag := table.get(_n(m.ability or ""))):
            out[key][flag] = True
    for m in (aa, da):
        if m is not None and (flag := FIELD_ABILITIES.get(_n(m.ability or ""))):
            out[flag] = True
    # a partner's Helping Hand is chosen this turn, never sure: the foe's is assumed, ours is not
    if attacker_side == "foe" and aa is not None and any(_n(mv["name"]) == "helpinghand" for mv in aa.moves):
        out["attackerSide"]["helping_hand"] = True
    if cond is not None:
        for key, name in (("gravity", "gravity"), ("magicRoom", "magic_room"), ("wonderRoom", "wonder_room")):
            if name in cond.field:
                out[key] = True
        # no hazards: the calc's KO chance would subtract entry damage the battler on the field already took
        # (switch-in hazard damage is preview.switch_ins' job)
        for key, who in (("attackerSide", attacker_side), ("defenderSide", other)):
            vol = (mons[who].volatile or {}) if mons else {}
            for n, k in _SIDE_VOLATILES.items():
                if vol.get(n) or cond.has(who, n):
                    out[key][k] = True
    return out


# HP a scaled number can fall short of the game's, from the 1.15.2 damage formula's rounding (hns
# src/battle_util.c:7754-7806 DoMoveDamageCalcVars, ApplyModifiersAfterDmgRoll; include/fpmath.h:70 every modifier
# rounds half down). The top roll (100) is exact, and a whole modifier (x2, x4) is exact; each other one (STAB x1.5
# :7422, type x0.5, the GetOtherModifiers chain :7714) rounds by up to 0.5 HP, then grows by the modifiers after it.
# Crit (:7474, applied at :7772 before the roll): the calc's x1.5 step loses up to 0.5 HP, x4/3 later and through the
# post-roll product P, so the shortfall is (2/3)P + (7/3)R, R the post-roll rounding (0.5 per step times the product
# after it). Spread x0.5 (:7406-7411, applied at :7769) rounds down in the game, so only 1.5R is left.
# shortcut: CRIT_SLACK_HP / SPREAD_SLACK_HP take STAB <= 2, type <= 4 and no other-chain multiplier on the attacker's
# side: P <= 6 with STAB x1.5 (R = 0.5 * 4 = 2) gives 8.67 HP for a crit and 3 HP for spread. Where one can apply
# (other_chain) the WIDE bounds take that chain <= x2 (the Metronome item's top): P = 12, R = 0.5 * 8 + 0.5 = 4.5 give
# 18.5 HP for a crit and 6.75 HP for spread, written as could_be_up_to (not as read). Stacked chain multipliers past x2
# (the Metronome item with Sniper) are outside even that; read the row's own modifiers to tighten it. A whole x2 the
# pipeline applies after the calc (Minimize, Dig / Dive / Fly, Tar Shot) doubles the bounds with the row.
# the numbers a whole x2 doubles: the bounds with the row, else upper_pct reads a stale half-size bound
DOUBLED_KEYS = ("minPct", "maxPct", "critMaxPct", "could_be_up_to", "crit_could_be_up_to")
CRIT_SLACK_HP = 9
SPREAD_SLACK_HP = 3
WIDE_CRIT_SLACK_HP = 19
WIDE_SPREAD_SLACK_HP = 7
# What can multiply past the envelope, from the hns source (src/battle_util.c), on the attacker's side:
# GetAttackerAbilitiesModifier :7558-7578 (case labels), GetCollisionCourseElectroDriftModifier :7551-7556 (the move
# effect), GetAttackerItemsModifier :7656-7680 (Metronome, Expert Belt, Life Orb: any held item takes the wide path),
# GetOtherModifiers :7714-7745 chains them; GetGlaiveRushModifier :7481-7486 is a pre-roll x2 (:7773) on a target in
# Glaive Rush. On the defender's side only GetDefenderAbilitiesModifier :7604-7609 raises (Fluffy, x2 against a
# non-contact Fire move); Multiscale, Filter, Punk Rock, Ice Scales (:7587-7628), Friend Guard (:7640-7654), resist
# berries (:7682-7701) and screens (:7527) are <= x1. tests/test_play_1_15.py parses these sets from the source.
OTHER_CHAIN_DEFENDER_ABILITIES = frozenset({"fluffy"})
OTHER_CHAIN_ABILITIES = frozenset({"neuroforce", "sniper", "tintedlens"})
OTHER_CHAIN_EFFECTS = frozenset({"EFFECT_COLLISION_COURSE"})


def other_chain(attacker, target, effect: str | None) -> bool:
    """Whether an other-modifier multiplier (or Glaive Rush's x2) can apply to this hit, so the narrow slack is no
    bound: the attacker holds an item or its item reads empty (unread), its ability is unread or in
    OTHER_CHAIN_ABILITIES, the target's is unread or in OTHER_CHAIN_DEFENDER_ABILITIES, the move's effect is in
    OTHER_CHAIN_EFFECTS, or the target is in Glaive Rush."""
    ab, tab = (_n(getattr(m, "ability", "") or "") for m in (attacker, target))
    return (getattr(attacker, "item", None) is not None or not ab or ab in OTHER_CHAIN_ABILITIES
            or not tab or tab in OTHER_CHAIN_DEFENDER_ABILITIES
            or effect in OTHER_CHAIN_EFFECTS or bool((getattr(target, "volatile", None) or {}).get("glaive_rush")))


def slack_pct(hp: float, max_hp: int) -> float:
    """`hp` of slack as a percent of the target's max HP."""
    return 100 * hp / max(1, max_hp)


def crit_pct(pct: float, k: float, max_hp: int, slack: float = CRIT_SLACK_HP) -> float:
    """The calc's crit maxPct at this ROM's crit multiplier (`k`: mechanics.crit_ratio) plus `slack` HP of the
    target's `max_hp`, rounded up: an upper bound on the game's crit (no other-chain multiplier: other_chain)."""
    return pct if k == 1 or not pct else math.ceil(round((pct * k + slack_pct(slack, max_hp)) * 10, 6)) / 10


def hits_to_ko(row: dict, target) -> str | None:
    """The calc's fallback KO text (calc.mjs) from the row's own minPct / maxPct and `target`'s current HP."""
    if not row["maxPct"]:
        return None
    fast, slow = (max(1, math.ceil((target.hp - 0.5) * 100 / (row[k] * target.max_hp))) if row[k] else None
                  for k in ("maxPct", "minPct"))

    def name(n):
        return "OHKO" if n == 1 else f"{n}HKO"
    return f"guaranteed {name(fast)}" if fast == slow else \
        f"possible {name(fast)}" + (f" (guaranteed {name(slow)})" if slow else "")


def crit_into(row: dict, pct: float, k: float, target, wide: bool, sure: bool | None = None) -> None:
    """Write the row's critMaxPct (crit_pct); where `wide` (other_chain) also `crit_could_be_up_to` at
    WIDE_CRIT_SLACK_HP, which _kills and grind.one_shot judge by. `sure`: this use surely crits (True: the row is
    already the calc's crit) or surely does not (False: `k` is then not applied); None: it may.
    shortcut: a sure crit at another multiplier keeps the calc's crit roll as minPct (a floor, x1.5 where the ROM has
    x2) and takes the bound as maxPct; give the calc the ROM's multiplier if the range is too wide to play by."""
    if sure is False:
        k = 1
    row["critMaxPct"] = crit_pct(pct, k, target.max_hp)
    if k != 1 and wide:
        row["crit_could_be_up_to"] = max(row.get("crit_could_be_up_to", 0),
                                         crit_pct(pct, k, target.max_hp, WIDE_CRIT_SLACK_HP))
    if sure and k != 1:
        row["maxPct"] = row["critMaxPct"]
        row["ko"] = hits_to_ko(row, target)


def row_adjust(row: dict, side: str, target, mv: dict, cm: dict, specs: dict, other: str, calc, cfield,
               fld: dict, errored: bool = False, crit_k: float = 1.0, wide: bool = False,
               sure: bool | None = None) -> None:
    """Condition effects the calc does not model, applied to one damage row. `errored`: the calc refused
    the move. `crit_k`, `wide`, `sure`: crit_into's scale, other_chain and whether it surely crits."""
    mtype, name = norm_move(mv)["type"], _n(mv["name"])
    if mtype == "Ground" and ("minPct" in row or errored):
        immune, gone = ground_changes(target, fld)
        tvol = target.volatile or {}
        if immune:
            why = "Magnet Rise" if tvol.get("magnet_rise") else "Telekinesis"
            row.pop("error", None)
            row.update(minPct=0.0, maxPct=0.0, ko=None, critMaxPct=0.0, immune=f"{why}: immune to Ground")
        elif gone and (errored or row["maxPct"] == 0):
            spec = dict(specs[other])
            ov = dict(spec.get("overrides") or {})
            ov["types"] = ["Normal" if t == "Flying" else t for t in ov.get("types", [])]
            spec["overrides"] = ov
            if _n(spec.get("ability", "")) == "levitate":
                spec.pop("ability")
            if _n(spec.get("item", "")) == "airballoon":
                spec.pop("item")
            try:
                res = calc.calc(specs[side], spec, cm, cfield)
                crit = calc.calc(specs[side], spec, {**cm, "isCrit": sure is not False}, cfield)
                row.pop("error", None)
                row.pop("no_effect", None)
                row.update(minPct=res["minPct"], maxPct=res["maxPct"], ko=ko_text(res.get("koChance")),
                           grounded=f"grounded by {', '.join(gone)}: Ground hits")
                crit_into(row, crit["maxPct"], crit_k, target, wide, sure)
                if res.get("hits"):
                    row["hit_count"] = res["hits"]
            except CalcError:
                pass
    if (target.volatile or {}).get("minimize") and name in MINIMIZE_MOVES and "minPct" in row:
        for k in DOUBLED_KEYS:
            if k in row:
                row[k] = round(row[k] * 2, 2)
        row["ko"] = None
        row["minimize"] = "Minimize: double damage, never misses"
    if (target.volatile or {}).get("tar_shot") and mtype == "Fire" and "minPct" in row:
        for k in DOUBLED_KEYS:
            if k in row:
                row[k] = round(row[k] * 2, 2)
        row["ko"] = None


def condition_notes(cond) -> list[str]:
    notes = [f"{label} is active; the damage calc does not model it" for n, label in NOT_IN_CALC.items()
             if n in cond.field]
    for s in ("you", "foe"):
        for n in SIDE_NOT_IN_CALC:
            if n in cond.side[s]:
                notes.append(f"{s} side {n.replace('_', ' ')} is active; the calc does not model it")
        if cond.has(s, "tar_shot"):
            notes.append(f"{s} Tar Shot: Fire moves hit it for double (the Fire rows count it)")
    return notes
