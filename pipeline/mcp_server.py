"""Minimal MCP server: goal-level state + raw key escape hatch. Run: python -m pipeline.mcp_server"""

from __future__ import annotations

import atexit
from contextlib import suppress
from contextvars import ContextVar
import dataclasses
import os

import tempfile
import threading
from pathlib import Path

import functools
import inspect
import itertools

import pydantic
import pydantic_core

try:
    from mcp.server.fastmcp import FastMCP, Image
except ImportError:  # mcp 2.x renamed FastMCP to MCPServer
    from mcp.server.mcpserver import Image, MCPServer as FastMCP

from pipeline.guide import help_info, instructions
from pipeline.emu.client import BridgeError, BridgeTimeout, EmuClient, KeyPress
from pipeline.paths import rom_dir
from pipeline.rom.profile import ProfileError, load_profile
from pipeline.exec.executor import Executor
from pipeline.exec.menus import mark_start_menu
from pipeline.exec.travel import wild_kw
from pipeline.run import control
from pipeline.launch.launch import find_rom
from pipeline.state.reader import check_rom, read_state, start_menu_view
from pipeline.world.rom_image import RomImage
from pipeline.world.behaviors import encounter_kind
from pipeline.world.world import nearest_tiles, exits

mcp = FastMCP("nuz", instructions=instructions())
_register = mcp.tool


def _compact_tool():
    """mcp.tool, a dict result sent as compact JSON text (the SDK indents a dict: about 1.7x the characters). The
    module-level function stays the plain one, returning its dict."""
    def deco(fn):
        @functools.wraps(fn)
        def compact(*args, **kwargs):
            # read-only tools never wait on the machine-wide lock (a stale session can hold it while start.sh waits);
            # screenshot logs an event, battle_preview drives the battle actor shared with play tools
            if control.session_text() is None or (
                    (fn.__doc__ or "").startswith("[look]") and fn.__name__ not in ("screenshot", "battle_preview")):
                out = fn(*args, **kwargs)
            else:
                with control.operation_lock():
                    out = fn(*args, **kwargs)
            return pydantic_core.to_json(out, fallback=str).decode() if isinstance(out, dict) else out
        _register(structured_output=False)(compact)
        _refuse_unknown_args(fn)
        return fn
    return deco


def _refuse_unknown_args(fn):
    """The SDK's argument model ignores a key the tool does not declare (note 674: buy(quantity=8) bought one): give
    the registered tool a model that refuses one, naming the real parameters, before the tool body runs."""
    tool = mcp._tool_manager.get_tool(fn.__name__)  # an SDK without this fails at import, never skips the check
    known = list(inspect.signature(fn).parameters)

    class Strict(tool.fn_metadata.arg_model):
        @pydantic.model_validator(mode="before")
        @classmethod
        def _known_only(cls, data):
            unknown = [k for k in data if k not in known] if isinstance(data, dict) else []
            if unknown:
                raise ValueError(f"unknown argument(s) {', '.join(unknown)}; {fn.__name__} takes: "
                                 f"{', '.join(known) or 'no arguments'}")
            return data

    tool.fn_metadata.arg_model = Strict


mcp.tool = _compact_tool
_ctx: dict = {}
_goal_recorder = ContextVar("goal_recorder", default=None)


def _profile_stamp(rom_id: str | None):
    """Version of the ROM profile, emulator session, and operator handoff."""
    try:
        st = (rom_dir(rom_id) / "profile.json").stat() if rom_id else None
    except FileNotFoundError:
        st = None
    session = control.session_text()
    return (st.st_mtime_ns if st else None, st.st_size if st else None, session,
            control.operator_state(session).get("revision"))


_ctx_lock = threading.RLock()


def _get_ctx():
    # tools run in worker threads and read-only ones skip operation_lock: serialize the refresh in-process
    with _ctx_lock:
        return _load_ctx()


def _load_ctx():
    """Revalidate every new emulator session. Defer only a profile edit during an open battle."""
    rom_id = os.environ.get("NUZ_ROM_ID")
    stamp = _profile_stamp(rom_id)
    old = _ctx.get("stamp")
    changed_session = old is not None and old[2:] != stamp[2:]
    changed_profile = old is not None and old[:2] != stamp[:2]
    if changed_session or (changed_profile and getattr(_ctx.get("recorder"), "_open_battle", None) is None):
        _close_ctx()
        if changed_session and _ctx.get("client") is not None:
            _ctx["client"].close()
        for k in ("profile", "executor", "stamp", "lookup_tables"):
            _ctx.pop(k, None)
        if changed_session:
            for k in ("recorder", "recorder_key", "recorder_rules"):
                _ctx.pop(k, None)
    if "executor" not in _ctx:
        if not rom_id:
            raise ProfileError("NUZ_ROM_ID is not set")
        port = None
        if len(stamp) > 2 and stamp[2] is not None:
            session = control.session_metadata(stamp[2])
            if session["rom_id"] != rom_id:
                raise ProfileError(f"the active session uses {session['rom_id']}, but NUZ_ROM_ID is {rom_id}")
            port = session.get("port")
            if port is not None and (type(port) is not int or not 1 <= port <= 65535):
                raise ProfileError("invalid bridge port in session.json")
        profile = load_profile(rom_id)
        client = _ctx.get("client")
        if port is not None and (client is None or client.port != port):
            client = EmuClient(port=port)
        elif client is None:
            client = EmuClient()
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
        ex.run_rules = _run_rules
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
    """Reuse rules throughout a goal. Between goals, a changed rules file rebuilds the engine."""
    if (rec := _goal_recorder.get()) is not None:
        return rec
    with _ctx_lock:  # [look] tools in other worker threads build it too
        return _build_recorder()


def _build_recorder():
    from pipeline.run.context import active_run
    from pipeline.run.recorder import Recorder

    run = active_run()
    key = (run.rom_id, run.run_id) if run else None
    try:
        rules_text = (run.dir / "rules.yaml").read_text() if run else None
    except FileNotFoundError:
        rules_text = None
    rec = _ctx.get("recorder")
    old_rules = _ctx.get("recorder_rules")
    if key is not None and _ctx.get("recorder_key") == key and old_rules is not None and rules_text is None:
        raise ProfileError(f"rules.yaml disappeared for {run.run_id}; restore it before playing")
    if rec is None or _ctx.get("recorder_key") != key or old_rules != rules_text:
        c, p, _ = _get_ctx()
        from pipeline.run.saves import SavePolicy

        engine = None
        if run:
            import yaml

            from pipeline import paths
            from pipeline.nuzlocke.engine import RulesEngine
            from pipeline.nuzlocke.rules import Rules

            try:
                fields = yaml.safe_load(rules_text or "")
                if fields is not None and not isinstance(fields, dict):
                    raise ValueError("expected a YAML mapping")
                rules = Rules.from_dict(fields or {})
            except (yaml.YAMLError, ValueError, TypeError, AttributeError) as e:
                raise ProfileError(f"invalid rules.yaml for {run.run_id}: {e}") from e
            engine = RulesEngine(run.dir, rules, paths.rom_dir(run.rom_id) / "extracted")
            engine.pc_reader = lambda: _get_ctx()[2]._read_pc()
            engine.bag_reader = lambda: _get_ctx()[2]._read_bag()
            engine.surf_reader = lambda: _get_ctx()[2]._on_water()
            engine.exp_share_reader = lambda: _get_ctx()[2].exp_share()
        rec = Recorder(c, p, _LazyTables(), run, saves=SavePolicy(c, run.dir) if run else None, engine=engine,
                       reader=lambda c, p: mark_start_menu(read_state(c, p), _get_ctx()[2]))
        rec.switch_ins_reader = lambda: getattr(_get_ctx()[2].battle, "turn_switch_ins", None)
        _ctx["recorder"], _ctx["recorder_key"], _ctx["recorder_rules"] = rec, key, rules_text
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


def _partner_ledger(st):
    """The run ledger for a battle beside a partner (it tells whose Pokémon is whose, as for `team`), else None."""
    if getattr(st, "battle_format", None) != "partner":
        return None
    try:
        return _run_ledger()
    except Exception:  # noqa: BLE001 - an unreadable run log: the slots alone, never a failed read
        return None


def _summary(st) -> dict:
    led = _partner_ledger(st)
    return st.summary() if led is None else st.summary(led)


def _run_rules():
    """The active run's Rules; None outside a run."""
    return getattr(_recorder().engine, "rules", None)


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


def _play(tool: str, args: dict, fn, *, operator: bool = False):
    """Serialize goals with operator handoff, keeping one rules revision for each goal."""
    def run():
        with control.operation_lock():
            paused = control.operator_state(control.session_text()).get("paused", False)
            if paused != operator:
                return {"status": "failed", "reason": "operator_paused" if paused else "operator_not_paused",
                        "hint": ("Operator input is enabled. Run nuz operator resume to return control."
                                 if paused else "Run nuz operator pause before sending operator input.")}
            _get_ctx()
            rec = _recorder()
            token = _goal_recorder.set(rec)
            try:
                return _with_level_cap(rec.around(tool, args, lambda: _with_calls(fn())))
            finally:
                _goal_recorder.reset(token)
    return _guard(run)


