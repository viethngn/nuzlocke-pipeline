"""Minimal MCP server: goal-level state + raw key escape hatch. Run: python -m pipeline.mcp_server"""

from __future__ import annotations

import atexit
import dataclasses
import os

import tempfile
from pathlib import Path

try:
    from mcp.server.fastmcp import FastMCP, Image
except ImportError:  # mcp 2.x renamed FastMCP to MCPServer
    from mcp.server.mcpserver import Image, MCPServer as FastMCP

from pipeline.guide import help_info, instructions
from pipeline.emu.client import BridgeError, BridgeTimeout, EmuClient, KeyPress
from pipeline.paths import rom_dir
from pipeline.rom.profile import ProfileError, load_profile
from pipeline.exec.executor import Executor
from pipeline.launch.launch import find_rom
from pipeline.state.reader import check_rom, read_state
from pipeline.world.rom_image import RomImage
from pipeline.world.behaviors import is_tall_grass
from pipeline.world.world import nearest_tiles, exits

mcp = FastMCP("nuz", instructions=instructions())
_ctx: dict = {}


def _profile_stamp(rom_id: str):
    try:
        st = (rom_dir(rom_id) / "profile.json").stat()
    except OSError:
        return None
    return st.st_mtime_ns, st.st_size


def _get_ctx():
    """Return (client, profile, executor); builds them after check_rom, and again when profile.json changed on disk
    (`nuz discover` rewrote it), except while a battle is open: the battle actor keeps its turn state until it ends."""
    rom_id = os.environ.get("NUZ_ROM_ID")
    if ("stamp" in _ctx and _ctx["stamp"] != _profile_stamp(rom_id)
            and getattr(_ctx.get("recorder"), "_open_battle", None) is None):
        _close_ctx()
        for k in ("profile", "executor", "stamp", "lookup_tables"):   # everything built from the old profile
            _ctx.pop(k, None)
    if "executor" not in _ctx:
        if not rom_id:
            raise ProfileError("NUZ_ROM_ID is not set")
        stamp = _profile_stamp(rom_id)   # taken before the read: a write during it is caught on the next call
        profile = load_profile(rom_id)
        client = _ctx.get("client") or EmuClient()   # the bridge socket does not depend on the profile
        check_rom(client, profile)
        try:
            rom = RomImage(find_rom(rom_id))
        except SystemExit as e:  # find_rom exits on a missing/ambiguous ROM
            raise ProfileError(str(e)) from e
        _ctx["profile"], _ctx["client"] = profile, client
        _ctx["executor"] = Executor(client, profile, rom)
        ex = _ctx["executor"]
        # the one place the rules hooks are wired: whichever tool runs first, the battle actor gets them when built
        ex.encounter_check, ex.log_battle = _walk_encounter, _log_battle
        ex.run_ledger, ex.catch_refusal, ex.exp_cap_note = _run_ledger, _catch_refusal, _exp_cap_note
        from pipeline.run.context import active_run
        ex.run_dir = getattr(active_run(), "dir", None)
        _ctx["stamp"] = stamp
        rec = _ctx.get("recorder")
        if rec is not None:              # keep the run's recorder (rules engine, ledger, open battle)
            rec.profile = profile
    return _ctx["client"], _ctx["profile"], _ctx["executor"]


def _close_ctx() -> None:
    """Shutdown or profile reload: stop the calc subprocess the battle actor started (one per server context)."""
    ex = _ctx.get("executor")
    if ex is not None:
        try:
            ex.close()
        except Exception:  # noqa: BLE001 - shutting down
            pass


atexit.register(_close_ctx)


BATTLE_HINT = "battle started: call battle_turn({'advance': true}) to reach the action menu"


def _with_battle_hint(out: dict) -> dict:
    """A goal that stopped because a battle began points at the next call; nothing is pressed for it."""
    if isinstance(out, dict) and out.get("reason") == "battle":
        out["hint"] = BATTLE_HINT + (f"\n{out['hint']}" if out.get("hint") else "")
    return out


class _LazyTables:
    """ROM tables of the battle actor, resolved on first use (it builds the calc service)."""

    def __getattr__(self, name):
        return getattr(_get_ctx()[2].battle.tables, name)


def _recorder():
    """The Recorder of the active run (one per run id), or one with run=None when no run is active."""
    from pipeline.run.context import active_run
    from pipeline.run.recorder import Recorder

    run = active_run()
    key = (run.rom_id, run.run_id) if run else None
    rec = _ctx.get("recorder")
    if rec is None or _ctx.get("recorder_key") != key:
        c, p, _ = _get_ctx()
        from pipeline.run.saves import SavePolicy

        engine = None
        if run:
            from pipeline import paths
            from pipeline.nuzlocke.engine import RulesEngine
            from pipeline.nuzlocke.rules import load_rules

            engine = RulesEngine(run.dir, load_rules(run.dir), paths.rom_dir(run.rom_id) / "extracted")
            engine.pc_reader = lambda: _get_ctx()[2]._read_pc()
            engine.bag_reader = lambda: _get_ctx()[2]._read_bag()
            engine.surf_reader = lambda: _get_ctx()[2]._is_surfing(None)   # a walk-started wild battle: land or water
            engine.exp_share_reader = lambda: _get_ctx()[2].exp_share()
        rec = Recorder(c, p, _LazyTables(), run, saves=SavePolicy(c, run.dir) if run else None, engine=engine)
        _ctx["recorder"], _ctx["recorder_key"] = rec, key
    return rec


def _walk_encounter(state, confirm, method="land"):
    """The rules' verdict on a walk over this map's encounter tiles (RulesEngine.walk_encounter); None outside a run."""
    eng = getattr(_ctx.get("recorder"), "engine", None)
    return eng.walk_encounter(state, confirm, method) if eng is not None else None


def _log_battle():
    """The battle left open in the active run's log (a restart mid-battle: recorder.open_battle_log), or None."""
    from pipeline.run.context import active_run
    from pipeline.run.events import EventLog
    from pipeline.run.recorder import open_battle_log

    run = active_run()
    return open_battle_log(EventLog(run.dir / "events.jsonl").since(None)) if run else None


def _run_ledger():
    """The active run's RunLedger (building the recorder if no play tool has yet); None outside a run."""
    eng = _recorder().engine
    return eng.ledger if eng is not None else None


def _catch_refusal():
    """The rules engine's refusal of a `catch` now (the check `catch` itself gets), or None; read-only (no emit)."""
    eng = _recorder().engine
    return eng.check("catch", {}, None) if eng is not None else None


def _exp_cap_note(battlers):
    """RulesEngine.exp_cap_note for the battle now (``battlers``: the personalities on the field), or None outside a run."""
    eng = _recorder().engine
    return eng.exp_cap_note(_get_ctx()[2]._state(), battlers) if eng is not None else None


def _theme() -> str | None:
    from pipeline.run.context import active_run, nickname_theme

    run = active_run()
    try:
        return nickname_theme(run.dir) if run else None
    except Exception:  # noqa: BLE001
        return None


def _with_theme(out: dict) -> dict:
    out = dict(out)
    out["theme"] = _theme() or "none set: pick a name that suits the Pokemon"
    return out


def _graveyard_ref():
    """rules.pc.graveyard_box of the active run ("last" without one)."""
    eng = getattr(_ctx.get("recorder"), "engine", None)
    return getattr(getattr(eng, "rules", None), "graveyard_box", "last") or "last"


def _play(tool: str, args: dict, fn):
    """Run a play tool through the recorder; the tool's own result is unchanged apart from event_ids."""
    def run():
        _get_ctx()
        return _recorder().around(tool, args, fn)
    return _guard(run)


def _guard(fn):
    try:
        return fn()
    except (ProfileError, BridgeError, BridgeTimeout, OSError) as e:
        return {"error": str(e) or type(e).__name__}


# -- slot arguments by nickname (live-run note 102) -------------------------------------------------------
def _party_mons():
    """The party as read_state reads it (gPlayerParty now: every party slot argument numbers it); None when unread."""
    try:
        c, p, _ = _get_ctx()
        return list(read_state(c, p).party)
    except Exception:  # noqa: BLE001 - unread: a name is refused, a number goes on unnamed
        return None


def _box_mons(box):
    """The 30 slots of PC box `box` (the tools' own number, from 1, or a name), index i = box slot i; None when unread."""
    from pipeline.state.storage import box_index
    try:
        st = _get_ctx()[2]._read_pc()
        b = box_index(st, box)
        if b is None:
            return None
        mons = [None] * 30
        for m in st["boxes"][b]["mons"]:
            if 0 <= m["slot"] < 30:
                mons[m["slot"]] = m["mon"]
        return mons
    except Exception:  # noqa: BLE001
        return None


def _by_name(pairs, read, where="party slot"):
    """pairs [(arg, value, base, prefix)] -> (values, notes, None) or (None, None, refusal before any press). The one
    place a player's index (counted from 0) or nickname becomes the number the tool uses inside (resolve_slot: + base,
    1 for the field and PC tools), before the rules engine and the executor see it, and before `args` is logged (so
    logged args keep their old meaning). Every number is named in `notes`, the result's `resolved`."""
    from pipeline.state.slots import describe, resolve_slot
    mons = read() if pairs else None
    vals, notes = [], []
    for arg, v, base, prefix in pairs:
        if mons is None:
            if isinstance(v, str):
                return None, None, {"status": "failed", "reason": "unknown_name",
                                    "hint": f"the {where}s could not be read to find {v!r}; nothing was pressed"}
            vals.append(v + base if isinstance(v, int) and not isinstance(v, bool) else v)   # unread: the tool checks it
            continue
        v, bad = resolve_slot(v, mons, base, arg, where)
        if bad:
            return None, None, {"status": "failed", "reason": "bad_slot" if "out of range" in bad else "unknown_name",
                                "hint": bad}
        if d := describe(v, mons, base, where):
            notes.append(prefix + d)
        vals.append(v)
    return vals, notes, None


def _box_in(box):
    """The player's box number (counted from 0) as the PC tools number it inside (from 1, as the rules' graveyard_box
    and storage.box_index do); a box name is unchanged."""
    if isinstance(box, int) and not isinstance(box, bool):
        return box + 1
    if isinstance(box, str) and box.strip().isdigit():
        return int(box) + 1
    return box


_IDX_KEYS = ("slot", "slot_a", "slot_b", "slots", "party_slot", "box", "box_slot", "from_box", "from_slot", "to_box")
_IDX_EVENTS = ("item_event", "pc_event", "party_event", "nickname_event", "item_events", "new_events", "chosen", "members")


def _down(d: dict, keys) -> dict:
    out = dict(d)
    for k in keys:
        v = out.get(k)
        if isinstance(v, int) and not isinstance(v, bool):
            out[k] = v - 1
        elif isinstance(v, list):
            out[k] = [x - 1 if isinstance(x, int) and not isinstance(x, bool) else x for x in v]
    return out


def _shown(out, extra=()):
    """A field or PC tool's result as the player sees it: its slots and boxes counted from 0. Inside, those tools number
    them from 1 (the game's screens), and their events are logged that way; this runs after the recorder, so the log
    keeps its meaning and only the copy the player reads changes. Paths: the top level (``extra`` adds party_order's
    from/to), `goal`, and the event copies and rows in _IDX_EVENTS."""
    if not isinstance(out, dict):
        return out
    out = _down(out, ("box", "box_slot", "party_slot") + tuple(extra))
    if isinstance(out.get("goal"), dict):
        out["goal"] = _down(out["goal"], _IDX_KEYS)
    for k in _IDX_EVENTS:
        v = out.get(k)
        if isinstance(v, dict):
            out[k] = _down(v, _IDX_KEYS)
        elif isinstance(v, list):
            out[k] = [_down(e, _IDX_KEYS) if isinstance(e, dict) else e for e in v]
    return out


def _noted(out, notes):
    return {**out, "resolved": notes} if isinstance(out, dict) and notes else out


