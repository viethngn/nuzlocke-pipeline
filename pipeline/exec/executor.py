"""Executor: turns walk_to(x, y) into button presses, verifying each step against RAM."""
from __future__ import annotations

from pipeline.emu.client import EmuClient, KeyPress
from pipeline.exec.dialogue import DialogueMixin
from pipeline.exec.field import FieldMixin
from pipeline.exec.fishing import FishingMixin
from pipeline.exec.grind import GrindMixin
from pipeline.exec.items import ItemsMixin
from pipeline.exec.navigator import DELTA, _offmap_ok, plan_path
from pipeline.exec.mart import MartMixin
from pipeline.exec.naming import NamingMixin
from pipeline.exec.pc import PcMixin
from pipeline.exec.result import goal_result
from pipeline.exec.travel import TravelMixin
from pipeline.rom.profile import Profile
from pipeline.state.reader import GameState, read_state
from pipeline.world import behaviors as B
from pipeline.world.rom_image import RomImage
from pipeline.world.world import World, WorldCache

ARROW_TO_KEY = {"north": "up", "south": "down", "east": "right", "west": "left"}
CHUNK = 10
MAP_SETTLE_FRAMES = 180
LOCK_WAIT_FRAMES = 60
MAX_REPLANS = 3


def _hp(m) -> int | None:
    return getattr(m, "hp", None)


def _fainted(before: GameState, after: GameState) -> bool:
    for b, a in zip(before.party, after.party):
        hb, ha = _hp(b), _hp(a)
        if hb is not None and ha is not None and hb > 0 and ha == 0:
            return True
    return False


def _path_positions(world: World, start: tuple[int, int], path: list[str]) -> list[tuple[int, int]]:
    """Tile occupied after each step (index 0 = start); a ledge hop covers two tiles."""
    pos = [start]
    x, y = start
    for d in path:
        dx, dy = DELTA[d]
        if B.jump_dir(world.behavior(x + dx, y + dy)) is not None:
            dx, dy = dx * 2, dy * 2
        x, y = x + dx, y + dy
        pos.append((x, y))
    return pos


def _why_unreachable(world: World, goal: tuple[int, int], swim: bool, goal_special: bool) -> str:
    x, y = goal
    if not world.in_bounds(x, y) or not (world.on_map(x, y) or _offmap_ok(world, x, y)):
        return f"{goal} is off this map and not next to a map connection"
    if world.tile(x, y)[1] and not goal_special:
        return f"the target tile {goal} is not walkable (a wall, tree, rock or other solid tile): pick a tile next to it"
    if B.is_water(world.behavior(x, y)) and not swim:
        return f"the target tile {goal} is water: it needs Surf"
    return (f"no walkable way from here to {goal}: walls, water or one-way ledges cut it off "
            "(call get_state(detail=True), or travel_to for a way round through other maps)")


