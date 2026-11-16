"""Discovery orchestration: run_discovery and discover()."""

from __future__ import annotations

from pathlib import Path

from pipeline.emu.client import EmuClient
from pipeline.battle.condition_discovery import step_conditions
from pipeline.rom.discover.battle import step_bag, step_battle_ram, step_trainer
from pipeline.rom.discover.core import ALL_STEPS, Ask, Found, merge_profile, render_report
from pipeline.rom.discover.dialogue import step_dialogue
from pipeline.rom.discover.learn_move import step_learn_move
from pipeline.rom.discover.m1 import (
    step_battle, step_location, step_party, step_position, step_saveblock1, step_saveblock2,
)
from pipeline.rom.discover.map import step_map, step_objects
from pipeline.rom.identify import identify
from pipeline.rom.profile import Profile, make_fingerprint, save_profile
from pipeline.paths import rom_dir
from pipeline.world.rom_image import RomImage

def run_discovery(c: EmuClient, ask: Ask, layout: str, out: Found | None = None,
                  rom_path: Path | None = None, only: set[str] | None = None,
                  pos: tuple[int, int] | None = None, tables=None,
                  queue_files: list[Path] | None = None) -> Found:
    """Run the discovery steps; ``only`` restricts to those names (default: all).

    map/objects need ``rom_path``. In a full run they follow the M1 steps and use the
    position recorded in ``out`` unless ``pos`` is given; with ``only`` the warp check is
    skipped so they never prompt.
    """
    out = out or Found()
    want = set(ALL_STEPS) if only is None else set(only)
    xs: list[int] = []
    ys: list[int] = []
    if "position" in want:
        xs, ys = step_position(c, ask)
    if "saveblock" in want and xs and ys:
        step_saveblock1(c, xs, ys, out)
    have_sb1 = "gSaveBlock1Ptr" in out.symbols
    if "location" in want and have_sb1:
        step_location(c, ask, out)
    if "saveblock2" in want and have_sb1:
        step_saveblock2(c, ask, out)
    party = None
    if "party" in want:
        party = step_party(c, ask, layout, out)
    elif "gPlayerParty" in out.symbols:
        party = out.symbols["gPlayerParty"].addr
    if "battle" in want:
        step_battle(c, ask, layout, party, out)
    if ("map" in want or "objects" in want) and rom_path is not None:
        rom = RomImage(rom_path)
        full = only is None
        if "map" in want:
            step_map(c, rom, out, ask if full else None)
        if "objects" in want and (pos is not None or (have_sb1 and "sb1.pos" in out.symbols)):
            step_objects(c, out, pos)
    if "dialogue" in want:
        step_dialogue(c, ask, out)
    # battle RAM steps run only with --only (never in ALL_STEPS); each needs the profile's ROM tables
    if want & {"battle_ram", "bag"} and tables is None:
        out.pending["battle_ram"] = "needs rom_tables in the profile (run `nuz tables`) and a ROM"
    elif "battle_ram" in want:
        step_battle_ram(c, ask, layout, tables, out)
    if "bag" in want and tables is not None:
        step_bag(c, ask, tables, out)
    if "trainer" in want:
        step_trainer(c, ask, out)
    if "learn_move" in want and only is not None:
        step_learn_move(c, ask, out)
    if "conditions" in want and only is not None:
        step_conditions(c, ask, out, queue_files)
    return out


def discover(rom_id: str, layout: str = "expansion", ask: Ask = input,
             client: EmuClient | None = None, rom_path: Path | None = None,
             only: set[str] | None = None, out: Found | None = None) -> Profile:
    from pipeline.launch.launch import find_rom
    from pipeline.rom.profile import ProfileError, load_profile
    from pipeline.state.reader import read_state

    rom_path = rom_path or find_rom(rom_id)
    info = identify(rom_path)
    c = client or EmuClient()
    c.ping()
    try:
        existing = load_profile(rom_id)
    except ProfileError:
        existing = None
    out = out if out is not None else Found()
    pos = None
    if only is not None:
        if existing is None:
            raise ProfileError(f"--only needs an existing profile for {rom_id}")
        out.symbols = dict(existing.symbols)
        out.mode_signatures = dict(existing.mode_signatures)
        out.layouts = dict(existing.layouts)
        out.battle_signatures = dict(existing.battle_signatures)
        if "objects" in only and "position" not in only:
            st = read_state(c, existing)
            pos = (st.x, st.y)
    tables = None
    if only and only & {"battle_ram", "bag"}:
        from pipeline.rom.tables import RomTables
        tables = RomTables(RomImage(rom_path), existing)
    queue_files = sorted(rom_dir(rom_id).glob("runs/*/discovery_queue.jsonl"))
    found = run_discovery(c, ask, layout, out, rom_path=rom_path, only=only, pos=pos,
                          tables=tables, queue_files=queue_files)
    new = Profile(
        rom_id=rom_id, sha1=info.sha1, base="pokeemerald-expansion", layout=layout,
        symbols=found.symbols, mode_signatures=found.mode_signatures,
        layouts=found.layouts, battle_signatures=found.battle_signatures,
        fingerprint=make_fingerprint(rom_path), verified=False,
    )
    keep = only is not None and only <= {"map", "objects"}
    merged = merge_profile(existing, new, keep_verified=keep)
    save_profile(merged)
    (rom_dir(rom_id) / "profile_report.md").write_text(render_report(merged))
    return merged