def _battle_names(action):
    """battle_turn's action with every slot argument (switch, an item's target, the same in doubles orders; never a
    move's target, which is a position) resolved: (action, notes, refusal or None)."""
    if not isinstance(action, dict):
        return action, [], None
    act = dict(action)
    orders = act.get("orders")
    if isinstance(orders, list):
        act["orders"] = orders = [dict(o) if isinstance(o, dict) else o for o in orders]
    many = isinstance(orders, list)
    refs = []
    for d in ([o for o in orders if isinstance(o, dict)] if many else [act]):
        pos = f"{d.get('pos')}: " if many else ""
        if "switch" in d:
            refs.append((d, "switch", f"{pos}switch to "))
        if "item" in d and "target" in d:
            refs.append((d, "target", f"{pos}{d['item']} on "))
    vals, notes, bad = _by_name([(k, d[k], 0, pre) for d, k, pre in refs], _party_mons)
    if bad:
        return action, [], bad
    for (d, k, _), v in zip(refs, vals):
        d[k] = v
    return act, notes, None


def _add_battle_block(ex, out: dict) -> None:
    try:
        block = ex.battle_block()
    except Exception as e:  # noqa: BLE001 - the plain state is still useful
        block = {"error": f"{type(e).__name__}: {e}"}
    if block is not None:
        out["battle"] = block


def _start_menu(ex, out: dict) -> dict:
    """The start menu locks the field like a text box (its clock window reads as `text`): name it as a menu."""
    if out.get("mode") != "dialogue":
        return out
    try:
        if ex.menus.screen() != "start_menu":
            return out
    except Exception:  # noqa: BLE001 - menus not discovered or unreadable: keep the plain dialogue read
        return out
    for k in ("text", "prompt_open", "cursor"):
        out.pop(k, None)
    out.update(mode="menu", menu="start")
    return out


@mcp.tool()
def get_state(detail: bool | str = False) -> dict:
    """[look] Current game state: mode, map, position, party; `map_name` is the map's own name (indoors: "Rustboro City: Gym", "Rustboro City: building (door at 34,40)") and `town` its town. With the start menu open, mode is `menu` and `menu` is `start`. In a battle it also has `battle`: {phase, you: {name, hp, status}, foe: {...}, prompt_kind (when a yes/no prompt is open)}. In a double battle `battle` has `format` (double|partner), `chooser` and `battlers` [{pos, seat, name, species, level, hp, status, party_slot (counted from 0), empty?}]. detail=True adds objects, on-screen text,
    the map's exits (warps and connections) and the nearest walkable tall-grass tiles. After a lost run it adds `run_over` (every play tool then refuses).
    detail: False (the summary), True (adds `objects`: every object of the map with its kind, plus exits and grass) or "grid" (the summary plus `grid`: a text picture of the room)."""
    if detail not in (True, False, "grid"):
        return {"error": 'detail is true, false or "grid"'}

    def run():
        c, p, ex = _get_ctx()
        st = read_state(c, p)
        if detail is not True:
            out = _map_place(p, st, st.summary())
            if st.mode == "battle":
                _add_battle_block(ex, out)
            if detail == "grid":
                out["grid"] = ex.room_grid(st) if st.mode in ("overworld", "dialogue") else \
                    {"error": f"no room grid in mode {st.mode}"}
            return _run_over(_start_menu(ex, out))
        out = _map_place(p, st, dataclasses.asdict(st))
        del out["flags"]   # raw SaveBlock1 bytes: not JSON, and no use to the player (badges are decoded already)
        if st.mode == "battle":
            _add_battle_block(ex, out)
        if st.mode in ("overworld", "dialogue"):
            world = ex.world_cache.get(c, p, ex.rom, st)
            out["exits"] = exits(world)
            out["tall_grass"] = nearest_tiles(world, (st.x, st.y), is_tall_grass)
            out["objects"] = ex.room_objects(st)
        else:      # room_objects needs the map's world, built only on the field: no raw rows that read like them
            del out["objects"]
            out["objects_unavailable"] = "not in the overworld"
        return _run_over(_start_menu(ex, out))

    return _guard(run)


def _map_place(p, st, out: dict) -> dict:
    """`map_name` (an indoor map's own name, e.g. "Rustboro City: Gym") and `town` of the map the player is on."""
    try:
        from pipeline import paths
        from pipeline.world.place_names import load

        named = load(paths.rom_dir(p.rom_id) / "extracted").get(f"{st.map_group}.{st.map_num}")
    except Exception:  # noqa: BLE001 - no extracted names: the state without them
        named = None
    if named:
        out["map_name"], out["town"] = named["name"], named["town"]
    return out


def _run_over(out: dict) -> dict:
    """A lost run says so in get_state: the play tools refuse with run_over from here on."""
    eng = _recorder().engine
    if eng is not None and eng.ledger.run_over:
        from pipeline.nuzlocke.ledger import RUN_OVER
        out["run_over"] = RUN_OVER
    return out


@mcp.tool()
def press_buttons(seq: list[dict]) -> dict:
    """[act] Raw escape hatch: [{"keys": ["A"], "hold": 6, "release": 6}, ...]. Keys: A, B, Select, Start, Right, Left, Up, Down, R, L (any case); hold and release are 0..120 frames each, at most 50 steps. A bad step (or A+B+Start+Select, a soft reset) refuses the whole sequence with nothing pressed. Returns frame and state. Recorded as a manual_input event."""

    def run():
        c, p, ex = _get_ctx()
        steps = [
            KeyPress(tuple(s["keys"]), int(s.get("hold", 6)), int(s.get("release", 6)))
            for s in seq
        ]
        frame = c.press(steps)
        ex.keys_pressed([k for s in steps for k in s.keys])   # an auto-run key pressed here: the tracked state is stale
        st = read_state(c, p)
        ex.note_text(st)                                       # ...unless its message ("Auto Run Enabled.") is on screen
        return {"frame": frame, "state": st.summary()}

    return _play("press_buttons", {"seq": seq}, lambda: _guard(run))


@mcp.tool()
def walk_to(x: int, y: int, avoid_grass: bool = True, fight_trainers: bool = False, confirm: bool = False,
            reason: str | None = None, detour_limit: float | None = 1.5) -> dict:
    """[act] Walk to map tile (x, y), re-planning around obstacles and stopping early on a battle, dialogue or map change. A wild battle the last step starts is waited for and returned as interrupted/battle, and so is a call made while a battle is open or starting (nothing pressed); failed/not_in_overworld (a message, menu or cutscene) says what the screen is. A warp/door tile, or an off-map tile next to a connection (e.g. y = -1 for north), can be the target to change maps. A warp target counts as reached only on the map it leads to (a warp whose destination a script sets, map 0x7F.0x7F or warp id 0xFF, on any map): landing anywhere else is interrupted/wrong_warp with `from_tile` (the tile pressed from) and the map entered in the hint. `avoid_grass` is best effort: when the only way is through tall grass it walks through it and says so (`grass: {avoided: false, needed: true}`; a wild battle may start). Unbeaten trainers' sight lines (range and the ways it can face from the ROM, stopped by a wall or a change of elevation; a turning trainer sees only the way it faces when you step, so one on `on_path` may let you pass; an unreadable beaten flag counts as unbeaten) are avoided like walls when there is a way around; when the only way crosses one it stops on the tile before with interrupted/trainer_ahead (the trainer, its team and your party in the hint) unless `fight_trainers=True`. A double-battle trainer (its ROM doubleBattle flag) is avoided and fought like any trainer with `fight_trainers=True`; its trainer_ahead stop has `double: true` and the hint says to play it with battle_turn({"orders": [...]}) (and, with fewer than two usable Pokémon, that the game does not start the double battle: expansion 1.9.3, not checked on Seaglass). A tile two unbeaten trainers see at once (one battle against both) is still a wall even with `fight_trainers=True`: it is walked around, or the walk stops before it with interrupted/trainer_ahead, `double: true` and `two_trainers: true` (find another way or ask_user). `trainers: {avoided, on_path: [{trainer, at, team, double?}]}` is in the result when the map has an unbeaten trainer. When the way crosses an unused area's encounter tiles (tall grass, cave floor, or water while surfing; whatever `avoid_grass` says; in a cave there is no way around) it stops before the first one with interrupted/encounter_at_risk as find_encounter does (no Poké Balls, a lead below half HP, one Pokémon alive while another waits in the PC) unless `confirm=True`; otherwise `grass.note` says the area is unused and a wild battle there will count. Returns {status, reason, ...} with status done/failed/interrupted; failed/unreachable (nothing pressed) has a hint on what blocks the tile: the nearest tile you can reach, or walls/water/ledges; after the walk has moved, a way that closed is failed/blocked instead, with `blocked: [[x, y, dir], ...]` (the steps that did not move you, in the order they happened: the last one is what stopped the walk, the earlier ones were walked around), `moved: {from, steps}` and a hint naming, for each bump, the object that stood there at that moment (`object local id N at (x,y) was in the way`) or something not in the map data; `blocked: []` means the way closed without a refused step (the hint then gives the map's reason). interrupted/dialogue and interrupted/script_lock: the hint has the text on screen, the tile the walk stopped on and the one it was heading for, and says when a script moved you off the planned path; `repeated_stop: true` when dialogue stopped a walk on the same tile twice in a row (a scripted stop: the same call will stop there again). an Egg is hatching ("Oh?" with an Egg due); nothing more is pressed and the hint says what to call (advance_dialog, then answer_prompt and nickname); travel_to and find_encounter stop the same way. Each press moves at most one tile whether running is on or off (`running`); interrupted/overshot if one press ever moved further (the tiles crossed were not checked). `reason`: a short note on why, recorded as a decision event. `detour_limit` (default 1.5): stop before the first step when the way around unbeaten trainers' sight is longer than this times the short way (None: always walk around)."""
    args = {"x": x, "y": y, "avoid_grass": avoid_grass, "fight_trainers": fight_trainers, "confirm": confirm,
            "reason": reason, "detour_limit": detour_limit}
    return _play("walk_to", args, lambda: _guard(lambda: _with_battle_hint(_get_ctx()[2].walk_to(
        x, y, avoid_grass=avoid_grass, fight_trainers=fight_trainers, confirm=confirm, detour_limit=detour_limit))))


@mcp.tool()
def travel_to(target: str | list[int], avoid_grass: bool = True, fight_trainers: bool = False, confirm: bool = False,
              reason: str | None = None, detour_limit: float | None = 1.5) -> dict:
    """[act] Travel across maps to `target`: a place name or area id ("Rustboro City", "route-104"; a town or route name means its outdoor map, not the houses in it), "group.num", [group, num] (arrive on that map) or [group, num, x, y] (that tile); "pokemon_center" / "mart" (the nearest one you can reach) or "Rustboro City Pokemon Center" / "Rustboro City Mart"; a building by its name as map_name / boss_info give it ("Rustboro City: Gym", also "Rustboro Gym"; a house is "<town>: building (door at x,y)"); a name that fits several places fails with `candidates`. Plans over the ROM world graph (warps, map connections, ledges and gates) with the gates you can open right now (badge + HM in the bag for Surf, Cut, Rock Smash, Waterfall; story flags), then walks leg by leg with walk_to, using field moves where a gate needs one (it presses yes only when the prompt names the move). Strength puzzles and Dive are not supported yet. Stops early on a battle (interrupted/battle, also when called while one is open or starting), dialogue or unexpected prompt: call it again with the same target to resume from where you stand. failed/loop: a leg ended where an earlier leg began (the same tile on the same graph node); `loop` has the legs from that earlier one on; interrupted/wrong_warp: a leg's warp led to another map, as walk_to says, with `from_tile` and no `resume` (calling again can take the same warp); failed/blocked: a leg's walk bumped into something, with its `blocked` and `moved` and no `resume`. Returns {status, reason, legs, grass, ...} (done adds `map_name` and `town`); failed/no_path names the gates that block the way and why (`closed`), or says this map has no exit in the graph (scripted exits: walk_to one from get_state(detail=True)); `grass` is for the whole trip: avoided false and `needed_legs` when a leg needed tall grass, and the hint names those legs and maps. A dialogue or script lock stops it as walk_to does (text, tiles, a moved player, `repeated_stop`; no `resume` then). Each leg avoids unbeaten trainers' sight lines as walk_to does: interrupted/trainer_ahead when the only way crosses one, unless `fight_trainers=True`; a double-battle trainer is fought like any (`double: true` on the stop), a tile two trainers see at once is never crossed (`double: true`, `two_trainers: true`: find another way or ask_user); `trainers` sums the legs. Tall grass, cave floor or surfed water that is an unused area's one encounter stops a leg with interrupted/encounter_at_risk as walk_to does, unless `confirm=True` (`grass.note` when nothing is at risk). Optional `reason` is recorded as a decision event. `detour_limit` (default 1.5) applies to each leg as walk_to's."""
    args = {"target": target, "avoid_grass": avoid_grass, "fight_trainers": fight_trainers, "confirm": confirm,
            "reason": reason, "detour_limit": detour_limit}
    return _play("travel_to", args, lambda: _guard(lambda: _with_battle_hint(_get_ctx()[2].travel_to(
        target, avoid_grass=avoid_grass, fight_trainers=fight_trainers, confirm=confirm, detour_limit=detour_limit))))