class Executor(DialogueMixin, TravelMixin, FieldMixin, ItemsMixin, FishingMixin, PcMixin, NamingMixin, MartMixin, GrindMixin):
    def __init__(self, client: EmuClient, profile: Profile, rom: RomImage, reader=None, battle=None):
        self.client = client
        self.profile = profile
        self.rom = rom
        self.world_cache = WorldCache()
        self._read = reader or read_state
        self._battle = battle

    # -- battle goals (pipeline.battle.actor) ---------------------------------------------------
    @property
    def battle(self):
        """The BattleActor, built on first use (ROM tables, and the calc service when it starts)."""
        if self._battle is None:
            from pipeline.battle.actor import BattleActor
            from pipeline.battle.preview import type_chart_patch
            from pipeline.calc.service import CalcService
            from pipeline.rom.tables import RomTables
            tables = RomTables(self.rom, self.profile)
            try:
                calc = CalcService(type_chart=type_chart_patch(tables))
            except Exception:  # noqa: BLE001 - previews degrade to a plain summary without the calc
                calc = None
            self._battle = BattleActor(self.client, self.profile, tables, calc, reader=self._read)
        return self._battle

    def battle_turn(self, action: dict) -> dict:
        return self.battle.battle_turn(action)

    def catch(self, ball: str) -> dict:
        return self.battle.catch(ball)

    def answer_prompt(self, answer: str, reason: str = "") -> dict:
        return self.battle.answer_prompt(answer, reason)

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
        return self._read(self.client, self.profile)

    def _press(self, direction: str) -> None:
        self.client.press([KeyPress(keys=(direction.capitalize(),), hold=16, release=2)])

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

    def walk_to(self, x: int, y: int, *, avoid_grass: bool = True, max_steps: int = 200,
                swim: bool = False) -> dict:
        goal = (x, y)
        goal_d = {"type": "walk_to", "x": x, "y": y}
        steps = 0
        grass = None

        def res(status, reason, st, hint=None):
            if grass and hint is None:
                hint = "no way around the tall grass: walked through it (a wild battle may start)"
            out = goal_result(status, goal_d, reason, steps, st, hint)
            if grass:
                out["grass"] = grass
            return out

        s = self._state()
        if s.mode != "overworld":
            return res("failed", "not_in_overworld", s)
        # A surfer plans over water even when the caller did not say so; unknown (None) keeps the caller's value.
        swim = swim or bool(self._is_surfing(s))
        world = self.world_cache.get(self.client, self.profile, self.rom, s)
        goal_special = (
            any((w.x, w.y) == goal for w in world.map.warps)
            or (world.in_bounds(x, y) and (B.is_door(world.behavior(x, y))
                                           or B.arrow_warp_dir(world.behavior(x, y)) is not None))
            or not world.on_map(x, y))
        warp_tiles = {(w.x, w.y) for w in world.map.warps}
        goal_is_warp = goal in warp_tiles
        blocked: set = set()
        replans = drifts = 0
        retried: set = set()

        def after_press(prev: GameState, at_goal_press: bool, remaining: int):
            """Classify the state after a press. Returns a result dict, or None to continue."""
            nonlocal s, steps
            pm = (prev.map_group, prev.map_num)
            s = self._await(pm)
            if _fainted(prev, s):
                return res("interrupted", "fainted", s)
            if (s.map_group, s.map_num) == pm and s.mode == "overworld" and (s.x, s.y) in warp_tiles:
                # The map id only changes after the fade: wait for a warp to fire.
                s = self._poll_map_change(pm)
                arrow = B.arrow_warp_dir(world.behavior(s.x, s.y)) if (
                    (s.map_group, s.map_num) == pm and s.mode == "overworld"
                    and world.in_bounds(s.x, s.y)) else None
                if arrow is not None:
                    self._press(ARROW_TO_KEY[arrow])
                    steps += 1
                    s = self._poll_map_change(pm)
                if ((s.map_group, s.map_num) == pm and s.mode == "overworld"
                        and (s.x, s.y) == goal and goal_is_warp):
                    return res("done", "reached", s, "warp did not trigger")
                if _fainted(prev, s):
                    return res("interrupted", "fainted", s)
            if s.mode == "battle":
                return res("interrupted", "battle", s)
            if (s.map_group, s.map_num) != (prev.map_group, prev.map_num):
                if s.mode == "dialogue":
                    return res("interrupted", "dialogue", s, s.text or None)
                if s.mode != "overworld":
                    return res("interrupted", "script_lock", s)
                hint = f"entered map {s.map_group}.{s.map_num} at ({s.x},{s.y})"
                if goal_is_warp or (goal_special and (at_goal_press or remaining <= 2)):
                    return res("done", "reached", s, hint)
                return res("interrupted", "map_changed", s, hint)
            if s.mode == "dialogue":
                return res("interrupted", "dialogue", s, s.text or None)
            if s.mode != "overworld":
                return res("interrupted", "script_lock", s)
            return None

        def arrived():
            """On the goal tile: take an arrow warp if there is one."""
            nonlocal steps
            arrow = B.arrow_warp_dir(world.behavior(x, y)) if world.in_bounds(x, y) else None
            if arrow is None:
                return res("done", "reached", s)
            prev = s
            self._press(ARROW_TO_KEY[arrow])
            steps += 1
            r = after_press(prev, True, 0)
            if r is not None:
                return r
            return res("done", "reached", s, "arrow warp press did not change map")

        if (s.x, s.y) == goal:
            return arrived()

        while True:
            path = plan_path(world, (s.x, s.y), s.elevation, goal, s.objects,
                             avoid_grass=avoid_grass, blocked_edges=frozenset(blocked), swim=swim)
            if path is None:
                return res("failed", "unreachable", s, _why_unreachable(world, goal, swim, goal_special))
            positions = _path_positions(world, (s.x, s.y), path)
            # avoid_grass is only a cost in the planner: best effort, so a path through grass means there was no other
            if avoid_grass and any(world.in_bounds(*p) and B.is_tall_grass(world.behavior(*p)) for p in positions[1:]):
                grass = {"avoided": False, "needed": True}
            i = 0
            replan = False
            while i < len(path):
                if steps >= max_steps:
                    return res("interrupted", "step_budget", s)
                prev = s
                d = path[i]
                self._press(d)
                steps += 1
                r = after_press(prev, False, len(path) - i)
                if r is not None:
                    return r
                here = (s.x, s.y)
                ahead = next((j for j in range(i + 1, len(positions)) if positions[j] == here), None)
                if ahead is not None:
                    i = ahead
                    replans = 0
                    retried.clear()
                    if here == goal:
                        return arrived()
                    continue
                if here == positions[i]:
                    key = (here, d)
                    if s.facing != prev.facing and key not in retried:
                        retried.add(key)
                        continue
                    blocked.add((here, d))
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
                replan = True
                break
            if not replan:
                return res("failed", "stuck", s)  # path ended without reaching goal
