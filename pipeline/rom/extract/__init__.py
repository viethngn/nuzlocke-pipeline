"""`nuz extract`: decode game data from the ROM into roms/<id>/extracted/.

Each step registers in STEPS with the steps whose output it reads; `--only X` runs X's
dependencies first and every step downstream of X after it. Undecodable things go to `Report.undecoded`, never guessed.
"""
from __future__ import annotations

import sys
from dataclasses import dataclass, field
from typing import Callable

from pipeline.paths import rom_dir
from pipeline.rom.extract.output import AnchorCheckFailed, Report  # noqa: F401 - AnchorCheckFailed re-exported
from pipeline.rom.profile import Profile, load_profile, save_profile
from pipeline.rom.tables import RomTables, from_layout
from pipeline.world.rom_image import RomImage

# world_graph before story: it writes profile.mechanics.field_moves, whose badges story reads (field_move_badges)
ORDER = ["maps", "trainers", "encounters", "scripts", "learnsets", "species", "world_graph", "story"]


@dataclass
class ExtractCtx:
    rom_id: str
    rom: RomImage
    profile: Profile
    tables: RomTables
    report: Report
    data: dict = field(default_factory=dict)


@dataclass
class Step:
    fn: Callable[[ExtractCtx], None]
    deps: list[str] = field(default_factory=list)     # steps whose output this step reads (plan() walks both ways)
    writes: list[str] = field(default_factory=list)   # extracted/*.json files besides <step name>.json


def _step_maps(ctx: ExtractCtx) -> None:
    from pipeline.rom.extract.maps import list_maps
    from pipeline.rom.extract.output import write_json

    maps = list_maps(ctx.rom, ctx.profile)
    ctx.data["maps"] = maps
    write_json(ctx.rom_id, "maps", [{"group": m.group, "num": m.num, "mapsec": m.mapsec,
                                     "mapsec_name": m.mapsec_name} for m in maps])
    names = {m.mapsec_name for m in maps}
    ctx.report.table("maps", {"count": len(maps),
                              "evidence": ["map headers read through gMapGroups; mapsec name "
                                           "from gRegionMapEntries"]})
    from pipeline.rom.profile import load_anchors
    from pipeline.rom.tables import _display
    a = load_anchors(ctx.rom_id)
    for anchor in ((a.get("region_map_names") or {}).get("names", ["Littleroot Town"])[0],
                   (a.get("wild") or {}).get("map", "Route 101")):
        ctx.report.check(f"map anchor {_display(anchor)}", _display(anchor) in names)
    n_names = int(ctx.profile.rom_tables["region_map_names"]["count"])
    for m in maps:
        if m.mapsec >= n_names:
            ctx.report.undecoded("mapsec", m.header_addr + 0x14,
                                 f"map {m.group}.{m.num} has mapsec {m.mapsec}, past the {n_names}-entry region-map table")


def _step_trainers(ctx: ExtractCtx) -> None:
    from pipeline.rom.extract.trainers import run_trainers_step
    run_trainers_step(ctx)


STEPS: dict[str, Step] = {"maps": Step(_step_maps, deps=[])}
STEPS["trainers"] = Step(_step_trainers, deps=["maps"])
from pipeline.rom.extract.encounters import step_encounters  # noqa: E402
STEPS["encounters"] = Step(step_encounters, deps=["maps"])
from pipeline.rom.extract.scan import step_scripts  # noqa: E402
STEPS["scripts"] = Step(step_scripts, deps=["maps", "trainers"], writes=["script_events", "trainers"])
from pipeline.rom.extract.story import step_story  # noqa: E402
STEPS["story"] = Step(step_story, deps=["maps", "trainers", "encounters", "scripts", "world_graph"],
                      writes=["areas", "bosses"])

from pipeline.rom.extract.learnsets import step_learnsets  # noqa: E402
STEPS["learnsets"] = Step(step_learnsets, deps=[])
from pipeline.rom.extract.species import step_species  # noqa: E402
STEPS["species"] = Step(step_species, deps=[])
from pipeline.rom.extract.items import step_items  # noqa: E402
STEPS["items"] = Step(step_items, deps=["scripts", "story"])
from pipeline.rom.extract.battle_facts import step_battle_facts  # noqa: E402
STEPS["battle_facts"] = Step(step_battle_facts, deps=[])

# Finders for tables the steps need: profile key -> (finder, required)
# tables whose readers have a planned fallback (World.tile_attrs None: the hand list, tiles_basis "hand list")
OPTIONAL_TABLES = {"tile_attributes"}
# looked for, and nothing is lost when a ROM has none: its scripts do not use it
UNUSED_OK = {"speakername_native", "stat_boost_native", "wild_moves_native"}
# expansion natives vanilla pokeemerald has no counterpart of: it gives Pokemon with its own `givemon` command and its
# item balls call `finditem` with the item inline (pret asm/macros/event.inc), so these are not looked for there
EXPANSION_ONLY_TABLES = {"createmon_native", "object_item_native", "speakername_native", "stat_boost_native", "wild_moves_native"}