@mcp.tool()
def step(direction: str, count: int = 1, fight_trainers: bool = False, confirm: bool = False,
         reason: str | None = None) -> dict:
    """[act] Move exactly `count` tiles (1 to 20) `direction` (up, down, left, right), with no planning; a press that only turns you is not counted. It stops before a warp, an unbeaten trainer's sight (unless `fight_trainers=True`) and an unused area's encounter tiles (unless `confirm=True`), as walk_to does. Optional `reason` is recorded as a decision event."""
    args = {"direction": direction, "count": count, "fight_trainers": fight_trainers, "confirm": confirm,
            "reason": reason}
    return _play("step", args, lambda: _guard(lambda: _with_battle_hint(_get_ctx()[2].step(
        direction, count, fight_trainers=fight_trainers, confirm=confirm))))


@mcp.tool()
def find_encounter(method: str = "land", max_steps: int = 200, purpose: str | None = None, max_casts: int = 20,
                   reason: str | None = None, confirm: bool = False) -> dict:
    """[act] Look for a wild battle: pace between neighbouring tall-grass / cave encounter tiles of this map (`method="land"`) or surfable water while you are surfing (`"water"`) until a battle starts. Ends done/battle when one begins (then call battle_turn), interrupted on a stop while pacing (dialogue, map change, step_budget; rods: max_casts), failed with nothing pressed for bad_method, not_in_overworld, not_surfing, no_encounter_tiles (none on this map) or no_reachable_encounter_tiles (the hint names the nearest tile and the gate, e.g. a Cut tree, that walls it off); both hints name the nearest map you can reach with encounters of that method (e.g. the town outside a building), the travel_to to get there and whether its area is still unused: it never walks there itself. Rods (`old_rod`, `good_rod`, `super_rod`, or `rod` for the best you carry) cast up to `max_casts` times (default 20) from the shore you face, like `fish`; water needs you to be surfing (the surf bit of gPlayerAvatar is still a prior: refused as not_discovered while it reads not surfing). Refuses with rule_blocked when this area's encounter is already used, unless `purpose="grind"` (battles for experience, only on a used area: on an unused one it is rule_blocked, as grind's battles are). On an unused area (its one encounter) it stops first with interrupted/encounter_at_risk, nothing pressed, when the bag has no Poké Balls, the lead is below half HP or only one Pokémon is alive while the run owns another living one (in the PC): heal or stock up, or call again with confirm=True to go ahead. Refused (rule_blocked, nothing pressed, even with confirm=True) while the lead is dead by the rules (healed after it fell): bury it first. Never uses a repel. Optional `reason` is recorded as a decision event."""
    args = {"method": method, "max_steps": max_steps, "purpose": purpose, "max_casts": max_casts, "reason": reason,
            "confirm": confirm}
    return _play("find_encounter", args, lambda: _guard(lambda: _with_battle_hint(
        _get_ctx()[2].find_encounter(method, max_steps=max_steps, purpose=purpose, max_casts=max_casts))))


@mcp.tool()
def fish(rod: str = "rod", reason: str | None = None, confirm: bool = False) -> dict:
    """[act] Cast a rod once from where you stand: `rod` is old_rod, good_rod, super_rod or rod (the best one in your Key Items). Uses the rod from the bag (start menu, BAG, the rod, USE; no registered-item shortcut), after turning to the adjacent water (failed/no_water when none is next to you: walk_to a shore tile; failed/no_rod when you carry none; failed/not_discovered when the Key Items pocket is not discovered). Presses A the moment "Oh! A bite!" shows. Ends done/battle when a wild Pokemon was hooked (then call battle_turn; the encounter's method is the rod), done/no_bite (cast: no_nibble or got_away) otherwise. Refuses with rule_blocked when this area's (rod) encounter is already used: grind with find_encounter(method="rod", purpose="grind"). On an unused area it stops first with interrupted/encounter_at_risk, nothing pressed, as find_encounter does (no Poké Balls, a lead below half HP, one Pokémon alive while another waits in the PC), unless confirm=True. Refused (rule_blocked, nothing pressed) while the lead is dead by the rules (healed after it fell): bury it first. Not live-verified yet. Optional `reason` is recorded as a decision event."""
    return _play("fish", {"rod": rod, "reason": reason, "confirm": confirm},lambda: _guard(lambda: _with_battle_hint(_get_ctx()[2].fish(rod))))


@mcp.tool()
def heal_at_center(fight_trainers: bool = False, confirm: bool = False, town: str | None = None,
                   reason: str | None = None, detour_limit: float | None = 1.5) -> dict:
    """[act] Heal the whole team: travel to a Pokemon Center, talk to the nurse across the counter, say yes only to the heal question and press through to the end. The Center is the nearest in steps whose way crosses no unbeaten trainer's sight (else the one crossing the fewest); `center: {town, map, steps, trainers_on_path, why}` says which and why. When every way crosses a trainer's sight it returns interrupted/trainer_ahead at once (nothing pressed; the trainers and their teams in the hint) unless `fight_trainers=True` (a double-battle trainer is fought like any and marked in the hint; a way across a tile two trainers see at once ranks last and still stops it with `double: true`, `two_trainers: true`); the hint names a member under half HP with the potions in the bag (use_item heals where you stand), and every member with a status (poisoned, burned, asleep...) with what its ability does with it (e.g. Poison Heal, Guts: a fact, curing is your call), its cure in the bag or the Center, and for poison whether walking hurts it in this game; `party_hp` rows carry each member's `status`. done/healed records a `heal` event with every party member's HP before and after; done/healed_unverified means some party slots could not be read, so no heal event is written (check `team`); any other result has `healed: false` and `party_hp: {now}` only (failed/not_healed: the dialogue ended but the hint's Pokemon are still hurt). Stops on a battle, dialogue or any prompt it does not know: call it again to resume. A way through an unused area's grass, cave floor or surfed water stops with interrupted/encounter_at_risk as walk_to does, unless `confirm=True`. Refused (rule_blocked, nothing pressed) while a dead Pokemon is in the party, since the nurse would revive it: `bury` it first. After done/healed it saves the game as `save_game` does: `saved: true`, or `saved: false` with `save: {status, reason, hint}` (a failed save never fails the heal). Optional `reason` is recorded as a decision event. `town`: the Center to heal at (a town, "<town> Pokémon Center" or its map "g.n"); without it the nearest as above. `detour_limit` as walk_to's."""
    args = {"fight_trainers": fight_trainers, "confirm": confirm, "town": town, "reason": reason,
            "detour_limit": detour_limit}
    return _play("heal_at_center", args, lambda: _guard(lambda: _with_battle_hint(_get_ctx()[2].heal_at_center(
        fight_trainers=fight_trainers, confirm=confirm, town=town, detour_limit=detour_limit))))


@mcp.tool()
def party_order(slot_a: int | str, slot_b: int | str, reason: str | None = None) -> dict:
    """[act] Swap two party slots (`slot_a`, `slot_b`: each the Pokemon's nickname (recommended) or its party index counted from 0, 0-5, as `team` and get_state list it) from the overworld: start menu, POKéMON, slot A, SWITCH, slot B. Entries are chosen by their on-screen text, every press is checked in RAM, and the party's order is read back after (done/reordered with `from`, `to` (indices from 0), `personalities`). Use it to put the Pokemon you want in slot 0 (the lead) before a boss or a risky route. Refused (rule_blocked, nothing pressed) when the swap would put a Pokemon dead by the rules in slot 0, whatever its HP reads: bury it. Presses B back to the overworld at the end or on any failure; when a press did not reach the expected screen, the result's `menu` says what was read instead (interrupted/menu_desync); failed/not_discovered when the field menus are not discovered for this ROM (nothing pressed). Optional `reason` is recorded as a decision event. The result's `resolved` names who each slot resolved to; an unknown name (unknown_name) or an index past the party (bad_slot) is refused with the party by index in the hint, nothing pressed."""
    vals, notes, bad = _by_name([("slot_a", slot_a, 1, ""), ("slot_b", slot_b, 1, "")], _party_mons)
    if bad:
        return bad
    slot_a, slot_b = vals
    args = {"slot_a": slot_a, "slot_b": slot_b, "reason": reason}   # logged and checked as the executor's 1-based slots
    return _noted(_shown(_play("party_order", args, lambda: _guard(lambda: _get_ctx()[2].party_order(slot_a, slot_b))),
                         ("from", "to")), notes)


@mcp.tool()
def give_item(slot: int | str, item: str, reason: str | None = None) -> dict:
    """[act] Give a bag item to the party Pokemon in `slot` (its nickname, recommended, or its party index counted from 0, 0-5) to hold: party menu, ITEM, GIVE, the item in its pocket. A "swap items?" prompt is answered yes only when its text names both the held item and the new one; any other prompt stops the goal (interrupted/unexpected_prompt) and presses No. The held item is verified in RAM after (done/given). Refuses (nothing pressed) for a dead Pokemon (rule_blocked), an item not in the bag (not_in_bag), a name it does not know (unknown_item) or one already held. interrupted/menu_desync when the bag cursor is not on that item (nothing given, menus closed with B): check `bag`, then call again. Optional `reason` is recorded as a decision event. The result's `resolved` names who `slot` resolved to; an unknown name (unknown_name) or an index past the party (bad_slot) is refused with the party by index in the hint, nothing pressed."""
    vals, notes, bad = _by_name([("slot", slot, 1, f"{item} to ")], _party_mons)
    if bad:
        return bad
    slot, = vals
    args = {"slot": slot, "item": item, "reason": reason}
    return _noted(_shown(_play("give_item", args, lambda: _guard(lambda: _get_ctx()[2].give_item(slot, item)))), notes)


@mcp.tool()
def take_item(slot: int | str, reason: str | None = None) -> dict:
    """[act] Take the held item from the party Pokemon in `slot` (its nickname, recommended, or its party index counted from 0, 0-5) back into the bag: party menu, ITEM, TAKE. The held item is verified empty in RAM after (done/taken). Works on a dead Pokemon too (take its item before `bury`). Refuses (nothing pressed) for one holding nothing (holding_nothing). Optional `reason` is recorded as a decision event. The result's `resolved` names who `slot` resolved to; an unknown name (unknown_name) or an index past the party (bad_slot) is refused with the party by index in the hint, nothing pressed."""
    vals, notes, bad = _by_name([("slot", slot, 1, "")], _party_mons)
    if bad:
        return bad
    slot, = vals
    args = {"slot": slot, "reason": reason}
    return _noted(_shown(_play("take_item", args, lambda: _guard(lambda: _get_ctx()[2].take_item(slot)))), notes)


