"""Independent ROM-backed checks of D-344 (grid marks for rocks, boulders, trees; the pick-up hint for item balls and
hidden items) over every Seaglass object and item event."""
import json
from collections import Counter
from types import SimpleNamespace as NS

import pytest

from pipeline.exec.executor import Executor
from pipeline.exec.navigator import DELTA
from pipeline.exec.travel import TravelMixin
from pipeline.rom.extract.maps import list_maps
from pipeline.rom.profile import load_profile
from pipeline.state.reader import GameState
from pipeline.world import behaviors as B
from pipeline.world.grid import LEGEND, OBSTACLE_LEGEND, text_grid
from pipeline.world.rom_image import RomImage
from tests.test_travel import Sim
from tests.test_world_graph import ROM_FILE, SEAGLASS, needs_rom

GFX = {82: "tree", 86: "rock", 87: "boulder"}       # the Seaglass graphics of the three obstacle objects


class _Rom(TravelMixin):
    """The executor's real room_objects / region / world lookups over the Seaglass ROM, no emulator."""

    client = None
    room_objects = Executor.room_objects

    def __init__(self):
        self.profile, self.rom = load_profile(SEAGLASS), RomImage(ROM_FILE)
        self._map_infos = list_maps(self.rom, self.profile)
        self._layout_table = self._region_cache = self._travel_nav = self._script_events = None
        self.world_cache = NS(get=lambda c, p, r, s: self._map_world(f"{s.map_group}.{s.map_num}"))

    def _trainer_id(self, script):
        return None

    def _trainer_info(self, x):
        return {"trainer": "x"}

    def state(self, key):
        g, n = key.split(".")
        return GameState(frame=0, mode="overworld", map_group=int(g), map_num=int(n), x=0, y=0, objects=[], badges=[],
                         flags=b"")


@pytest.fixture(scope="module")
def rom():
    return _Rom()


@needs_rom
def test_every_obstacle_object_on_seaglass_is_marked_by_its_graphic_and_nothing_else_is(rom):
    kinds = Counter()
    for m in rom._map_infos:
        key = f"{m.group}.{m.num}"
        for t, r in zip(rom._map_world(key).map.objects, rom.room_objects(rom.state(key))):
            assert r["kind"] in GFX.values() if t.graphics_id in GFX else r["kind"] not in GFX.values(), (key, t, r)
            if t.graphics_id in GFX:
                assert r["kind"] == GFX[t.graphics_id], (key, t, r)
                kinds[r["kind"]] += 1
    assert kinds == {"boulder": 59, "rock": 44, "tree": 34}      # the world graph's obstacle script counts


@needs_rom
def test_legend_names_exactly_the_marks_drawn_and_real_windows_stay_under_880(rom):
    for key in ("24.44", "0.26", "0.30", "24.9", "24.28", "24.29", "0.31", "29.3"):
        rows, w = rom.room_objects(rom.state(key)), rom._map_world(key)
        for r in rows:
            r["live"] = True
        for cy in range(0, w.height, 2):
            for cx in range(0, w.width, 2):
                g = text_grid(w, (cx, cy), rows, set())
                drawn = set("".join(g))
                legend = LEGEND + "".join(f", {v}" for k, v in OBSTACLE_LEGEND.items() if k in "".join(g).upper())
                for k in "RSC":
                    assert (OBSTACLE_LEGEND[k] in legend) == (k in drawn)
                seen = [[cx + 7, cy - 5 + k] for k in range(3)]       # a full sight list on top
                assert len(json.dumps({"origin": [cx - 7, cy - 5], "rows": g, "legend": legend, "sight_unmarked": seen,
                                       "sight_unmarked_more": 162})) <= 880


class _Real(Sim):
    def __init__(self, rom, key, pos):
        super().__init__(pos=pos, key=key)
        self.s.elevation = 3
        self.r, self._travel_nav, self._script_events = rom, rom._nav(), rom._events()

    def _regions(self, key):
        return self.r._regions(key)

    def _map_world(self, key):
        return self.r._map_world(key)


