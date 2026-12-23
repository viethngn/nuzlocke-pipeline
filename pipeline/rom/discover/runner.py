"""Discovery orchestration: run_discovery and discover()."""

from __future__ import annotations

import copy
import json
import types
from pathlib import Path

from pipeline.emu.client import EmuClient
from pipeline.battle.condition_discovery import step_conditions
from pipeline.rom.discover.bag import step_bag_pockets
from pipeline.rom.discover.battle_flag import step_battle_flag
from pipeline.rom.discover.battle_turn import step_battle_turn
from pipeline.rom.discover.storage import step_storage
from pipeline.rom.discover.battle import step_bag, step_battle_ram, step_trainer
from pipeline.rom.discover.core import ALL_STEPS, PRESSING_STEPS, Ask, Found, merge_profile, render_report
from pipeline.rom.discover.dialogue import step_dialogue
from pipeline.rom.discover.doubles import step_battle_doubles
from pipeline.rom.discover.egg_hatch import step_egg_hatch
from pipeline.rom.discover.field_menus import step_field_menus
from pipeline.rom.discover.flags import step_flags
from pipeline.rom.discover.hm_unlearned import step_hm_unlearned
from pipeline.rom.discover.learn_move import step_learn_move
from pipeline.rom.discover.load_map import step_load_map
from pipeline.rom.discover.mart import step_mart
from pipeline.rom.discover.naming_screen import step_naming_screen
from pipeline.rom.discover.pc_storage import step_pc_storage
from pipeline.rom.discover.run_state import step_run_state
from pipeline.rom.discover.text_wait import step_battle_text_wait
from pipeline.rom.discover.pokenav import step_pokenav
from pipeline.rom.discover.title import step_title
from pipeline.rom.discover.m1 import (
    save_block1_priors, step_battle, step_location, step_party, step_position, step_saveblock1, step_saveblock2,
)
from pipeline.rom.discover.map import step_map, step_objects
from pipeline.rom.discover.progress import Progress
from pipeline.rom.identify import identify
from pipeline.rom.profile import Profile, make_fingerprint, save_profile
from pipeline.paths import rom_dir
from pipeline.world.rom_image import RomImage

CLOCK_PENDING = ("not built yet (D-538): no step finds the game clock (gLocalTime); time_now and the Dusk Ball's night "
                 "stay unread")