@mcp.tool()
def use_item(item: str, slot: int | str | None = None, move: int | None = None, allow_evolution: bool = True,
             allow_over_cap: bool = False, reason: str | None = None) -> dict:
    """[act] Field only: outside a battle (in a battle, heal or boost with battle_turn({"item": name, "target": nickname})). Uses a bag item through the start menu, BAG, the item, USE, then `slot`, the party Pokemon it applies to: its nickname (recommended) or its party index counted from 0 (0-5), as every tool counts. Medicine (potions, status cures, revives), Rare Candy, evolution stones, PP items (`move`, counted from 0, 0-3, in the order `team` lists the moves, picks the move) and TMs/HMs (teaches the move). The result is checked in RAM (HP, level, species, moves, PP, bag count); done/used lists `new_events` (level_up, evolution, tm_taught) and `qty`. failed/no_effect when the game used nothing up (its refusal text, e.g. "It won't have any effect.", is in the hint); for a TM the Pokemon cannot learn or already knows, failed/cannot_learn or failed/already_knows with the game's text.failed/no_such_move when `move` names an empty move slot (nothing pressed). interrupted/menu_desync when the bag row, move row or TM question was not the expected one (nothing chosen, menus closed with B): check `bag` and `team`, then call again. A move-learn prompt (Rare Candy level-up, TM with four moves) is NOT answered: it returns interrupted/learn_move with the prompt text. An evolution that then asks to learn a move returns interrupted/evolution_learn_move with `packet` and `move` (call learn_move), or interrupted/evolution_learn_refused when the scene could not be handed over (call ask_user). An evolution is let through (B is never pressed on an evolution scene unless allow_evolution=False, which stops a Rare Candy's evolution; a stone's cannot be stopped: it evolves and the notes say so; the learn_move that answers its interrupted/learn_move follows the same allow_evolution). Refuses (nothing pressed) for a dead or 0-HP Pokemon (revives included), an egg, a banned item, an item not in the bag, and a Rare Candy or Exp. Candy that would pass the level cap (rule_blocked; for an Exp. Candy the hint says how many of each size still fit) or while caps are on but the cap (or, for an Exp. Candy, the Pokemon's growth rate or exp) cannot be read (cap_unknown), unless allow_over_cap=True (logged as a rule_note); allow_over_cap only lifts this pipeline refusal: a game with its own Rare Candy cap (Seaglass) still refuses with failed/no_effect. Repels use use_repel. Optional `reason` is recorded as a decision event. The result's `resolved` names who `slot` resolved to; an unknown name (unknown_name) or an index past the party (bad_slot) is refused with the party by index in the hint, nothing pressed."""
    vals, notes, bad = _by_name([("slot", slot, 1, f"{item} on ")] if slot is not None else [], _party_mons)
    if bad:
        return bad
    slot = vals[0] if vals else slot
    args = {"item": item, "slot": slot, "move": move, "allow_evolution": allow_evolution,
            "allow_over_cap": allow_over_cap, "reason": reason}
    return _noted(_shown(_play("use_item", args, lambda: _guard(lambda: _with_battle_hint(_get_ctx()[2].use_item(
        item, slot, move, allow_evolution=allow_evolution, allow_over_cap=allow_over_cap))))), notes)


@mcp.tool()
def use_repel(item: str | None = None, reason: str | None = None) -> dict:
    """[act] Use a Repel, Super Repel or Max Repel from the bag (the first one found when `item` is omitted): start menu, BAG, the item, USE. Done/used when one is used up (records `repel_used`); failed/no_effect with the game's message otherwise. Refused (rule_blocked, nothing pressed) when this run's rules forbid repel manipulation (`encounters.repel_manipulation: forbidden`) or the item is banned. Optional `reason` is recorded as a decision event."""
    args = {"item": item, "reason": reason}
    return _play("use_repel", args, lambda: _guard(lambda: _get_ctx()[2].use_repel(item)))


@mcp.tool()
def save_game(reason: str | None = None) -> dict:
    """[act] Save the game in-game from the overworld: start menu, SAVE (chosen by its text), YES to "save the game?" and to the overwrite question (or the WARNING about a different game file), then the game's own "saved the game" back to the overworld. A is pressed only on a recognised question with the cursor read on YES; any other text stops (interrupted/unknown_text, nothing more pressed). done/saved (`saved: true`) only when the game said it saved and the run's own battery file was written; failed/save_error, canceled, not_saved, battery_not_written or no_run_battery (the emulator was not started with this run's battery file: nothing pressed) otherwise, with `texts` seen. The save goes to this run's own battery file (runs/<run>/saves/), never another run's. A save is a safety copy, not an undo: no tool loads it. heal_at_center saves by itself; call this before a boss or before stopping. Optional `reason` is recorded as a decision event."""
    return _play("save_game", {"reason": reason}, lambda: _guard(lambda: _get_ctx()[2].save_game()))


@mcp.tool()
def set_exp_share(on: bool, reason: str | None = None) -> dict:
    """[act] Switch the key-item Exp. Share on or off: start menu, BAG, Exp. Share, USE (the game says "turned on" / "turned off"), then B to the overworld. The state is read back after (its flag, else the game's text): done/toggled with `exp_share` and `texts`, done/already when it was already so (nothing pressed), failed/unverified when the read-back did not change. Refuses (nothing pressed) with failed/no_exp_share when there is none in the bag, failed/not_toggleable when this ROM's Exp. Share is a held item (use give_item / take_item). Optional `reason` is recorded as a decision event."""
    args = {"on": on, "reason": reason}
    return _play("set_exp_share", args, lambda: _guard(lambda: _get_ctx()[2].set_exp_share(on)))


@mcp.tool()
def set_running(on: bool, reason: str | None = None) -> dict:
    """[act] Run or walk: your choice; the walk tools stay exact either way (one tile per press, every stop on its tile). A held-B ROM (kind hold_b): done/set, nothing pressed, every later walked step holds B while on. An auto-run toggle (kind auto_run_toggle, Seaglass: R, which shows "Auto Run Enabled." / "Auto Run Disabled."): taps the key, reads that message as the proof, closes it with A and ends in the overworld; when the first tap gave the other state it taps once more: done/toggled (verified_by message, `texts`), failed/unexpected_text (any other text: nothing more pressed), failed/not_closed, failed/unverified. A ROM whose toggle shows no message is tapped only when RAM knows the state (verified_by ram). done/already when it is already so; refuses with nothing pressed: failed/state_unknown, failed/no_running, failed/unknown_kind, failed/not_in_overworld. Returns `running` as the `running` tool gives it. Optional `reason` is recorded as a decision event."""
    args = {"on": on, "reason": reason}
    return _play("set_running", args, lambda: _guard(lambda: _get_ctx()[2].set_running(on)))


@mcp.tool()
def pc_deposit(slot: int | str, box: int | str, reason: str | None = None) -> dict:
    """[act] Put the party Pokemon in `slot` (its nickname, recommended, or its party index counted from 0, 0-5) into PC box `box` (a box number counted from 0, as `pc` lists them, or the box's name): travel to the nearest Pokemon Center if needed, stand at the PC, storage PC, DEPOSIT POKéMON, the slot, STORE, the box in the "Deposit in which BOX?" chooser. Every press is checked in RAM (cursor area/position, the Pokemon menu's own entry texts, the chooser's box) and the result is read back from the PC and the party (done/deposited with `box`, `box_slot`, counted from 0; records a `pc_deposit` event). RELEASE is never selected. Refuses before any press (rule_blocked or failed): a dead Pokemon outside the graveyard box (use bury), a living one into it, the last living party member (failed/last_pokemon), the last Pokemon, a full box, a bad slot or box. failed/not_discovered until `nuz discover --only pc_storage` has run at a PC. Optional `reason` is recorded as a decision event. The result's `resolved` names who `slot` resolved to; an unknown name (unknown_name) or an index past the party (bad_slot) is refused with the party by index in the hint, nothing pressed."""
    vals, notes, bad = _by_name([("slot", slot, 1, "")], _party_mons)
    if bad:
        return bad
    slot, = vals
    box = _box_in(box)
    args = {"slot": slot, "box": box, "reason": reason}
    return _noted(_shown(_play("pc_deposit", args, lambda: _guard(lambda: _get_ctx()[2].pc_deposit(slot, box)))), notes)


@mcp.tool()
def pc_withdraw(box: int | str, box_slot: int | str, reason: str | None = None) -> dict:
    """[act] Take the Pokemon in PC box `box` (a box number counted from 0, or its name), slot `box_slot` (the boxed Pokemon's nickname, recommended, or its box slot counted from 0, 0-29, row by row, 6 across, as `pc` lists it) into the party: at a Pokemon Center PC, storage PC, WITHDRAW POKéMON, the box title arrows, the slot, WITHDRAW. Verified by the PC contents and the party (done/withdrawn with `party_slot`, counted from 0; records a `pc_withdraw` event). Refuses before any press: a dead Pokemon (one at 0 HP in the box included), anything in the graveyard box (nothing leaves it), a full party, an empty slot, a bad box or slot. Optional `reason` is recorded as a decision event. The result's `resolved` names who `box_slot` resolved to; an unknown name (unknown_name) or a slot past 29 (bad_slot) is refused with the box's Pokemon by slot in the hint, nothing pressed."""
    box = _box_in(box)
    vals, notes, bad = _by_name([("box_slot", box_slot, 1, "")], lambda: _box_mons(box), "box slot")
    if bad:
        return bad
    box_slot, = vals
    args = {"box": box, "box_slot": box_slot, "reason": reason}
    return _noted(_shown(_play("pc_withdraw", args, lambda: _guard(lambda: _get_ctx()[2].pc_withdraw(box, box_slot)))), notes)


@mcp.tool()
def pc_move(from_box: int | str, from_slot: int | str, to_box: int | str, reason: str | None = None) -> dict:
    """[act] Move the boxed Pokemon at `from_box` / `from_slot` to the first free slot of `to_box` (boxes: a number counted from 0, or a name; `from_slot`: the boxed Pokemon's nickname, recommended, or its box slot counted from 0, 0-29): MOVE POKéMON, pick it up (MOVE), carry it across the box arrows, PLACE. Verified by the PC contents (done/moved with `box`, `box_slot`, counted from 0; records a `pc_move` event). Refuses before any press: moving out of the graveyard box, a living Pokemon into it, a dead one (0 HP included) anywhere else, the same box, a full target box, an empty slot. If a step fails while the Pokemon is in the cursor's hand the result says so: check `pc`. Optional `reason` is recorded as a decision event. The result's `resolved` names who `from_slot` resolved to; an unknown name (unknown_name) or a slot past 29 (bad_slot) is refused with the box's Pokemon by slot in the hint, nothing pressed."""
    from_box, to_box = _box_in(from_box), _box_in(to_box)
    vals, notes, bad = _by_name([("from_slot", from_slot, 1, "")], lambda: _box_mons(from_box), "box slot")
    if bad:
        return bad
    from_slot, = vals
    args = {"from_box": from_box, "from_slot": from_slot, "to_box": to_box, "reason": reason}
    return _noted(_shown(_play("pc_move", args, lambda: _guard(lambda: _get_ctx()[2].pc_move(from_box, from_slot, to_box)))), notes)


@mcp.tool()
def bury(slot: int | str, keep_item: bool = False, reason: str | None = None) -> dict:
    """[act] Put the dead party Pokemon in `slot` (its nickname, recommended, or its party index counted from 0, 0-5) into the graveyard box (rules `pc.graveyard_box`, default the last box) at a Pokemon Center PC; a `pc_deposit` event with why=bury. Refused (rule_blocked) for a Pokemon that is not dead. Same checks and presses as pc_deposit. One holding an item is refused (holds_item, nothing pressed, `held_item` named): `take_item` first, or `keep_item=True` to bury it with the item (no tool reaches it in the graveyard box). Optional `reason` is recorded as a decision event. The result's `resolved` names who `slot` resolved to; an unknown name (unknown_name) or an index past the party (bad_slot) is refused with the party by index in the hint, nothing pressed."""
    vals, notes, bad = _by_name([("slot", slot, 1, "")], _party_mons)
    if bad:
        return bad
    slot, = vals
    args = {"slot": slot, "keep_item": keep_item, "reason": reason}
    return _noted(_shown(_play("bury", args, lambda: _guard(lambda: _get_ctx()[2].bury(slot, _graveyard_ref(),
                                                                                    keep_item=keep_item)))), notes)