def _with_calls(out):
    """The phone calls the goal read on its way (Executor._read_call), as `phone_calls`."""
    calls = getattr(_ctx.get("executor"), "calls", None)
    if calls and isinstance(out, dict):
        out["phone_calls"] = calls[:]
        calls.clear()
    return out


def _with_level_cap(out):
    """A move-learn `packet` with the run's level cap in `upcoming`: it is built without the rules."""
    packet = out.get("packet") if isinstance(out, dict) else None
    up = packet.get("upcoming") if isinstance(packet, dict) else None
    eng = getattr(_ctx.get("recorder"), "engine", None)
    if not isinstance(up, dict) or eng is None:
        return out
    from pipeline.nuzlocke.lookups import _put_cap
    try:
        st = read_state(*_get_ctx()[:2])
        cap = eng.state_cap(st)
        _put_cap(up, cap, eng.rules, st, eng, eng.ledger)
    except Exception:  # noqa: BLE001 - unread: said so, the packet stands
        up["unknown"] = ["level_cap"]
        return out
    for e in up.get("evolutions") or []:
        if cap is not None and "level" in e:
            e["within_level_cap"] = e["level"] <= cap
    return out


def _guard(fn):
    try:
        return fn()
    except (ProfileError, BridgeError, BridgeTimeout, OSError, control.ControlError) as e:
        return {"error": str(e) or type(e).__name__}


# -- slot arguments by nickname (live-run note 102) -------------------------------------------------------
def _party_mons():
    """The party as read_state reads it (gPlayerParty now: every party slot argument numbers it); None when unread."""
    try:
        c, p, _ = _get_ctx()
        return list(read_state(c, p).party)
    except Exception:  # noqa: BLE001 - unread: a name is refused, a number goes on unnamed
        return None


def _party_order():
    """read_state's party_order: "menu" when the open in-battle party menu's order could not be put in team order."""
    try:
        c, p, _ = _get_ctx()
        return read_state(c, p).party_order
    except Exception:  # noqa: BLE001 - unread: the tools' own checks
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


def _item_name(name):
    """A typed item name as the ROM writes it ("poke ball" -> "Poké Ball"), before the rules engine, the log and the
    tool see it, so that they all judge the same name; unchanged when no single item is meant or none can be read."""
    if not isinstance(name, str):
        return name
    from pipeline.names import match_name
    try:
        return match_name(name, [v.get("name") for v in _get_ctx()[2]._item_table().values()]) or name
    except Exception:  # noqa: BLE001 - no item table: the tool's own checks
        return name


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
    from pipeline.state.slots import is_number
    if is_number(box):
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
        if "item" in d:
            d["item"] = _item_name(d["item"])
        pos = f"{d.get('pos')}: " if many else ""
        if "switch" in d:
            refs.append((d, "switch", f"{pos}switch to "))
        if "item" in d and "target" in d:
            refs.append((d, "target", f"{pos}{d['item']} on "))
    from pipeline.state.slots import as_index
    mons = _party_mons() or [] if any(isinstance(d[k], str) for d, k, _ in refs) else []
    if any(isinstance(as_index(d[k], mons), int) and not isinstance(d[k], bool) for d, k, _ in refs) \
            and _party_order() == "menu":
        return action, [], {"status": "failed", "reason": "slot_order_unknown",
                            "hint": "the party menu is open and the team order could not be read back, so a slot "
                                    "number is ambiguous: pass the nickname instead; nothing was pressed"}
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


def _add_evo_scene(ex, st, out: dict) -> None:
    """An evolution scene the battle actor owns reads as mode "unknown": say so, naming its open learn question."""
    b = getattr(ex, "_battle", None)     # _battle, not .battle: never builds the actor here
    try:
        if st.mode == "battle" or b is None or b._evo is None or not b.in_evolution_scene():
            return
    except Exception:  # noqa: BLE001 - unread: the plain state stands
        return
    pend = b._pending_learn or {}
    out["evolution_scene"] = (f"{pend.get('mon')} learning {pend['move']}: answer with learn_move(forget=slot or None)"
                              if pend.get("evo") and pend.get("move") else
                              'an evolution scene after the battle: battle_turn({"evolution": "allow"|"cancel"})')


@mcp.tool()
def get_state(detail: bool | str = False) -> dict:
    """[look] State: mode, map, position, party, map_name and town. Adds battle in combat and run_over after completion. detail: False, True (objects, exits, nearby tall_grass and water in the field), "grid" (room grid), or "route" (grid, observed movement and latest route stop). Read-only. Details: help("walking")"""
    if detail not in (True, False, "grid", "route"):
        return {"error": 'detail is true, false, "grid" or "route"'}

    def run():
        c, p, ex = _get_ctx()
        st = mark_start_menu(read_state(c, p), ex)   # note 344: the start menu reads as dialogue
        if detail is not True:
            out = _map_place(p, st, _summary(st))
            if st.mode == "battle":
                _add_battle_block(ex, out)
            _add_evo_scene(ex, st, out)
            if detail in ("grid", "route"):
                grid = ex.room_grid(st) if st.mode in ("overworld", "dialogue") else (
                    {"error": f"no room grid in mode {st.mode}"})
                if detail == "grid":
                    out["grid"] = grid
                else:
                    from pipeline.run.context import active_run
                    from pipeline.run.events import EventLog
                    from pipeline.run.route import route_view

                    ref = active_run()
                    log = EventLog(ref.dir / "events.jsonl") if ref else None
                    out["route"] = route_view(log, current=st.summary(), grid=grid)
            return _run_over(out, st)
        out = _map_place(p, st, _lean(dataclasses.asdict(st), _STATE_DEFAULTS))
        out.pop("flags", None)   # raw SaveBlock1 bytes: not JSON, and no use to the player (badges are decoded already)
        if not st.prompt_open:
            out.pop("cursor", None)   # a menu cursor only means something with a prompt open
        out.update(st.notes())
        for side in ("party", "enemy_party"):
            if out.get(side):
                out[side] = [_lean(m, _MON_DEFAULTS) if "personality" in m else m for m in out[side]]
        for i in st.partner_slots(_partner_ledger(st)):
            out["party"][i]["partner"] = True
        for k in ("map_group", "map_num", "x", "y"):   # the plain call's `map` and `pos`: one shape for both
            del out[k]
        out.update(map=[st.map_group, st.map_num], pos=[st.x, st.y])
        if st.mode == "battle":
            _add_battle_block(ex, out)
        _add_evo_scene(ex, st, out)
        if st.mode in ("overworld", "dialogue"):
            world = ex.world_cache.get(c, p, ex.rom, st)
            out["exits"] = exits(world)
            # land encounter tiles by the ROM's tile table (sand, ash, cave floor too); the key name is kept
            out["tall_grass"] = nearest_tiles(world, (st.x, st.y),
                                              lambda mb: encounter_kind(world.tile_attrs, mb) == "land")
            out["water"] = nearest_tiles(world, (st.x, st.y),
                                         lambda mb: encounter_kind(world.tile_attrs, mb) == "water")
            out["objects"] = ex.room_objects(st)
        else:      # room_objects needs the map's world, built only on the field: no raw rows that read like them
            del out["objects"]
            out["objects_unavailable"] = "not in the overworld"
        return _run_over(start_menu_view(out), st)

    return _guard(run)


# get_state(detail=True) leaves out a key at its default: None (unread or not in play), no text, no prompt, no item
_STATE_DEFAULTS = {"enemy_party": None, "last_elevation": None, "facing": None, "text": "", "prompt_open": False,
                   "badges": None, "money": None, "flags": b"", "battle_format": None, "player_id": None,
                   "player_gender": None, "box_sig": None, "screen": None, "call_waits": False}
_MON_DEFAULTS = {"held_item": 0, "is_egg": False, "shiny": False, "status": 0, "pp_bonuses": [0, 0, 0, 0],
                 "evs": dict.fromkeys(("hp", "atk", "def", "spe", "spa", "spd"), 0), "friendship": None}


def _lean(d: dict, defaults: dict) -> dict:
    return {k: v for k, v in d.items() if k not in defaults or v != defaults[k]}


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


def _run_over(out: dict, st) -> dict:
    """Expose run completion, operator ownership and unusable Pokémon in live state."""
    if control.operator_state(control.session_text()).get("paused"):
        out["operator_paused"] = True
    eng = _recorder().engine
    if eng is None:
        return out
    from pipeline.nuzlocke.lookups import unusable_warnings
    if warnings := unusable_warnings(eng, eng.ledger, st, eng.rules):
        out["warnings"] = warnings
    if eng.ledger.run_over:
        from pipeline.nuzlocke.ledger import RUN_OVER
        out["run_over"] = getattr(eng.ledger, "run_over_message", RUN_OVER)
    return out


