"""Condition effects inside `battle_preview` (split out of preview.py to keep it under ~600 lines).

  calc_field    the calc's Field with Gravity / Magic Room / Wonder Room and per-battler flags (no hazards)
  row_adjust    effects the calc cannot model: Ground immunity changes (Magnet Rise, Telekinesis, Smack Down,
                Gravity, Ingrain) and Minimize doubling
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


def calc_field(f: dict | None, attacker_side: str, cond=None, mons: dict | None = None) -> dict:
    """The calc's Field: weather, terrain, per-side screens, plus (from `cond`) Gravity, Magic/Wonder Room,
    the per-battler flags the calc knows (charge, foresight, power trick, salt cure,
    nightmare, leech seed). Ion Deluge and the sports have no calc option (see `condition_notes`)."""
    f = f or {}
    side = f.get("side") or {}
    other = "foe" if attacker_side == "you" else "you"
    out = {"weather": f.get("weather"), "terrain": f.get("terrain"),
           "attackerSide": dict(side.get(attacker_side) or {}),
           "defenderSide": dict(side.get(other) or {})}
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
            notes.append(f"{s} Tar Shot: Fire moves hit it for double (not in the calc)")
    return notes