@mcp.tool()
def bench(slot: int | str, box: int | str | None = None, force: bool = False, reason: str | None = None) -> dict:
    """[act] Box the party Pokemon in `slot` (its nickname, recommended, or its party index counted from 0, 0-5) because it is over the level cap: into `box` (a number counted from 0, or a name), else the first box with room that is not the graveyard; a `pc_deposit` event with why=bench. Refused (rule_blocked) unless the Pokemon is above the current cap, unless `force=True` with a `reason` (logged as a rule_note); never a dead Pokemon (bury) or the last living one. Same presses as pc_deposit. The result's `resolved` names who `slot` resolved to; an unknown name (unknown_name) or an index past the party (bad_slot) is refused with the party by index in the hint, nothing pressed."""
    vals, notes, bad = _by_name([("slot", slot, 1, "")], _party_mons)
    if bad:
        return bad
    slot, = vals
    box = _box_in(box)
    args = {"slot": slot, "box": box, "force": force, "reason": reason}
    return _noted(_shown(_play("bench", args, lambda: _guard(lambda: _get_ctx()[2].bench(slot, box, _graveyard_ref())))), notes)


@mcp.tool()
def unbench(box: int | str, box_slot: int | str, reason: str | None = None) -> dict:
    """[act] Take a benched Pokemon (PC `box`: a number counted from 0, or a name; `box_slot`: its nickname, recommended, or its box slot counted from 0, 0-29) back into the party once the level cap has risen to or above its level; a `pc_withdraw` event with why=unbench. Refused (rule_blocked) while it is still over the cap, for a dead one (0 HP in the box included) or anything in the graveyard box; refused (cap_unknown) while caps are on but the cap cannot be read. Same presses as pc_withdraw. The result's `resolved` names who `box_slot` resolved to; an unknown name (unknown_name) or a slot past 29 (bad_slot) is refused with the box's Pokemon by slot in the hint, nothing pressed."""
    box = _box_in(box)
    vals, notes, bad = _by_name([("box_slot", box_slot, 1, "")], lambda: _box_mons(box), "box slot")
    if bad:
        return bad
    box_slot, = vals
    args = {"box": box, "box_slot": box_slot, "reason": reason}
    return _noted(_shown(_play("unbench", args, lambda: _guard(lambda: _get_ctx()[2].unbench(box, box_slot)))), notes)


def _level_cap_now():
    """The active run's level cap for the current badge count (None without a run, rules or boss data)."""
    eng = getattr(_ctx.get("recorder"), "engine", None)
    if eng is None:
        return None
    try:
        c, p, _ = _get_ctx()
        return eng.cap(eng._badges(read_state(c, p)))   # guarded: a bad read never lifts the cap above the ledger
    except Exception:  # noqa: BLE001
        return None


@mcp.tool()
def grind(move: int | str, target_level: int | None = None, max_battles: int = 20, reason: str | None = None) -> dict:
    """[act] Fight wild battles on a used area with your lead (the first party member that is not an Egg) and the one move you name (`move`: its slot counted from 0 or its name; a status move is refused), up to `target_level` (default and maximum: the level cap). grind decides nothing for you: it never reorders the party, switches, runs, heals, uses an item or sets the Exp. Share (it reads it). Refused with nothing pressed: failed/bad_move, failed/bad_max_battles, failed/no_party, failed/cap_unknown (caps on but unreadable), failed/rule_blocked (the area's encounter is unused), interrupted/party_unreadable. Between battles: done/target_reached, done/max_battles, interrupted/fainted_member (bury it), interrupted/status (the lead is asleep or frozen, or a member gained a status during this call; a status it had when you called is your call), interrupted/no_pp (the chosen move), or a find_encounter stop. Inside a battle it hands the open battle back, nothing more pressed, with the `preview` that caused it: interrupted/danger (a foe hit or crit can KO the lead at the preview's upper bound, or a damage is unknown; the hint names the moves), interrupted/cap_limit (the next KO would take the lead, or anyone while the Exp. Share is on or unread, over the cap), interrupted/cap_unknown, interrupted/move_blocked (the chosen move is blocked or fails now), interrupted/trainer_battle, interrupted/turn_limit. Play it with battle_turn. Any other battle result (a learn-move prompt, an evolution, a loss) is returned as it is, unanswered. Returns `battles`, `turns`, `target`, `cap`, `lead` {name, before, after, gained_exp, exp_per_battle, battles_to_target}, `exp_share` (as read) and records a `grind_session` event. Optional `reason` is recorded as a decision event."""
    args = {"move": move, "target_level": target_level, "max_battles": max_battles, "reason": reason}
    def run():
        cap = _level_cap_now()
        eng = getattr(_ctx.get("recorder"), "engine", None)
        if cap is None and eng is not None and eng.rules.level_cap_enabled:
            return {"status": "failed", "reason": "cap_unknown", "goal": {"type": "grind"},
                    "hint": "the rules have level caps on but the current cap could not be read; nothing pressed"}

        def check(tool, a):
            if eng is None:
                return None
            try:
                c, p, _ = _get_ctx()
                return eng.check(tool, a, read_state(c, p))
            except Exception as e:  # noqa: BLE001 - fail closed
                return f"rule_check_failed: the rules could not be checked ({type(e).__name__}: {e}); nothing was pressed"
        return _with_battle_hint(_get_ctx()[2].grind(move, target_level, cap, max_battles, check=check))

    return _shown(_play("grind", args, lambda: _guard(run)))


@mcp.tool()
def buy(item: str, qty: int = 1, town: str | None = None, confirm: bool = False, reason: str | None = None) -> dict:
    """[act] Buy `qty` (1-99) of `item` at a Pokemon Mart: travel to the nearest Mart if you are not in one, stand in front of a clerk, BUY, the item in the clerk's live list, the quantity, then YES only when the shop's prompt names the item and shows exactly quantity x the item's price. Money and the bag are read back (done/bought with `money`, `qty_in_bag`; records a `bought` event). Refuses before pressing: unknown_item, bad_quantity, not_enough_money, not_sold_here (no clerk of this Mart sells it in any shop variant, or it is not in the live list: lists grow with badges), rule_blocked for banned items. A prompt that differs is backed out (interrupted/price_mismatch, nothing spent). Seaglass has several shop variants per clerk: the live list is the truth. `town`: the Mart to buy at (a town, "<town> mart" or its map "g.n"); without it the nearest whose clerk sells the item. `confirm`: go ahead on a way that crosses an unused area's encounter tiles. Optional `reason` is recorded as a decision event."""
    args = {"item": item, "qty": qty, "town": town, "confirm": confirm, "reason": reason}
    return _play("buy", args, lambda: _guard(lambda: _get_ctx()[2].buy(item, qty, town=town, confirm=confirm)))


@mcp.tool()
def sell(item: str, qty: int = 1, confirm: bool = False, reason: str | None = None) -> dict:
    """[act] Sell `qty` of `item` from the bag to a Mart clerk (SELL opens the bag in sell mode): YES only when the offer equals quantity x the item's price / the ROM's sell divisor (a quarter here). Money and the bag are read back (done/sold, records a `sold` event). Refuses before pressing: key items, HMs, items without a price (not_sellable), more than the bag holds (not_in_bag). interrupted/menu_desync when the bag cursor is not on that item (nothing sold, the shop closed with B): check `bag`, then call again. `confirm`: go ahead on a way that crosses an unused area's encounter tiles. Optional `reason` is recorded as a decision event."""
    args = {"item": item, "qty": qty, "confirm": confirm, "reason": reason}
    return _play("sell", args, lambda: _guard(lambda: _get_ctx()[2].sell(item, qty, confirm=confirm)))


@mcp.tool()
def nickname(name: str, reason: str | None = None) -> dict:
    """[act] Type `name` on the open naming keyboard and confirm it (answer yes to the game's "Give a nickname to the captured X?" prompt with answer_prompt first). The keyboard's character grids come from the ROM; every cursor move is read back from RAM (a dropped press is re-planned), A is pressed only on the target cell, and the name buffer is checked after every letter (a wrong one is deleted and retyped); then START and A on OK. Refuses before pressing: failed/not_on_keyboard, unsupported_character (the result lists the keyboard), too_long (the screen's limit, at most 12 stored on an expansion ROM, 10 on vanilla), name_taken or rule_blocked (nicknames are unique across the ledger, party, PC and the fallen). The result's `what` says what the keyboard named (pokemon, player, box; from the ROM template): the player's own name (new-game intro) skips the Pokemon rules, is checked against the player name and records no `nickname` event. Done/named records a `nickname` event for a Pokemon; done/named_unverified (the keyboard closed but the name does not read back yet: check `team`; the hint says when the kind was unreadable) records none; the result carries the run's naming `theme` (guidance, not checked). Optional `reason` is recorded as a decision event."""
    args = {"name": name, "reason": reason}
    return _play("nickname", args, lambda: _guard(lambda: _with_theme(_get_ctx()[2].nickname(name))))


@mcp.tool()
def interact(direction: str | None = None, reason: str | None = None) -> dict:
    """[act] Face direction (up/down/left/right, lowercase; default the current facing) and press A on whatever is there, then advance any dialogue until it ends or a prompt opens. Returns {status, reason, ...} with the text seen. Optional `reason` is recorded as a decision event."""
    return _play("interact", {"direction": direction, "reason": reason}, lambda: _guard(lambda: _with_battle_hint(_get_ctx()[2].interact(direction))))


@mcp.tool()
def advance_dialog() -> dict:
    """[act] Press A through the open dialogue until it closes or a choice prompt opens; stops (step_budget) after 20 presses with no new text. An Egg's hatch: it pages "Oh?", then waits through the hatch scene pressing nothing and stops at interrupted/hatch_nickname_prompt (answer with answer_prompt); on a ROM where the scene is not discovered yet it stops at interrupted/egg_hatching with the steps to do by hand. Returns {status, reason, ...} with the text seen."""
    return _play("advance_dialog", {}, lambda: _guard(lambda: _with_battle_hint(_get_ctx()[2].advance_dialog())))


@mcp.tool()
def choose(option: int, reason: str | None = None) -> dict:
    """[act] Pick an option in the open prompt menu; option is the menu index counted from 0 (0 = top entry). Returns {status, reason, ...} after the selection resolves; interrupted/naming_keyboard when it opened the naming keyboard (call nickname). Optional `reason` is recorded as a decision event."""
    return _play("choose", {"option": option, "reason": reason}, lambda: _guard(lambda: _with_battle_hint(_get_ctx()[2].choose(option))))