@mcp.tool()
def press_buttons(seq: list[dict]) -> dict:
    """[act] Raw escape hatch: [{"keys": ["A"], "hold": 6, "release": 6}, ...]. Keys: A, B, Select, Start, Right, Left, Up, Down, R, L (any case); hold and release 0..120 frames each, at most 50 steps. A bad step (or A+B+Start+Select, a soft reset) refuses the whole sequence with nothing pressed. Returns frame and state. Recorded as a manual_input event. Details: help("field")"""

    return _press_buttons(seq)


def operator_snapshot() -> dict:
    c, p, ex = _get_ctx()
    return _summary(mark_start_menu(read_state(c, p), ex))


def _press_buttons(seq: list[dict], *, operator: bool = False, reason: str | None = None) -> dict:
    for i, s in enumerate(seq):
        if not isinstance(s, dict) or "keys" not in s or set(s) - {"keys", "hold", "release"}:
            return {"status": "failed", "reason": "bad_action",
                    "hint": f"step {i} is {s!r}: each step is {{'keys': ['A'], 'hold': 6, 'release': 6}} ('keys' is needed, "
                            "'hold' and 'release' may be left out, no other field); nothing was pressed"}

    def run():
        c, p, ex = _get_ctx()
        steps = [
            KeyPress(tuple(s["keys"]), int(s.get("hold", 6)), int(s.get("release", 6)))
            for s in seq
        ]
        frame = c.press(steps)
        ex.keys_pressed([k for s in steps for k in s.keys])   # an auto-run key pressed here: the tracked state is stale
        try:
            st = read_state(c, p)
        except ProfileError as e:      # a profile with no RAM symbols yet (onboarding): the keys were pressed all the same
            return {"frame": frame, "state_unread": str(e)}
        ex.note_text(st)                                       # ...unless its message ("Auto Run Enabled.") is on screen
        if st.mode == "battle" and ex._battle is not None:
            # a raw press may have been a run attempt or a trainer's item the actor never read
            ex._battle._run_tries, ex._battle._items_unread = None, True
        return {"frame": frame, "state": _summary(mark_start_menu(st, ex))}   # as get_state reports it (D-221)

    args = {"seq": seq, **({"operator": True, "reason": reason} if operator else {})}
    if operator:
        return _play("press_buttons", args, lambda: _guard(run), operator=True)
    return _play("press_buttons", args, lambda: _guard(run))


@mcp.tool()
def walk_to(x: int, y: int, avoid_grass: bool = True, fight_trainers: bool = False, confirm: bool = False,
            reason: str | None = None, detour_limit: float | None = 1.5) -> dict:
    """[act] Walk to tile (x, y) of this map, re-planning around obstacles; a warp or door tile, or an off-map tile next to a connection, changes maps. It avoids tall grass when it can (`avoid_grass`) and unbeaten trainers' sight lines. Stops early: interrupted/battle, trainer_ahead (the only way is in a trainer's sight; `fight_trainers=True` takes the short way and fights (a two-trainer tile last) but seeks none: walk_to a tile a trainer sees to fight it), encounter_at_risk (an unused area's encounter at risk; `confirm=True` goes ahead), dialogue, script_lock, egg_hatching, wrong_warp, map_changed, overshot, fainted; failed/unreachable or failed/blocked. `reason` is logged. Details: help("walking")"""
    args = {"x": x, "y": y, "avoid_grass": avoid_grass, "fight_trainers": fight_trainers, "confirm": confirm,
            "reason": reason, "detour_limit": detour_limit}
    return _play("walk_to", args, lambda: _guard(lambda: _with_battle_hint(_get_ctx()[2].walk_to(
        x, y, avoid_grass=avoid_grass, fight_trainers=fight_trainers, confirm=confirm, detour_limit=detour_limit,
        onto_trigger=True))))


@mcp.tool()
def travel_to(target: str | list[int], avoid_grass: bool = True, fight_trainers: bool = False, confirm: bool = False,
              reason: str | None = None, detour_limit: float | None = 1.5, try_doors: bool = False,
              on_wild: str = "stop") -> dict:
    """[act] Travel across maps to `target`: a place name or area id, "group.num", [group, num], [group, num, x, y], "pokemon_center" / "mart" (the nearest) or "<town> Pokemon Center" / "<town> Mart", or a building as map_name gives it. Plans with the gates you can open now; walks each leg as walk_to (the same stops, `avoid_grass`, `fight_trainers`, `confirm` (only the encounter's consent), `detour_limit`). try_doors=True: try a door whose lock is unread (else the trip stops before it). on_wild="run": runs from wild battles that use no area (`wild_runs`). Call again with the same target to resume. Returns {status, reason, legs, grass, trainers, ...}; no_path names closed gates (`closed`) or an NPC in the way (`blocked_by`). `reason` is logged. Details: help("walking")"""
    args = {"target": target, "avoid_grass": avoid_grass, "fight_trainers": fight_trainers, "confirm": confirm,
            "reason": reason, "detour_limit": detour_limit, "try_doors": try_doors, "on_wild": on_wild}
    return _play("travel_to", args, lambda: _guard(lambda: _with_battle_hint(_get_ctx()[2].travel_to(
        target, avoid_grass=avoid_grass, fight_trainers=fight_trainers, confirm=confirm, detour_limit=detour_limit,
        try_doors=try_doors, **wild_kw(on_wild)))))


@mcp.tool()
def step(direction: str, count: int = 1, fight_trainers: bool = False, confirm: bool = False,
         reason: str | None = None) -> dict:
    """[act] Move exactly `count` tiles (1 to 20) `direction` (up, down, left, right), with no planning; a press that only turns you is not counted (`steps` tiles, `presses` presses). Before each tile it stops with nothing pressed: interrupted/warp_ahead (it never takes a warp), trainer_ahead (unless `fight_trainers=True`), encounter_at_risk (unless `confirm=True`). Ends done/stepped, or failed/blocked, interrupted/overshot, still_moving, map_changed, battle, dialogue and the other walk_to stops. `reason` is logged. Details: help("walking")"""
    args = {"direction": direction, "count": count, "fight_trainers": fight_trainers, "confirm": confirm,
            "reason": reason}
    return _play("step", args, lambda: _guard(lambda: _with_battle_hint(_get_ctx()[2].step(
        direction, count, fight_trainers=fight_trainers, confirm=confirm))))


@mcp.tool()
def find_encounter(method: str = "land", max_steps: int = 200, purpose: str | None = None, max_casts: int = 20,
                   reason: str | None = None, confirm: bool = False) -> dict:
    """[act] Look for a wild battle: pace on this map's encounter tiles (`method="land"`: land encounter tiles; `"water"`: while surfing; at most `max_steps` steps) or cast a rod (`old_rod`, `good_rod`, `super_rod`, or `rod` for your best) up to `max_casts` times, until a battle starts (done/battle: then battle_turn). On an unused area (its one encounter) it stops first with interrupted/encounter_at_risk (no Poké Balls, a lead below half HP, one Pokémon alive while another waits in the PC) unless `confirm=True`. On a used area it is refused (rule_blocked) unless `purpose="grind"`, which only works on a used area. It never leaves the map or uses a repel. `reason` is logged. Details: help("walking")"""
    args = {"method": method, "max_steps": max_steps, "purpose": purpose, "max_casts": max_casts, "reason": reason,
            "confirm": confirm}
    return _play("find_encounter", args, lambda: _guard(lambda: _with_battle_hint(
        _get_ctx()[2].find_encounter(method, max_steps=max_steps, purpose=purpose, max_casts=max_casts))))


@mcp.tool()
def fish(rod: str = "rod", reason: str | None = None, confirm: bool = False) -> dict:
    """[act] Cast a rod once at the water next to you: `rod` is old_rod, good_rod, super_rod or rod (your best). done/battle when a Pokémon is hooked (then battle_turn), done/no_bite otherwise. On an unused area it stops first with interrupted/encounter_at_risk as find_encounter does, unless `confirm=True`; on a used area it is refused (rule_blocked). Not live-verified yet. `reason` is logged. Details: help("walking")"""
    return _play("fish", {"rod": rod, "reason": reason, "confirm": confirm},lambda: _guard(lambda: _with_battle_hint(_get_ctx()[2].fish(rod))))


@mcp.tool()
def heal_at_center(fight_trainers: bool = False, confirm: bool = False, town: str | None = None,
                   reason: str | None = None, detour_limit: float | None = 1.5, on_wild: str = "stop") -> dict:
    """[act] Heal at a Pokémon Center, then save, unless the party then reads shorter (`saved`). `town` picks the Center (a town, "<town> Pokémon Center" or its map "g.n"); else the one whose way crosses the fewest unbeaten trainers' sight, then the nearest; when that pick is not the nearest it stops (choose_center, nothing pressed). Walks like travel_to (`fight_trainers`, `confirm`, `detour_limit`, `on_wild`). Refused (rule_blocked) with a dead Pokémon in the party: bury it. `reason` is logged. Details: help("walking")"""
    args = {"fight_trainers": fight_trainers, "confirm": confirm, "town": town, "reason": reason,
            "detour_limit": detour_limit, "on_wild": on_wild}
    return _play("heal_at_center", args, lambda: _guard(lambda: _with_battle_hint(_get_ctx()[2].heal_at_center(
        fight_trainers=fight_trainers, confirm=confirm, town=town, detour_limit=detour_limit, **wild_kw(on_wild)))))


