"""`extracted/species.json`: types, base stats, abilities, catch rate, family, evolutions."""
from __future__ import annotations

from pipeline.nuzlocke.families import families
from pipeline.rom.evo_methods import method_name
from pipeline.rom.tables import TYPE_NAMES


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
        out[str(i)] = {
            "name": s.name,
            "types": types,
            "base": {k: s.base[k] for k in ("hp", "atk", "def", "spa", "spd", "spe")},
            "abilities": abilities,
            "catch_rate": s.catch_rate,
            "family": fam[i],
            "evolutions": [{"method": e["method"], "method_name": method_name(e["method"]),
                            "param": e["param"], "target": e["target"],
                            "target_name": named[e["target"]].name if e["target"] in named else ""}
                           for e in evos[i]],
        }
    return out


def step_species(ctx) -> None:
    from pipeline.rom.extract.output import write_json

    data = decode_species(ctx)
    ctx.data["species"] = data
    write_json(ctx.rom_id, "species", data)
    ctx.report.table("species.json", {"species": len(data),
                                      "families": len({v["family"] for v in data.values()})})
    ctx.report.check("species.json non-empty", bool(data))