@mcp.tool()
def battle_preview() -> dict:
    """[look] Damage numbers for the current battle, read-only (presses nothing; refuses with {"error": ...} outside a battle). `mine` and `theirs` list each side's known moves: minPct/maxPct as % of the target's max HP (`ko` accounts for its current HP), `expected_pct` (average roll x hit chance x chance to act, the number to compare moves by), ko text, hit and crit_chance, `no_effect` (the reason: a type immunity or an ability such as Water Absorb) on a move that does nothing (0%), `critMaxPct` (max roll on a crit) and secondary `effects`; against a Pokemon underground, in the air or underwater (Dig, Fly, Dive) a row may have `misses` (it cannot reach it if it moves first), `hidden_x2` (its numbers are doubled: its move reaches that state for double and it moves first, or it is the foe's move against your hidden Pokemon) or `x2_if_you_move_first` {minPct, maxPct, critMaxPct} (the order is uncertain: the doubled numbers if you move first, and `ko` adds the KO they make); a move whose hit count the game rolls (2-5 hits) has `hit_count` [fewest, most]: minPct assumes the fewest, maxPct, critMaxPct and ko the most, expected_pct the average count; a hit that would KO but leaves the target at 1 HP has `survives_at_1` (Sturdy or a Focus Sash at full HP, every fact read: that one hit cannot KO, and `ko` says so; a second hit, a multi-hit move or a Mold Breaker-type attacker still KOs) or `may_survive_at_1` (a Focus Band, or the attacker's ability unread: `ko` says "unless", still counted as a KO); blocked or useless moves say why; a status move has `works` (true, false, or "unknown" when its effect is not modelled: never count on it) and `why`. In a wild battle `catch` lists each ball's odds, or is {"refused": ...} with the rules engine's own refusal when `catch` would be refused (area used, dupe, not counted, run over). A catch gives exp as a KO does (to whoever fought the foe and, with the Exp. Share on, half to the rest): `exp_over_cap` {members: [{name, level, cap, exp_to_next, gain_up_to, from (the foe), passes_cap}], note} appears in every battle (wild or trainer, single or double) when one KO of a living foe could take a living member past the level cap (then it is benched): who gains is the whole party with the Exp. Share on, else the Pokémon on the field; gain_up_to is an upper bound (no double-battle split); its note says what you can do. It only informs. In a wild battle with balls the same note is `catch_level_cap`, a catch giving exp as a KO does; catching is never refused for it. A move row or a catch row may carry a `note`, and a move whose power cannot be known has `damage: "unknown"` and no numbers (every move does when the ROM's move data is not verified: see its `note`); one whose damage the game's rule fixes (OHKO moves, Super Fang, Endeavor, Psywave) has those numbers, and one that returns damage taken (Counter, Mirror Coat, Metal Burst, Bide) has only `maxPct` with `bound: true` (at most that) and `why`. `order` says who moves first with the assumed moves and why (speed, priority, Trick Room, Stall / Lagging Tail); `speed` is the plain speed comparison; `order.priority` lists every move of either side outside priority 0 (Prankster, Gale Wings, Triage, Grassy Glide included) with the other side's moves it goes before or after, or why it fails (Psychic Terrain against a grounded target, Queenly Majesty, Fake Out after its user's first turn), and such a row has `priority`. `act` is each side's chance to act this turn (sleep, paralysis, confusion, flinch); yours is the worst case over the foe's moves that go first and can flinch you (Fake Out on its first turn: 0), each named in `reasons`; the foe's names your moves that would flinch it. `boosts` are the non-zero stat stages per side ({"you": {"atk": -1}, ...}; absent when none). `conditions` are the statuses, screens, hazards and locks the tracker inferred from battle text and RAM; `field` is weather and terrain. `end_of_turn` is the residual damage and healing expected after the moves. `warnings` flags things that change the call (a foe about to heal, a move lock, uncertain stats, a foe priority move that goes first and flinches you or can KO you; a switch-in's `warning` repeats the KO one). Read `switch_ins` before a switch: per living bench Pokemon {slot, name, hp (after entry hazards), entry (with hazards on your side: damage, lines, status, speed it takes on coming in), theirs (the foe's moves against it at that HP, with the entry status and Speed drop, stat stages otherwise zero), first (who moves first the turn after), warning (it faints on entry; one foe hit, or a crit, can KO it; or a foe move's damage against it is unknown, or the foe's moves are unread: never safe)}. The foe's moves come from RAM and its EVs are inferred, so treat its numbers as estimates. In a double or partner battle the result has `format`, `seats` and, per position, `mine` {left, right: rows per move with `screen`, `needs_target`, `spread` and `vs` per target it can hit}, `theirs` {foe_left, foe_right: each foe move vs each of ours}, `partner` (partner battles: its moves, not ours), `switch_ins`, `order` (by effective speed; `tie: true` on battlers of equal speed, which the game orders at random; `priority` lists a battler's moves outside priority 0, which go before every lower priority whatever the speed), `field` (weather, terrain, screens per side, Trick Room from the battle text, as in singles: `field_known` false and a "field unknown" note when nothing was tracked), `warnings` (including the two foes together KOing one of ours) and `notes`. Damage against your Pokemon is always the full number (a spread move's reduced number is the extra `spreadPct`); your spread move against the foes shows the reduced number while it hits two or more (`fullPct` is the full one, which applies if the other target faints first; `fullPct_x2_if_you_move_first` its double against a hidden foe). A move row with `refused` opens a target screen not discovered for this ROM (battle_turn refuses it). Row keys to act on: `ability_unmodelled` (an ability the calc does not know) gives a foe row, and our row against our own ally, `could_be_up_to` / `crit_could_be_up_to`: judge KOs by these bounds, not maxPct (`ko` and `warnings` do); `ability_applied` names a ROM ability already in the numbers. `if_used` on a foe setup move: its best hit, speed and boosts after it, judged against you. `self_damage_pct` (recoil, contact chip), `self_damage_on_miss_pct` (a crash on a miss) and `confusion_self_hit` are damage to your own Pokemon: count them. `grows` / `grows_to` / `next_hit` / `power_assumed`: a move whose power changes; our growing move can out-damage its row's maxPct by `grows_to` (mind a catch target). `no_pp` (a foe move at 0 PP, numbers kept), `fails` (why it fails now); `foe_struggle` with a `struggle` row: the foe has no PP left and will use Struggle. `weather_uncertain`: the weather may be suppressed, the numbers are the worse case. Unknown damage, or unread foe moves, are never safe. Choose moves from these numbers, then call battle_turn."""
    def run():
        out = _get_ctx()[2].battle_preview()
        _recorder().saw_preview(out)        # a KO on the battle's first turn has no other prediction
        return out
    return _guard(run)


@mcp.tool()
def battle_turn(action: dict, reason: str | None = None) -> dict:
    """[act] Make one battle decision and press through the resulting text.
    Single battle: {"move": 0}. Double battle: {"orders": [{"pos": "left", "move": 1, "target": "foe_right"}, {"pos": "right", "switch": 4}]} (an item order: {"pos": "left", "item": "Potion", "target": 2}). A party slot (`switch`, an item's `target`) counts from 0, as every index in every tool does (`team`, get_state, the field and PC tools); name the Pokemon by nickname instead ({"switch": "Harpoon"}, {"item": "Potion", "target": "Buoybell"}); the result's `resolved` names who each slot resolved to, and an unknown name (unknown_name) or an index past the party (bad_slot) is refused with the party by index in the hint, nothing pressed.
    action is exactly one of: {"move": 0-3} (a move slot of your active Pokemon, counted from 0 in the order battle_preview's `mine` and `team` list the moves), {"switch": 0-5 or nickname} (a party slot from the `party` list, counted from 0, never the one on the field: from the action menu it switches voluntarily; at the party menu that "Use next POKéMON?" or a faint opens (interrupted/choose_switch) it sends that slot out; slots then follow the menu's order, which can differ from the party order after a switch, so take the slot from the `party` list in the choose_switch result, never from an earlier get_state or preview. Never a fainted or active slot; a slot dead by the rules is refused (rule_blocked) whatever its HP reads; nothing is pressed if the menu is not as expected; read the preview's `switch_ins` first: the foe hits the incoming Pokemon this turn), {"run": true} (wild battles; refused with nothing pressed in a known trainer battle; allowed while the battle kind cannot be read, where in a trainer battle the game itself says no), {"advance": true} (press A through battle text, e.g. the intro after a battle starts, up to the action menu), {"item": name, "target": 0-5 or nickname} (use a bag item, by its in-game name, if the rules allow items in battle: medicine (potions, status cures) on the party slot `target` (counted from 0 as for switch: 0 is the first `party` slot, so the 6th Pokemon is 5; or its nickname; the in-battle menu's own order is matched by personality), or an X item / Guard Spec. / Poké Doll on the active Pokemon with no target; it spends the turn and the foe moves. Refused with nothing pressed: unknown_item, not_in_bag, needs_target, bad_slot, dead (0 HP: no Revive either), not_usable (no battle use, a ball: use catch, or an Ether-type item that asks for a move), bad_action (a target for an item that takes none), and rule_blocked when the rules ban it or allow no items in battle. failed/no_effect when the game says it won't have any effect: back at the action menu, the item kept and the turn not spent. A used item comes back as `item_event` (item_used, HP before and at the end of the call)), or {"evolution": "allow"|"cancel"} (answer an evolution scene it stopped at: allow lets it evolve, cancel presses B to stop it; the scene's packet shows the stats and moves before and after, and cancelling is permanent for that level-up).
    Stops at the next decision: done/turn with the next preview as state_summary (same fields as battle_preview, including `boosts`: non-zero stat stages per side; minPct/maxPct are % of the target's max HP, `ko` accounts for its current HP) when the action menu is back; done/battle_won|battle_lost|ran|caught|foe_fled when the battle ends (state_summary is the overworld state), or done/outcome_unknown when it ended but how could not be read (logged as unknown, never as a loss); interrupted/choice_prompt with prompt_kind and text for a prompt (learn_move: call learn_move; use_next, nickname, shift: call answer_prompt); interrupted/evolution with a packet; interrupted/choose_switch at the party menu; interrupted/unknown_screen when the screen is not recognised (nothing is pressed); interrupted/double_battle_unsupported in a wild double battle or one beside a partner (nothing pressed: call ask_user, never press_buttons); failed with a reason (not_my_turn, illegal_action, bad_action, menu_desync, not_discovered, timeout) when nothing or only the cursor moved; failed/move_refused when the game refused the move (its text is in the hint; never retried); failed/trapped when the game refused a switch (a trapping move or ability); failed/switch_unconfirmed when the party menu closed but the chosen Pokemon never showed as active (check get_state before acting). A result whose hint is not the battle text carries `lines`, the battle pages the call read (a failed call's too: what the game showed before it stopped); a KO whose move page was never read names the move from PP, an Encore/Choice lock or the last move, said in the hit's `move_source`. `retried: true` means a dropped move press (no battle text after it) was pressed once more; when the turn played and the next turn's move menu ended up open, one B (the menu's own back) gives done/turn at the action menu; if B does not bring it back, failed/menu_desync still carries the turn's `hits` and HP and nothing more is pressed. Battle tools return to the Fight/Bag menu themselves from an open move menu or battle bag (one B per menu level, read back after each; failed/menu_desync if it does not appear), so never use press_buttons for that; the party menu, prompts and text get no B. With every move at 0 PP, {"move": any slot} presses FIGHT and the game uses Struggle (`struggle: true`). Under Encore (battle_preview warns: must use X) FIGHT opens no move menu: {"move": any slot} plays the turn with the locked move, done/turn with `forced` {move, asked, note}; in a double battle order the locked move's slot (others are refused when the lock is known) and done/turn has `forced` {positions, note}. new_events lists level-ups, learned moves, evolutions and battle_end. Optional `reason` (1-3 sentences: why this move over the others, from the preview numbers) is recorded as a decision event with the preview.
    Trainer double battles (get_state's `battle.format` is "double"; a walking tool's trainer_ahead stop with `double: true` says one is coming): call battle_preview first. One call carries one order for each of your Pokemon that gets an action menu this turn (the form at the top). Each order is {"pos": "left"|"right"} plus exactly one of "move": 0-3 (+ "target"), "switch": 0-5, or "item": name (+ "target": party slot 0-5); slots count from 0 as above, or are the Pokemon's nickname ({"pos": "right", "switch": "Harpoon"}). A move's `target` ("foe_left", "foe_right", "ally" or "self") is required exactly when its preview row has `needs_target: true` (the game opens the target picker this turn) and must be one of the row's `vs` keys; otherwise leave it out (if given, it must be the one Pokemon the move will hit). Leave out a position that is empty or gets no menu (recharge, a locked move, Bide). The single forms ({"move": n} and the rest) are refused in a double battle (bad_action) and `orders` in a single battle; {"advance": true} works in both. Every order is checked before any press: failed/illegal_action with `refused` [{pos, reason, hint}] (bad_action, illegal_action, rule_blocked or not_discovered: a missing or extra order, a foe's position, an empty move slot, 0 PP, a move blocked by Disable, Taunt, Encore or a Choice lock, a move whose target screen is not discovered, a wrong or missing target, a fainted, Egg or on-field switch slot, a slot ordered twice, a Pokemon dead by the rules on the field, whose only order is a switch) and nothing pressed; the rules engine refuses the same way (rule_blocked, naming the order's position). Orders are entered left, then right. If one fails after another was entered, the tool backs out with B through screens it has identified (read back after each) and the result has `entered`, `held` (the orders the game still holds), `unknown` (those it could not tell; only when any) and `at` ({pos, phase} now); every other failed or interrupted result after orders were entered also has `held` and, when any, `unknown` (none held once the turn's text was paged). A call made at the right's action menu while the left can act first takes the left's held order back with B; failed/menu_desync if the game keeps it (call ask_user). failed/move_refused: the game refused an order (the position, the move and the game's text in the hint); the tool pages that text with one A, reads the seat's menu back and backs out to your first action menu, so the refused order is not held and `held` is normally []; if no menu came back, `held` and `unknown` say what the game may still hold. failed/no_effect: an item would have no effect (the item kept, the turn not spent). done/turn adds `format`, `entered`, `item_events`, `switched_in` {pos: {nickname, personality}} and `actives` {pos: personality}; `hits` carry `attacker_pos` and `target_pos` (one hit per target of a spread move), faint events carry `pos`. No B is pressed to leave a move menu or bag in a double battle: battle_turn needs one of your action menus (else not_my_turn, nothing pressed). When one of yours faints: interrupted/choose_switch with `position` (the position whose party menu is open) and `empty` (positions that will stay empty: no Pokemon left to send); {"switch": n} fills that position (with two empty positions the game asks for the other next: another choose_switch); a Pokemon already on the field or already sent to the other position is refused, nothing pressed."""
    act, notes, bad = _battle_names(action)
    if bad:
        return bad
    return _noted(_play("battle_turn", {"action": act, "reason": reason}, lambda: _guard(lambda: _get_ctx()[2].battle_turn(act))), notes)