def _bg_elevation(rom, key, x, y):
    info = next(m for m in rom._map_infos if f"{m.group}.{m.num}" == key)
    n, p = rom.rom.u8(info.events_ptr + 3), rom.rom.u32(info.events_ptr + 0x10)
    return [rom.rom.u8(p + 12 * i + 4) for i in range(n) if (rom.rom.s16(p + 12 * i), rom.rom.s16(p + 12 * i + 2)) == (x, y)]


@needs_rom
def test_the_pickup_tile_of_every_ball_and_hidden_item_is_standable_adjacent_level_and_faces_it(rom):
    items = [e for e in rom._events() if e["type"] in ("item_ball", "hidden_item")]
    assert len(items) == 302
    none = []
    for e in items:
        key, x, y = e["map"], e["x"], e["y"]
        w, (label, _) = rom._map_world(key), rom._regions(key)
        words, pick = rom._pickup_hint(key, (x, y))
        if pick is None:
            none.append((key, (x, y)))
            continue
        (sx, sy), face = pick
        assert (sx + DELTA[face][0], sy + DELTA[face][1]) == (x, y) and (sx, sy) in label and not w.tile(sx, sy)[1]
        thing = next(o.elevation for o in w.map.objects if o.local_id == e.get("object_id")) if e["type"] == "item_ball" \
            else _bg_elevation(rom, key, x, y)[0]
        assert 0 in (thing, w.tile(sx, sy)[2]) or thing == w.tile(sx, sy)[2], (key, (x, y), words)
        assert not B.is_water(w.behavior(sx, sy)) or B.is_water(w.behavior(x, y)), (key, (x, y), words)
        assert not any((o.x, o.y) == (sx, sy) for o in w.map.objects), (key, (x, y), words)
    assert none == [("24.24", (15, 9))]      # the Aqua Hideout Master Ball: both open sides hold an object, none stands free


@needs_rom
def test_the_ball_at_route_110_and_the_tiles_next_to_it_name_it_and_an_orthogonal_tile(rom):
    for tile in ((6, 38), (7, 38), (6, 37)):
        r = _Real(rom, "0.25", (0, 67)).travel_to([0, 25, *tile])
        assert r["reason"] == "bad_target" and "the Elixir item ball is on (6, 38)" in r["hint"]
        assert r["nearest"] == [5, 38] and r["face"] == "right"
    r = _Real(rom, "0.34", (25, 45)).travel_to([0, 34, 24, 42])
    assert r["nearest"] == [25, 42] and r["face"] == "left"


@needs_rom
def test_a_plain_wall_keeps_the_old_refusal_and_every_obstacle_names_its_kind(rom):
    r = _Real(rom, "0.31", (2, 6)).travel_to([0, 31, 0, 0])
    assert "(a waterfall, an obstacle or a wall)" in r["hint"] and "face" not in r and r["nearest"] == [2, 6]
    for m in rom._map_infos:
        key = f"{m.group}.{m.num}"
        label = rom._regions(key)[0]
        for t, r in zip(rom._map_world(key).map.objects, rom.room_objects(rom.state(key))):
            if r["kind"] in GFX.values() and (t.x, t.y) not in label:
                hint = rom._pickup_hint(key, (t.x, t.y))
                assert hint and {"rock": "a rock (Rock Smash", "boulder": "a boulder (Strength",
                                 "tree": "a tree (Cut"}[r["kind"]] in hint[0], (key, t)


@needs_rom
@pytest.mark.xfail(strict=True, reason="BUG: a taken ball is still named as lying on the tile (the hint ignores its flag)")
def test_a_taken_ball_is_not_named_as_still_there(rom):
    s = _Real(rom, "0.25", (0, 67))
    flags = bytearray(1000)
    flags[1141 // 8] |= 1 << (1141 % 8)           # the Route 110 Elixir's flag
    s.s.flags = bytes(flags)
    assert "item ball is on" not in s.travel_to([0, 25, 6, 38])["hint"]