@mcp.tool()
def fly(destination: str, reason: str | None = None) -> dict:
    """[act] Fly to a visited town. done/flew only on landing there; refused, nothing pressed, off the overworld, indoors, with no Fly user or badge, or for an unvisited town (`flyable` lists the visited). `reason` is logged. Details: help("walking")"""
    return _play("fly", {"destination": destination, "reason": reason},
                 lambda: _guard(lambda: _get_ctx()[2].fly(destination)))


@mcp.tool()
def party_order(slot_a: int | str, slot_b: int | str, reason: str | None = None) -> dict:
    """[act] Swap two party slots from the overworld: `slot_a`, `slot_b` are each nickname or party index counted from 0. Read back after (done/reordered with `from`, `to`). Refused (rule_blocked, nothing pressed) when it would put a Pokémon dead by the rules in slot 0. `resolved` names who each slot went to. `reason` is logged. Details: help("field")"""
    vals, notes, bad = _by_name([("slot_a", slot_a, 1, ""), ("slot_b", slot_b, 1, "")], _party_mons)
    if bad:
        return bad
    slot_a, slot_b = vals
    args = {"slot_a": slot_a, "slot_b": slot_b, "reason": reason}   # logged and checked as the executor's 1-based slots
    return _noted(_shown(_play("party_order", args, lambda: _guard(lambda: _get_ctx()[2].party_order(slot_a, slot_b))),
                         ("from", "to")), notes)


@mcp.tool()
def give_item(slot: int | str, item: str, reason: str | None = None) -> dict:
    """[act] Give a bag item to the party Pokémon in `slot` (nickname or party index counted from 0) to hold. Verified in RAM (done/given). Refused with nothing pressed for a dead Pokémon (rule_blocked), an item not in the bag or unknown, or one already held. `resolved` names who `slot` went to. `reason` is logged. Details: help("field")"""
    item = _item_name(item)
    vals, notes, bad = _by_name([("slot", slot, 1, f"{item} to ")], _party_mons)
    if bad:
        return bad
    slot, = vals
    args = {"slot": slot, "item": item, "reason": reason}
    return _noted(_shown(_play("give_item", args, lambda: _guard(lambda: _get_ctx()[2].give_item(slot, item)))), notes)


@mcp.tool()
def take_item(slot: int | str, reason: str | None = None) -> dict:
    """[act] Take the held item of the party Pokémon in `slot` (nickname or party index counted from 0) back into the bag; verified in RAM (done/taken). Works on a dead Pokémon too (take its item before `bury`). Refused for one holding nothing (holding_nothing). `resolved` names who `slot` went to. `reason` is logged. Details: help("field")"""
    vals, notes, bad = _by_name([("slot", slot, 1, "")], _party_mons)
    if bad:
        return bad
    slot, = vals
    args = {"slot": slot, "reason": reason}
    return _noted(_shown(_play("take_item", args, lambda: _guard(lambda: _get_ctx()[2].take_item(slot)))), notes)


@mcp.tool()
def use_item(item: str, slot: int | str | None = None, move: int | None = None, allow_evolution: bool = True,
             allow_over_cap: bool = False, reason: str | None = None, confirm: bool = False, count: int = 1) -> dict:
    """[act] Field only (in battle: battle_turn's item form). Use a bag item on the party Pokémon `slot` (nickname or party index counted from 0): medicine, candies, stones, PP items (`move`: the move slot), TMs/HMs. No party target: `bag_changes`. Screen bag_choose: picks `item`. `confirm`: for Honey, as find_encounter. Checked in RAM: done/used with `new_events` (level_up, evolution, tm_taught) and `qty`; failed/no_effect. A move-learn prompt is not answered (interrupted/learn_move). `allow_evolution=False` stops a Rare Candy's evolution. `count`: up to that many uses on `slot`; `used`, `stopped` (why). A candy past the level cap is refused (rule_blocked, cap_unknown) unless `allow_over_cap=True`. Refused: a dead Pokémon, an Egg, a banned item, one not in the bag. `resolved` names who `slot` went to. `reason` is logged. Details: help("field")"""
    item = _item_name(item)
    vals, notes, bad = _by_name([("slot", slot, 1, f"{item} on ")] if slot is not None else [], _party_mons)
    if bad:
        return bad
    slot = vals[0] if vals else slot
    if count < 1 or count > 1 and slot is None:
        return {"status": "failed", "reason": "bad_count",
                "hint": "count is 1 or more, and above 1 needs `slot` (an item used on one Pokémon); nothing pressed"}
    args = {"item": item, "slot": slot, "move": move, "allow_evolution": allow_evolution,
            "allow_over_cap": allow_over_cap, "reason": reason, "confirm": confirm}

    def once(**kw) -> dict:
        return _shown(_play("use_item", args, lambda: _guard(lambda: _with_battle_hint(_get_ctx()[2].use_item(
            item, slot, move, allow_evolution=allow_evolution, allow_over_cap=allow_over_cap, **kw)))))
    if count == 1:
        return _noted(once(), notes)
    ex = _guard(lambda: _get_ctx()[2])
    if isinstance(ex, dict) or not ex.row_texts():       # this ROM is not known to keep the menu open: one by one
        return _noted(_use_many(once, count), notes)
    nth = itertools.count(1)
    with control.operation_lock():                       # the menu is open between two uses: no operator hand-over there
        try:
            out = _use_many(lambda: once(**({"stay": True} if next(nth) < count else {})), count)
        except BaseException:
            with suppress(Exception):                    # the first error is the one to report
                ex.end_row({})
            raise
        out = ex.end_row(out)
    out.pop("menu_open", None)
    return _noted(out, notes)


def _use_many(once, count: int) -> dict:
    """Up to ``count`` calls of ``once``, each a whole use_item goal (rules check, RAM checks and events of its own),
    until one does not end done/used, evolves the Pokémon, uses up the item or could not be logged. The last result,
    with every use's events, notes and steps, `qty` over all of them, `used` (one the game did not confirm counts, and
    stops as used_unverified) and `stopped` (None: all used)."""
    used, steps, first, last, lists = 0, 0, None, None, {"new_events": [], "notes": [], "event_ids": []}
    while True:
        out = once()
        q, ok = out.get("qty") or {}, out.get("status") == "done"        # done: used, used_unverified, got_on, got_off
        spent = bool(q) and q["after"] < q["before"] or bool(out.get("bag_changes"))
        used += ok or spent
        steps += out.get("steps") or 0
        first, last = first or q, q or last
        for k, v in lists.items():
            v += [x for x in out.get(k) or [] if k != "notes" or x not in v]
        stopped = (out.get("reason") or "error" if not ok or out.get("reason") != "used" else None if used >= count
                   else "evolution" if any(e.get("type") == "evolution" for e in out.get("new_events") or [])
                   else "no_party_target" if not q else "item_gone" if q["after"] < 1
                   else "record_error" if out.get("record_error") else "")
        if stopped != "":
            break
    res = {**out, **lists, "steps": steps, "used": used, "count": count, "stopped": stopped}
    if first:
        res["qty"] = {"before": first["before"], "after": last["after"]}
    if used > 1:
        res.pop("item_event", None)          # one use's effect; every use has its own item_used in the log
    if used and not ok and not spent:        # the uses before this one stand: its hint is about the next one alone
        res["hint"] = f"used {used} of {count}, then the next use: {out.get('hint') or out.get('error') or stopped}"
        if out.get("status") == "failed":
            res["status"] = "interrupted"
    return res


@mcp.tool()
def use_repel(item: str | None = None, reason: str | None = None) -> dict:
    """[act] Use a Repel, Super Repel or Max Repel from the bag (`item`, else the first found). done/used records `repel_used`; failed/no_effect with the game's message. Refused (rule_blocked, nothing pressed) when the run's rules forbid repels or ban the item. `reason` is logged. Details: help("field")"""
    item = _item_name(item)
    args = {"item": item, "reason": reason}
    return _play("use_repel", args, lambda: _guard(lambda: _get_ctx()[2].use_repel(item)))


@mcp.tool()
def save_game(reason: str | None = None) -> dict:
    """[act] Save the game in-game from the overworld into this run's own battery file. done/saved (`saved: true`) only when the game said it saved and the file was written; otherwise failed or interrupted with `texts` seen. A save is a safety copy, not an undo: no tool loads it. `reason` is logged. Details: help("field")"""
    return _play("save_game", {"reason": reason}, lambda: _guard(lambda: _get_ctx()[2].save_game()))


@mcp.tool()
def set_exp_share(on: bool, reason: str | None = None) -> dict:
    """[act] Switch the key-item Exp. Share on or off, read back after: done/toggled with `exp_share`, done/already (nothing pressed), failed/unverified. Refused with nothing pressed: failed/no_exp_share, failed/not_toggleable (a held-item Exp. Share: give_item / take_item). `reason` is logged. Details: help("field")"""
    args = {"on": on, "reason": reason}
    return _play("set_exp_share", args, lambda: _guard(lambda: _get_ctx()[2].set_exp_share(on)))