def _finders() -> dict[str, Callable]:
    from pipeline.rom.extract.maps import find_map_groups, find_region_map_names
    from pipeline.rom.extract.trainers import find_trainer_class_names, find_trainers
    from pipeline.rom.extract.scan import (find_createmon_native, find_object_item_native, find_speakername_native,
                                           find_stat_boost_native, find_static_mon_special, find_std,
                                           find_wild_moves_native)
    from pipeline.rom.extract.tiles import find_tile_attributes
    return {"map_groups": find_map_groups, "region_map_names": find_region_map_names,
            "trainers": find_trainers, "trainer_class_names": find_trainer_class_names,
            "std_scripts": find_std, "createmon_native": find_createmon_native,
            "object_item_native": find_object_item_native, "speakername_native": find_speakername_native,
            "stat_boost_native": find_stat_boost_native, "wild_moves_native": find_wild_moves_native,
            "static_mon_special": find_static_mon_special, "tile_attributes": find_tile_attributes}


def _vanilla_finders(profile) -> dict[str, Callable]:
    """The pokeemerald trainer finders (pret symbols, value-checked) in place of the expansion ones."""
    from functools import partial

    from pipeline.rom.extract.scan import find_std
    from pipeline.rom.extract.trainers import find_trainer_class_names_vanilla, find_trainers_vanilla
    from pipeline.rom.layout import load_layout
    layout = load_layout(profile)
    return {"trainers": partial(find_trainers_vanilla, layout=layout),
            "trainer_class_names": partial(find_trainer_class_names_vanilla, layout=layout),
            "std_scripts": partial(find_std, profile=profile)}


def _layout_finders(profile) -> dict[str, Callable]:
    """1.15.2 on: trainer and class tables by the layout's struct shapes, anchored on anchors.json's trainer (and its
    class name); region-map names on anchors.json's two first names when given; std scripts by the engine's shape."""
    from functools import partial

    from pipeline.rom.extract.maps import find_region_map_names
    from pipeline.rom.extract.trainers import find_trainer_class_names_layout, find_trainers_layout
    from pipeline.rom.extract.scan import find_std
    from pipeline.rom.layout import load_layout
    from pipeline.rom.profile import load_anchors
    layout, anchors = load_layout(profile), load_anchors(profile.rom_id)
    out = {"std_scripts": partial(find_std, profile=profile)}
    if "trainer" not in anchors:
        why = {"not_found": f"needs a trainer anchor in roms/{profile.rom_id}/anchors.json"}
        out |= {"trainers": lambda rom: why, "trainer_class_names": lambda rom, trainers=None: why}
    else:
        out |= {"trainers": partial(find_trainers_layout, layout=layout, anchor=anchors["trainer"]),
                "trainer_class_names": partial(find_trainer_class_names_layout, layout=layout,
                                               anchor=anchors["trainer"])}
    if "region_map_names" in anchors:
        rn = anchors["region_map_names"]
        out["region_map_names"] = partial(find_region_map_names, names=rn["names"], index=rn.get("index"))
    return out


def step_writing(output: str) -> str | None:
    """The step that writes extracted/<output>.json (for `--only`)."""
    return output if output in STEPS else next((n for n, s in STEPS.items() if output in s.writes), None)


def _outputs(name: str) -> set[str]:
    return {name, *STEPS[name].writes}


def plan(only: list[str] | None) -> list[str]:
    """Steps to run, in ORDER: the ones asked for and every step reading their output (its file would go
    stale), then the inputs of those, and every step sharing a file with one that runs (trainers.json gets
    its maps from scripts, areas.json its reach fields from reach: a lone rewrite would drop them)."""
    known = [n for n in ORDER if n in STEPS] + [n for n in STEPS if n not in ORDER]
    if not only:
        return known
    wanted = set(only)
    grew = True
    while grew:  # downstream: a re-run step's readers re-run too
        more = {n for n, s in STEPS.items() if wanted & set(s.deps)} - wanted
        wanted |= more
        grew = bool(more)
    grew = True
    while grew:  # inputs and co-writers only re-make what they made before (same ROM), so not their readers
        more = {d for n in wanted for d in STEPS[n].deps}
        more |= {m for n in wanted for m in STEPS if _outputs(m) & _outputs(n)}
        more -= wanted
        wanted |= more
        grew = bool(more)
    return [n for n in known if n in wanted]