@mcp.tool()
def catch(ball: str, reason: str | None = None) -> dict:
    """[act] Throw a ball at the wild Pokemon: opens the bag, goes to the Poke Balls pocket, selects `ball` by its in-game name (e.g. "Poké Ball") and uses it. Needs the action menu of a wild battle and that ball in the bag; from an open move menu or battle bag it returns to the Fight/Bag menu itself first (one B per menu level, read back after each; failed/menu_desync if it does not appear), so never press_buttons for that; refuses trainer battles, and battles whose kind cannot be read (illegal_action, nothing pressed). Stops like battle_turn: done/turn if it broke free (next preview), done/caught when caught, interrupted/choice_prompt for the nickname prompt (answer with answer_prompt), failed/not_discovered if the bag is not yet discovered for this ROM (nothing pressed); failed/menu_desync when the bag cursor did not land on that ball (nothing thrown; the bag may still be open: check get_state); interrupted/double_battle_unsupported in a wild double battle or one beside a partner (nothing pressed: call ask_user); a trainer double battle is refused like any trainer battle (illegal_action, nothing pressed). The Nuzlocke rules engine refuses the throw (rule_blocked, nothing pressed) when the encounter's area is used, it is a dupe, it does not count (not_counted: no Poké Balls received yet), the ball is in the rules' banned_items, or the run is over, and with rule_check_failed when the rules cannot be checked (e.g. no encounter verdict for this battle): fail closed, nothing pressed; the result's `rules` block says what it decided. A catch gives exp as a KO does: when it could take a member past the level cap the result carries `level_cap` (the preview's `catch_level_cap`, read before the throw); that is a note, never a refusal. Optional `reason` is recorded as a decision event."""
    return _play("catch", {"ball": ball, "reason": reason}, lambda: _guard(lambda: _get_ctx()[2].catch(ball)))


@mcp.tool()
def learn_move(forget: int | None, reason: str) -> dict:
    """[act] Answer the open "Delete a move to make room for X?" prompt. forget is the move slot to replace, counted from 0 (0-3, in the order `team` and battle_preview list the moves), or None to keep the current moves and skip the new one; None also answers an open "Stop learning X?" (yes, stop), where a slot is refused with nothing pressed. Before choosing, read the prompt packet from the previous result: the new move's coverage against the foe types you expect, STAB, fit with the Pokemon's attack/special stats, what the other moves already cover, and the moves it will learn later. Then give a 1-3 sentence `reason`; it is recorded in the event log. HM moves cannot be forgotten (failed/forget_refused: the forget screen is still open; its hint says how to get back to the prompt and pick another slot or None). In battle it stops like battle_turn: done/turn or battle end after the text, or interrupted/choice_prompt if another prompt follows; None logs move_skipped only once "did not learn X" shows (else interrupted/unexpected_text, nothing more pressed); outside a battle (TM, Rare Candy) it ends done/replaced or done/skipped, or, when a Rare Candy's learn goes on, interrupted/learn_move (another level-up move), interrupted/evolution_learn_move (with `packet` and `move`: call learn_move again) or interrupted/evolution_learn_refused (call ask_user), and its result carries an `evolution` event when the learn went on into an evolution (stopped, with a note, when the use_item that raised the question had allow_evolution=False). On the forget screen it presses Down, Down, Up, Up (or Up, Up, Down, Down near the bottom) to find its cursor, then moves to the slot; failed/menu_desync (no A on a move; the hint says what was pressed and gives the hand steps) when it cannot; move_learned is logged from the party's moves, also when you finish by hand, and `warning` says so if another move than the slot's was forgotten; failed/not_discovered (nothing pressed) when the forget screen itself is not yet discovered; a forget screen an earlier call left open is finished by learn_move(slot) from where its cursor is. Outside a battle it answers only an Egg hatch's "nickname the newly hatched X?" (after advance_dialog's interrupted/hatch_nickname_prompt): yes opens the naming keyboard (interrupted/naming_keyboard: call nickname), no goes back to the field; failed/not_discovered (nothing pressed, the hand steps in the hint) where this ROM's hatch scene is not discovered. It works the same in a trainer double battle; interrupted/double_battle_unsupported if the text after it leads into a wild double battle or one beside a partner (call ask_user)."""
    def run():
        ex = _get_ctx()[2]
        st = read_state(*_get_ctx()[:2])
        # an evolution scene (after a battle, or a field one use_item handed to the actor) reads as "unknown" but its
        # question is the actor's; otherwise outside a battle it is a TM or Rare Candy: the field's own question.
        # _battle, not .battle: never builds the actor here, so an actor that cannot be built does not raise.
        # A battle's forget screen left open by an earlier call is not "battle" either: it is the actor's (tides-04 e001350)
        b = ex._battle
        if st.mode != "battle" and not (b is not None and (b.in_evolution_scene() or b.owns_forget_screen())):
            return ex.field_learn_move(forget)
        return ex.scene_learn_move(forget, reason)
    return _play("learn_move", {"forget": forget, "reason": reason}, lambda: _guard(run))


@mcp.tool()
def answer_prompt(answer: str, reason: str = "") -> dict:
    """[act] Answer a battle yes/no prompt that has no tool of its own: "Use next POKéMON?" (use_next), "Give a nickname to the captured X?" (nickname), "Do you want to change POKéMON?" (shift). answer is "yes" (A) or "no" (B); `reason` is a short note for the log. Refuses (pressing nothing) when no such prompt is open, and for learn-move prompts, which belong to learn_move. After the answer it continues like battle_turn and stops at the next decision, prompt, party menu (choose_switch), the naming keyboard (interrupted/naming_keyboard after yes to the nickname prompt: call nickname) or the end of the battle. Outside a battle it answers only an Egg hatch's "nickname the newly hatched X?" (after advance_dialog's interrupted/hatch_nickname_prompt): yes opens the naming keyboard (interrupted/naming_keyboard: call nickname), no goes back to the field; failed/not_discovered (nothing pressed, the hand steps in the hint) where this ROM's hatch scene is not discovered. It works the same in a trainer double battle (a party menu then stops as battle_turn's choose_switch, with `position`); interrupted/double_battle_unsupported in a wild double battle or one beside a partner (nothing pressed: call ask_user)."""
    return _play("answer_prompt", {"answer": answer, "reason": reason}, lambda: _guard(lambda: _get_ctx()[2].answer_prompt(answer, reason)))


@mcp.tool()
def choose_party(slots: list[int | str], reason: str | None = None) -> dict:
    """[act] Pick who fights on the party screen a battle beside a partner opens first (it shows CONFIRM under the party; the Mossdeep Space Center battle with Steven): `slots` are 1 to 3 different party members (nicknames, recommended, or party indices counted from 0, 0-5) in fighting order, the first leads; pick fewer than 3 when fewer can fight. Each is chosen by ENTER in its submenu, read back in RAM, then CONFIRM (done/chosen with `chosen` [{slot (from 0), nickname, personality}]). Never presses B or CANCEL. Refused with nothing pressed: not_live_checked (battles beside a partner are not live-checked yet: only a test run may use it; call ask_user), bad_action (not 1 to 3 different slots), illegal_action (an empty slot, an Egg or 0 HP), not_choose_screen (that party screen is not open), not_discovered, and rule_blocked for a Pokemon dead by the rules. Any unexpected screen stops with nothing more pressed (failed/menu_desync, no_enter: the submenu shows NO ENTRY, too_many), with `chosen` so far: call ask_user, never press_buttons. Optional `reason` is recorded as a decision event. The result's `resolved` names who each slot resolved to; an unknown name (unknown_name) or an index past the party (bad_slot) is refused with the party by index in the hint, nothing pressed."""
    vals, notes, bad = _by_name([("slots", v, 1, "") for v in slots] if isinstance(slots, list) else [], _party_mons)
    if bad:
        return bad
    slots = vals if isinstance(slots, list) else slots
    args = {"slots": slots, "reason": reason}
    return _noted(_shown(_play("choose_party", args, lambda: _guard(lambda: _get_ctx()[2].choose_party(slots, reason or "")))), notes)


# -- read-only lookups (not recorded, work without an active run or emulator) ---------------------------
def _lookup_env(need_bag: bool = False):
    """(Extracted, ledger | None, state | None, rules | None, bag | None) for the lookup tools. Run fields are
    None without an active run; state and bag are None without a reachable emulator (or an undiscovered bag)."""
    from pipeline import paths
    from pipeline.nuzlocke import lookups
    from pipeline.run.context import active_run

    run = active_run()
    rom_id = run.rom_id if run else os.environ.get("NUZ_ROM_ID")
    if not rom_id:
        raise ProfileError("no ROM: start a run or set NUZ_ROM_ID")
    ext_dir = paths.rom_dir(rom_id) / "extracted"
    ex = _ctx.get("lookup_ex")
    if ex is None or ex.dir != ext_dir:
        ex = _ctx["lookup_ex"] = lookups.Extracted(ext_dir)
    ledger = rules = None
    if run:
        from pipeline.nuzlocke.engine import RulesEngine
        from pipeline.nuzlocke.rules import load_rules

        try:
            engine = _recorder().engine     # the run's one engine, the one the play tools use
        except Exception:  # noqa: BLE001 - no emulator: no recorder can be built
            engine = None
        if engine is None:       # fold the events fresh
            engine = RulesEngine(run.dir, load_rules(run.dir), ext_dir)
        ledger, rules = engine.ledger, engine.rules
    state = bag = None
    gen = None
    try:
        from pipeline.battle.mechanics import rules_for

        r = rules_for(load_profile(rom_id))
        gen = None if r.get("assumed") else int(r["gen"])
    except Exception:  # noqa: BLE001 - no profile: the gen stays unknown
        pass
    try:
        c, p, _ = _get_ctx()
        state = read_state(c, p)
        if need_bag:
            from pipeline.nuzlocke.lookups import bag_counts
            from pipeline.state.bag import read_bag

            bag = bag_counts(read_bag(c, p, ex.items))     # None when no pocket is discovered
    except Exception:  # noqa: BLE001 - lookups work without the emulator
        pass
    return ex, ledger, state, rules, bag, gen


def _live_kwargs(live: str, ex, state) -> dict:
    """The live reads bag/team/pc need beyond the game state: {} without a reachable emulator (the lookup then
    answers {error: "no emulator"})."""
    if state is None:
        return {}
    from pipeline.rom.tables import RomTables
    from pipeline.state.bag import pocket_flags, read_bag
    from pipeline.state.storage import read_storage

    c, p, exe = _get_ctx()
    if live == "area":      # area_info: the TM/HM and Key Items pockets; without a readable bag it answers by badge alone
        try:
            return {"bag": read_bag(c, p, ex.items), "bag_flags": pocket_flags(p)}
        except Exception:  # noqa: BLE001
            return {}
    if live == "bag":
        return {"contents": read_bag(c, p, ex.items), "flags": pocket_flags(p)}
    tables = _ctx.get("lookup_tables")
    if tables is None:
        tables = _ctx["lookup_tables"] = RomTables(exe.rom, p)
    if live == "team":
        return {"tables": tables}
    return {"storage": read_storage(c, p, ex._load("species")), "tables": tables}