@mcp.tool()
def set_running(on: bool, reason: str | None = None) -> dict:
    """[act] Run or walk; the walk tools stay exact either way (one tile per press). A held-B ROM: done/set, nothing pressed. An auto-run toggle: taps the ROM's key, verified by its message or RAM: done/toggled, or a failed reason. done/already when it is already so. Returns `running` as the `running` tool gives it. `reason` is logged. Details: help("field")"""
    args = {"on": on, "reason": reason}
    return _play("set_running", args, lambda: _guard(lambda: _get_ctx()[2].set_running(on)))


@mcp.tool()
def pc_deposit(slot: int | str, box: int | str, confirm: bool = False, reason: str | None = None) -> dict:
    """[act] Put the party Pokémon in `slot` (nickname or party index counted from 0) into PC box `box` (number counted from 0 or name), travelling to the nearest Center's PC if needed. Read back after (done/deposited with `box`, `box_slot`; a `pc_deposit` event). Refused before any press for a dead Pokémon outside the graveyard box (use bury), a living one into it, the last living party member, a full box or a bad slot or box. `resolved` names who `slot` went to. confirm: as travel_to. `reason` is logged. Details: help("field")"""
    vals, notes, bad = _by_name([("slot", slot, 1, "")], _party_mons)
    if bad:
        return bad
    slot, = vals
    box = _box_in(box)
    args = {"slot": slot, "box": box, "confirm": confirm, "reason": reason}
    return _noted(_shown(_play("pc_deposit", args, lambda: _guard(lambda: _get_ctx()[2].pc_deposit(
        slot, box, confirm=confirm)))), notes)


@mcp.tool()
def pc_withdraw(box: int | str, box_slot: int | str, confirm: bool = False, reason: str | None = None) -> dict:
    """[act] Take the Pokémon in PC box `box` (number counted from 0 or name), `box_slot` (nickname or box slot counted from 0), into the party, at a Pokémon Center PC. Verified (done/withdrawn with `party_slot`; a `pc_withdraw` event). Refused before any press for a dead Pokémon, anything in the graveyard box, a full party or an empty slot. `resolved` names who `box_slot` went to. confirm: as travel_to. `reason` is logged. Details: help("field")"""
    box = _box_in(box)
    vals, notes, bad = _by_name([("box_slot", box_slot, 1, "")], lambda: _box_mons(box), "box slot")
    if bad:
        return bad
    box_slot, = vals
    args = {"box": box, "box_slot": box_slot, "confirm": confirm, "reason": reason}
    return _noted(_shown(_play("pc_withdraw", args, lambda: _guard(lambda: _get_ctx()[2].pc_withdraw(
        box, box_slot, confirm=confirm)))), notes)


@mcp.tool()
def pc_move(from_box: int | str, from_slot: int | str, to_box: int | str, confirm: bool = False,
            reason: str | None = None) -> dict:
    """[act] Move the boxed Pokémon at `from_box` / `from_slot` (nickname or box slot counted from 0) to the first free slot of `to_box` (boxes: number counted from 0 or name). Verified (done/moved with `box`, `box_slot`; a `pc_move` event). Refused before any press: out of the graveyard box, a living Pokémon into it, a dead one anywhere else, the same box, a full box, an empty slot. `resolved` names who `from_slot` went to. confirm: as travel_to. `reason` is logged. Details: help("field")"""
    from_box, to_box = _box_in(from_box), _box_in(to_box)
    vals, notes, bad = _by_name([("from_slot", from_slot, 1, "")], lambda: _box_mons(from_box), "box slot")
    if bad:
        return bad
    from_slot, = vals
    args = {"from_box": from_box, "from_slot": from_slot, "to_box": to_box, "confirm": confirm, "reason": reason}
    return _noted(_shown(_play("pc_move", args, lambda: _guard(lambda: _get_ctx()[2].pc_move(
        from_box, from_slot, to_box, confirm=confirm)))), notes)


@mcp.tool()
def bury(slot: int | str, keep_item: bool = False, confirm: bool = False, reason: str | None = None) -> dict:
    """[act] Put the dead party Pokémon in `slot` (nickname or party index counted from 0) into the graveyard box at a Pokémon Center PC, as pc_deposit does; a `pc_deposit` event with why=bury. Refused (rule_blocked) for a Pokémon that is not dead. One holding an item is refused (holds_item, nothing pressed): take_item first, or `keep_item=True` to bury it with the item (no tool reaches it there). `resolved` names who `slot` went to. confirm: as travel_to. `reason` is logged. Details: help("field")"""
    vals, notes, bad = _by_name([("slot", slot, 1, "")], _party_mons)
    if bad:
        return bad
    slot, = vals
    args = {"slot": slot, "keep_item": keep_item, "confirm": confirm, "reason": reason}
    return _noted(_shown(_play("bury", args, lambda: _guard(lambda: _get_ctx()[2].bury(
        slot, _graveyard_ref(), keep_item=keep_item, confirm=confirm)))), notes)


@mcp.tool()
def bench(slot: int | str, box: int | str | None = None, force: bool = False, confirm: bool = False,
          reason: str | None = None) -> dict:
    """[act] Box the party Pokémon in `slot` (nickname or party index counted from 0) because it is over the level cap: into `box` (number counted from 0 or name), else the first box with room that is not the graveyard; as pc_deposit, a `pc_deposit` event with why=bench. Refused (rule_blocked) unless it is above the current cap, unless `force=True` with a `reason` (logged as a rule_note); never a dead Pokémon or the last living one. `resolved` names who `slot` went to. confirm: as travel_to. `reason` is logged. Details: help("field")"""
    vals, notes, bad = _by_name([("slot", slot, 1, "")], _party_mons)
    if bad:
        return bad
    slot, = vals
    box = _box_in(box)
    args = {"slot": slot, "box": box, "force": force, "confirm": confirm, "reason": reason}
    return _noted(_shown(_play("bench", args, lambda: _guard(lambda: _get_ctx()[2].bench(
        slot, box, _graveyard_ref(), confirm=confirm)))), notes)


@mcp.tool()
def unbench(box: int | str, box_slot: int | str, confirm: bool = False, reason: str | None = None) -> dict:
    """[act] Take a benched Pokémon (`box`: number counted from 0 or name; `box_slot`: nickname or box slot counted from 0) back into the party once the level cap is at or above its level; as pc_withdraw, a `pc_withdraw` event with why=unbench. Refused (rule_blocked) while it is over the cap, for a dead one or anything in the graveyard box; cap_unknown while the cap cannot be read. `resolved` names who `box_slot` went to. confirm: as travel_to. `reason` is logged. Details: help("field")"""
    box = _box_in(box)
    vals, notes, bad = _by_name([("box_slot", box_slot, 1, "")], lambda: _box_mons(box), "box slot")
    if bad:
        return bad
    box_slot, = vals
    args = {"box": box, "box_slot": box_slot, "confirm": confirm, "reason": reason}
    return _noted(_shown(_play("unbench", args, lambda: _guard(lambda: _get_ctx()[2].unbench(
        box, box_slot, confirm=confirm)))), notes)


def _level_cap_now():
    """The active run's level cap for the current badge count (None without a run, rules or boss data)."""
    eng = getattr(_ctx.get("recorder"), "engine", None)
    if eng is None:
        return None
    try:
        c, p, _ = _get_ctx()
        return eng.state_cap(read_state(c, p))   # guarded: a bad read never lifts the cap above the ledger
    except Exception:  # noqa: BLE001
        return None


def _level_cap_unread(eng) -> bool:
    """Caps on but the cap cannot be told now (a lifted league cap is no cap, D-339)."""
    try:
        c, p, _ = _get_ctx()
        return eng.cap_unread(eng._badges(read_state(c, p)))
    except Exception:  # noqa: BLE001
        return eng.rules.level_cap_enabled


@mcp.tool()
def grind(move: int | str, target_level: int | None = None, max_battles: int = 20, reason: str | None = None) -> dict:
    """[act] Fight wild battles on a used area's land tiles with your lead (the first non-Egg) and the damaging move you name (`move`: its slot counted from 0 or its name), up to `target_level` (default and maximum: the level cap), at most `max_battles`. It never reorders, switches, runs, heals, uses items or sets the Exp. Share. Ends done/target_reached or max_battles; stops between battles on a fainted member, a status, the chosen move at 0 PP (heal first) or a find_encounter stop. Inside a battle it hands the open battle back with the `preview` that stopped it (interrupted/danger, cap_limit, trapped and more): play it with battle_turn. Returns `battles`, `turns`, `kos`, `target`, `cap`, `lead` and `exp_share`, and records a `grind_session` event. `reason` is logged. Details: help("grind")"""
    args = {"move": move, "target_level": target_level, "max_battles": max_battles, "reason": reason}
    def run():
        cap = _level_cap_now()
        eng = getattr(_ctx.get("recorder"), "engine", None)
        if cap is None and eng is not None and _level_cap_unread(eng):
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

    return _without_hits(_shown(_play("grind", args, lambda: _guard(run))))


