"""`extracted/species.json`: types, base stats, abilities, catch rate, family, evolutions."""
from __future__ import annotations

from pipeline.nuzlocke.families import families
from pipeline.rom.evo_methods import method_name
from pipeline.rom.extract.output import AnchorCheckFailed
from pipeline.rom.tables import TYPE_NAMES

# SpeciesInfo.growthRate (u8) in expansion 1.9.3, enum order of include/constants/pokemon.h
# GROWTH_MEDIUM_FAST 0, ERRATIC 1, FLUCTUATING 2, MEDIUM_SLOW 3, FAST 4, SLOW 5.
GROWTH_RATES = ("medium_fast", "erratic", "fluctuating", "medium_slow", "fast", "slow")
GROWTH_OFF = 0x15
EXP_YIELD_OFF = 0x0A      # SpeciesInfo.expYield (u16) in expansion 1.9.3 (the base experience the species gives)
# Anchors that fix EXP_YIELD_OFF on Seaglass: well-known base experience values (every one reads back at +0x0A).
EXP_YIELD_ANCHORS = {"Bulbasaur": 64, "Magikarp": 40, "Pikachu": 112, "Chansey": 395, "Gengar": 250, "Ralts": 40}
# Anchors that fix GROWTH_OFF on Seaglass (known growth rates; every one reads back at +0x15 and no
# other offset in 0x08..0x2B agrees on all of them). Checked on every extraction.
GROWTH_ANCHORS = {"Bulbasaur": "medium_slow", "Magikarp": "slow", "Pikachu": "medium_fast",
                  "Lotad": "medium_slow", "Wurmple": "medium_fast", "Clefairy": "fast",
                  "Chansey": "fast", "Ralts": "slow", "Goldeen": "medium_fast", "Gengar": "medium_slow"}


def growth_rate(ctx, species_id: int) -> str:
    addr, _ = ctx.tables._check("species", species_id)
    v = ctx.tables.rom.u8(addr + GROWTH_OFF)
    return GROWTH_RATES[v] if v < len(GROWTH_RATES) else f"unknown_{v}"


def exp_yield(ctx, species_id: int) -> int:
    addr, _ = ctx.tables._check("species", species_id)
    return ctx.tables.rom.u16(addr + EXP_YIELD_OFF)


def decode_species(ctx) -> dict:
    t = ctx.tables
    count = int(ctx.profile.rom_tables["species"].get("count", 0))
    named = {i: t.species(i) for i in range(1, count)}
    named = {i: s for i, s in named.items() if s.name}
    evos = {i: t.evolutions(i) for i in named}
    fam = families(evos, names={i: s.name for i, s in named.items()})
    out: dict = {}
    for i, s in named.items():
        types = [TYPE_NAMES.get(x, f"type{x}") for x in dict.fromkeys(s.types)]
        abilities = [t.ability(a).name for a in dict.fromkeys(s.abilities) if a]
        # abilities[2] is the hidden slot (+0x1C): a trainer mon with no set ability never has it.
        # null when it is empty or repeats slot 0/1, so readers may drop `hidden_ability` from `abilities`.
        hid = s.abilities[2] if len(s.abilities) > 2 and s.abilities[2] not in s.abilities[:2] else 0
        out[str(i)] = {
            "name": s.name,
            "types": types,
            "base": {k: s.base[k] for k in ("hp", "atk", "def", "spa", "spd", "spe")},
            "abilities": abilities,
            "hidden_ability": t.ability(hid).name or None if hid else None,
            "catch_rate": s.catch_rate,
            "growth_rate": growth_rate(ctx, i),
            "exp_yield": exp_yield(ctx, i),
            "family": fam[i],
            "evolutions": [{"method": e["method"], "method_name": method_name(e["method"]),
                            "param": e["param"], "target": e["target"],
                            "target_name": named[e["target"]].name if e["target"] in named else ""}
                           for e in evos[i]],
        }
    return out


# SpeciesInfo fields read at expansion 1.9.3 offsets with no anchor check here (pipeline/rom/tables.py `species`)
UNANCHORED = "types @+6/+7, catch rate @+8, gender @+0x12, abilities @+0x18/+0x1A/+0x1C"


def step_species(ctx) -> None:
    from pipeline.rom.extract.output import write_json

    data = decode_species(ctx)
    ctx.report.check("species.json non-empty", bool(data))
    by_name = {}
    for v in data.values():
        by_name.setdefault(v["name"], v["growth_rate"])
    bad_growth = {n: (by_name.get(n), g) for n, g in GROWTH_ANCHORS.items() if by_name.get(n) != g}
    ctx.report.check(f"growth_rate @+{GROWTH_OFF:#x} matches {len(GROWTH_ANCHORS)} known species", not bad_growth,
                     f"{bad_growth}" if bad_growth else "")
    by_exp = {}
    for v in data.values():
        by_exp.setdefault(v["name"], v["exp_yield"])
    bad = {n: (by_exp.get(n), e) for n, e in EXP_YIELD_ANCHORS.items() if by_exp.get(n) != e}
    ctx.report.check(f"exp_yield @+{EXP_YIELD_OFF:#x} matches {len(EXP_YIELD_ANCHORS)} known species", not bad,
                     f"{bad}" if bad else "")
    ctx.report.table("species.json", {"species": len(data), "families": len({v["family"] for v in data.values()}),
                                      "evidence": [f"growth_rate @+{GROWTH_OFF:#x}, exp_yield @+{EXP_YIELD_OFF:#x}: "
                                                   "checked against the anchor species above",
                                                   f"priors (1.9.3 layout, not anchored): {UNANCHORED}"]})
    if not data or bad_growth or bad:
        msg = ("species.json NOT written: an anchor check failed, so the offsets are wrong for this ROM "
               "(the previous species.json, if any, is kept)")
        ctx.report.note(msg)
        raise AnchorCheckFailed(msg)
    ctx.data["species"] = data
    write_json(ctx.rom_id, "species", data)