def run_discovery(c: EmuClient, ask: Ask, layout: str, out: Found | None = None,
                  rom_path: Path | None = None, only: set[str] | None = None,
                  pos: tuple[int, int] | None = None, tables=None,
                  queue_files: list[Path] | None = None,
                  progress: Progress | None = None,
                  flag_signature: dict | None = None, items: dict | None = None,
                  places: list | None = None, profile: Profile | None = None,
                  item_flags: dict[int, dict] | None = None) -> Found:
    """Run the discovery steps; ``only`` restricts to those names (default: all).

    map/objects need ``rom_path``. In a full run they follow the M1 steps and use the
    position recorded in ``out`` unless ``pos`` is given; with ``only`` the warp check is
    skipped so they never prompt.
    """
    out = out or Found()
    want = set(ALL_STEPS) if only is None else set(only)
    st: dict = {"xs": [], "ys": [], "party": None}
    full = only is None
    no_tables = "needs rom_tables in the profile (run `nuz tables`) and a ROM"

    def skip(name: str, why: str):
        out.skipped[name] = why
        return ("skipped", why)

    def have_sb1() -> bool:
        return "gSaveBlock1Ptr" in out.symbols

    def s_position():
        st["xs"], st["ys"] = step_position(c, ask)

    def s_saveblock():
        if not (st["xs"] and st["ys"]):
            return False
        step_saveblock1(c, st["xs"], st["ys"], out, save_block1_priors(profile).get("pos"))

    def s_location():
        if not have_sb1():
            return False
        step_location(c, ask, out, save_block1_priors(profile).get("location"))

    def s_saveblock2():
        if not have_sb1():
            return False
        return step_saveblock2(c, ask, out) is not None

    def s_party():
        st["party"] = step_party(c, ask, layout, out, RomImage(rom_path) if rom_path is not None else None)
        return st["party"] is not None

    def s_battle():
        party = st["party"]
        if "party" not in want and "gPlayerParty" in out.symbols:
            party = out.symbols["gPlayerParty"].addr
        old = profile.symbols.get("gMain") if profile is not None else None
        step_battle(c, ask, layout, party, out, RomImage(rom_path) if rom_path is not None else None,
                    old.addr if old else None)
        return not out.pending.keys() & {"gMain", "gEnemyParty"}

    def s_map():
        if rom_path is None:
            return False
        return step_map(c, RomImage(rom_path), out, ask if full else None)

    def s_objects():
        if rom_path is None or not (pos is not None or (have_sb1() and "sb1.pos" in out.symbols)):
            return False
        return step_objects(c, out, pos)

    def s_dialogue():
        return step_dialogue(c, ask, out)

    # battle RAM steps run only with --only (never in ALL_STEPS); each needs the profile's ROM tables
    def s_battle_ram():
        if tables is None:
            out.pending["battle_ram"] = no_tables
            return False
        return step_battle_ram(c, ask, layout, tables, out)

    def s_battle_bag():
        if tables is None:
            out.pending["battle_ram"] = no_tables
            return False
        return step_bag(c, ask, tables, out)

    def s_battle_doubles():   # test run or no run, trainer double battle: A on FIGHT / POKéMON / a move only, never confirms
        if tables is None:
            out.pending["battle_doubles"] = no_tables
            return False
        return step_battle_doubles(c, ask, out, tables)

    def s_bag():            # pure RAM reads: never presses a button, never asks
        return step_bag_pockets(c, out, items, profile)

    def s_storage():        # pure RAM reads: never presses a button, never asks
        return step_storage(c, out, layout)

    def s_field_menus():    # self-driving: START/B/Up/Down and A on text-matched entries only
        return step_field_menus(c, out, RomImage(rom_path) if rom_path is not None else None, profile)

    def s_pc_storage():     # self-driving at a Center PC: A on text-verified entries only, otherwise B
        if only is None:
            return False
        return step_pc_storage(c, out, RomImage(rom_path) if rom_path is not None else None, places, profile)

    def s_naming_screen():  # run with the keyboard open: moves, SELECT, one typed character per page; never confirms
        if only is None:
            return False
        return step_naming_screen(c, out, RomImage(rom_path) if rom_path is not None else None, profile)

    def s_mart():           # self-driving in front of a clerk: A on text-verified entries and the first item, never a YES
        if only is None:
            return False
        return step_mart(c, out, RomImage(rom_path) if rom_path is not None else None, items, places)

    def s_battle_text_wait():   # presses nothing: reads a text page, then an open yes/no box
        if only is None:
            return False
        return step_battle_text_wait(c, ask, out, RomImage(rom_path) if rom_path is not None else None, profile)

    def s_egg_hatch():          # presses nothing: reads the hatch scene at its nickname question
        if only is None:
            return False
        return step_egg_hatch(c, ask, out)

    def s_load_map():           # holds the answered direction one step into a warp, then reads callback2 each frame
        if only is None:
            return False
        return step_load_map(c, ask, out, RomImage(rom_path) if rom_path is not None else None)

    def s_title():              # presses nothing: reads callback2 while the user holds the title screen, then the main menu
        if only is None:
            return False
        return step_title(c, ask, out)

    def s_pokenav():            # presses nothing: reads callback2 while the user holds the PokéNav open
        if only is None:
            return False
        return step_pokenav(c, ask, out)

    def s_battle_turn():        # presses nothing: snapshots RAM at four action menus (five: a locked span) while the user plays
        if only is None:
            return False
        return step_battle_turn(c, ask, out)

    def s_battle_flag():        # presses nothing: snapshots gMain on the field, the field party menu and in a battle
        if only is None:
            return False
        return step_battle_flag(c, ask, out)

    def s_run_state():    # never on a real run (discover checks): steps out and back on an open tile, taps R (even times)
        if only is None:
            return False
        kind = ((profile.mechanics or {}).get("run") or {}).get("kind") if profile is not None else None
        if kind in ("hold_b", "none"):     # no toggle, so no auto-run byte to find (vanilla: B runs with the shoes)
            return skip("run_state", f"not applicable: profile mechanics.run.kind is {kind!r}, no auto-run toggle")
        if profile is None:
            out.pending["autoRun"] = "needs the ROM's profile (mechanics.run, dialogue symbols)"
        else:
            from pipeline.state.reader import read_state

            def screen(cl):
                st = read_state(cl, profile)
                return st.mode, st.text
            if step_run_state(c, out, (profile.mechanics or {}).get("run") or {}, screen):
                return True
        return ("pending", out.pending["autoRun"])      # it ran (or could not start) and found nothing: say why

    def s_hm_unlearned():       # test run: opens one party submenu, reads it, B out (never chooses an entry)
        if only is None:
            return False
        from pipeline.nuzlocke.lookups import Extracted
        ls = Extracted(rom_dir(profile.rom_id) / "extracted").learnsets if profile is not None else None
        return step_hm_unlearned(c, out, profile, RomImage(rom_path) if rom_path is not None else None, items, ls)

    def s_trainer():
        return step_trainer(c, ask, out)

    def s_learn_move():
        if only is None:
            return False
        return step_learn_move(c, ask, out, profile)

    def s_conditions():
        if only is None:
            return False
        step_conditions(c, ask, out, queue_files, profile)

    def s_flags():
        if only is None:
            return False
        return step_flags(c, ask, out, flag_signature, item_flags, profile)

    def s_clock():      # shortcut: a declared stub (D-538); build it to find gLocalTime when time_now is needed live
        out.pending["clock"] = CLOCK_PENDING
        return False

    plan = [("position", s_position), ("saveblock", s_saveblock), ("location", s_location),
            ("saveblock2", s_saveblock2), ("party", s_party), ("battle", s_battle),
            ("map", s_map), ("objects", s_objects), ("dialogue", s_dialogue),
            ("battle_ram", s_battle_ram), ("battle_bag", s_battle_bag), ("battle_doubles", s_battle_doubles), ("bag", s_bag), ("storage", s_storage),
            ("field_menus", s_field_menus), ("trainer", s_trainer),
            ("learn_move", s_learn_move), ("conditions", s_conditions),
            ("flags", s_flags), ("pc_storage", s_pc_storage), ("naming_screen", s_naming_screen), ("mart", s_mart),
            ("battle_text_wait", s_battle_text_wait), ("egg_hatch", s_egg_hatch), ("run_state", s_run_state),
            ("load_map", s_load_map), ("title", s_title), ("pokenav", s_pokenav), ("battle_turn", s_battle_turn),
            ("battle_flag", s_battle_flag), ("hm_unlearned", s_hm_unlearned), ("clock", s_clock)]
    plan = [(n, f) for n, f in plan if n in want]
    current = [""]
    if progress is not None:
        progress.plan([n for n, _ in plan])
        real_ask = ask

        def ask(q: str) -> str:  # noqa: F811 - `question` is set while waiting for the answer
            progress.asking(current[0], q)
            try:
                return real_ask(q)
            finally:
                progress.answered()

    for name, fn in plan:
        current[0] = name
        before = types.SimpleNamespace(symbols=dict(out.symbols))
        pending_before = dict(out.pending)
        if progress is not None:
            progress.start(name)
        try:
            ran = fn()
        except BaseException as e:  # incl. KeyboardInterrupt: record the step as failed, then propagate
            if progress is not None:
                progress.failed(name, e)
            raise
        if progress is not None:
            added = [v for k, v in out.pending.items() if pending_before.get(k) != v]
            if ran is False and added:    # returned False after recording why: pending with that message, not skipped
                progress.pending(name, "; ".join(map(str, added)))
            elif ran is False:
                progress.skipped(name)
            elif isinstance(ran, tuple) and ran[0] == "skipped":
                progress.skipped(name, ran[1])
            elif isinstance(ran, tuple) and ran[0] == "pending":
                progress.pending(name, ran[1])
            else:
                progress.done(name, before, out)
    return out