def _without_hits(out):
    """grind's result as the player sees it (note 415): the recorder has logged every event, so the per-hit `hits`
    events, the KOs and the won `battle_end`s (`battles` counts those) are left out here and counted (`hits_left_out`,
    `kos`), and `event_ids` keeps only the last one (the call's goal_end); every other event stays."""
    if not isinstance(out, dict):
        return out
    if isinstance(out.get("event_ids"), list) and len(out["event_ids"]) > 1:
        out = {**out, "event_ids": out["event_ids"][-1:]}
    evs = out.get("new_events")
    if not isinstance(evs, list):
        return out
    t = lambda e: e.get("type") if isinstance(e, dict) else None    # noqa: E731
    kept = [e for e in evs if t(e) not in ("hits", "ko") and not (t(e) == "battle_end" and e.get("outcome") == "won")]
    if len(kept) == len(evs):
        return out
    hits, kos = sum(t(e) == "hits" for e in evs), sum(t(e) == "ko" for e in evs)
    return {**out, "new_events": kept} | ({"hits_left_out": hits} if hits else {}) | ({"kos": kos} if kos else {})


@mcp.tool()
def buy(item: str, qty: int = 1, town: str | None = None, confirm: bool = False, reason: str | None = None,
        on_wild: str = "stop") -> dict:
    """[act] Buy `qty` (1-99) of `item` at a Pokémon Mart: in a Mart it buys there; else it travels to the nearest Mart that sells it, or to the one in `town` (a town, "<town> mart" or its map "g.n"). done/bought with `money`, `qty_in_bag` and `shop`; a `bought` event. failed/not_sold_here or no_path (not on foot) lists `sold_at`. The walk has travel_to's stops (`confirm=True` past encounter_at_risk) and `on_wild`; no fight_trainers or detour_limit. Refused with nothing pressed for an unknown, banned or unaffordable item or a bad quantity. `reason` is logged. Details: help("field")"""
    item = _item_name(item)
    args = {"item": item, "qty": qty, "town": town, "confirm": confirm, "reason": reason, "on_wild": on_wild}
    return _play("buy", args, lambda: _guard(lambda: _get_ctx()[2].buy(item, qty, town=town, confirm=confirm,
                                                                      **wild_kw(on_wild))))


@mcp.tool()
def sell(item: str, qty: int = 1, confirm: bool = False, reason: str | None = None, on_wild: str = "stop") -> dict:
    """[act] Sell `qty` of `item` from the bag to a Mart clerk (outside a Mart it travels to the nearest). YES only when the offer is qty x the sell price. done/sold with the money and bag read back; a `sold` event. Refused with nothing pressed for key items, HMs, items without a price, or more than the bag holds. The walk has travel_to's stops (`confirm=True` past encounter_at_risk) and `on_wild`. `reason` is logged. Details: help("field")"""
    item = _item_name(item)
    args = {"item": item, "qty": qty, "confirm": confirm, "reason": reason, "on_wild": on_wild}
    return _play("sell", args, lambda: _guard(lambda: _get_ctx()[2].sell(item, qty, confirm=confirm, **wild_kw(on_wild))))


@mcp.tool()
def nickname(name: str, reason: str | None = None) -> dict:
    """[act] Type `name` on the open naming keyboard and confirm it (yes to its prompt first, if the game asks: answer_prompt in battle, else choose(0)). Refused before pressing: not on the keyboard, a character the keyboard lacks, too long, or a name already used in the run. done/named records a `nickname` event; the result has `what` (pokemon, player, box) and the run's naming `theme`. `reason` is logged. Details: help("field")"""
    args = {"name": name, "reason": reason}
    return _shown(_play("nickname", args, lambda: _guard(lambda: _with_theme(_get_ctx()[2].nickname(name)))))


@mcp.tool()
def interact(direction: str | None = None, reason: str | None = None) -> dict:
    """[act] Face `direction` (up/down/left/right; default the current facing) and press A on what is there, then advance any dialogue until it ends or a prompt opens. Returns {status, reason, ...} with the text seen. `reason` is logged. Details: help("field")"""
    return _play("interact", {"direction": direction, "reason": reason}, lambda: _guard(lambda: _with_battle_hint(_get_ctx()[2].interact(direction))))


@mcp.tool()
def advance_dialog() -> dict:
    """[act] Press A through the open dialogue until it closes or a choice prompt opens; stops (step_budget) after 20 presses with no new text. An Egg hatching stops at interrupted/hatch_nickname_prompt (answer with answer_prompt). Returns {status, reason, ...} with the text seen. Details: help("field")"""
    return _play("advance_dialog", {}, lambda: _guard(lambda: _with_battle_hint(_get_ctx()[2].advance_dialog())))


@mcp.tool()
def choose(option: int | str, reason: str | None = None) -> dict:
    """[act] Pick `option` in the open prompt: its index counted from 0 or its name in `options`. Returns {status, reason, ...}; interrupted/naming_keyboard when it opened the keyboard (call nickname). `reason` is logged. Details: help("field")"""
    return _play("choose", {"option": option, "reason": reason}, lambda: _guard(lambda: _with_battle_hint(_get_ctx()[2].choose(option))))


@mcp.tool()
def battle_preview() -> dict:
    """[look] Damage numbers and turn order for the current battle; presses nothing, not recorded ({"error": ...} outside a battle). `mine` and `theirs`: one row per known move of each side: minPct/maxPct (% of the target's max HP), critMaxPct, `ko` (at its current HP), `kills_on_rolls`, `expected_pct`, `goes_first` (1, 0 or the chance), `goes_first_unless`, `effects`, and marks such as `no_effect`, `blocked`, `fails`, `damage: "unknown"`, `could_be_up_to` (judge KOs by these bounds) and `countered`. Also `order` (who moves first for the pair in `order.basis`, why; `order.priority`), `speed`, `act` (each side's chance), `hp`, `status`, `boosts`, `conditions`, `field`, `end_of_turn`, `warnings`, `notes`, `facts` (types, ability, held item per side) and `item_notes`. `switch_ins`: per living bench Pokémon {slot, name, hp after entry hazards, entry, facts, theirs, warning}. Wild battles: `catch` (ball odds or a refusal) and `run` (escape odds). Trainer battles: `trainer_items`. `exp_over_cap` / `catch_level_cap` when a KO or catch could take a member past the cap. Doubles: rows per position. Unknown damage or unread foe moves are never safe; foe numbers are estimates. Details: help("battle")"""
    def run():
        out = _get_ctx()[2].battle_preview()
        _recorder().saw_preview(out)        # a KO on the battle's first turn has no other prediction
        return out
    return _guard(run)


@mcp.tool()
def battle_turn(action: dict, reason: str | None = None) -> dict:
    """[act] Make one battle decision and press through the resulting text. Single battle: {"move": 0}. Double battle: {"orders": [{"pos": "left", "move": 1, "target": "foe_right"}, {"pos": "right", "switch": 4}]} (an item order: {"pos": "left", "item": "Potion", "target": 2}), one order per Pokémon of yours that gets a menu. Every party slot counts from 0 as in `team`; a nickname works too (`resolved` says who). `action` is exactly one of: {"move": 0-3} (a move slot, as battle_preview's `mine` lists them), {"switch": slot}, {"item": name, "target": slot} (medicine; an X item takes none; spends the turn), {"run": true} (wild battles; pages the intro text first), {"advance": true} (text to the next decision), {"evolution": "allow"|"cancel"}. In a double battle a move's `target` (foe_left, foe_right, ally, self) is given only when its preview row has `needs_target`; a `refused` order presses nothing; after a failure `held` lists what the game still holds; a faint stops at choose_switch with `position` and `empty`. Stops at the next decision: done/turn (the next preview as `state_summary`, its `switch_ins` compact: `switch_ins_full` points to battle_preview), done/battle_won, battle_lost, ran, caught, foe_fled or outcome_unknown; interrupted/choice_prompt (learn_move or answer_prompt), evolution, choose_switch (take the slot from its `party` list), unknown_screen, double_battle_unsupported (a wild double battle: nothing pressed, call ask_user); failed/<reason> when nothing or only the cursor moved. A refused action presses nothing. `new_events`: level-ups, moves learned, evolutions, the battle's end. `reason` (why) is logged. Details: help("battle")"""
    act, notes, bad = _battle_names(action)
    if bad:
        return bad
    return _noted(_play("battle_turn", {"action": act, "reason": reason}, lambda: _guard(lambda: _get_ctx()[2].battle_turn(act))), notes)


@mcp.tool()
def catch(ball: str, reason: str | None = None) -> dict:
    """[act] Throw `ball` (its in-game name, e.g. "Poké Ball") at the wild Pokémon from the action menu of a wild battle. Stops like battle_turn: done/caught, done/turn when it broke free, interrupted/choice_prompt for the nickname prompt (answer_prompt), or interrupted/naming_keyboard when the game asks no question (call nickname). Refused with nothing pressed in a trainer battle (illegal_action) and by the rules (rule_blocked: area used, a dupe, not counted, a banned ball; rule_check_failed); `rules` says what was decided. `level_cap` notes when the catch could take a member past the cap (never a refusal). `reason` is logged. Details: help("battle")"""
    ball = _item_name(ball)
    return _play("catch", {"ball": ball, "reason": reason}, lambda: _guard(lambda: _get_ctx()[2].catch(ball)))


