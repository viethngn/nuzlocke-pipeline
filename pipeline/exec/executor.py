"""Executor: turns walk_to(x, y) into button presses, verifying each step against RAM."""
from __future__ import annotations

from pipeline.emu.client import EmuClient, KeyPress
from pipeline.exec import hatch
from pipeline.exec.dialogue import DialogueMixin, close_message
from pipeline.exec.field import FieldMixin
from pipeline.exec.fishing import FishingMixin
from pipeline.exec.fly import FlyMixin
from pipeline.exec.grind import GrindMixin
from pipeline.exec.items import ItemsMixin
from pipeline.exec.navigator import (_DIRS, DELTA, _FACINGS, RANGED_TYPES, STANDING_TYPES, beaten_unknown, _offmap_ok, double_walls, enter_elevation, ice_run, in_window, known_objects, ledge_landing, plan_path, stairs_landing,
                                     armed_values, live_triggers, map_var, sight_tiles, still_objects, trigger_runs, trigger_view)
from pipeline.exec.mart import MartMixin
from pipeline.exec.menus import START_MENU_HINT, mark_start_menu
from pipeline.exec.naming import NamingMixin
from pipeline.exec.pc import PcMixin
from pipeline.exec.result import GRASS_HINT, goal_result
from pipeline.exec.save import SaveMixin
from pipeline.exec.status import status_name
from pipeline.exec.travel import TravelMixin, _template_objs
from pipeline.nuzlocke.rules import NO_TRAINER_ITEMS
from pipeline.rom.profile import Profile
from pipeline.run.route import observe_blocker, observe_route, plan_route
from pipeline.state.reader import SCREEN_NOTES, GameState, read_state
from pipeline.world import behaviors as B
from pipeline.world.graph import DYNAMIC_MAP, WARP_ID_NONE
from pipeline.world.gates import GATE_STATES, GateRoom, GateSearchLimit, solid
from pipeline.world.mapdata import MAP_TYPE_UNDERWATER
from pipeline.world.grid import GATE_LEGEND, LEGEND, OBSTACLE_KIND, OBSTACLE_LEGEND, SIGHT_LIST_MAX, sight_unmarked, text_grid
from pipeline.world.rom_image import RomImage
from pipeline.world.world import World, WorldCache, warp_landing, warps

ARROW_TO_KEY = {"north": "up", "south": "down", "east": "right", "west": "left"}
KEY_TO_ARROW = {v: k for k, v in ARROW_TO_KEY.items()}
MAX_STEP_COUNT = 20
CHUNK = 10
TILE_FRAMES = 16          # one walking step's frames, the slowest a slide or current moves
MAP_SETTLE_FRAMES = 180
LOCK_WAIT_FRAMES = 60
# A ledge hop (32 frames) can still be landing when a press has landed a walk step.
STEP_SETTLE_FRAMES = 20
# One press per tile (but see _stretch), held less than a run step (8 frames) and a turn in place (8): a press starts at
# most one step or one turn whatever the run state (auto-run on or off, B held or not), so every per-tile check before
# it stays exact.
STEP_HOLD, STEP_RELEASE = 6, 3
# Surfing can move a tile in 4 frames (PlayerWalkFaster; upstream surfs at 8): held less than that, one tile at either
# speed. As long in all as a tap on foot, so a turn in place (8) is over before the next press.
SURF_HOLD, SURF_RELEASE = 3, 6
# Over plain floor one press is held for n tiles: (n - 1) run steps and a tap, so a runner lands on the n-th tile and a
# walker or one who first turned lands short of it, never past it. RUN_STEP_FRAMES is the fastest a player on foot moves.
RUN_STEP_FRAMES = 8
MAX_STRETCH = 12          # tiles: a surprise is seen soon, and the hold (94 frames) stays under the client's MAX_HOLD
# Without the avatar's tile-transition byte: wait after a press until a walk-speed step (16 frames) begun in it has landed.
LAND_WAIT = 8
LAND_POLL = 2
RUN_KINDS = ("hold_b", "auto_run_toggle")   # profile mechanics.run.kind: a fact about the ROM, never an on/off
MAX_REPLANS = 3
CARRY_READS = 60          # reads a tile apart while a current carries the player on after the walk's last press
HATCH_STOP_HINT = ("an Egg is hatching (\"Oh?\" or \"Huh?\"): nothing more was pressed. Call advance_dialog: it pages it and waits, "
                   "pressing nothing, through the hatch scene to its YES/NO nickname question; then answer_prompt(\"yes\") "
                   "and nickname(name)")
TRAINERBATTLE = 0x5C   # a trainer object's script starts `trainerbattle`; the id's offset by engine (_tb_id_off)
GATES_UNREAD = ("this room has rotating gates and their positions (game variables) can not be read: nothing pressed")


def _hp(m) -> int | None:
    return getattr(m, "hp", None)


def _fainted(before: GameState, after: GameState) -> bool:
    for b, a in zip(before.party, after.party):
        hb, ha = _hp(b), _hp(a)
        if hb is not None and ha is not None and hb > 0 and ha == 0:
            return True
    return False


def _coord_elevation(s: GameState, prev: GameState) -> int:
    """The elevation a step trigger under `s` compares (PlayerGetElevation): read when known, else the tile's own
    unless it is 0 or 15, then the one the player came with (`prev`)."""
    if getattr(s, "last_elevation", None) is not None:
        return s.last_elevation
    return s.elevation if s.elevation not in (0, 15) else prev.elevation


def _path_runs(world: World, start: tuple[int, int], path: list[str]) -> list[list[tuple[int, int]]]:
    """The tiles each step of `path` enters, its landing last: one, or every tile a slide on ice crosses (Way.slides); a
    ledge hop covers two tiles (its landing only), a horizontal press on sideways stairs lands diagonally
    (B.stairs_diagonal)."""
    runs = []
    slides = getattr(path, "slides", {})
    x, y = start
    for i, d in enumerate(path):
        if i in slides:
            runs.append(slides[i])
            x, y = slides[i][-1]
            continue
        dx, dy = DELTA[d]
        if world.in_bounds(x + dx, y + dy) and (diag := B.stairs_diagonal(world.behavior(x, y), world.behavior(
                x + dx, y + dy), _DIRS[d][2])):
            dx, dy = diag
        elif B.jump_dir(world.behavior(x + dx, y + dy)) is not None:
            dx, dy = dx * 2, dy * 2
        x, y = x + dx, y + dy
        runs.append([(x, y)])
    return runs


def _path_positions(world: World, start: tuple[int, int], path: list[str]) -> list[tuple[int, int]]:
    """Tile occupied after each step (index 0 = start)."""
    return [start, *(r[-1] for r in _path_runs(world, start, path))]


def _path_tiles(world: World, start: tuple[int, int], path: list[str]) -> set[tuple[int, int]]:
    """Every tile the path enters, those a slide only crosses too."""
    return {t for r in _path_runs(world, start, path) for t in r}


def _object_on(objects, tile):
    """The object standing on `tile` (another object before the player's following Pokémon), or None."""
    on = [o for o in objects if (o.x, o.y) == tuple(tile)]
    return next((o for o in on if not o.is_follower), on[0] if on else None)


def _floor_around(world: World, at: tuple[int, int]) -> set[tuple[int, int]]:
    """Every tile joined to `at` over tiles that are no wall, whatever their level, water or one-way edges."""
    seen, todo = {at}, [at]
    while todo:
        x, y = todo.pop()
        for dx, dy in DELTA.values():
            t = (x + dx, y + dy)
            if t not in seen and world.on_map(*t) and not world.tile(*t)[1]:
                seen.add(t)
                todo.append(t)
    return seen


def _why_unreachable(world: World, goal: tuple[int, int], swim: bool, goal_special: bool, *,
                     start: tuple[int, int], start_elev: int, objects: list, bumps: list = (),
                     blocked_edges: set = frozenset(), gates: tuple | None = None) -> str:
    """`bumps`: the refused steps in the order they happened, (x, y, dir, local id of the object on the tile
    stepped into at that moment, or None[, True when that object is the following Pokémon]); the last one is what
    stopped the walk. `blocked_edges`: edges bumped
    earlier in the walk, kept closed in the map-based reason. `gates` (a rotating-gate room's (GateRoom, orientations)):
    no gate-blind search names a cause there."""
    x, y = goal
    if not world.in_bounds(x, y) or not (world.on_map(x, y) or _offmap_ok(world, x, y)):
        return f"{goal} is off this map and not next to a map connection"
    if world.tile(x, y)[1] and not goal_special:
        return f"the target tile {goal} is not walkable (a wall, tree, rock or other solid tile): pick a tile next to it"
    if B.is_water(world.behavior(x, y)) and not swim and world.map.map_type != MAP_TYPE_UNDERWATER:
        return (f"the target tile ({x},{y}) is water: travel_to([{world.map_group}, {world.map_num}, {x}, {y}]) surfs "
                "there when the party can use Surf")
    if bumps:       # the map says the way is open: name what the bumps found, not a guess from the map
        def say(bx, by, d, oid, follower=False):
            tx, ty = bx + DELTA[d][0], by + DELTA[d][1]
            if follower:
                return f"your following Pokémon was at ({tx},{ty}) (object local id {oid})"
            return (f"object local id {oid} at ({tx},{ty}) was in the way" if oid is not None else
                    f"the step from ({bx},{by}) {d} into ({tx},{ty}) did not move you: something not in the map data "
                    "is there")
        out = f"what stopped the walk: {say(*bumps[-1])}"
        if len(bumps) > 1:
            out += ("; earlier steps that did not move (the walk went around them): "
                    + "; ".join(say(*b) for b in bumps[:-1]))
        return out
    if not swim and world.behavior(x, y) in B.ACRO_BIKE_ONLY:
        return (f"the target tile {goal} is an Acro Bike tile (a bumpy slope or a rail): a walker can not step on it, "
                "and the tools ride only the Mach Bike")
    if gates:
        return (f"no order of pushes of this room's rotating gates, from their positions read now "
                f"({list(gates[1])}, 0..3 = 0/90/180/270 degrees), opens a way from {start} to {goal}")
    if plan_path(world, start, start_elev, goal, [], swim=swim, blocked_edges=blocked_edges) is None \
            and (up := plan_path(world, start, start_elev, goal, [], swim=swim, blocked_edges=blocked_edges, climb=True)):
        if any(world.behavior(*t) == B.MB_CRACKED_FLOOR for t in _path_tiles(world, start, up)):
            return f"the only way crosses {B.CRACKED_FLOOR_HINT}; on foot {goal} can not be reached from here"
        if any(world.behavior(*t) == B.MB_CRACKED_FLOOR_HOLE for t in _path_tiles(world, start, up)):
            return f"the only way crosses {B.HOLE_HINT}; {goal} can not be reached from here"
        return ("the only way climbs a muddy slope (it slides a walker back down: only the Mach Bike at full speed goes "
                "up one: travel_to rides it there) or crosses an Acro Bike tile (a bumpy slope or a rail: the tools ride "
                f"only the Mach Bike), so on foot {goal} can not be reached from here")
    # without the objects: an object standing on that way is what blocks it
    path = plan_path(world, start, start_elev, goal, [], swim=swim, blocked_edges=blocked_edges)
    if path is not None:
        on = _path_tiles(world, start, path)
        named = [f"object local id {o.local_id} at ({o.x},{o.y}) is in the way"
                 + ("" if in_window(start, o.x, o.y) else " (its place in the ROM, too far off to be seen now: walk nearer to check)")
                 for o in objects if not o.is_follower and (o.x, o.y) in on]
        if named:
            return "; ".join(named)
    ice = ""
    if any(world.behavior(tx, ty) == B.MB_ICE for ty in range(world.height) for tx in range(world.width)):
        ice = ("; on ice you slide on until something stops you, and no order of slides gets there"
               if start in _floor_around(world, goal) else
               f"; walls close the floor around {goal} in on every side, so no slide gets there either: only a warp or a "
               "script could")
    near = sorted(((tx, ty) for tx in range(x - 3, x + 4) for ty in range(y - 3, y + 4)
                   if 0 < abs(tx - x) + abs(ty - y) <= 3 and (tx, ty) != start and world.on_map(tx, ty)
                   and not world.tile(tx, ty)[1]),
                  key=lambda t: (abs(t[0] - x) + abs(t[1] - y), t[1], t[0]))[:12]
    for t in near:
        if plan_path(world, start, start_elev, t, objects, swim=swim, blocked_edges=blocked_edges) is not None:
            return f"the nearest tile you can reach is ({t[0]},{t[1]}): no way from there to {goal}{ice}"
    return (f"no walkable way from here to {goal}: walls, water or one-way ledges cut it off "
            f"(call get_state(detail=True), or travel_to for a way round through other maps){ice}")


# Note 370: a trainer that turns (sight_tiles) may face away as you step, so the pair can come as two battles in a row.
TWO_IN_A_ROW = (". If one of them faces away as you step (a trainer that turns sees only the way it faces), one "
                "challenges you, and the other right after that battle with no turn on the field between: both "
                "battles start with the party order you step in with (party_order cannot run between them; a "
                "switch in battle can)")

