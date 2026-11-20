"""Condition effects inside `battle_preview` (split out of preview.py to keep it under ~600 lines).

  calc_field    the calc's Field with Gravity / Magic Room / Wonder Room and per-battler flags (no hazards)
  row_adjust    effects the calc cannot model: Ground immunity changes (Magnet Rise, Telekinesis, Smack Down,
                Gravity, Ingrain), Minimize and Tar Shot doubling
  ability_specs / gendered  the calc's told-only ability facts and an unread gender, risk-averse
  bench_options hazard damage for each party Pokemon that could switch in
  condition_notes  active conditions the calc does not model at all (they go to the preview `notes`)
"""

from __future__ import annotations

from types import SimpleNamespace

from pipeline.battle.condition_rules import ground_changes, hazard_entry
from pipeline.battle.mechanics import MINIMIZE_MOVES, _n, norm_move
from pipeline.battle.state import decode_status
from pipeline.calc.service import CalcError
from pipeline.rom.tables import TYPE_NAMES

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
        return TYPE_NAMES.get(tables.move(mid).type) if mid else None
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
        on = False
        if ab == "flashfire":      # a Fire move hit it since it came in
            fire = [sure for mv, sure in (b or {}).get("hit_by", []) if _move_type(tables, mv) == "Fire"]
            on = any(fire) or (foe and (bool(fire) or not known))
        elif ab == "stakeout":     # x2 vs a target on its switch-in turn: before the turn never sure, so a foe's only
            on = foe and (tb is None or tb["since"] is None or tb["since"] >= turn - 1)
        elif ab == "slowstart":    # halves Attack for 5 turns from its switch-in: a foe's only when sure, ours unless
            fresh = known and turn - b["since"] < 5
            on = fresh if foe else (fresh or not known)
        elif ab in ("plus", "minus"):
            on = _n(getattr(allies.get(side), "ability", "") or "") in ("plus", "minus")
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
        # (switch-in hazard damage is bench_options' job)
        for key, who in (("attackerSide", attacker_side), ("defenderSide", other)):
            vol = (mons[who].volatile or {}) if mons else {}
            for n, k in _SIDE_VOLATILES.items():
                if vol.get(n) or cond.has(who, n):
                    out[key][k] = True
    return out


def row_adjust(row: dict, side: str, target, mv: dict, cm: dict, specs: dict, other: str, calc, cfield,
               fld: dict, errored: bool = False) -> None:
    """Condition effects the calc does not model, applied to one damage row. `errored`: the calc refused
    the move."""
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
                crit = calc.calc(specs[side], spec, {**cm, "isCrit": True}, cfield)
                row.pop("error", None)
                row.pop("no_effect", None)
                row.update(minPct=res["minPct"], maxPct=res["maxPct"], ko=ko_text(res.get("koChance")),
                           critMaxPct=crit["maxPct"], grounded=f"grounded by {', '.join(gone)}: Ground hits")
                if res.get("hits"):
                    row["hit_count"] = res["hits"]
            except CalcError:
                pass
    if (target.volatile or {}).get("minimize") and name in MINIMIZE_MOVES and "minPct" in row:
        for k in ("minPct", "maxPct", "critMaxPct"):
            if k in row:
                row[k] = round(row[k] * 2, 2)
        row["ko"] = None
        row["minimize"] = "Minimize: double damage, never misses"
    if (target.volatile or {}).get("tar_shot") and mtype == "Fire" and "minPct" in row:
        for k in ("minPct", "maxPct", "critMaxPct"):
            if k in row:
                row[k] = round(row[k] * 2, 2)
        row["ko"] = None


def bench_options(bench, tables, hazards: dict, chart: dict, fld: dict) -> list[dict]:
    """[(slot, Mon)] -> what each would take on switching in under `hazards` (your side's)."""
    out = []
    for slot, m in bench:
        try:
            sp = tables.species(m.species)
            ab_id = sp.abilities[m.ability_slot] if m.ability_slot < len(sp.abilities) else 0
            view = SimpleNamespace(
                types=[TYPE_NAMES[t] for t in dict.fromkeys(sp.types) if t in TYPE_NAMES and t != 10],
                hp=m.hp, max_hp=m.max_hp, item=tables.item(m.held_item).name if m.held_item else None,
                ability=tables.ability(ab_id).name if ab_id else "", status=decode_status(getattr(m, "status", 0) or 0))
            r = hazard_entry(view, hazards, chart, terrain=fld.get("terrain"), gravity=bool(fld.get("gravity")))
            out.append({"slot": slot, "name": m.nickname or sp.name, "hp": f"{m.hp}/{m.max_hp}",
                        "status_now": view.status["name"],
                        "entry_damage": r["damage"], "entry_pct": r["pct"], "status": r["status"],
                        "speed": r["speed"], "lines": r["lines"]})
        except Exception as e:  # noqa: BLE001 - one odd party Pokemon must not hide the rest
            out.append({"slot": slot, "error": f"{type(e).__name__}: {e}"})
    return out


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