@mcp.tool()
def learn_move(forget: int | None, reason: str) -> dict:
    """[act] Answer the open "Delete a move to make room for X?" prompt: `forget` is the move slot to replace (counted from 0, as `team` lists the moves) or None to skip the new move (None also answers "Stop learning X?"). `reason` (1-3 sentences: why) is recorded. Some games refuse an HM move: failed/forget_refused. In battle it then stops like battle_turn; outside a battle (TM, Rare Candy) it ends done/replaced or done/skipped. Details: help("battle")"""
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
    return _shown(_play("learn_move", {"forget": forget, "reason": reason}, lambda: _guard(run)))


@mcp.tool()
def answer_prompt(answer: str, reason: str = "") -> dict:
    """[act] Answer a battle yes/no prompt that has no tool of its own: "Use next POKéMON?" (use_next), "Give a nickname to X?" (nickname), "Will you change POKéMON?" (shift), "Add X to your party?" (add_to_party), or an Egg hatch's nickname question. `answer` is "yes" (A) or "no" (B); `reason` is logged. Presses nothing when no such prompt is open, or at a learn-move prompt (learn_move). Then continues like battle_turn (after yes to a nickname: interrupted/naming_keyboard, call nickname). Details: help("battle")"""
    return _play("answer_prompt", {"answer": answer, "reason": reason}, lambda: _guard(lambda: _get_ctx()[2].answer_prompt(answer, reason)))


@mcp.tool()
def choose_party(slots: list[int | str], reason: str | None = None) -> dict:
    """[act] Pick who fights on the party screen a battle beside a partner opens first (it shows CONFIRM under the party): `slots` are 1 to 3 different party members (nicknames or party indices counted from 0) in fighting order, the first leads. done/chosen with `chosen`; never presses B or CANCEL. Refused with nothing pressed for a bad pick or a Pokémon dead by the rules; an unexpected screen stops with `chosen` so far. `resolved` names who each slot went to. `reason` is logged. Details: help("battle")"""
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
    state = bag = gen = ball_gens = None
    try:
        from pipeline.battle.mechanics import rules_for

        r = rules_for(load_profile(rom_id))
        gen = None if r.get("assumed") else int(r["gen"])
        ball_gens = r.get("ball_gens")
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
    return ex, ledger, state, rules, bag, gen, ball_gens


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

        ex, ledger, state, rules, bag, gen, ball_gens = _lookup_env(need_bag)
        if need_bag:
            kw["bag"], kw["gen"] = bag, gen
        if fn_name == "item_info":
            kw["ball_gens"] = ball_gens
        if live:
            kw.update(_live_kwargs(live, ex, state))
        if fn_name == "find_item" and state is not None and getattr(state, "flags", b""):
            kw["flag_set"] = state.flag
        return getattr(lookups, fn_name)(ex, ledger, state, rules, **kw)
    except Exception as e:  # noqa: BLE001
        return {"error": f"{type(e).__name__}: {e}"}


@mcp.tool()
def bag(pocket: str | None = None) -> dict:
    """[look] What you carry, by pocket (Items, Poké Balls, TM/HM, Berries, Key Items): each item with its quantity and a one-line effect. `pocket` limits it to one; undiscovered pockets are under `not_discovered`. Needs the emulator. Read-only. Details: help("items")"""
    return _lookup("bag", live="bag", pocket=pocket)


@mcp.tool()
def team() -> dict:
    """[look] Your party in full, slot by slot (`slot` counted from 0, the index every tool takes): nickname, species, types, level, EXP to next level, HP, status, nature, ability, held item with its effect, moves, stats, IVs, EVs, shiny, and the Nuzlocke standing (dead, over the level cap, how and where obtained). An Egg shows `egg` and `hatch` (about how many steps it needs). After a lost run it adds `run_over`. Needs the emulator. Read-only. Details: help("field")"""
    return _lookup("team", live="team")


@mcp.tool()
def exp_share() -> dict:
    """[look] Whether you have the Exp. Share and whether it is on: {have, on, kind, source}. kind is party (a key item set with set_exp_share), held (a held item: on means a party Pokémon holds it), none or unknown; `on` is null when it cannot be read and `source` says why. Needs the emulator. Read-only. Details: help("field")"""
    return _guard(lambda: _get_ctx()[2].exp_share())


@mcp.tool()
def running() -> dict:
    """[look] Whether this ROM can run and whether running is on: {available, kind, key, on, source}. kind is hold_b (on is your set_running choice), auto_run_toggle (on from RAM when known, else from the key's last message, which a server restart forgets), none or unknown. `on` is null when it cannot be known and `source` says why. Needs the emulator. Read-only. Details: help("field")"""
    return _guard(lambda: _get_ctx()[2].running())


@mcp.tool()
def pc(box: int | str | None = None) -> dict:
    """[look] PC storage: the current box, every box (`box`, counted from 0) with its name and Pokémon (`slot`), which box is the graveyard (rules `pc.graveyard_box`, default the last box) and counts. `box` (number counted from 0 or name) returns that box with every field `team` has; a boxed Pokémon at 0 HP counts as dead. Needs the emulator. Read-only. Details: help("field")"""
    return _lookup("pc", live="pc", box=box)


@mcp.tool()
def area_info(area: str = "here") -> dict:
    """[look] An area (id e.g. "route-102", name, or "here"): its maps, whether its one encounter is used (with a run), and per method whether it is `open`, the species by evolution family with chance %, levels, `new` and `odds_new`. Also gifts and statics, `trainers` by map (with `beaten`), `notes` (the ROM wiki's lines), `reachable_now` (a gated way open now), `gates` (closed). Unknown names return {error, did_you_mean}. Read-only. Details: help("encounters")"""
    return _lookup("area_info", live="area", area=area)


@mcp.tool()
def species_info(name: str) -> dict:
    """[look] A species by name or id: types, base stats, abilities, catch rate, evolution family, level-up moves up to the level cap, TM/tutor moves, where it can be found (areas, methods, chances), gifts and statics, and (with a run) whether its family is caught or dead. Read-only. Details: help("encounters")"""
    return _lookup("species_info", name=name)


@mcp.tool()
def boss_info(name_or_id: str, vs_party: bool = False) -> dict:
    """[look] A boss trainer by name or id: its team sheet (party list, not send-out order; levels, moves, held items, IVs, ability or `ability_one_of`, `starting_boosts`), the bag `items`, the segment, `cap` (its own), `level_cap` (in force), `at` (where it stands) and `notes` (ROM wiki lines). A name gives every team of its upcoming fight (`sheets`, with `when` it is picked and if it `applies` now): plan for all; rematches, other fights: `other_teams`. `vs_party=True` adds per sheet `matchup` (each boss Pokémon vs each living member: best hits, who is faster) and `exp` (per member vs the cap); needs the emulator. Read-only. Details: help("bosses")"""
    out = _lookup("boss_info", name_or_id=name_or_id)
    if vs_party and "sheets" in out:
        return {**out, "sheets": [{**s, **m} for s, m in zip(out["sheets"], _vs_party(*out["sheets"]))]}
    return {**out, **_vs_party(out)[0]} if vs_party and "team" in out else out


def _vs_party(*views: dict) -> list[dict]:
    """boss_info's `matchup` (boss_matchup over the living party, the battle actor's tables and calc) and `exp`
    (RulesEngine.boss_exp; without a run there is no cap, so none), one per view; the emulator is read once."""
    from types import SimpleNamespace

    from pipeline.battle import matchup
    from pipeline.battle.mechanics import rules_for
    from pipeline.nuzlocke.engine import _mons

    try:
        c, p, exe = _get_ctx()
        st = read_state(c, p)
    except (ProfileError, BridgeError, BridgeTimeout, OSError) as e:
        return [{"matchup": {"error": f"no emulator: {e or type(e).__name__}"}} for _ in views]

    def one(view):
        try:
            eng = _recorder().engine
            # our own (no partner's) readable members, dead by the rules (the run ledger) left out
            party = [m for m in (eng._ours(st) if eng else _mons(st)) if not (eng and eng._is_dead(m))]
            rules = getattr(eng, "rules", None)
            ev = rules.trainer_ev(eng._badges(st)) if rules else None
            out = {"matchup": matchup.boss_matchup(view, party, exe.battle.tables, exe.battle.calc, rules_for(p),
                                                   badges=getattr(st, "badges", None),
                                                   **({"trainer_ev": ev} if ev else {}))}
            said = str(view.get("starting_boosts") or "none")
            if not said.startswith(("none", "not extracted")) and not any(t.get("starting_boosts") for t in view["team"]):
                out["matchup_note"] = f"these numbers do not count the starting stat boosts: {said}"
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

    return [one(v) for v in views]