def run_extract(rom_id: str, only: list[str] | None) -> int:
    profile = load_profile(rom_id)
    if profile.layout not in ("expansion", "vanilla"):
        print("extraction supports the expansion layout only (M6 adds others)", file=sys.stderr)
        return 2
    bad = [n for n in (only or []) if n not in STEPS]
    if bad:
        print(f"unknown step(s) {bad}; choose from {', '.join(STEPS)}", file=sys.stderr)
        return 2
    roms = sorted((rom_dir(rom_id) / "rom").glob("*.gba"))
    if not roms:
        print(f"no .gba in {rom_dir(rom_id) / 'rom'}", file=sys.stderr)
        return 2
    rom = RomImage(roms[0])
    report = Report()
    missing = []
    finders = _finders() | (_vanilla_finders(profile) if profile.layout == "vanilla" else {}) \
        | (_layout_finders(profile) if from_layout(profile) else {})
    if profile.layout == "vanilla":
        finders = {k: f for k, f in finders.items() if k not in EXPANSION_ONLY_TABLES}
    for name, finder in finders.items():
        if name not in profile.rom_tables:
            found = finder(rom, trainers=profile.rom_tables.get("trainers")) \
                if name == "trainer_class_names" else finder(rom)
            if found is None or "not_found" in found:     # a finder may say why (how many candidates, where)
                if name in UNUSED_OK:
                    continue
                why = found["not_found"] if found else "not found in ROM"
                if name in OPTIONAL_TABLES:     # its readers fall back (and say so): the steps still run
                    report.check(f"table {name} found", False, f"{why}; its readers use their fallback")
                else:
                    missing.append((name, why))
                continue
            found = dict(found)
            found["addr"] = f"0x{found['addr']:08X}"
            profile.rom_tables[name] = found
    save_profile(profile)
    for name, t in profile.rom_tables.items():
        if name in ("map_groups", "region_map_names", "trainers", "trainer_class_names",
                    "std_scripts", "createmon_native", "object_item_native", "speakername_native",
                    "stat_boost_native", "wild_moves_native", "static_mon_special", "tile_attributes"):
            report.table(name, {k: v for k, v in t.items() if k != "groups"}
                         | ({"groups": len(t["groups"]),
                             "maps": sum(t["groups"])} if "groups" in t else {}))
    for name in ("species", "items"):
        t = profile.rom_tables.get(name)
        if t and "named" in t:
            report.table(name, {"table size": t["count"], "named": t["named"]})
    for n, why in missing:
        report.check(f"table {n} found", False, why)
    # expansion: a missing table stops here. vanilla and 1.15.2 on: the steps still run (species/items/learnsets need
    # none of them), but a missing required table leaves scripts/items/gifts incomplete, so the exit status is non-zero
    if missing and profile.layout != "vanilla" and not from_layout(profile):
        report.write(rom_id)
        print(f"NOT FOUND: {', '.join(n for n, _w in missing)}", file=sys.stderr)
        return 1
    if missing:
        print(f"NOT FOUND: {', '.join(n for n, _w in missing)}", file=sys.stderr)
    ctx = ExtractCtx(rom_id, rom, profile, RomTables(rom, profile), report)
    failed = False
    for name in plan(only):
        try:
            STEPS[name].fn(ctx)
        except Exception as e:  # a broken step must not hide the others' results
            failed = True
            report.check(f"step {name} ran", False, f"{type(e).__name__}: {e}")
            print(f"step {name} failed: {e}", file=sys.stderr)
    path = report.write(rom_id)
    print(f"wrote {path}")
    return 1 if failed or missing else 0
from pipeline.rom.extract.world_graph import step_world_graph  # noqa: E402
STEPS["world_graph"] = Step(step_world_graph, deps=["maps"])
from pipeline.rom.extract.places import step_places  # noqa: E402
STEPS["places"] = Step(step_places, deps=["maps", "scripts"])
from pipeline.rom.extract.reach import step_reach  # noqa: E402
STEPS["reach"] = Step(step_reach, deps=["world_graph", "story", "items"], writes=["areas"])
from pipeline.rom.extract.flags import step_flag_setters  # noqa: E402
STEPS["flag_setters"] = Step(step_flag_setters, deps=["maps", "scripts"])
from pipeline.rom.extract.fly import step_fly  # noqa: E402
STEPS["fly"] = Step(step_fly, deps=["maps", "flag_setters"])
from pipeline.rom.extract.triggers import step_triggers  # noqa: E402
STEPS["triggers"] = Step(step_triggers, deps=["maps", "scripts"])
from pipeline.rom.extract.vars import step_vars  # noqa: E402
STEPS["vars"] = Step(step_vars, deps=[])
from pipeline.rom.extract.battle_text import step_battle_text  # noqa: E402
STEPS["battle_text"] = Step(step_battle_text, deps=[])
from pipeline.rom.extract.gates import step_rotating_gates  # noqa: E402
STEPS["rotating_gates"] = Step(step_rotating_gates, deps=["maps"])
from pipeline.rom.extract.battle_script import step_battle_script  # noqa: E402
STEPS["battle_script"] = Step(step_battle_script, deps=[])
from pipeline.rom.extract.trades import step_trades  # noqa: E402
STEPS["trades"] = Step(step_trades, deps=[])