def discover(rom_id: str, layout: str | None = None, ask: Ask = input,
             client: EmuClient | None = None, rom_path: Path | None = None,
             only: set[str] | None = None, out: Found | None = None) -> Profile:
    from pipeline.launch.launch import find_rom
    from pipeline.rom.profile import ProfileError, load_profile
    from pipeline.state.reader import check_rom, read_state

    if (set(ALL_STEPS) if only is None else only) & PRESSING_STEPS:    # never press keys in a real run
        from pipeline.dev import require_test_run
        require_test_run(rom_id, allow_no_run=True)                   # no run at all: onboarding a new ROM
    rom_path = rom_path or find_rom(rom_id)
    info = identify(rom_path)
    c = client or EmuClient()
    game = c.ping()
    # never write another game's findings into this ROM's profile: the header first (a clear message), then the
    # ROM's own bytes (hacks share their base's header); a new ROM has no profile, so compare with the file itself
    if ((game.get("title") or "").rstrip("\x00 "), game.get("code")) != (info.title, info.game_code):
        raise ProfileError(f"the emulator runs {game.get('title')!r} ({game.get('code')}), not {rom_id} "
                           f"({info.title!r}, {info.game_code}): load {rom_path} in mGBA first")
    check_rom(c, types.SimpleNamespace(rom_id=rom_id, fingerprint=make_fingerprint(rom_path)))
    try:
        existing = load_profile(rom_id)
    except ProfileError:
        existing = None
    # never guess the engine: the layout and base come from the profile `nuz onboard` wrote
    if existing is None or not existing.layout:
        raise ProfileError(f"no profile with a layout for {rom_id}: run `nuz onboard <rom>` first "
                           "(discovery never assumes a layout)")
    from pipeline.rom.symbols import load_and_apply
    load_and_apply(existing)    # pret symbols the profile lacks (onboarded before an alias existed); None/no-op with no .sym file
    out = out if out is not None else Found()
    out.sha1 = info.sha1
    pos = None
    if only is not None:
        out.symbols = dict(existing.symbols)
        out.mode_signatures = dict(existing.mode_signatures)
        out.layouts = copy.deepcopy(existing.layouts)  # steps edit nested dicts; the merge needs the old ones intact
        out.battle_signatures = dict(existing.battle_signatures)
        if "objects" in only and "position" not in only:
            st = read_state(c, existing)
            pos = (st.x, st.y)
    tables = None
    if only and only & {"battle_ram", "battle_bag", "battle_doubles"}:
        from pipeline.rom.tables import RomTables
        tables = RomTables(RomImage(rom_path), existing)
    items_path = rom_dir(rom_id) / "extracted" / "items.json"
    items = json.loads(items_path.read_text()) if items_path.exists() else None
    places_path = rom_dir(rom_id) / "extracted" / "places.json"
    places = json.loads(places_path.read_text())["places"] if places_path.exists() else None
    queue_files = sorted(rom_dir(rom_id).glob("runs/*/discovery_queue.jsonl"))
    sig_path = rom_dir(rom_id) / "flag_signature.json"
    flag_signature = json.loads(sig_path.read_text()) if sig_path.exists() else None
    events_path = rom_dir(rom_id) / "extracted" / "script_events.json"
    item_flags = {e["flag"]: {"map": e.get("map"), "item_name": e.get("item_name")}
                  for e in json.loads(events_path.read_text())
                  if e.get("type") == "item_ball" and e.get("flag")} if events_path.exists() else None
    layout = layout or existing.layout

    def save(found: Found) -> Profile:
        new = Profile(
            rom_id=rom_id, sha1=info.sha1, base=existing.base,
            layout=layout, symbols=found.symbols, mode_signatures=found.mode_signatures,
            layouts=found.layouts, battle_signatures=found.battle_signatures,
            mechanics=found.mechanics, fingerprint=make_fingerprint(rom_path), verified=False,
        )
        merged = merge_profile(existing, new, keep_verified=True)
        # `verified` is hand-set after review and covers the discovered data and the ROM build and layout it was
        # found on: a run that changed any of it (or a first run) leaves it for the user to confirm again.
        if existing is not None and merged.verified and any(
                getattr(merged, k) != getattr(existing, k)
                for k in ("symbols", "mode_signatures", "layouts", "battle_signatures", "mechanics",
                          "layout", "sha1", "fingerprint")):
            merged.verified = False
        save_profile(merged)
        (rom_dir(rom_id) / "profile_report.md").write_text(render_report(merged))
        return merged

    try:
        found = run_discovery(c, ask, layout, out, rom_path=rom_path, only=only, pos=pos,
                              tables=tables, queue_files=queue_files, flag_signature=flag_signature, items=items, places=places, profile=existing, item_flags=item_flags,
                              progress=Progress(rom_dir(rom_id) / "discovery.json", rom_id))
    except BaseException:  # keep what the earlier steps found (the user did them in the game), then re-raise
        save(out)
        raise
    merged = save(found)
    return merged