@mcp.tool()
def next_boss() -> dict:
    """[look] The next boss for the run's badge count: the boss_info view of its fight (every team) and the level cap (`cap_unsure`: unread). Without a run it assumes 0 badges and says so. Read-only. Details: help("bosses")"""
    return _lookup("next_boss")


@mcp.tool()
def find_item(name: str) -> dict:
    """[look] Where to get an item: shops, item balls, hidden items and gifts with area, map, coordinates, story segment and `quantity` when more than one is given. With the emulator it adds `taken` to flagged sources, and with a discovered bag `in_bag`. Unknown names return {error, did_you_mean}. Read-only. Details: help("items")"""
    return _lookup("find_item", need_bag=True, name=name)


@mcp.tool()
def item_info(name: str) -> dict:
    """[look] An item's data: price, pocket, description, hold effect, battle use, decoded effect, and for balls the catch modifier rule. With the emulator and a discovered bag it adds `in_bag`. Read-only. Details: help("items")"""
    return _lookup("item_info", need_bag=True, name=name)


@mcp.tool()
def look():
    """[look] See the game screen now: the current 240x160 screen as an image. Presses nothing. Read-only, not recorded (no event, no file in the run); call it before any `press_buttons`. Details: help("notes")"""

    def run():
        c, _, _ = _get_ctx()
        with tempfile.TemporaryDirectory() as d:   # the bridge only writes shots to a path
            p = c.screenshot(Path(d) / "screen.png")
            return Image(data=Path(p).read_bytes(), format="png")

    return _guard(run)


@mcp.tool()
def screenshot(note: str = ""):
    """[look] Save a screenshot of the game screen into the run log (a `screenshot` event with an optional `note`) for the comic writer, and return it as an image too. To just look, use `look`. Presses nothing. Needs an active run. Details: help("notes")"""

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
    """[speak] Say something in your own voice for the run log: a thought, a plan, a reaction; `mood` is an optional one-word tone. `kind="note"` keeps a note instead (at most 400 characters) under `topic` (a-z, 0-9 and '-', at most 40 characters), read back by `recap`; `rom=True` (notes only) also writes it on the area's page of the ROM's wiki (`wiki`, or `wiki_skipped` / `wiki_error`). Refused with nothing written: bad_kind, bad_text, bad_topic. Presses nothing. Needs an active run. Details: help("notes")"""

    def run():
        _get_ctx()
        return _recorder().narrate(text, mood, kind, topic, rom)

    return _guard(run)


@mcp.tool()
def recap(narrations: int = 5) -> dict:
    """[look] The run so far, read back from the active run's log (for a fresh session): where, party (the dead marked), PC, badges, level cap, next boss, the dead, used areas, families caught, trainers beaten, open questions, your notes and the last `narrations` story lines. Bounded in size: long texts are cut and `*_left_out` counts what was left out; the log keeps everything. Presses nothing. Read-only. Details: help("notes")"""
    from pipeline.run import recap as rc
    from pipeline.run.context import active_run

    run = active_run()
    if run is None:
        return {"error": "no active run"}
    try:
        ex, ledger, state, *_ = _lookup_env()      # the active run's ledger (the recorder's engine, or a fresh fold of its log)
        return rc.recap(run.dir, ex, ledger, narrations, state)
    except Exception as e:  # noqa: BLE001
        return {"error": f"{type(e).__name__}: {e}"}


@mcp.tool()
def ask_user(question: str, kind: str = "puzzle", screenshot: bool = True) -> dict:
    """[speak] You are stuck (a puzzle, a rules question, anything else): log the question with a screenshot and notify the user. `kind` is puzzle, rules or other. Returns waiting_for_user and a `qid`: stop pressing buttons, ask the user in chat, then call user_answer. Presses nothing. Needs an active run. Details: help("notes")"""

    def run():
        _get_ctx()
        from pipeline.run import ask
        return ask.ask_user(_recorder(), question, kind, screenshot)

    return _guard(run)


@mcp.tool()
def user_answer(qid: str, answer: str) -> dict:
    """[speak] Record the user's answer to an ask_user question (by its `qid`): a `user_answer` event and a line in the ROM's wiki (the area's page for puzzle/other, rulings for rules). Presses nothing. Needs an active run. Details: help("notes")"""

    def run():
        _get_ctx()
        from pipeline.run import ask
        return ask.user_answer(_recorder(), qid, answer)

    return _guard(run)


@mcp.tool()
def help(topic: str | None = None) -> dict:
    """[look] The playing guide: tools by group (look, act, speak) and the habits. With `topic` (items, team, pc, nicknames, encounters, bosses, rules, ask_user, new_game, doubles, walking, battle, field, grind, notes) it says which tool answers what; most hold `details` per tool (every stop, refusal and result key); `rules` adds `briefing`: this run's Nuzlocke rules, read on every call; `rom_notes`: the active ROM's notes. A tool name gives that tool's details. Read-only."""
    import yaml

    from pipeline.run.context import active_run

    run = active_run()
    try:        # the active ROM's play notes (hack_features.yaml guide_notes); none when unreadable
        notes = yaml.safe_load((rom_dir(run.rom_id if run else os.environ["NUZ_ROM_ID"])
                                / "hack_features.yaml").read_text())["guide_notes"]
    except Exception:  # noqa: BLE001
        notes = None
    out = help_info(topic, notes if isinstance(notes, dict) else None)
    if topic == "nicknames" and "error" not in out:
        out = {**out, "theme": _theme() or "none set: pick a name that suits the Pokemon", "unique": "no two Pokemon in a run share a name"}
    return out


# -- test-run cheats: `nuz dev` for an agent with no shell (onboarding, D-505) ----------------------------------------
def _dev(what: str, a: dict) -> dict:
    from pipeline import dev
    try:
        run = dev.require_test_run(os.environ.get("NUZ_ROM_ID", ""))      # first: a refusal reads and writes nothing
        c, p, _ = _get_ctx()
        return {"result": "done", **dev.cheat(run, c, p, what, a)}
    except dev.DevError as e:
        return {"result": "refused", "reason": str(e)}
    except Exception as e:  # noqa: BLE001 - the bridge or the profile; dev.cheat logged a write that may have landed
        return {"result": "failed", "reason": f"{type(e).__name__}: {e}"}


@mcp.tool()
def dev_give_item(item: str, qty: int = 1) -> dict:
    """[dev] Test runs only: add `qty` of an item to the bag. Details: help("dev")"""
    return _dev("give-item", {"item": item, "qty": qty})


@mcp.tool()
def dev_remove_item(item: str, qty: int | None = None) -> dict:
    """[dev] Test runs only: take an item out of the bag (all of it without `qty`). Details: help("dev")"""
    return _dev("remove-item", {"item": item, "qty": qty})


@mcp.tool()
def dev_set_money(amount: int) -> dict:
    """[dev] Test runs only: set the money (0..999999). Details: help("dev")"""
    return _dev("set-money", {"amount": amount})


@mcp.tool()
def dev_heal_party() -> dict:
    """[dev] Test runs only: full HP and no status for the party, never the dead. Details: help("dev")"""
    return _dev("heal-party", {})


@mcp.tool()
def dev_set_party_mon(slot: int, level: int | None = None, exp: int | None = None, exp_to_next: int | None = None,
                      hp: int | None = None, status: str | None = None, moves: list[str] | None = None,
                      held_item: str | None = None, friendship: int | None = None) -> dict:
    """[dev] Test runs only: rewrite party slot `slot` (0..5); only the given fields change. Details: help("dev")"""
    return _dev("set-party-mon", {"slot": slot, "level": level, "exp": exp, "exp_to_next": exp_to_next, "hp": hp,
                                  "status": status, "move": moves, "item": _item_name(held_item), "friendship": friendship})


@mcp.tool()
def dev_add_party_mon(from_slot: int, personality: int | None = None) -> dict:
    """[dev] Test runs only: copy party slot `from_slot` into the first empty party slot. Details: help("dev")"""
    return _dev("add-party-mon", {"from_slot": from_slot, "personality": personality})


@mcp.tool()
def dev_set_flag(flag: int, on: bool) -> dict:
    """[dev] Test runs only: set or clear one event flag. Details: help("dev")"""
    return _dev("set-flag", {"flag": flag, "on": on})


@mcp.tool()
def dev_set_var(var: int, value: int) -> dict:
    """[dev] Test runs only: set one saved game variable (0x4000 and up) to 0..65535. Details: help("dev")"""
    return _dev("set-var", {"var": var, "value": value})


@mcp.tool()
def dev_set_badges(count: int) -> dict:
    """[dev] Test runs only: own the first `count` badges and none of the rest. Details: help("dev")"""
    return _dev("set-badges", {"count": count})


@mcp.tool()
def dev_warp(map_group: int, map_num: int, x: int, y: int) -> dict:
    """[dev] Test runs only: on the overworld, load map `map_group`.`map_num` with the player on tile (x, y). Details: help("dev")"""
    return _dev("warp", {"map_group": map_group, "map_num": map_num, "x": x, "y": y})


if __name__ == "__main__":
    mcp.run()