def _lookup(fn_name: str, need_bag: bool = False, live: str | None = None, **kw) -> dict:
    """Run a lookups.* function; never raises to the agent."""
    try:
        from pipeline.nuzlocke import lookups

        ex, ledger, state, rules, bag, gen = _lookup_env(need_bag)
        if need_bag:
            kw["bag"], kw["gen"] = bag, gen
        if live:
            kw.update(_live_kwargs(live, ex, state))
        if fn_name == "find_item" and state is not None and getattr(state, "flags", b""):
            kw["flag_set"] = state.flag
        return getattr(lookups, fn_name)(ex, ledger, state, rules, **kw)
    except Exception as e:  # noqa: BLE001
        return {"error": f"{type(e).__name__}: {e}"}


@mcp.tool()
def bag(pocket: str | None = None) -> dict:
    """[look] What you carry, by pocket (Items, Poké Balls, TM/HM, Berries, Key Items): each item with its quantity and a one-line effect ("heals 20 HP", "teaches Surf", HMs say whether the badge for field use is owned). Pockets named only from the game's table order carry `unverified: true`; undiscovered pockets are listed under `not_discovered`. `pocket` limits it to one. Needs the emulator. Read-only, not recorded."""
    return _lookup("bag", live="bag", pocket=pocket)


@mcp.tool()
def team() -> dict:
    """[look] Your party in full, slot by slot (`slot` counted from 0, the index every tool takes): nickname, species, types, level, EXP to the next level, HP, status, nature, ability, held item with its effect, moves (type, category, power, accuracy, PP), stats, IVs, EVs, shiny, and the Nuzlocke standing (dead, over the level cap, how and where it was obtained; a white-out's revived party still shows dead). An Egg shows `egg` and `hatch` (about how many steps it still needs). After a lost run it adds `run_over`. Needs the emulator. Read-only, not recorded."""
    return _lookup("team", live="team")


@mcp.tool()
def exp_share() -> dict:
    """[look] Whether you have the Exp. Share and whether it is on: {have, on, kind, source}. kind is party (a key item switched with set_exp_share: every party Pokemon gets EXP while on), held (the old held item: on means a party Pokemon holds it), none (no such item in this ROM) or unknown (not extracted); on is null when it cannot be read and `source` says why. Needs the emulator. Read-only, not recorded."""
    return _guard(lambda: _get_ctx()[2].exp_share())


@mcp.tool()
def running() -> dict:
    """[look] Whether this ROM can run and whether running is on: {available, kind, key, on, source}. kind is hold_b (on is your set_running choice), auto_run_toggle (a key toggles it; on is read from RAM when known (Seaglass: a save-block flag), else from the game's own message the last time the key was pressed (set_running, press_buttons or a walk that met it), which lives in this server's memory, so a restart forgets it), none, or unknown (the profile does not say). on is null when it cannot be known and `source` says why. Running does not change the walk tools' stops. Needs the emulator. Read-only, not recorded."""
    return _guard(lambda: _get_ctx()[2].running())


@mcp.tool()
def pc(box: str | None = None) -> dict:
    """[look] PC storage: the current box, every box (`box`, counted from 0) with its name and Pokémon (`slot`, counted from 0), which box is the graveyard (rules.yaml `pc.graveyard_box`, default the last box) and counts. `box` (a box number counted from 0, or a name) returns that box with every field `team` has (HP and status as stored in the box; a boxed Pokémon at 0 HP counts as dead and is never withdrawn). Needs the emulator. Read-only, not recorded."""
    return _lookup("pc", live="pc", box=box)


@mcp.tool()
def area_info(area: str = "here") -> dict:
    """[look] Reference for an area (id such as "route-102", its name, or "here" for the current map). Read-only, not recorded. Returns its maps, whether its one encounter is used (with a run), and per method (land, water, hidden, old_rod, good_rod, super_rod, rock_smash): `open` (now) or `opens` (what it needs: HM + badge for Surf/Rock Smash, the rod), the species grouped by evolution family with each family's chance %, level range, `new` (family not yet caught) and `odds_new`: the chance % of each family that is still new, renormalised after the dupes clause (empty and `all_caught` when nothing new remains; null with `unknown: ["odds_new"]` when the slots have no chances, as for `hidden`). Also gifts and static Pokemon there; a gift with `choice` is one of several (`starter`: the starter pick), one with `flag` is a map object there only while its hide flag is clear (`shown` with the emulator). Run-state fields are left out without an active run. Unknown names return {error, did_you_mean}."""
    return _lookup("area_info", live="area", area=area)


@mcp.tool()
def species_info(name: str) -> dict:
    """[look] Reference for a species by name (or id): types, base stats, abilities, catch rate, evolution family with each member's evolutions, level-up moves up to the current level cap, TM/tutor moves, where it can be found (areas, methods, chances), gifts and statics, and (with a run) whether its family is caught or dead. Read-only, not recorded."""
    return _lookup("species_info", name=name)


@mcp.tool()
def boss_info(name_or_id: str, vs_party: bool = False) -> dict:
    """[look] `vs_party=True` adds `matchup` (each foe against each living party member: best hits both ways, who is faster) and `exp` (the exp the whole team could give each member, against the level cap); it needs the emulator, else `matchup: {error}`. A boss trainer (gym leader, rival, admin, Elite Four, champion) by name or id: team with levels, moves, items and abilities, the segment, the level cap and where to find them. A name shared by several fights returns {error, did_you_mean: [every id], matches: [{id, segment, kind}]} (none cut): pick the id of the segment you are in. Once the run has a starter, a rival's fights for another starter are left out (`variants_left_out`) and each rival fight says `variant`: yours or unknown. Read-only, not recorded."""
    out = _lookup("boss_info", name_or_id=name_or_id)
    return {**out, **_vs_party(out)} if vs_party and "team" in out else out


def _vs_party(view: dict) -> dict:
    """boss_info's `matchup` (boss_matchup over the living party, the battle actor's tables and calc) and `exp`
    (RulesEngine.boss_exp; without a run there is no cap, so none)."""
    from types import SimpleNamespace

    from pipeline.battle import matchup
    from pipeline.battle.mechanics import rules_for
    from pipeline.nuzlocke.engine import _mons

    try:
        c, p, exe = _get_ctx()
        st = read_state(c, p)
    except (ProfileError, BridgeError, BridgeTimeout, OSError) as e:
        return {"matchup": {"error": f"no emulator: {e or type(e).__name__}"}}
    try:
        eng = _recorder().engine
        # our own (no partner's) readable members, dead by the rules (the run ledger) left out
        party = [m for m in (eng._ours(st) if eng else _mons(st)) if not (eng and eng._is_dead(m))]
        out = {"matchup": matchup.boss_matchup(view, party, exe.battle.tables, exe.battle.calc, rules_for(p))}
        if eng is None:
            out["exp"] = {"error": "no active run: no level cap"}
        else:
            ex = _lookup_env()[0]
            b = next((b for b in ex.bosses if b["id"] == view.get("id")), {})
            tr = next((t for t in ex._load("trainers") or [] if t.get("id") == b.get("trainer")), {})
            foes = [SimpleNamespace(species=t.get("species_id"), level=t.get("level")) for t in view["team"]]
            out["exp"] = eng.boss_exp(st, foes, bool(tr.get("double")))
        return out
    except Exception as e:  # noqa: BLE001 - the plain view is still useful
        return {"matchup": {"error": f"{type(e).__name__}: {e}"}}


@mcp.tool()
def next_boss() -> dict:
    """[look] The next boss for the run's badge count: team, level cap and location. Read-only, not recorded. Without a run it assumes 0 badges (and says so)."""
    return _lookup("next_boss")


@mcp.tool()
def find_item(name: str) -> dict:
    """[look] Where to get an item: shops, item balls, hidden items and gifts with area, map, coordinates, story segment and `quantity` when more than one is given. With the emulator it adds `taken` to flagged sources, and with a discovered bag `in_bag`. Read-only, not recorded. Unknown names return {error, did_you_mean}."""
    return _lookup("find_item", need_bag=True, name=name)


@mcp.tool()
def item_info(name: str) -> dict:
    """[look] An item's data: price, pocket, description, hold effect, battle use, decoded effect, and for balls the catch modifier rule (base and when it triggers). With the emulator and a discovered bag it adds `in_bag`, the quantity you carry. Read-only, not recorded."""
    return _lookup("item_info", need_bag=True, name=name)


@mcp.tool()
def look():
    """[look] See the game screen now: returns the current 240x160 screen as an image. Presses nothing. Read-only, not recorded (no event, no file in the run); call it before any `press_buttons`."""

    def run():
        c, _, _ = _get_ctx()
        with tempfile.TemporaryDirectory() as d:   # the bridge only writes shots to a path
            p = c.screenshot(Path(d) / "screen.png")
            return Image(data=Path(p).read_bytes(), format="png")

    return _guard(run)


@mcp.tool()
def screenshot(note: str = ""):
    """[look] Save a screenshot of the game screen into the run log (a `screenshot` event with an optional `note`) for the comic writer, and return it as an image too. To just look, use `look`. Presses nothing. Needs an active run."""

    def run():
        _get_ctx()
        rec = _recorder()
        out = rec.screenshot(note)
        if not out.get("shot"):
            return out
        return [out, Image(data=(rec.run.dir / out["shot"]).read_bytes(), format="png")]

    return _guard(run)


@mcp.tool()
def narrate(text: str, mood: str | None = None, kind: str = "story", topic: str | None = None, rom: bool = False) -> dict:
    """[speak] Say something in your own voice for the run log (the comic writer and the UI read it): what you are thinking, a plan, a reaction. `mood` is an optional one-word tone (tense, proud, worried...). `kind="note"` keeps a note instead (at most 400 characters) under `topic` (a-z, 0-9 and '-', at most 40 characters), read back by `recap`; `rom=True` (notes only) also writes it to the area's page of the ROM's wiki. Presses nothing. Needs an active run."""

    def run():
        _get_ctx()
        return _recorder().narrate(text, mood, kind, topic, rom)

    return _guard(run)


@mcp.tool()
def recap(narrations: int = 5) -> dict:
    """[look] The run so far, read back from the active run's log (for a fresh session): where, party, PC, badges, level cap, next boss, the dead, used areas, families caught, trainers beaten, open questions, your notes and the last `narrations` story lines. Presses nothing. Read-only, not recorded."""
    from pipeline.run import recap as rc
    from pipeline.run.context import active_run

    run = active_run()
    if run is None:
        return {"error": "no active run"}
    try:
        ex, ledger, *_ = _lookup_env()      # the active run's ledger (the recorder's engine, or a fresh fold of its log)
        return rc.recap(run.dir, ex, ledger, narrations)
    except Exception as e:  # noqa: BLE001
        return {"error": f"{type(e).__name__}: {e}"}


@mcp.tool()
def ask_user(question: str, kind: str = "puzzle", screenshot: bool = True) -> dict:
    """[speak] You are stuck (a puzzle you cannot solve, a rules question, anything else): log the question with a screenshot and notify the user. `kind` is puzzle, rules or other. Returns waiting_for_user and a qid: stop pressing buttons, ask the user in chat, then call user_answer. Presses nothing. Needs an active run."""

    def run():
        _get_ctx()
        from pipeline.run import ask
        return ask.ask_user(_recorder(), question, kind, screenshot)

    return _guard(run)


@mcp.tool()
def user_answer(qid: str, answer: str) -> dict:
    """[speak] Record the user's answer to an ask_user question (by its qid): a `user_answer` event, and a line in the ROM's wiki (the area's page for puzzle/other, rulings for rules). Presses nothing. Needs an active run. A retry for an answered qid writes nothing new: it returns the first answer with `already: true`."""

    def run():
        _get_ctx()
        from pipeline.run import ask
        return ask.user_answer(_recorder(), qid, answer)

    return _guard(run)


@mcp.tool()
def help(topic: str | None = None) -> dict:
    """[look] The playing guide: tools by group (look, act, speak) and the habits. With `topic` (items, team, pc, nicknames, encounters, bosses, rules, ask_user, new_game, doubles) it says which tool answers what; `rules` adds `briefing`: how this run's Nuzlocke rules work and how to play them, read from the active run's rules.yaml on every call (the defaults when no run is active). Read-only, not recorded."""
    out = help_info(topic)
    if topic == "nicknames" and "error" not in out:
        out = {**out, "theme": _theme() or "none set: pick a name that suits the Pokemon", "unique": "no two Pokemon in a run share a name"}
    return out


if __name__ == "__main__":
    mcp.run()