class Executor(DialogueMixin, TravelMixin, FieldMixin, ItemsMixin, FishingMixin, PcMixin, NamingMixin, MartMixin, GrindMixin,
               SaveMixin, FlyMixin):
    _last_stop = None   # (reason, map, tile) of the last walk interrupted by dialogue or a script lock
    def __init__(self, client: EmuClient, profile: Profile, rom: RomImage, reader=None, battle=None):
        self.client = client
        self.profile = profile
        self.calls: list[dict] = []   # the phone calls read since the MCP server last took them (_read_call)
        self.rom = rom
        self.world_cache = WorldCache()
        self._read = reader or read_state
        self._battle = battle
        self.encounter_check = None   # (state, confirm, method) -> RulesEngine.walk_encounter's text, wired by the MCP server
        self.log_battle = None        # () -> the battle open in the run's log (open_battle_log), wired by the MCP server
        self.run_ledger = None        # () -> the run's RunLedger, wired by the MCP server (handed to the battle actor)
        self.catch_refusal = None     # () -> the rules' refusal of a catch now, wired by the MCP server (likewise)
        self.run_rules = None         # () -> the run's Rules, wired by the MCP server (likewise)
        self.exp_cap_note = None      # (battler personalities) -> RulesEngine.exp_cap_note, wired by the MCP server (likewise)
        self.run_dir = None           # the active run's folder, wired by the MCP server (the battle actor's discovery queue)
        self.hold_run = False         # hold_b ROMs: the player's set_running choice, honoured by every walked step
        self.run_seen = None          # {"on", "source"}: the toggle's last message seen by this process (no RAM address)

    # -- battle goals (pipeline.battle.actor) ---------------------------------------------------
    @property
    def battle(self):
        """The BattleActor, built on first use (ROM tables, and the calc service when it starts)."""
        if self._battle is None:
            from pipeline.battle.actor import BattleActor
            from pipeline.battle.mechanics import rules_for
            from pipeline.battle.preview import type_chart_patch
            from pipeline.calc.service import CalcService
            from pipeline.rom.tables import RomTables
            tables = RomTables(self.rom, self.profile)
            try:
                gen = rules_for(self.profile)["gen"]     # the same generation as the battle rules (Gen 9 when unknown)
                calc = CalcService(type_chart=type_chart_patch(tables, gen), gen=gen)
            except Exception:  # noqa: BLE001 - previews degrade to a plain summary without the calc
                calc = None
            self._battle = BattleActor(self.client, self.profile, tables, calc, reader=self._read,
                                       run_dir=self.run_dir)
            self._battle.log_battle = self.log_battle
            self._battle.run_ledger, self._battle.catch_refusal = self.run_ledger, self.catch_refusal
            self._battle.exp_cap_note, self._battle.run_rules = self.exp_cap_note, self.run_rules
        return self._battle

    def battle_turn(self, action: dict) -> dict:
        return self.battle.battle_turn(action)

    def catch(self, ball: str) -> dict:
        return self.battle.catch(ball)

    def answer_prompt(self, answer: str, reason: str = "") -> dict:
        s = self._state()
        if s.mode == "unknown":           # off the field and out of battle: an Egg's hatch scene, or a screen not known
            return self.hatch_answer(answer, s)
        return self.battle.answer_prompt(answer, reason)

    def choose_party(self, slots: list[int], reason: str = "") -> dict:
        from pipeline.battle.choose_party import choose_party
        return choose_party(self.battle, slots, reason)

    def battle_preview(self) -> dict:
        return self.battle.preview()

    def battle_block(self) -> dict | None:
        return self.battle.battle_block()

    def close(self) -> None:
        """Stop the calc subprocess if one was started."""
        calc = getattr(self._battle, "calc", None)
        if calc is not None:
            calc.close()

    def _state(self) -> GameState:
        s = mark_start_menu(self._read(self.client, self.profile), self)
        self.note_text(s)
        return s

    def _run_facts(self) -> dict:
        """Profile `mechanics.run`: {kind: hold_b | auto_run_toggle | none, key, messages: {on, off}}, what running
        this ROM has (messages: the text the toggle key shows, e.g. Seaglass "Auto Run Enabled.")."""
        return (getattr(self.profile, "mechanics", None) or {}).get("run") or {}

    def run_message(self, text) -> bool | None:
        """True / False when `text` is this ROM's auto-run on / off message, else None."""
        msgs = self._run_facts().get("messages") or {}
        t = " ".join(str(text or "").split())
        for on, key in ((True, "on"), (False, "off")):
            m = " ".join(str(msgs.get(key) or "").split())
            if m and m in t:
                return on
        return None

    def note_text(self, s) -> None:
        """Every state read: the toggle's own message on screen sets the tracked run state (this process's memory:
        a server restart forgets it until the next message; RAM, when known, is read instead)."""
        text = getattr(s, "text", None)
        got = self.run_message(text) if text else None
        if got is not None:
            self.run_seen = {"on": got,
                             "source": f"the game's message {' '.join(text.split())!r} when the toggle key was last "
                                       "pressed (kept in this server's memory: a restart forgets it)"}

    def _press(self, direction: str, tiles: int = 1) -> None:
        """One walking press, held for at most `tiles` tiles (_stretch), then wait for what it began to land (`_land`)."""
        keys = (direction.capitalize(),)
        run = self._run_facts()
        if self.hold_run and run.get("kind") == "hold_b":
            keys += (run.get("key") or "B",)
        hold, release = (tiles - 1) * RUN_STEP_FRAMES + STEP_HOLD, STEP_RELEASE
        if tiles == 1 and self._is_surfing(None):       # read at each tap: a walk can go ashore; a stretch is on foot
            hold, release = SURF_HOLD, SURF_RELEASE
        self.client.press([KeyPress(keys=keys, hold=hold, release=release)])
        # a tap starts its step at once; a walk step can begin on a long hold's last frame: wait for all of it
        self._land(LAND_WAIT if tiles == 1 else TILE_FRAMES)

    def _land(self, wait: int = LAND_WAIT) -> None:
        """Wait until the step a press began has landed, so the next press is not lost in it: poll
        layouts.PlayerAvatar.tile_transition_off to 0 (`nuz discover --only run_state`), else a fixed wait. Not a run
        reading: on Seaglass both a run and a walk step land within the press (measured 5 and 8 busy frames)."""
        sym = (getattr(self.profile, "symbols", None) or {}).get("gPlayerAvatar")
        off = ((getattr(self.profile, "layouts", None) or {}).get("PlayerAvatar") or {}).get("tile_transition_off")
        if sym is None or off is None:
            self.client.advance(wait)
            return
        waited = 0
        while waited < wait + 2 * LAND_POLL and self.client.read(sym.addr + off, 1)[0]:
            self.client.advance(LAND_POLL)
            waited += LAND_POLL

    def _auto_run_ram(self) -> tuple[bool, str] | None:
        """(on, where) from the auto-run byte: `sb2.autoRun` / `sb1.autoRun` (an offset into the save block, read
        through its pointer every time: the game relocates the save blocks) or a fixed `autoRun`; None when unknown."""
        syms, lay = self.profile.symbols, self.profile.layouts.get("AutoRun")
        if not lay:
            return None
        for name, ptr in (("sb2.autoRun", "gSaveBlock2Ptr"), ("sb1.autoRun", "gSaveBlock1Ptr"), ("autoRun", None)):
            sym = syms.get(name)
            if sym is None:
                continue
            if ptr is None:
                addr, where = sym.addr, f"{sym.addr:#x}"
            else:
                if ptr not in syms:
                    return None
                base = int.from_bytes(self.client.read(syms[ptr].addr, 4), "little")
                addr, where = base + sym.addr, f"{ptr} ({base:#x}) + {sym.addr:#x}"
            v = self.client.read(addr, 1)[0]
            return (v & lay["mask"]) == lay["on"], f"RAM {where} & {lay['mask']:#x}"
        return None

    def running(self) -> dict:
        """{available, kind, key, on, source}, read-only. kind from profile mechanics.run (a ROM fact): hold_b (on is
        the set_running choice), auto_run_toggle (on from RAM when known, else from the toggle's last message seen by
        this process), none; unknown when the profile does not say. on is None when it cannot be known and `source`
        says why."""
        m = self._run_facts()
        kind = m.get("kind")
        if kind == "none":
            return {"available": False, "kind": "none", "key": None, "on": False, "source": "this ROM has no running"}
        if kind not in RUN_KINDS:
            return {"available": None, "kind": "unknown", "key": None, "on": None,
                    "source": "profile has no mechanics.run {kind: hold_b | auto_run_toggle | none, key}"}
        key = m.get("key") or ("B" if kind == "hold_b" else "R")
        out = {"available": True, "kind": kind, "key": key}
        if kind == "hold_b":
            return {**out, "on": self.hold_run,
                    "source": f"your set_running choice: the walk tools hold {key} on each step while on"}
        ram = self._auto_run_ram()
        if ram is not None:
            return {**out, "on": ram[0], "source": ram[1]}
        if self.run_seen is None:
            self._state()                      # its message may be on screen now (note_text)
        if self.run_seen is not None:
            return {**out, **self.run_seen}
        return {**out, "on": None, "source": "unknown: no RAM address for it (`nuz discover --only run_state`, test runs "
                                             f"only), and this server process has seen no {key} message (a server "
                                             "restart forgets what was seen)"}

    def set_running(self, on: bool) -> dict:
        """hold_b: remember the choice (nothing pressed). auto_run_toggle with messages (Seaglass): tap the key, read
        its message as the proof, close it with A; tap again once if it gave the other state. Without messages (a
        silent toggle): tap once only when RAM knows the state, and read RAM back."""
        on = bool(on)
        goal = {"type": "set_running", "on": on}
        s, info = self._state(), self.running()

        def res(status, reason, st, hint=None, steps=0, **kw):
            return {**goal_result(status, goal, reason, steps, st, hint), "running": info, **kw}

        if info["kind"] == "none":
            return res("failed", "no_running", s, "this ROM has no running (nothing pressed)")
        if info["kind"] == "unknown":
            return res("failed", "unknown_kind", s, info["source"] + " (nothing pressed)")
        if info["kind"] == "hold_b":
            self.hold_run = on
            info = self.running()
            return res("done", "set", s)
        if info["on"] is on:
            return res("done", "already", s)
        msgs = self._run_facts().get("messages") or {}
        ram = info["source"].startswith("RAM")
        if info["on"] is None and not msgs:
            return res("failed", "state_unknown", s, f"{info['source']}; pressing {info['key']} blind could turn it the "
                                                     "wrong way (nothing pressed)")
        if s.mode != "overworld":
            status, reason, s, hint = self._not_walkable(s)
            return res(status, reason, s, hint)
        key = info["key"]
        if not msgs:                           # a silent toggle: RAM reads it back
            self.client.press([KeyPress(keys=(key,), hold=2, release=8)])
            after = self._state()
            info = self.running()
            if info["on"] is not on:
                return res("failed", "unverified", after, f"pressed {key} once but RAM still reads on={info['on']}",
                           steps=1)
            return res("done", "toggled", after, steps=1, verified_by="ram")
        # The toggle shows its message ("Auto Run Enabled."): the text is the proof; one A closes it. A second press
        # only when the first gave the other state (it was unknown, or the tracked state was wrong).
        texts, presses = [], 0
        for _ in range(2):
            self.client.press([KeyPress(keys=(key,), hold=2, release=8)])
            presses += 1
            st = self._state()
            waited = 0
            while not (st.mode == "dialogue" and st.text) and waited < LOCK_WAIT_FRAMES:
                self.client.advance(CHUNK)
                waited += CHUNK
                st = self._state()
            texts.append(st.text)
            got = self.run_message(st.text) if st.mode == "dialogue" else None
            if got is None:
                info = self.running()
                return res("failed", "unexpected_text", st,
                           f"pressed {key} {presses}x; expected {msgs.get('on')!r} or {msgs.get('off')!r}, the screen "
                           f"shows {st.text!r} (mode {st.mode}); nothing more pressed: look", steps=presses, texts=texts)

            def screen(_c):
                s2 = self._state()
                return s2.mode, s2.text
            closed, mode, text, n = close_message(self.client, screen, lambda t: self.run_message(t) is not None)
            presses += n
            if not closed:
                info = self.running()             # the message already told the state
                return res("failed", "not_closed", self._state(),
                           f"{n} A press(es) did not close {texts[-1]!r}; the screen is {mode} {text!r}: advance_dialog",
                           steps=presses, texts=texts)
            st = self._state()
            if got is on:
                info = self.running()
                return res("done", "toggled", st, steps=presses, texts=texts, verified_by="message")
        info = self.running()
        return res("failed", "unverified", st, f"pressed {key} twice and the game said {texts!r}", steps=presses,
                   texts=texts)

    def keys_pressed(self, keys) -> None:
        """press_buttons pressed `keys`: the auto-run key pressed outside set_running makes the tracked state stale
        (press_buttons then reads the state: its message, when still open, sets it again through note_text)."""
        m = self._run_facts()
        key = (m.get("key") or "R").upper()
        if m.get("kind") == "auto_run_toggle" and any(str(k).upper() == key for k in keys):
            self.run_seen = None

    def _await(self, prev_map: tuple[int, int]) -> GameState:
        """Read state after a press, advancing until a map change / script lock has settled."""
        s = self._state()
        waited = 0
        stable = 0
        last_map = (s.map_group, s.map_num)
        changed_seen = last_map != prev_map
        while True:
            cur = (s.map_group, s.map_num)
            if s.mode == "battle":
                return s
            if cur != prev_map:
                changed_seen = True
            if changed_seen:
                if s.mode == "overworld":
                    stable = stable + 1 if cur == last_map else 1
                else:
                    stable = 0
                if stable >= 2:
                    return s
                budget = MAP_SETTLE_FRAMES
            else:
                if s.mode == "overworld":
                    return s
                budget = LOCK_WAIT_FRAMES
            if waited >= budget:
                return s
            self.client.advance(CHUNK)
            waited += CHUNK
            last_map = cur
            s = self._state()

    def _await_battle(self, st: GameState, frames: int = 120) -> GameState:
        """A wild battle's intro locks the screen longer than _await waits before gMain says battle: advance up to
        `frames` more while it is not a battle; return the state then."""
        waited = 0
        while st.mode != "battle" and waited < frames:
            self.client.advance(CHUNK)
            waited += CHUNK
            st = self._state()
        return st

    def _through_lock(self, st: GameState, frames: int = 120) -> tuple[GameState, str | None]:
        """After a step: wait out a silent lock (_await_battle), and read a phone call that rang to its end. (state, why
        the goal must stop though the field is free, as _read_call gives it)."""
        if self._locked(st) and st.screen != "match_call":
            st = self._await_battle(st, frames)
        return self._read_call(st) if st.screen == "match_call" else (st, None)

    def _locked(self, st: GameState) -> bool:
        """The field is locked with no message: a wild battle's transition (or a silent script), not a dialogue."""
        return st.mode == "unknown" or (st.mode == "dialogue" and not st.text)

    def _ride_out(self, st: GameState) -> tuple[GameState, bool]:
        """(state, still moving): on a current the game moves the player on by itself (ForcedMovement, no input) until
        calm water or a blocked push; wait until two reads a tile apart agree or the tile is calm, at most CARRY_READS.
        A carry across a map edge reads locked with no message while the next map loads (item 317): still the ride."""
        for _ in range(CARRY_READS):
            silent = st.mode == "dialogue" and not st.text      # only after a carried step: we enter on the overworld
            if not silent:
                if st.mode != "overworld":
                    return st, False
                world = self.world_cache.get(self.client, self.profile, self.rom, st)
                if not (world.in_bounds(st.x, st.y) and B.current_dir(world.behavior(st.x, st.y))):
                    return st, False
            self.client.advance(TILE_FRAMES)
            last, st = st, self._state()
            if last.mode == "overworld" and \
                    (st.x, st.y, st.map_group, st.map_num) == (last.x, last.y, last.map_group, last.map_num):
                return st, False
        return st, True

    def _slide_out(self, st: GameState, pm: tuple[int, int], reads: int) -> tuple[GameState, bool]:
        """(state, still moving) once a hop or a slide has ended: two equal reads a tile apart, a map other than `pm`, or
        no longer the field; at most `reads` reads."""
        for _ in range(reads):
            if st.mode != "overworld" or (st.map_group, st.map_num) != pm:
                return st, False
            self.client.advance(TILE_FRAMES)
            last, st = st, self._state()
            if (st.x, st.y) == (last.x, last.y) and st.mode == "overworld":
                return st, False
        return st, True

    def _settle_step(self, st: GameState) -> tuple[GameState, str | None]:
        """The last step may still be landing when the walk stops: the game checks for a wild encounter on the frame
        the step ends and locks the field that frame (field_control_avatar.c, battle_setup.c DoStandardWildBattle).
        Only on an encounter tile: wait out the rest of the step, then what locked the field (_through_lock)."""
        world = self.world_cache.get(self.client, self.profile, self.rom, st)
        if not (world.in_bounds(st.x, st.y) and world.encounter_kind(st.x, st.y)):
            return st, None
        waited = 0
        while st.mode == "overworld" and waited < STEP_SETTLE_FRAMES:
            self.client.advance(CHUNK)
            waited += CHUNK
            st = self._state()
        return self._through_lock(st, LOCK_WAIT_FRAMES + 120)

    def _learn_prompt_open(self, b) -> bool:
        """A learn-move question (learn_move / stop_learning) is up on the battle screen; False when unreadable."""
        from pipeline.battle.screen import prompt_kind, read_screen
        from pipeline.battle.texts import load_texts

        try:
            texts = getattr(b, "texts", None) or load_texts(getattr(self.profile, "rom_id", None))
            scr = read_screen(self.client, self.profile, texts)
            return scr.phase == "prompt" and prompt_kind(scr.all_text, texts, scr.script_kind) in ("learn_move",
                                                                                                    "stop_learning")
        except Exception:  # noqa: BLE001 - no battle screen read: the plain battle hint
            return False

    def _not_walkable(self, s: GameState) -> tuple:
        """(status, reason, state, hint) for a walking tool called off the overworld: a battle open or starting is
        interrupted/battle (its hint names a learn-move prompt or an evolution scene left open after it, and the call
        that answers it); anything else is failed/not_in_overworld saying what the screen is. Nothing is pressed."""
        if self._locked(s):
            s = self._await_battle(s, LOCK_WAIT_FRAMES + 120)
        b = getattr(self, "_battle", None)        # _battle, not .battle: never builds the actor here
        if s.mode == "battle":
            pend = (b._pending_learn if b is not None else None) or {}
            # the battle screen names the prompt (GameState.text is read only in dialogue); a stale _pending_learn
            # (answered by press_buttons) only names who
            if self._learn_prompt_open(b):
                who = f" ({pend['mon']} learning {pend['move']})" if pend.get("mon") and pend.get("move") else ""
                return ("interrupted", "choice_prompt", s, f"a learn-move prompt is open after the battle{who}: answer "
                        "it with learn_move(forget=slot or None); nothing walked")
            return "interrupted", "battle", s, "a battle is open: battle_turn plays it on; nothing walked"
        if b is not None and b._evo is not None and b.in_evolution_scene():
            return ("interrupted", "battle", s, "an evolution scene is open after the battle: battle_turn({\"evolution\":"
                    " \"allow\"|\"cancel\"}), or learn_move at its learn-move question; nothing walked")
        if s.mode == "dialogue":
            what = START_MENU_HINT if s.screen == "start_menu" else \
                f"a message is open ({s.text!r}): advance_dialog, or choose at a question" if s.text else \
                "a list is open: choose(n) picks an entry, `look` shows it" if s.prompt_open else \
                s.dialogue_notes()["note"]
        elif s.screen in SCREEN_NOTES:
            return "failed", "not_in_overworld", s, SCREEN_NOTES[s.screen] + "; nothing pressed"
        elif s.mode == "overworld":
            what = "the field was locked a moment (a fade or a script) and is free now: call again"
        else:
            # the title screen and main menu read as unknown too (no mode signature names them): never pressed here
            what = ("the screen is not the field (a menu, a fade, a cutscene, or the title screen and main menu after a start): look;"
                    " at the title screen or the start of a new game see help(\"new_game\")")
        return "failed", "not_in_overworld", s, f"{what}; nothing pressed"

    def _poll_map_change(self, prev_map: tuple[int, int]) -> GameState:
        """Advance in chunks until the map id changes (or battle), up to 180 frames; then settle."""
        s = self._state()
        waited = 0
        while (s.map_group, s.map_num) == prev_map and s.mode != "battle" and waited < MAP_SETTLE_FRAMES:
            self.client.advance(CHUNK)
            waited += CHUNK
            s = self._state()
        if (s.map_group, s.map_num) != prev_map and s.mode != "battle":
            s = self._await(prev_map)
        return s

    def _trainer_id(self, script: int) -> int | None:
        """GetTrainerFlagFromScriptPointer: the trainer id in the object's `trainerbattle`; None when unreadable."""
        try:
            return self.rom.u16(script + self._tb_id_off()) if self.rom.u8(script) == TRAINERBATTLE else None
        except Exception:  # noqa: BLE001 - no ROM or a bad pointer: the trainer counts as unbeaten
            return None

    def _tb_id_off(self) -> int:
        """Trainer A's id offset in `trainerbattle`: +3 in 1.15.2's fixed form (op, flags, localIdA, trainerA), else +2
        (op, type, trainer)."""
        if getattr(self, "_tb_off", None) is None:
            from pipeline.rom.extract.script import TB_FIXED_ARGS, cmds_for
            self._tb_off = 3 if len(cmds_for(self.profile)[TRAINERBATTLE]["args"]) == TB_FIXED_ARGS else 2
        return self._tb_off

    def _trainer_info(self, tid: int | None) -> dict:
        """{"trainer": class and name, "team": ["Species LvN @ held item"], "items": its bag} from
        extracted/trainers.json, when known (an unknown trainer shows no team and no items)."""
        if getattr(self, "_trainers", None) is None:
            import json

            from pipeline import paths
            try:
                rows = json.loads((paths.rom_dir(self.profile.rom_id) / "extracted" / "trainers.json").read_text())
                self._trainers = {t["id"]: t for t in rows}
            except (OSError, ValueError, KeyError, TypeError):
                self._trainers = {}
        t = self._trainers.get(tid)
        if t is None:
            return {"trainer": f"trainer {tid}" if tid is not None else "a trainer"}
        items = [i["item_name"] for i in t.get("items") or [] if i.get("item_name")]
        rules = self.run_rules() if items and getattr(self, "run_rules", None) else None
        no_items = rules is not None and not rules.trainer_items
        from pipeline.nuzlocke.lookups import boost_lines
        return {"trainer": " ".join(x for x in (t.get("class_name"), t.get("name")) if x),
                "team": boost_lines([f"{m['species_name']} Lv{m['level']}"
                                     + (f" @ {m['item_name']}" if m.get("item_name") else "")
                                     for m in t.get("party", [])], t),
                **({"items": [], "items_note": NO_TRAINER_ITEMS} if no_items else {"items": items} if items else {}),
                **({"double": True} if t.get("double") else {})}

    def _watchers(self, s: GameState, world: World, objects=None) -> list[dict]:
        """Unbeaten trainers on `world`'s map with the tiles they see. Unknown (no flags, no ROM) counts as unbeaten.
        `objects`: the map's objects (default the player's map, read live now; a map ahead passes its ROM templates).
        Sight stops at an object only on the player's map: a live object read now whose template never moves and whose
        elevation is compatible with the trainer's (trainer_see.c: AreElevationsCompatible; 0 matches any, an unknown
        one never blocks). A map ahead's templates never block: their presence and place are not known."""
        live = {o.local_id: o for o in (s.objects if objects is None else objects) if not o.is_follower}
        still = {} if objects is not None else {
            p: live[i] for p, i in still_objects(world, list(live.values())).items()}
        out = []
        for t in world.map.objects:
            if not t.trainer_type or not t.trainer_range:
                continue
            o = live.get(t.local_id)
            if o is None and t.flag_id and s.flag(t.flag_id):
                continue                       # hidden by its flag (an off-screen trainer is not live either)
            tid = self._trainer_id(t.script)
            beaten = s.trainer_beaten(tid) if tid is not None else None
            if beaten:
                continue                       # beaten
            at = (o.x, o.y) if o else (t.x, t.y)
            spots = {at}
            if t.movement_type in RANGED_TYPES:      # a walker sees from any tile of its range (a 0 range is 1)
                rx, ry = max(1, t.range_x), max(1, t.range_y)
                spots |= {(x, y) for x in range(t.x - rx, t.x + rx + 1) for y in range(t.y - ry, t.y + ry + 1)
                          if world.in_bounds(x, y) and not world.tile(x, y)[1]}
            te = o.elevation if o else t.elevation
            blockers = frozenset(p for p, b in still.items() if p != at and te is not None
                                 and getattr(b, "elevation", None) is not None and (0 in (te, b.elevation)
                                                                                    or te == b.elevation))
            out.append({"tiles": set().union(*(sight_tiles(world, *p, t.trainer_type, t.movement_type, t.trainer_range,
                                                           t.elevation, blockers) for p in spots)),
                        "at": list(at), **self._trainer_info(tid),
                        **({"beaten_unknown": beaten_unknown(s, tid)} if beaten is None else {})})
        return out + self._battle_triggers(s, world)

    def _battle_triggers(self, s: GameState, world: World) -> list[dict]:
        """The step triggers of `world`'s map whose script starts a trainer battle not yet fought, as watchers of their
        own tile (`trigger`: its trigger_view): walked around like a trainer's sight, stopped before, crossed only with
        fight_trainers. Fought: some branch's trainers all read beaten (a rival's one variant for this starter and
        gender), none of them behind a trigger with another variable too. Unknown (no flags) counts as not fought. One
        whose own variable reads off is left out (map_var: a temporary one only on the map `s` was read on); read on, it
        "starts" a battle; unread, it "may start" one. A scripted wild battle is not here (encounter_at_risk,
        _wild_triggers)."""
        key = f"{world.map_group}.{world.map_num}"
        try:
            recs = getattr(self._nav(), "triggers", {}).get(key, {})
        except Exception:  # noqa: BLE001 - no world data: no triggers known
            return []
        var = map_var(s, key)
        out = []
        armed_by: dict = {}         # trainer id -> the variables of the triggers that start its battle
        for r in (r for rs in recs.values() for r in rs):
            for t in (t for g in (r.get("battle") or {}).get("trainers") or [] for t in g):
                armed_by.setdefault(t, set()).add(r["var"])
        for tile, rs in live_triggers(recs, var).items():
            for r in rs:
                groups = (r.get("battle") or {}).get("trainers")
                # one trainer behind several alarms, each with its own variable: its flag does not say which one is spent
                if not groups or any(all(s.trainer_beaten(t) and len(armed_by[t]) == 1 for t in g) for g in groups):
                    continue
                el = world.tile(*tile)[2] if world.in_bounds(*tile) else 0
                if r["elevation"] and el not in (0, 15) and el != r["elevation"]:
                    continue        # one standing there has the tile's elevation: the coord event never fires for him
                ids = sorted({t for g in groups for t in g})
                info = [self._trainer_info(t) for t in ids]
                names = " or ".join(dict.fromkeys(i["trainer"] for i in info))
                w = {"tiles": {tile}, "at": list(tile), "trainer": names,
                     "trigger": trigger_view(r, self._item_name) | {"battle": "trainer"}}
                if len(info) == 1:
                    w |= {k: v for k, v in info[0].items() if k != "trainer"}
                else:       # which variant the script picks (the starter, the player's gender) is a check not read
                    w["variants"] = [{"trainer": i["trainer"], **({"team": i["team"]} if i.get("team") else {})}
                                     for i in info]
                if not s.flags:
                    w["beaten_unknown"] = "no flags"
                if trigger_runs(r, var, armed_values(recs)) is None:
                    w["unread_var"] = (f"it runs only while variable {r['var']:#x} is {r['value']}, which is not read "
                                       "or another step trigger here can set")
                out.append(w)
        return out

    def _wild_triggers(self, s: GameState) -> dict:
        """{tile: the stop's text} of this map's step triggers whose script starts a wild battle (a static encounter):
        stopped before unless confirm=True. One whose own variable reads off is spent: no stop; so is one whose map
        script arms it only under flag checks (`armed_while`) that read otherwise."""
        key = f"{s.map_group}.{s.map_num}"
        try:
            recs = getattr(self._nav(), "triggers", {}).get(key, {})
        except Exception:  # noqa: BLE001 - no world data: no triggers known
            return {}
        out = {}
        var, armed = map_var(s, key), armed_values(recs)
        for tile, rs in live_triggers(recs, var).items():
            for r in rs:
                arm = r.get("armed_while") or []
                if arm and s.flags and not all(s.flag(c["flag"]) == c["set"] for c in arm):
                    continue        # its map script no longer arms it (the battle's own flag reads spent)
                if wild := (r.get("battle") or {}).get("wild"):
                    names = " or ".join(str(self._species().get(str(sp), {}).get("name") or f"species {sp}")
                                        if sp is not None else "a Pokémon the script sets elsewhere" for sp in wild)
                    runs = ("whether it still runs is not read" if trigger_runs(r, var, armed) is None else
                            f"it runs while variable {r['var']:#x} is {r['value']} (it reads {r['value']})" if r["var"]
                            else "it runs on every step")
                    out[tile] = (f"the step trigger at {tile} starts a wild battle with {names} (a static encounter: "
                                 f"the area's one chance while its encounter is unused, and a strong foe can KO); {runs}. "
                                 "Nothing was pressed for it: call again with confirm=True to step on")
        return out

    def room_objects(self, s: GameState) -> list[dict]:
        """The map's objects: every ROM template not hidden by its set flag, joined with the live ones by local id,
        then live objects no template names. Kind from the template's trainer type and extracted/script_events.json
        (trainer, static, gift, item; else npc; unknown when the events data is missing), never from graphics.
        Followers are left out."""
        key = f"{s.map_group}.{s.map_num}"
        events: dict[int, dict] = {}
        battles: dict[int, list] = {}      # object id -> every trainer id its script can fight, in event order
        rank = ("trainer_battle", "static_mon", "gift_mon", "gift_item", "item_ball")   # an object's main event first
        obstacles = self._obstacle_scripts()
        for e in self._events():
            if e.get("source") == "object" and e.get("map") == key and e.get("type") in rank:
                if e["type"] == "trainer_battle" and e.get("trainer") not in battles.setdefault(e["object_id"], []):
                    battles[e["object_id"]].append(e.get("trainer"))
                old = events.get(e["object_id"])
                if old is None or rank.index(e["type"]) < rank.index(old["type"]):
                    events[e["object_id"]] = e
        live = {o.local_id: o for o in s.objects if not o.is_follower}
        world = self.world_cache.get(self.client, self.profile, self.rom, s)
        out = []
        for t in world.map.objects:
            o = live.pop(t.local_id, None)
            if o is None and t.flag_id and s.flag(t.flag_id):
                continue                       # hidden by its flag (a taken item ball, a gone NPC)
            e = events.get(t.local_id, {})
            taken = s.flag(e["flag"]) if s.flags and e.get("flag") else None    # a received gift keeps its object
            row = {"id": t.local_id, "at": [o.x, o.y] if o else [t.x, t.y], "live": o is not None}
            if o is None:
                row["spawned"] = False         # off the camera's spawn window: shown at its template tile (D-224)
            if t.movement_type in RANGED_TYPES:
                row["wanders"] = True          # walks within its range: `at` is a snapshot
            if t.script in obstacles and not t.trainer_range:      # a boulder's template may carry a trainer type, sight 0
                row["kind"] = OBSTACLE_KIND[obstacles[t.script]]
            elif t.trainer_type or e.get("type") == "trainer_battle":
                tid = self._trainer_id(t.script)
                # a script that branches (the starter, the player's gender) names every trainer it can fight: none picked
                tids = [tid] if tid is not None else battles.get(t.local_id) or [None]
                vals = [s.trainer_beaten(x) if x is not None else None for x in tids]
                row |= {"kind": "trainer",
                        "trainer": " / ".join(dict.fromkeys(self._trainer_info(x)["trainer"] for x in tids)),
                        "beaten": True if True in vals else None if None in vals else False}   # any variant fought
                if row["beaten"] is None:
                    row["beaten_unknown"] = beaten_unknown(s, tids[vals.index(None)])
                if t.trainer_type:                 # a trainer without one (a leader) battles only when talked to
                    row |= {"sight": t.trainer_range, "can_face": list(_FACINGS.get(t.movement_type, DELTA))
                            if t.trainer_type == 1 else list(DELTA)}
            elif e.get("type") in ("static_mon", "gift_mon"):
                row |= {"kind": "static" if e["type"] == "static_mon" else "gift", "species": e.get("species_name"),
                        "taken": taken}
            elif e.get("type") == "gift_item":
                row |= {"kind": "gift_item", "item": e.get("item_name"), "taken": taken}   # "gift" is a gift Pokemon only
            elif e.get("type") == "item_ball":
                row |= {"kind": "item", "item": e.get("item_name"), "taken": taken}
            else:
                row["kind"] = "npc" if self._script_events else "unknown"     # no events data: never a guessed npc
            out.append(row)
        out += [{"id": o.local_id, "at": [o.x, o.y], "live": True, "kind": "unknown"} for o in live.values()]   # no template, no event: not a guessed npc
        return out

    def _is_boulder(self, world: World, o) -> bool:
        obstacles = self._obstacle_scripts()
        return any(t.local_id == o.local_id and obstacles.get(t.script) == "strength" for t in world.map.objects)

    def room_grid(self, s: GameState) -> dict:
        """A 15 x 11 text picture around the player (grid.text_grid): a larger map shows only this window, whose
        top-left tile is `origin`, so a cell's map coordinates are origin + (column, row)."""
        world = self.world_cache.get(self.client, self.profile, self.rom, s)
        sight = set().union(*(w["tiles"] for w in self._watchers(s, world) if not w.get("trigger")))
        origin = [s.x - 7, s.y - 5]
        gr = self._gate_room(s)
        arms = gr[0].arm_tiles(gr[1]) if isinstance(gr, tuple) else {}
        rows = text_grid(world, (s.x, s.y), self.room_objects(s), sight, arms=arms)
        drawn = set("".join(rows).upper())
        out = {"origin": origin, "rows": rows, "legend": LEGEND + (GATE_LEGEND if arms else "") + "".join(
            f", {v}" for k, v in OBSTACLE_LEGEND.items() if k in drawn)}
        if isinstance(gr, str):
            out["gates_unread"] = gr.replace(": nothing pressed", ": no gate arm is drawn")
        if seen := sight_unmarked(rows, origin, sight):          # sight over grass, a ledge or water carries no `!`
            out["sight_unmarked"] = seen[:SIGHT_LIST_MAX]
            if len(seen) > SIGHT_LIST_MAX:
                out["sight_unmarked_more"] = len(seen) - SIGHT_LIST_MAX
        return out

    def _gate_room(self, s: GameState):
        """This map's rotating gates from rotating_gates.json: None when no puzzle is known here (no file, or the map
        is not in it); a str (why nothing is pressed) when its puzzle was refused at extraction or the orientations
        can not be read; else (GateRoom, the orientations read now from `s`)."""
        try:
            data = self._nav().gates
        except Exception:  # noqa: BLE001 - no world data: no gate room known
            return None
        key = f"{s.map_group}.{s.map_num}"
        p = (data.get("puzzles") or {}).get(key) if isinstance(data, dict) else None
        if p is None:
            return None
        if "gates" not in p:
            return (f"this room has rotating gates but the ROM read could not say where they are ({p.get('refused')}): "
                    "nothing pressed")
        room = GateRoom(p, data["tables"])
        orient = room.orient_from_vars(map_var(s, key))
        return GATES_UNREAD if orient is None else (room, orient)

    def _stop_reason(self, s: GameState, prev: GameState | None = None) -> str:
        """Why a walk stopped off the field: egg_hatching ("Oh?" / "Huh?" with an Egg due, or an Egg that just hatched),
        dialogue (a message) or script_lock (a lock with no message)."""
        if s.mode != "battle" and hatch.looks_like_hatch(s.text, getattr(prev, "party", None) or [], s.party):
            return "egg_hatching"
        return "dialogue" if s.mode == "dialogue" else "script_lock"

    def _hatch_tail(self) -> str:
        return "" if hatch.SIGNATURE in (getattr(self.profile, "mode_signatures", None) or {}) else "; " + hatch.HAND_STEPS

    def _stop_hint(self, s: GameState, reason: str, goal, prev: GameState | None = None, path=()) -> tuple[str, bool]:
        """(hint, repeated) for a walk stopped by dialogue or a script lock: the text on screen, where it stopped and
        where it was heading, a script that moved the player off `path`, and a second dialogue stop here in a row."""
        here = (s.x, s.y)
        parts = [HATCH_STOP_HINT + self._hatch_tail()] if reason == "egg_hatching" else []
        key = f"{s.map_group}.{s.map_num}"
        moved = prev is not None and (s.map_group, s.map_num) != (prev.map_group, prev.map_num)
        name = self._map_name(key) if moved else None
        parts += [f'on screen: "{s.text}"' if s.text else
                  "a list is open with no text" if s.prompt_open else "no text on screen yet (advance_dialog reads it)",
                  f"the map changed to {key}" + (f" ({name})" if name else "") + f"; the walk stopped at {here}"
                  if moved else f"the walk stopped at {here} on its way to {tuple(goal)}"]
        if s.text and self.run_message(s.text) is not None:
            parts.append("this is the auto-run toggle's message (its key was pressed; movement waits until it closes): "
                         "advance_dialog closes it, then call again")
        if s.prompt_open:
            names = f": {', '.join(map(str, s.options))}" if s.options else ""
            parts.append(f"this is a question with {s.choices or 'some'} options{names}; nothing was answered: choose(option) "
                         "answers it (0 = the top one), then call again to go on")
        if prev is not None and path and (s.map_group, s.map_num) == (prev.map_group, prev.map_num) \
                and here not in path:
            parts.append(f"a script moved you off the planned path, from {(prev.x, prev.y)} to {here}")
        if s.screen == "match_call" or getattr(s, "call_unread", False):     # a phone call is no scripted stop of this tile
            return "; ".join(parts), False
        key = (reason, s.map_group, s.map_num, here)
        repeated = reason == "dialogue" and self._last_stop == key
        if repeated:
            parts.append("dialogue stopped this walk here twice in a row: this looks like a scripted stop (an NPC or "
                         "event blocks this way until something else is done); repeating the same call will repeat it")
        self._last_stop = key
        return "; ".join(parts), repeated

    def _map_name(self, key: str) -> str | None:
        try:
            return self._nav().map_names.get(key)
        except Exception:  # noqa: BLE001 - no world data: the map key alone
            return None

    def _arrival_stop(self, s: GameState, world: World, chain, goal, fight: bool):
        """(reason, hint, extra) before a press whose `chain` leaves the map: an unbeaten trainer of the next map (its
        templates and the live flags) sees the arrival tile or one next to it (a geyser or a slide after a fall lands
        a tile on, without a fact of one hack), unless `fight`; or a hole whose map is unknown, unless it is the goal
        (walk_to's named tile; step passes None). None when neither."""
        for p in chain:
            to = self._leaves_to(world, p)
            if to == "unknown":
                if goal is not None and tuple(p) == tuple(goal):
                    return None
                return ("warp_ahead", f"the step onto {p} drops through a hole whose destination the ROM's warp data "
                        f"does not give (a map script sets it); nothing pressed for it: walk_to({p[0]}, {p[1]}) drops "
                        "through it", {})
            if to is None:
                continue
            if fight:
                return None
            key, dst, at = to
            ring = {at, *((at[0] + dx, at[1] + dy) for dx, dy in DELTA.values())}
            # a trainer sees the ring; a battle trigger fires only when stepped on: its own tile, never the ring
            ws = [w for w in self._watchers(s, dst, _template_objs(s, dst))
                  if w["tiles"] & ({at} if w.get("trigger") else ring)]
            if not ws:
                return None
            # each one sees the arrival or its ring: said as the current-map stop says it (a double battle, two trainers)
            near = [{**w, "tiles": {at}, "trainer": w["trainer"]
                     + (" (beaten unknown: counted as unbeaten)" if w.get("beaten_unknown") else "")} for w in ws]
            seen, flags = self._sight_stop(s, at, near, double_walls(near, False))
            name = self._map_name(key)
            on = [{**{k: v for k, v in w.items() if k != "tiles"}, "map": key} for w in ws]
            return ("trainer_ahead", f"on the next map {key}" + (f" ({name})" if name else "")
                    + f", at or next to the arrival tile {at} where the step onto {p} leads: {seen}. Nothing was "
                    "pressed for this step: call again with fight_trainers=True to go on and fight",
                    {"trainers": {"avoided": False, "on_path": on}, "arrival": {"map": key, "at": list(at)}, **flags})
        return None

    def _sight_stop(self, s: GameState, nxt, watchers: list[dict], walls: set) -> tuple[str, dict]:
        """(hint, flags) for a stop before `nxt`, a tile an unbeaten trainer sees: who (team), the party, a double
        battle; flags `double` / `two_trainers`. The caller adds what to call next."""
        ws = [w for w in watchers if nxt in w["tiles"] and not w.get("trigger")]
        who = " and ".join(f"{w['trainer']}" + (f" ({', '.join(w['team'])})" if w.get("team") else "")
                           + f" at {tuple(w['at'])}" for w in ws)
        trig = "; ".join(
            f"the step trigger at {tuple(w['at'])} {'may start' if w.get('unread_var') else 'starts'} a battle with "
            f"{w['trainer']}"
            + (f" ({', '.join(w['team'])})" if w.get("team") else
               f" (one of {len(w['variants'])} teams, picked by a check not read: see trainers.on_path)"
               if w.get("variants") else "")
            + (" (fought or not: unknown, counted as not fought)" if w.get("beaten_unknown") else "")
            + (f" ({w['unread_var']})" if w.get("unread_var") else "")
            + f"; walk_to({w['at'][0]}, {w['at'][1]}) to exactly that tile steps onto it (every other stop holds)"
            for w in watchers if nxt in w["tiles"] and w.get("trigger"))
        if trig:
            who = f"{who} would see you at {nxt}; {trig}" if who else trig
            ws = [w for w in watchers if nxt in w["tiles"]]
        party = ", ".join(f"{m.nickname} {m.hp}/{m.max_hp}" for m in s.party if hasattr(m, "hp"))
        few = ""
        if sum(getattr(m, "hp", 0) > 0 and not getattr(m, "is_egg", False) for m in s.party) < 2:
            few = (". With fewer than two usable Pokémon the game does not start a double battle "
                   "(expansion 1.9.3 GetMonsStateToDoubles)")
        if nxt in walls:
            return (f"{who} would see you at {nxt} at once; party: {party}. With two usable Pokémon "
                    'that starts one double battle against both (play it with battle_turn({"orders": '
                    "[...]}))" + (f"{few}: as far as that rule goes, the two then challenge you one "
                                  "after the other" if few else "") + TWO_IN_A_ROW,
                    {"double": True, "two_trainers": True})
        dbl = ""
        if any(w.get("double") for w in ws):
            dbl = ('. This starts a double battle: play it with battle_turn({"orders": [...]}), '
                   "one order per Pokémon of yours that can act") + few
        flags = ({"double": True} if dbl else {}) | (
            {"trigger": next(w["trigger"] for w in ws if w.get("trigger"))} if trig else {})
        return (f"{who}; party: {party}{dbl}" if trig else f"{who} would see you at {nxt}; party: {party}{dbl}"), flags

    def _two_on_fight_way(self, s, world, goal, watchers, walls, avoid_grass, blocked, swim, costly, gates):
        """(text,) when the way fight_trainers=True would walk from here crosses a tile two trainers see at once (D-179:
        named before the player decides); None otherwise or when that way can not be planned."""
        try:
            way = plan_path(world, (s.x, s.y), s.elevation, goal, self._known_objects(world, s), avoid_grass=avoid_grass,
                            blocked_edges=frozenset(blocked), swim=swim, walls=walls, triggers=costly, gates=gates)
        except GateSearchLimit:
            return None
        at = next((p for r in _path_runs(world, (s.x, s.y), way) for p in r if p in walls), None) if way else None
        if at is None:
            return None
        who = " and ".join(f"{w['trainer']} at {tuple(w['at'])}" for w in watchers
                           if at in w["tiles"] and not w.get("trigger"))
        return (f". Walking on with fight_trainers=True, the way then crosses {at}, which {who} see at once: that "
                "starts one double battle against both" + TWO_IN_A_ROW,)

    def _settled(self, st: GameState, status: str, reason: str, hint) -> tuple:
        """(status, reason, hint, state) once the last step has landed: a wild battle, a message or a hatch it started
        replaces the stop the walk had. A water current still carrying the player is waited out first (bounded)."""
        before = (st.map_group, st.map_num, st.x, st.y)
        st, moving = self._ride_out(st)
        if moving:
            return "interrupted", "still_moving", (
                f"a water current was still carrying you, or a script still held the field, at the last read, at "
                f"{(st.x, st.y)}, after {CARRY_READS} reads (the walk had stopped with {status}/{reason}): look "
                "(get_state) before the next move"), st
        settled, moved = self._settle_step(st)
        if settled.mode == "battle":
            status, reason, hint = "interrupted", "battle", (
                f"a wild battle started as the last step landed (the walk had stopped with {status}/{reason})")
        elif settled.mode != "overworld":
            rode = (settled.map_group, settled.map_num, settled.x, settled.y) != before
            status, reason, hint = "interrupted", "dialogue" if settled.text else "script_lock", settled.text or (
                f"the field locked with no message at {(settled.x, settled.y)} of map "
                f"{settled.map_group}.{settled.map_num}"
                + (", where a water current had carried you" if rode else " as the last step landed")
                + f" (the walk had stopped with {status}/{reason}): look (get_state) before the next move")
            if self._stop_reason(settled, st) == "egg_hatching":
                reason, hint = "egg_hatching", HATCH_STOP_HINT + self._hatch_tail()
        elif moved:
            status, reason, hint = "interrupted", "moved", moved
        return status, reason, hint, settled

    def _stretch(self, s: GameState, world: World, path: list[str], positions: list, i: int, special: set) -> int:
        """How many tiles of the plan from positions[i] one held press may cover: a straight run of plain tiles, at most
        MAX_STRETCH; 1 (a tap) when there is none. Plain, the tile he stands on too: on this map, B.PLAIN floor of one
        elevation with no encounters, not in `special` (what trainers see, step triggers), and away from every object
        that can move. No member is poisoned: field poison is checked for a faint after each tile."""
        if any(status_name(m) in ("psn", "tox") for m in s.party):
            return 1
        el = world.tile(*positions[i])[2]
        still = set(still_objects(world, s.objects).values())
        templates = {t.local_id: t for t in world.map.objects}
        movers = []         # (x, y, tiles kept clear around it)
        for o in s.objects:
            if o.is_follower or o.local_id in still:
                continue
            t = templates.get(o.local_id)
            # _watchers judges a trainer that walks a known range from all of it; one that moves in an unknown way can
            # walk a tile per two run steps of the hold, then see
            roams = t is not None and t.trainer_type and t.movement_type not in RANGED_TYPES
            movers.append((o.x, o.y, t.trainer_range + MAX_STRETCH // 2 if roams else 1))
        live = {o.local_id for o in s.objects if not o.is_follower}
        # such a trainer not loaded yet can load and walk during the hold (unless its flag hides it)
        movers += [(t.x, t.y, t.trainer_range + MAX_STRETCH // 2) for t in world.map.objects
                   if t.trainer_type and t.local_id not in live and t.movement_type not in RANGED_TYPES | STANDING_TYPES
                   and not (t.flag_id and s.flag(t.flag_id))]

        def plain(p):
            return (world.on_map(*p) and world.tile(*p)[1:] == (0, el) and el != 15 and world.behavior(*p) in B.PLAIN
                    and world.encounter_kind(*p) is None and p not in special
                    and all(abs(p[0] - x) + abs(p[1] - y) > r for x, y, r in movers))

        dx, dy = DELTA[path[i]]
        n = 0
        while (n < MAX_STRETCH and i + n < len(path) and path[i + n] == path[i] and plain(positions[i + n])
               and positions[i + n + 1] == (positions[i + n][0] + dx, positions[i + n][1] + dy)
               and plain(positions[i + n + 1])):
            n += 1
        return max(1, n)

    def _encounter_why(self, s: GameState, confirm: bool, method: str) -> str | None:
        """encounter_check's text for a way over `method`'s tiles; an unreadable check is not safe: it stops unless
        confirmed."""
        if not self.encounter_check:
            return None
        try:
            return self.encounter_check(s, confirm, method)
        except Exception as e:  # noqa: BLE001 - any failure of the check is reported, not raised
            return None if confirm else f"encounter_at_risk: the encounter rules could not be checked: {e}"

    def walk_to(self, x: int, y: int, *, avoid_grass: bool = True, max_steps: int = 200,
                swim: bool = False, fight_trainers: bool = False, confirm: bool = False,
                detour_limit: float | None = 1.5, onto_trigger: bool = False) -> dict:
        """`onto_trigger`: the player's own walk_to call (the MCP tool) sets it: a battle step trigger on the goal tile is
        then the player's choice and is stepped onto. Every internal walk (pacing, travel legs, nudges) keeps the stop."""
        goal = (x, y)
        goal_d = {"type": "walk_to", "x": x, "y": y}
        steps = 0
        grass = None
        trainers = None
        crossing: list = []     # the step triggers the latest plan enters
        gates_turned: list = []     # the rotating gates the walk's presses turned, read after each press
        bit_note: dict = {}

        def res(status, reason, st, hint=None):
            if steps and st.mode == "overworld":
                was = (st.map_group, st.map_num, st.x, st.y)
                status, reason, hint, st = self._settled(st, status, reason, hint)
                if (status, reason) == ("done", "reached") and was[2:] == goal and was[:2] == start_map \
                        and (st.map_group, st.map_num, st.x, st.y) != was:
                    status, reason, hint = "interrupted", "carried", (
                        f"the walk reached {goal}, then a water current carried you on to {(st.x, st.y)}"
                        + ("" if was[:2] == (st.map_group, st.map_num) else f" of map {st.map_group}.{st.map_num}")
                        + ": the goal tile is on the current; look, then pick a calm tile")
            observe_route(st)
            if grass and grass.get("needed") and hint is None:
                hint = GRASS_HINT
            out = goal_result(status, goal_d, reason, steps, st, hint)
            if gates_turned:
                out["gates_turned"] = gates_turned
            if grass:
                out["grass"] = grass
            if (grass or reason == "encounter_at_risk") and world.tile_attrs is None:
                out["tiles_basis"] = "hand list"
            if trainers:
                out["trainers"] = trainers
            if crossing:
                out["triggers_on_path"] = crossing
            out.update(self._surf_contradiction(st), **bit_note)
            return out

        s = self._state()
        if s.mode != "overworld":
            return res(*self._not_walkable(s))
        plan_route(s, goal)
        if (s.x, s.y) != goal and (self._bike_state() or {}).get("mach"):
            # bike.c GetBikeCollisionAt: no-running and long-grass tiles are walls to a bike; the walk plans on foot
            off = self._use_bike(False)
            if off["status"] != "done":
                return res(off["status"], off["reason"], self._state(), off.get("hint"))
            s = self._state()
        # A surfer plans over water even when the caller did not say so; unknown (None) keeps the caller's value.
        surfing = self._is_surfing(s)
        swim = swim or bool(surfing)
        world = self.world_cache.get(self.client, self.profile, self.rom, s)
        # underwater the floor and the seaweed are one floor (enter_elevation); its encounter tiles are water's
        under, by_type = self._is_underwater(s, world)
        if under and by_type:
            bit_note["underwater_bit_unverified"] = (
                "underwater by the map type: the gPlayerAvatar underwater bit is not measured on this ROM "
                "(layouts.PlayerAvatar.underwater_bit)")
        # water tiles are judged as step judges them: also when the surf state is unread or the bit not yet confirmed
        judge_water = swim or under or surfing is not False or not self._surf_bit_confirmed()
        goal_special = (
            any((w.x, w.y) == goal for w in warps(world))
            or (world.in_bounds(x, y) and (B.is_door(world.behavior(x, y))
                                           or B.arrow_warp_dir(world.behavior(x, y)) is not None))
            or not world.on_map(x, y))
        warp_tiles = {(w.x, w.y) for w in warps(world)}
        goal_is_warp = goal in warp_tiles
        # the map a goal warp leads to; None when a script sets it (no map to check the arrival against)
        goal_dest = next(((w.dest_group, w.dest_num) for w in warps(world) if (w.x, w.y) == goal
                          and w.warp_id != WARP_ID_NONE and (w.dest_group, w.dest_num) != (DYNAMIC_MAP, DYNAMIC_MAP)),
                         None)
        # where a goal warp into this same map lands (rooms of one map): the map id never changes there
        goal_landing = next((warp_landing(world, w) for w in warps(world) if (w.x, w.y) == goal
                             and (w.dest_group, w.dest_num) == (s.map_group, s.map_num)), None)
        goal_arrow = B.arrow_warp_dir(world.behavior(x, y)) if world.in_bounds(x, y) else None
        blocked: set = set()
        bumps: list = []        # (x, y, dir, object local id there or None, press count, it is the follower), in order
        replans = drifts = 0
        retried: set = set()
        cut_short: set = set()      # (tile, direction) where a slide on ice ended before the plan's landing
        positions, runs = [(s.x, s.y)], []
        start = (s.x, s.y)
        start_map = (s.map_group, s.map_num)
        recs, costly = self._step_triggers(s)
        regrids = [0]

        def regrid() -> bool:
            """Read the room again; True (and the walk plans on it) when its tiles differ from the plan's, at most
            MAX_REPLANS times a walk."""
            nonlocal world
            if regrids[0] >= MAX_REPLANS:
                return False
            fresh = self.world_cache.get(self.client, self.profile, self.rom, s)
            if fresh.grid == world.grid:
                return False
            regrids[0] += 1
            world = fresh
            return True

        def stopped(reason, prev):
            hint, repeated = self._stop_hint(s, reason, goal, prev, [*positions, *(t for r in runs for t in r)])
            # on the tile it stopped on, else the one the press aimed at
            aimed = [positions[k + 1] for k, p in enumerate(positions[:-1]) if p == (prev.x, prev.y)][:1]
            t = self._trigger_on(recs, [(s.x, s.y), *aimed], _coord_elevation(s, prev)) if recs else None
            out = res("interrupted", reason, s, hint + "; " + t["what"] if t else hint)
            if t:
                out["trigger"] = t
            if repeated:
                out["repeated_stop"] = True
            return out

        def after_press(prev: GameState, at_goal_press: bool, remaining: int, tiles: int = 1):
            """Classify the state after a press. Returns a result dict, or None to continue."""
            nonlocal s, steps, recs, costly
            pm = (prev.map_group, prev.map_num)
            s = self._await(pm)
            if tiles > 1 and (s.map_group, s.map_num) == pm:      # a held press counts every tile it moved him
                steps += max(0, min(tiles, abs(s.x - prev.x) + abs(s.y - prev.y)) - 1)
            if _fainted(prev, s):
                return res("interrupted", "fainted", s)
            if (s.map_group, s.map_num) == pm and s.mode == "overworld" and (s.x, s.y) in warp_tiles:
                # The map id only changes after the fade: wait for a warp to fire.
                s = self._poll_map_change(pm)
                # an arrow warp fires only on its direction: arrived() presses it, and only at the goal
                if ((s.map_group, s.map_num) == pm and s.mode == "overworld"
                        and (s.x, s.y) == goal and goal_is_warp and goal_arrow is None):
                    return res("done", "reached", s, "warp did not trigger")
                if _fainted(prev, s):
                    return res("interrupted", "fainted", s)
            heard = len(self.calls)
            s, moved = self._through_lock(s)    # a battle intro locks the field before gMain says battle
            observe_route(s)
            if s.mode == "battle":
                return res("interrupted", "battle", s)
            if moved:
                return res("interrupted", "moved", s, moved)
            if len(self.calls) > heard and s.mode == "overworld":     # the call's script may have set a trigger's variable
                recs, costly = self._step_triggers(s)
            # after the lock wait: an arrow warp's fade can outlast the press's own wait (Petalburg Gym 8.1)
            # the game steps the player out of the arrival door: he may stand one tile off the landing
            if (goal_landing is not None and (s.map_group, s.map_num) == pm and s.mode == "overworld"
                    and abs(s.x - goal_landing[0]) + abs(s.y - goal_landing[1]) <= 1 and (s.x, s.y) != (prev.x, prev.y)
                    and abs(prev.x - x) + abs(prev.y - y) <= 1):
                return res("done", "reached", s, f"warped within map {pm[0]}.{pm[1]} to ({s.x},{s.y})")
            if (s.map_group, s.map_num) != (prev.map_group, prev.map_num):
                if s.mode != "overworld":
                    return stopped(self._stop_reason(s, prev), prev)
                hint = f"entered map {s.map_group}.{s.map_num} at ({s.x},{s.y})"
                if goal_dest is not None and (s.map_group, s.map_num) != goal_dest:
                    out = res("interrupted", "wrong_warp", s, f"{hint}, not map {goal_dest[0]}.{goal_dest[1]} where "
                              f"the goal warp ({x},{y}) leads: a warp fired on the press from ({prev.x},{prev.y})")
                    out["from_tile"] = [prev.x, prev.y]
                    return out
                if goal_is_warp or (goal_special and (at_goal_press or remaining <= 2)):
                    return res("done", "reached", s, hint)
                return res("interrupted", "map_changed", s, hint)
            if s.mode != "overworld":
                return stopped(self._stop_reason(s, prev), prev)
            return None

        def arrived():
            """On the goal tile: take an arrow warp if there is one."""
            nonlocal steps
            if goal_arrow is None:
                return res("done", "reached", s)
            plan_route(s, goal, ARROW_TO_KEY[goal_arrow], goal)
            if (a := self._arrival_stop(s, world, [goal], goal, fight_trainers)) is not None:
                out = res("interrupted", a[0], s, a[1])
                out.update(a[2])
                return out
            prev = s
            self._press(ARROW_TO_KEY[goal_arrow])
            steps += 1
            r = after_press(prev, True, 0)
            if r is not None:
                return r
            return res("done", "reached", s, "arrow warp press did not change map")

        if (s.x, s.y) == goal:
            return arrived()
        lid = still_objects(world, s.objects).get(goal)
        if lid is not None:
            pick = self._pickup_hint(f"{s.map_group}.{s.map_num}", goal, (s.x, s.y, s.elevation),
                                     s.flag if s.flags else None)
            out = res("failed", "occupied", s, f"object local id {lid} stands on ({x},{y})" + (f"; {pick[0]}" if pick else ""))
            out["occupied"] = {"local_id": lid, "at": [x, y]}
            return out
        gr = self._gate_room(s)
        if isinstance(gr, str):
            return res("failed", "gates_unread", s, gr)
        room, orient = gr or (None, None)
        # a same-map warp is told by where a press lands him, which a longer press would blur
        may_hold = not room and not under and goal_landing is None and self._on_foot()
        held_at = None      # the tile a held press did not move him from: taps there, which alone may record a bump
        gate_plan: list = []
        here_map = f"{s.map_group}.{s.map_num}"

        def read_gates(prev: GameState):
            """The orientations after a press (None off this map or unread); the gates that turned go in gates_turned."""
            if (s.map_group, s.map_num) != (prev.map_group, prev.map_num):
                return None
            got = room.orient_from_vars(map_var(s, here_map))
            if got is not None:
                gates_turned.extend(room.turns(orient, got))
            return got

        while True:
            # a battle trigger on the goal tile is the player's choice: walk_to(x, y) to it is its way through
            watchers = [w for w in self._watchers(s, world)
                        if not (onto_trigger and w.get("trigger") and goal in w["tiles"])]
            sight = set().union(*(w["tiles"] for w in watchers))
            # planned around a tile two trainers see even with fight_trainers (crossed only when no other way is
            # left: WALL_COST); the stop before it is only without the flag. fight_trainers takes the short way.
            walls = double_walls(watchers, fight_trainers)
            plan_walls = double_walls(watchers, False)
            crossed: list = []
            gates = (room, orient) if room else None
            try:
                path = plan_path(world, (s.x, s.y), s.elevation, goal, self._known_objects(world, s), avoid_grass=avoid_grass,
                                 blocked_edges=frozenset(blocked), swim=swim,
                                 sight=frozenset() if fight_trainers else sight, walls=plan_walls,
                                 triggers=costly, crossed=crossed, gates=gates, gate_plan=gate_plan)
            except GateSearchLimit:
                return res("failed", "gates_search_limit", s,
                           f"the way through this room's rotating gates was searched over {GATE_STATES:,} gate "
                           "positions without an end: " + ("nothing pressed" if not steps else
                                                           f"{steps} steps were taken; nothing more pressed"))
            if path is None:
                # the last press was refused: the bumps tell what stopped the walk; else the map is all there is
                bumped = bool(bumps) and bumps[-1][4] == steps
                why = _why_unreachable(world, goal, swim, goal_special, start=(s.x, s.y), start_elev=s.elevation,
                                       objects=self._known_objects(world, s), bumps=[(*b[:4], b[5]) for b in bumps] if bumped else (),
                                       blocked_edges=frozenset(blocked), gates=gates)
                if not bumped:
                    why += self._room_changers(s, world, swim)
                if not steps:
                    pick = self._pickup_hint(f"{s.map_group}.{s.map_num}", goal, (s.x, s.y, s.elevation),
                                             s.flag if s.flags else None)
                    return res("failed", "unreachable", s, f"{why}; {pick[0]}" if pick else why)
                # the player has moved: "unreachable" would hide that the way closed on the walk (a bump, an object)
                if not bumped:
                    why = f"no step was refused; the way closed after the walk started: {why}"
                out = res("failed", "blocked", s, why)
                out["blocked"] = [list(b[:3]) for b in bumps] if bumped else []
                if bumped and (by := [{"local_id": b[3], "at": [b[0] + DELTA[b[2]][0], b[1] + DELTA[b[2]][1]],
                                       **({"follower": True} if b[5] else {})}
                                      for b in bumps if b[3] is not None]):
                    out["blocked_by"] = by      # the objects bumped: travel names a story flag that removes one
                out["moved"] = {"from": list(start), "steps": abs(s.x - start[0]) + abs(s.y - start[1])}
                return out
            runs = _path_runs(world, (s.x, s.y), path)     # the tiles each press enters: a slide on ice crosses several
            positions = [(s.x, s.y), *(r[-1] for r in runs)]
            tiles_on = {t for r in runs for t in r}
            ends = still_objects(world, known_objects(world, s), unloaded=True) if getattr(path, "slides", None) else {}
            if path:
                plan_route(s, goal, path[0], positions[1])
            crossing = self._triggers_crossed(recs, crossed) if recs else []
            on = [w for w in watchers if w["tiles"] & tiles_on]
            short, detour = None, {}        # a replan drops the first plan's detour: its numbers no longer hold
            if not steps and watchers and not fight_trainers:
                # the way fight_trainers=True would walk, shown before the first press (a replan never stops for it)
                try:
                    short = plan_path(world, (s.x, s.y), s.elevation, goal, self._known_objects(world, s), avoid_grass=avoid_grass,
                                      blocked_edges=frozenset(blocked), swim=swim, walls=plan_walls, triggers=costly,
                                      gates=gates)
                except GateSearchLimit:
                    short = None        # no short way found within the bound: no detour is claimed
                seen_short = _path_tiles(world, (s.x, s.y), short) if short is not None else set()
                avoided = [w for w in watchers if w["tiles"] & seen_short and w not in on]     # only those the way around misses
                if short is not None and len(path) > len(short) and avoided:
                    detour = {"detour_steps": len(path) - len(short), "short_way": [w["trainer"] for w in avoided]}
            if watchers:
                trainers = {"avoided": not on, "on_path": [{k: v for k, v in w.items() if k != "tiles"} for w in on],
                            **detour}
            if short is not None and detour and detour_limit is not None and len(path) > detour_limit * len(short):
                who = " and ".join(f"{w['trainer']} at {tuple(w['at'])}" for w in avoided)
                still = " and ".join(f"{w['trainer']} at {tuple(w['at'])}" for w in on)
                out = res("interrupted", "trainer_ahead", s,
                          f"the way around is {len(path)} steps, {detour['detour_steps']} more than the short way "
                          f"({len(short)} steps), where {who} would see you"
                          + (f"; the way around still passes {still}, who would stop it" if still else "")
                          + ". Nothing was pressed: call again with fight_trainers=True to take the short way and "
                          "fight, or with detour_limit=None to walk around")
                out["detour"] = True
                return out
            if costly and not fight_trainers and (sight | walls) & tiles_on:
                # a step trigger costs as much as a trainer's sight, so the plan may cross the sight where a way past
                # the trigger avoids it: say so before any press rather than "no way around"
                alt_crossed: list = []
                try:
                    alt = plan_path(world, (s.x, s.y), s.elevation, goal, self._known_objects(world, s), avoid_grass=avoid_grass,
                                    blocked_edges=frozenset(blocked), swim=swim, sight=sight, walls=plan_walls,
                                    crossed=alt_crossed, gates=gates)
                except GateSearchLimit:
                    alt = None
                alt_tiles = _path_tiles(world, (s.x, s.y), alt) if alt is not None else set()
                ts = self._triggers_crossed(recs, alt_crossed) if alt is not None and recs else []
                if alt is not None and ts and not (sight | walls) & alt_tiles:
                    who = " and ".join(f"{w['trainer']} at {tuple(w['at'])}" for w in on)
                    trainers = {"avoided": False, "on_path": trainers["on_path"],
                                "detour_steps": len(alt) - len(path), "short_way": [w["trainer"] for w in on]}
                    out = res("interrupted", "trainer_ahead", s,
                              f"the way that avoids every step trigger passes where {who} would see you; a way around "
                              f"them ({len(alt)} steps) exists but crosses step triggers: "
                              + "; ".join(t["what"] for t in ts)
                              + (". Nothing was pressed" if not steps else
                                 f". {steps} step{'s were' if steps > 1 else ' was'} taken and you stand at "
                                 f"({s.x},{s.y}); nothing more was pressed")
                              + ": call again with fight_trainers=True to walk on and fight, or "
                              "walk_to a tile on the way around to take it")
                    out["detour"] = True
                    out["detour_triggers"] = ts
                    return out
            # avoid_grass is only a cost in the planner: best effort, so a path through grass means there was no other.
            # The encounter stop does not depend on it: find_encounter's own tiles (grass, cave floor; water surfing).
            # A surfer may get off and walk on: his water tiles are judged as "water", his land tiles as "land".
            by_method = {m: {p for p in tiles_on if world.in_bounds(*p) and world.encounter_kind(*p) == m}
                         for m in ("land", "water") if m == "land" or judge_water}
            at_risk = {}        # tile -> the encounter_at_risk reason of its method
            if avoid_grass and any(world.is_grass(*p) for p in by_method["land"]):
                grass = {"avoided": False, "needed": True}
            for method, tiles in by_method.items():
                why = self._encounter_why(s, confirm, method) if tiles else None
                if why and why.startswith("encounter_at_risk"):
                    at_risk.update(dict.fromkeys(tiles, why.partition(":")[2].strip()))
                elif why:
                    grass = {**(grass or {}), "note": why}
            if not confirm:
                at_risk.update({t: why for t, why in self._wild_triggers(s).items() if t in tiles_on})
            i = 0
            replan = False
            fresh = watchers
            while i < len(path):
                if steps >= max_steps:
                    return res("interrupted", "step_budget", s)
                # A press moves one planned step (a ledge hop is one); a current then carries a surfer on by itself, so
                # every tile it can carry him to is checked before the press.
                last = i + 1
                while last < len(path) and world.in_bounds(*positions[last]) \
                        and (B.current_dir(world.behavior(*positions[last]))
                             or world.behavior(*positions[last]) == B.MB_MUDDY_SLOPE):     # it slides you on down
                    last += 1
                if i:       # trainers walk, appear and step aside: judge the way on by where they stand now
                    fresh = [w for w in self._watchers(s, world)
                             if not (onto_trigger and w.get("trigger") and goal in w["tiles"])]
                    rest = {t for r in runs[i:] for t in r}
                    now_sight = set().union(*(w["tiles"] for w in fresh))
                    if double_walls(fresh, False) & rest != plan_walls & rest or (
                            not fight_trainers and now_sight & rest != sight & rest):
                        replan = True
                        break
                    # an object loaded since, or found absent: a slide planned to end at it does not end there
                    if ends and still_objects(world, known_objects(world, s), unloaded=True) != ends:
                        replan = True
                        break
                n = 1
                if may_hold and (s.x, s.y) != held_at:
                    n = min(max_steps - steps, self._stretch(s, world, path, positions, i,
                                                             set(recs).union(*(w["tiles"] for w in fresh))))
                    last = max(last, i + n)
                chain = [t for r in runs[i:last] for t in r]
                nxt = next((p for p in chain if p in walls or (not fight_trainers and p in sight)), chain[0])
                if nxt in walls or (not fight_trainers and nxt in sight):
                    hint, flags = self._sight_stop(s, nxt, watchers, walls)
                    if not fight_trainers and nxt not in walls and (two := self._two_on_fight_way(
                            s, world, goal, watchers, plan_walls, avoid_grass, blocked, swim, costly, gates)):
                        hint, flags = hint + two[0], flags | {"two_trainers": True}
                    out = res("interrupted", "trainer_ahead", s, hint + ". There is no way around: call again with "
                              "fight_trainers=True to walk on and fight")
                    out.update(flags)
                    return out
                if (a := self._arrival_stop(s, world, chain, goal, fight_trainers)) is not None:
                    out = res("interrupted", a[0], s, a[1])
                    out.update(a[2])
                    return out
                if (risky := next((p for p in chain if p in at_risk), None)) is not None:
                    return res("interrupted", "encounter_at_risk", s, at_risk[risky])
                prev = s
                d = path[i]
                # standing on ice, a press that only turns him starts the slide too (ForcedMovement_Slip)
                icy = any(world.in_bounds(*p) and world.behavior(*p) == B.MB_ICE for p in (positions[i], *runs[i]))
                heard = len(self.calls)
                self._press(d, n)
                steps += 1
                if icy:
                    s, moving = self._slide_out(self._state(), (prev.map_group, prev.map_num), len(runs[i]) + 2)
                    if moving:
                        return res("interrupted", "still_moving", s,
                                   f"the press {d} from {(prev.x, prev.y)} was still carrying you over the ice at the last "
                                   f"read, at {(s.x, s.y)}: look (get_state) before the next move")
                r = after_press(prev, False, len(path) - i, n)
                got = read_gates(prev) if room else None
                if r is not None:
                    if gates_turned:
                        r["gates_turned"] = gates_turned
                    return r
                here = (s.x, s.y)
                ahead = next((j for j in range(i + 1, last + 1) if positions[j] == here), None)
                if room:
                    want = gate_plan[ahead - 1] if ahead is not None else orient
                    if got != want:
                        return res("interrupted", "gates_unread" if got is None else "gate_mismatch", s,
                                   f"after the press {d} from {(prev.x, prev.y)} (now at {here}) " + (
                                       "the rotating gates' positions could not be read" if got is None else
                                       f"the rotating gates read {list(got)} where the plan expected {list(want)}")
                                   + ": the walk stopped; nothing more pressed")
                    orient = got
                if len(self.calls) > heard and here == (prev.x, prev.y) and not any(p in costly for p in chain):
                    replan = True       # a phone call swallowed the press: no bump and no spent retry
                    break
                land = positions[i + 1]
                far = (n > 1 or icy) and abs(here[0] - prev.x) + abs(here[1] - prev.y) > max(      # on the plan or off it
                    n, abs(land[0] - prev.x) + abs(land[1] - prev.y))
                if ahead is None and icy and far and here == goal:
                    r = arrived()
                    r["hint"] = "; ".join(filter(None, (r.get("hint"), f"the slide went on past {land}, where the plan ended it "
                                "(what should stop it there is gone): the tiles after it were not checked before for trainers' "
                                "sight, step triggers or encounters")))
                    return r
                if ahead is None and here != (prev.x, prev.y) and (
                        far or (here in positions[last + 1:] and here not in runs[i])):
                    # never on a planned press: those tiles were crossed unchecked for trainer sight and encounters
                    return res("interrupted", "overshot", s,
                               f"one press moved you from {(prev.x, prev.y)} to {here}, past {positions[last]}: the "
                               "tiles in between were not checked before; look, then call again to go on")
                if ahead is not None:
                    i = ahead
                    replans = 0
                    retried.clear()
                    if here == goal:
                        return arrived()
                    if here in costly and regrid():      # a switch may have opened or closed barriers: plan anew
                        replan = True
                        break
                    continue
                if n > 1 and here == (prev.x, prev.y):
                    held_at = here
                    continue
                # off the way after a press onto (or from) a tile whose script can move the player: stop, never press
                # that step again (a push-back would repeat). A first press that may only have turned him is retried.
                # Only costed tiles (a push-back whose item is held is inert); the tile pressed from only if he moved.
                turned = here == positions[i] and prev.facing != d and (here, d) not in retried
                tiles = [p for p in [*chain, *([(prev.x, prev.y)] if here != positions[i] else [])] if p in costly]
                t = self._trigger_on(recs, tiles, prev.elevation, moving=True) if tiles and not turned else None
                if t is not None:
                    out = res("interrupted", "step_trigger", s,
                              (f"the step {d} onto {chain[0]} did not land (an object there or a lost press looks "
                               f"the same); there {t['what']}" if here == (prev.x, prev.y) else
                               f"the press {d} from {(prev.x, prev.y)} left you at {here}, off the planned way; "
                               f"{t['what']}") + ". The walk stopped rather than press that step again")
                    out["trigger"] = t
                    return out
                if here == positions[i]:
                    key = (here, d)
                    # once: a tap facing another way only turns (then the next press moves), and a press made while a
                    # step was still landing (a 32-frame ledge hop outlasts the landing wait) is lost
                    if key not in retried:
                        retried.add(key)
                        continue
                    if regrid():         # the room in memory changed since the plan (a barrier a script drew): no bump
                        replan = True
                        break
                    blocked.add((here, d))
                    # what stood there now: an NPC may walk off (or onto) the tile before the walk ends
                    tx, ty = here[0] + DELTA[d][0], here[1] + DELTA[d][1]
                    o = _object_on(s.objects, (tx, ty))
                    observe_blocker(s, d, (tx, ty), o)
                    bumps.append((*here, d, o and o.local_id, steps, bool(o and o.is_follower)))
                    replans += 1
                    if replans >= MAX_REPLANS:
                        return res("failed", "stuck", s)
                elif any(world.in_bounds(*p) and B.current_dir(world.behavior(*p))
                         for p in ((prev.x, prev.y), here, positions[i + 1])):
                    # a current pushed him off the path: the planner already rides currents their way, so a
                    # re-plan would only drift again (and burn the step budget). Progress does not reset this count.
                    drifts += 1
                    if drifts >= MAX_REPLANS:
                        return res("failed", "current_drift", s,
                                   f"a water current pushed you off the path {drifts} times; the current flows the other "
                                   "way here. Pick a target downstream, or go around it")
                else:
                    replans = 0  # moved off the path: not a failure
                    if here == goal:
                        return arrived()
                    if here in runs[i] and (here, d) not in cut_short:
                        cut_short.add((here, d))    # an object that moves ended the slide: it may walk off, plan from here
                    elif here in runs[i] and not regrid():      # again at the same tile: it does not
                        ahead_at = (here[0] + DELTA[d][0], here[1] + DELTA[d][1])
                        o = _object_on(s.objects, ahead_at)
                        observe_blocker(s, d, ahead_at, o)
                        blocked.add((here, d))
                        bumps.append((*here, d, o and o.local_id, steps, bool(o and o.is_follower)))
                replan = True
                break
            if not replan:
                return res("failed", "stuck", s)  # path ended without reaching goal

    def step(self, direction: str, count: int = 1, *, fight_trainers: bool = False, confirm: bool = False) -> dict:
        """Move exactly `count` tiles `direction`, no planning. Per tile: the same stops as walk_to before the press
        (a trainer's sight, an encounter at risk, a warp), one more press when the first only turned (or was lost),
        then the same checks after it. `steps` counts tiles moved, `presses` the presses."""
        d = str(direction).lower()
        goal_d = {"type": "step", "direction": d, "count": count}
        steps = presses = 0
        note = None
        s = self._state()
        crossing: dict = {}     # tile -> the step trigger a press was made towards
        gates_turned: list = []
        pushes: list = []       # the Strength boulders the presses moved

        def res(status, reason, st, hint=None, **kw):
            if presses and st.mode == "overworld":
                status, reason, hint, st = self._settled(st, status, reason, hint)
            observe_route(st)
            for p in pushes:
                hint = "; ".join(filter(None, (f"the boulder moved from {tuple(p['from'])} to {tuple(p['to'])}" if p["to"] else
                                               f"the boulder pushed from {tuple(p['from'])} is no longer on the map", hint)))
            out = {**goal_result(status, goal_d, reason, steps, st, hint), "presses": presses, **kw}
            if pushes:
                out["boulders_moved"] = pushes
            if gates_turned:
                out["gates_turned"] = gates_turned
            if note:
                out["grass"] = {"note": note}
            if (note or reason == "encounter_at_risk") and world.tile_attrs is None:
                out["tiles_basis"] = "hand list"
            if crossing:
                out["triggers_on_path"] = list(crossing.values())
            out.update(self._surf_contradiction(st))
            return out

        if d not in DELTA:
            return res("failed", "bad_direction", s, f"direction is up, down, left or right, not {direction!r}; "
                       "nothing pressed")
        if not isinstance(count, int) or not 1 <= count <= MAX_STEP_COUNT:
            return res("failed", "bad_count", s, f"count is 1 to {MAX_STEP_COUNT}, not {count!r}; nothing pressed")
        if s.mode != "overworld":
            return res(*self._not_walkable(s))
        dx, dy = DELTA[d]
        goal = (s.x + dx * count, s.y + dy * count)
        recs, costly = self._step_triggers(s)
        gr = self._gate_room(s)
        if isinstance(gr, str):
            world = self.world_cache.get(self.client, self.profile, self.rom, s)
            return res("failed", "gates_unread", s, gr)
        room, orient = gr or (None, None)
        here_map = f"{s.map_group}.{s.map_num}"
        left, swallowed, shoved = count, set(), set()      # the tiles where a phone call, a boulder's push took the press
        while left:
            world = self.world_cache.get(self.client, self.profile, self.rom, s)
            here, nxt = (s.x, s.y), (s.x + dx, s.y + dy)
            plan_route(s, goal, d, nxt)
            # sideways stairs turn this press diagonal: the landing is the tile it reaches (as _path_positions)
            stairs = None if self._is_surfing(s) is True else stairs_landing(world, *here, dx, dy, KEY_TO_ARROW[d],
                                                                             s.elevation)
            if stairs is False:
                return res("failed", "blocked", s, f"sideways stairs at {here} turn the press {d} diagonal, onto a tile "
                           "off the map, a collision tile or water, which the tools do not walk onto; nothing pressed "
                           "for it",
                           blocked=[*here, d])
            if stairs:
                nxt = stairs[:2]
            # every tile this press can carry you to: a ledge's landing, then ice or a current pushing on
            chain = [nxt]
            land = ledge_landing(world, *nxt, dx, dy, KEY_TO_ARROW[d], s.elevation) \
                if world.in_bounds(*nxt) and not stairs else None
            if land:
                chain.append(land[:2])
            # (elevation 0 matches any: a surfer gets off onto the shore)
            el = (stairs or land or (0, 0, enter_elevation(world, *nxt, 0 if self._is_surfing(s) else s.elevation)))[2]
            if el is not None:
                slid: list = []
                ice_run(world, *chain[-1], el, d, still_objects(world, known_objects(world, s), unloaded=True), seen=slid)
                chain += [t[:2] for t in slid]
            while len(chain) < MAX_STEP_COUNT and world.in_bounds(*chain[-1]):
                b = world.behavior(*chain[-1])
                push = B.current_dir(b) or ("south" if b == B.MB_MUDDY_SLOPE else None)
                if push is None:
                    break
                px, py = DELTA[ARROW_TO_KEY[push]]
                on = (chain[-1][0] + px, chain[-1][1] + py)
                if not world.in_bounds(*on) or world.tile(*on)[1]:
                    break                      # a wall ends the slide: the player stops before it
                chain.append(on)
            nb = world.behavior(*nxt) if world.in_bounds(*nxt) else None
            if nb in B.ACRO_BIKE_ONLY or nb == B.MB_CRACKED_FLOOR or (nb == B.MB_MUDDY_SLOPE and d == "up"):
                return res("failed", "blocked", s, f"{nxt} is " + (
                    "a muddy slope: it slides a walker back down (only the Mach Bike at full speed goes up one)"
                    if nb == B.MB_MUDDY_SLOPE else B.CRACKED_FLOOR_HINT if nb == B.MB_CRACKED_FLOOR
                    else "an Acro Bike tile (a bumpy slope or a rail): a walker can not step on it") + "; step does not "
                    "ride (travel_to rides the Mach Bike over cracked floors and up muddy slopes). Nothing was pressed for "
                    "it", blocked=[*here, d])
            # a rotating gate's arm across this move (judged only when normal collision lets the step through)
            turn = room.move_effect(nxt, d, orient, solid(world)) if room and land is None and not stairs \
                and world.in_bounds(*nxt) \
                and not world.tile(*nxt)[1] else None
            if turn is not None and turn[1] is None:
                gx, gy, _ = room.gates[turn[0]]
                return res("failed", "blocked", s, f"a rotating gate's arm at {nxt} can not turn that way: the step "
                           f"from {here} crosses an arm of gate {turn[0]} at ({gx}, {gy}), and a wall is in that arm's "
                           "swing; nothing pressed for it", blocked=[*here, d])
            taken = {(w.x, w.y): w for w in warps(world)}
            arrow = here in taken and world.in_bounds(*here) and B.arrow_warp_dir(world.behavior(*here)) == KEY_TO_ARROW[d]
            at = here if arrow else next((p for p in chain if p in taken), None)
            if at is not None:
                w = taken[at]
                return res("interrupted", "warp_ahead", s,
                           f"{'this press' if arrow else f'the step onto {nxt}'} takes the warp at {at}"
                           f"{' (the press carries you there)' if not arrow and at != nxt else ''} to map "
                           f"{w.dest_group}.{w.dest_num}; nothing pressed for it: walk_to({at[0]}, {at[1]}) takes it")

            def sight_stop(st, world=world, chain=chain):
                watchers = self._watchers(st, world)
                sight = set().union(*(w["tiles"] for w in watchers))
                walls = double_walls(watchers, fight_trainers)
                seen = next((p for p in chain if p in walls or (not fight_trainers and p in sight)), None)
                if seen is None:
                    return None
                hint, flags = self._sight_stop(st, seen, watchers, walls)
                on = [{k: v for k, v in w.items() if k != "tiles"} for w in watchers if seen in w["tiles"]]
                return res("interrupted", "trainer_ahead", st, hint + ". Nothing was pressed for this step: call "
                           "again with fight_trainers=True to step on and fight",
                           trainers={"avoided": False, "on_path": on}, **flags)

            if (stop := sight_stop(s)) is not None:
                return stop
            # no goal: step's last tile is a count of presses, not a tile the player named, so a hole there stops too
            if (a := self._arrival_stop(s, world, chain, None, fight_trainers)) is not None:
                return res("interrupted", a[0], s, a[1], **a[2])
            # a surfer's press may land him on the shore: land tiles are judged as "land", water as "water";
            # an unread surf state (None) checks water too: an unknown is never treated as safe
            # and so does a clear read of a surf bit not yet confirmed on this ROM; underwater, seaweed is water's;
            # a stairs landing is judged for water too: stairs_landing refuses is_water landings, but the encounter
            # kind comes from the ROM's tile table, and any water-encounter tile rolls without the surf flag
            # (hns src/wild_encounter.c:878)
            for method in (("land", "water") if self._is_surfing(s) is not False or not self._surf_bit_confirmed()
                           or self._is_underwater(s, world)[0] or stairs else ("land",)):
                if any(world.in_bounds(*p) and world.encounter_kind(*p) == method for p in chain):
                    why = self._encounter_why(s, confirm, method)
                    if why and why.startswith("encounter_at_risk"):
                        return res("interrupted", "encounter_at_risk", s, why.partition(":")[2].strip())
                    note = why or note
            if not confirm and (wild := next((w for t, w in self._wild_triggers(s).items() if t in chain), None)):
                return res("interrupted", "encounter_at_risk", s, wild)
            prev, pm = s, (s.map_group, s.map_num)
            boulder = next((o for o in s.objects if (o.x, o.y) == nxt and not o.is_follower and self._is_boulder(world, o)), None)
            pushy = self._trigger_on(recs, [p for p in chain if p in costly], s.elevation, moving=True) if costly else None
            for v in self._triggers_crossed(recs, [(*p, s.elevation) for p in chain]) if recs else ():
                crossing.setdefault(tuple(v["at"]), v)
            for _try in range(2):      # once more: the first tap of a new direction only turns (or a press is lost)
                if _try and (stop := sight_stop(s)) is not None:
                    return stop        # a trainer may have turned while the first press only turned you
                if _try and pushy and prev.facing == d:
                    break              # that press was no turn: the trigger's script moved you back; never again
                self._press(d)
                presses += 1
                s = self._await(pm)
                if world.in_bounds(*here) and world.behavior(*here) == B.MB_ICE:      # there a turn starts a slide too
                    s, _moving = self._slide_out(s, pm, len(chain) + 2)
                if (s.x, s.y) != here or (s.map_group, s.map_num) != pm or s.mode != "overworld":
                    break
            # a hop or a slide is still moving on the first overworld read: wait for two equal reads a tile apart
            if len(chain) > 1:
                s, moving = self._slide_out(s, pm, len(chain) + 2)
                if moving:
                    steps += abs(s.x - here[0]) + abs(s.y - here[1])
                    return res("interrupted", "still_moving", s,
                               f"the press from {here} was still carrying you at the last read, at {(s.x, s.y)}: "
                               "look (get_state) before the next move", moved={"from": list(here), "to": [s.x, s.y]})
            same_map = (s.map_group, s.map_num) == pm
            if same_map and s.mode == "overworld" and (s.x, s.y) in taken:
                s = self._poll_map_change(pm)
            observe_route(s)
            if boulder and same_map and s.mode != "battle":
                now = next((o for o in s.objects if o.local_id == boulder.local_id), None)
                if now is None or (now.x, now.y) != nxt:
                    pushes.append({"local_id": boulder.local_id, "from": list(nxt), "to": now and [now.x, now.y]})
            moved = 1 if stairs or not same_map else abs(s.x - here[0]) + abs(s.y - here[1])   # a diagonal is one tile
            steps += moved
            if room and same_map:
                got = room.orient_from_vars(map_var(s, here_map))
                if got is not None:
                    gates_turned.extend(room.turns(orient, got))
                want = turn[1] if turn is not None and (s.x, s.y) == nxt else orient
                if got != want:
                    return res("interrupted", "gates_unread" if got is None else "gate_mismatch", s,
                               f"after the press {d} from {here} (now at {(s.x, s.y)}) " + (
                                   "the rotating gates' positions could not be read" if got is None else
                                   f"the rotating gates read {list(got)} where {list(want)} was expected")
                               + ": nothing more pressed")
                orient = got
            if _fainted(prev, s):
                return res("interrupted", "fainted", s)
            heard = len(self.calls)
            s, dragged = self._through_lock(s)
            if s.mode == "battle":
                return res("interrupted", "battle", s)
            if dragged:
                return res("interrupted", "moved", s, dragged)
            if len(self.calls) > heard and s.mode == "overworld":     # the call's script may have set a trigger's variable
                recs, costly = self._step_triggers(s)
            if (s.map_group, s.map_num) != pm or s.mode != "overworld":
                if s.mode == "overworld":
                    return res("interrupted", "map_changed", s,
                               f"the step from {here} entered map {s.map_group}.{s.map_num} at ({s.x},{s.y})")
                reason = self._stop_reason(s, prev)
                hint, repeated = self._stop_hint(s, reason, goal, prev, chain)
                t = self._trigger_on(recs, [(s.x, s.y), *chain], _coord_elevation(s, prev)) if recs else None
                return res("interrupted", reason, s, hint + "; " + t["what"] if t else hint,
                           **({"repeated_stop": True} if repeated else {}), **({"trigger": t} if t else {}))
            if len(self.calls) > heard and (s.x, s.y) == here and not pushy and here not in swallowed:
                swallowed.add(here)     # nothing refused the step: the same tile again, with every check before it
                continue
            if pushy and (s.x, s.y) not in chain:
                return res("interrupted", "step_trigger", s,
                           f"the step {d} from {here} left you at {(s.x, s.y)}; {pushy['what']}. Nothing more was "
                           "pressed for it", trigger=pushy)
            if (s.x, s.y) == here and pushes and pushes[-1]["from"] == list(nxt) and here not in shoved:
                shoved.add(here)        # the presses turned him and pushed: one more, with every check, walks onto the tile
                continue
            if (s.x, s.y) == here:
                o = _object_on(s.objects, nxt)
                if o is not None and not o.is_follower and self._is_boulder(world, o):
                    b = (nxt[0] + dx, nxt[1] + dy)
                    on = _object_on(s.objects, b)
                    return res("failed", "blocked", s,
                               f"the boulder (object local id {o.local_id}) at {nxt} did not move after 2 presses: "
                               + (f"{b} behind it is a wall" if not world.on_map(*b) or world.tile(*b)[1] else
                                  f"object local id {on.local_id} is behind it at {b}" if on is not None else
                                  f"Strength may not be on (interact with the boulder first), or {b} does not take a "
                                  "boulder"), blocked=[*here, d],
                               blocked_by=[{"local_id": o.local_id, "at": list(nxt)}])
                return res("failed", "blocked", s,
                           f"{nxt} did not let you through after 2 presses: "
                           + ("a wall, a ledge's wrong side or something not in the map data" if o is None else
                              f"your following Pokémon was there (object local id {o.local_id})" if o.is_follower else
                              f"object local id {o.local_id} was in the way"), blocked=[*here, d],
                           **({"blocked_by": [{"local_id": o.local_id, "at": list(nxt),
                                               **({"follower": True} if o.is_follower else {})}]} if o else {}))
            if (s.x, s.y) != nxt:
                return res("interrupted", "overshot", s,
                           f"one press moved you from {here} to {(s.x, s.y)}, not one tile to {nxt}: a ledge, ice or a "
                           "current carried you; look, then step again", moved={"from": list(here), "to": [s.x, s.y]})
            left -= 1
        return res("done", "stepped", s)
