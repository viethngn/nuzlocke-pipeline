"""fly on a game with several region maps: the grids' extraction, and the tool reading the open map's struct."""
import struct
from types import SimpleNamespace as NS

import pytest

from pipeline.exec.fly import AIM_TRIES, CURSOR_MIN, CURSOR_OFF
from pipeline.rom.extract.fly import GRID_H, GRID_W, find_fly, find_layouts
from pipeline.world.rom_image import ROM_BASE
from tests.test_fly import CB_FLY, FlyGame, fly_exec
from tests.test_menus import EW, GMAIN, IW

HEAP, REGION, STATICS = 0x02020000, 0x02020008, 0x02038114     # sFlyMap's block, its regionMap, {sRegionMap, sFlyMap}
NONE = 0xFF
LITTLEROOT, OLDALE, RUSTBORO = 0, 1, 2                          # test_fly's FLY: squares (4,11), (4,9), (0,5)
MAPS = {0: (0, 9), 1: (0, 10), 2: (0, 3)}


class RegionGame(FlyGame):
    """FlyGame whose Fly map keeps a struct FlyMap in EWRAM; `grid` {square: mapsec} is the region map shown."""

    def __init__(self, grid, start=(9, 7), stuck=False, lose=0, stale=False, **kw):
        self.grid, self.stuck, self.lose, self.stale, self.presses_a = grid, stuck, lose, stale, []
        super().__init__(**kw)
        self.cx, self.cy = start

    def sync(self):
        super().sync()
        if not hasattr(self, "cx"):
            return
        open_ = self.screen == "flymap"
        struct.pack_into("<II", self.ew, STATICS - EW, *((REGION, HEAP) if open_ else (0, 0)))
        if open_:
            struct.pack_into("<I", self.ew, HEAP - EW, 0x081F8F01)
            struct.pack_into("<H", self.ew, REGION - EW, self.grid.get((self.cx, self.cy), NONE))
            struct.pack_into("<HH", self.ew, REGION - EW + CURSOR_OFF, self.cx + CURSOR_MIN[0], self.cy + CURSOR_MIN[1])
            if self.stale:      # a second place that fits: {REGION2, HEAP2} with a callback and a cursor in range
                struct.pack_into("<II", self.ew, 0x30000, EW + 0x31008, EW + 0x31000)
                struct.pack_into("<I", self.ew, 0x31000, 0x08000001)
                struct.pack_into("<HH", self.ew, 0x31008 + CURSOR_OFF, *CURSOR_MIN)

    def press(self, seq):
        if self.screen != "flymap":
            return super().press(seq)
        for s in seq:
            self.keys.append(tuple(s.keys))
            if self.lose:
                self.lose -= 1
                continue
            for k in s.keys:
                if k == "A":
                    sec = self.grid.get((self.cx, self.cy), NONE)
                    self.presses_a.append(sec)
                    if sec in MAPS:
                        self.map, self.screen = MAPS[sec], "over"
                elif k == "B":
                    self.screen = "party"
                elif not self.stuck:
                    dx, dy = {"Left": (-1, 0), "Right": (1, 0), "Up": (0, -1), "Down": (0, 1)}[k]
                    self.cx, self.cy = max(0, min(27, self.cx + dx)), max(0, min(14, self.cy + dy))
        self.sync()
        return 0


def with_squares(ex, **squares):
    ex._fly_cache = {"destinations": [dict(d) for d in ex._fly_cache["destinations"]]}
    for d in ex._fly_cache["destinations"]:
        if d["name"].split()[0] in squares:
            d["squares"] = squares[d["name"].split()[0]]
    return ex


# -- the tool --------------------------------------------------------------------------------------
def test_the_second_region_maps_square_is_taken_when_the_first_has_no_town():
    g = RegionGame({(13, 11): RUSTBORO})
    r = with_squares(fly_exec(g), Rustboro=[[0, 5], [13, 11]]).fly("Rustboro City")
    assert r["reason"] == "flew" and r["fly_map"]["square"] == [13, 11] and g.presses_a == [RUSTBORO], r


def test_a_is_never_pressed_on_another_town_that_has_the_first_square():
    g = RegionGame({(0, 5): OLDALE, (13, 11): RUSTBORO})
    r = with_squares(fly_exec(g), Rustboro=[[0, 5], [13, 11]]).fly("Rustboro City")
    assert r["reason"] == "flew" and g.map == (0, 3) and g.presses_a == [RUSTBORO], r


def test_a_town_on_one_grid_only_uses_that_square_not_the_table_square():
    g = RegionGame({(19, 11): RUSTBORO})
    r = with_squares(fly_exec(g), Rustboro=[[19, 11]]).fly("Rustboro City")
    assert r["reason"] == "flew" and r["fly_map"]["square"] == [19, 11], r


@pytest.mark.parametrize("start", [(0, 0), (27, 14), (0, 14), (27, 0), (0, 5)])
def test_an_old_fly_json_without_squares_flies_from_any_cursor_start(start):
    g = RegionGame({(0, 5): RUSTBORO}, start=start)
    r = fly_exec(g).fly("Rustboro City")
    assert r["reason"] == "flew" and g.presses_a == [RUSTBORO] and len(g.keys) <= GRID_W + 1, r


def test_a_square_inside_a_two_square_town_is_that_town():
    g = RegionGame({(0, 5): RUSTBORO, (0, 6): RUSTBORO}, start=(0, 6))
    r = fly_exec(g).fly("Rustboro City")
    assert r["reason"] == "flew" and r["fly_map"]["square"] == [0, 5], r


@pytest.mark.parametrize("grid", [{}, {(0, 5): OLDALE}])          # no town there / another town there
def test_a_town_on_no_square_is_not_pressed(grid):
    g = RegionGame(grid)
    r = with_squares(fly_exec(g), Rustboro=[[0, 5], [13, 11]]).fly("Rustboro City")
    assert r["status"] == "failed" and r["reason"] == "not_flown" and g.presses_a == [], r
    assert r["fly_map"]["square"] is None and g.screen == "over" and g.map == (0, 20) and "closed it with B" in r["hint"]


def test_a_stuck_cursor_presses_a_bounded_number_of_times_and_no_a():
    g = RegionGame({(0, 5): RUSTBORO}, stuck=True)
    r = with_squares(fly_exec(g), Rustboro=[[0, 5], [13, 11]]).fly("Rustboro City")
    assert r["reason"] == "not_flown" and g.presses_a == [] and len(g.keys) <= 2 * AIM_TRIES * GRID_W, r


def test_a_stuck_cursor_is_not_reported_as_the_town_being_absent_from_the_map():
    g = RegionGame({(0, 5): RUSTBORO}, stuck=True)
    r = fly_exec(g).fly("Rustboro City")
    assert "is on none of its known squares" not in r["hint"], r["hint"]


def test_presses_not_taken_are_pressed_again():
    g = RegionGame({(0, 5): RUSTBORO}, lose=4)
    r = fly_exec(g).fly("Rustboro City")
    assert r["reason"] == "flew" and g.presses_a == [RUSTBORO], r


def test_two_places_that_fit_fall_back_to_the_blind_path():
    g = RegionGame({(0, 5): RUSTBORO}, stale=True)
    r = fly_exec(g).fly("Rustboro City")
    assert r["reason"] == "flew" and g.keys[:GRID_W] == [("Up", "Left")] * GRID_W, r


def test_the_blind_path_says_the_cursor_was_not_read():
    g = RegionGame({}, stale=True)
    r = fly_exec(g).fly("Rustboro City")
    assert r["reason"] == "not_flown" and "could not be read" in r["hint"], r


def test_a_read_cursor_on_the_town_that_does_not_fly_says_so():
    g = RegionGame({(0, 5): RUSTBORO})
    real = g.press
    g.press = lambda seq: 0 if g.screen == "flymap" and seq[0].keys == ("A",) else real(seq)
    r = fly_exec(g).fly("Rustboro City")
    assert r["reason"] == "not_flown" and "was under the cursor" in r["hint"] and g.screen == "over", r
    assert r["fly_map"]["square"] == [0, 5] and r["fly_map"]["cb2"] == hex(CB_FLY)


# -- extraction ----------------------------------------------------------------------------------
TOWNS = list(range(1, 13))                                     # mapsec 1..12
FIRST = {s: (s * 2, 3) for s in TOWNS}                          # gRegionMapEntries' squares, on grid A
SECOND = {s: (s * 2, 9) for s in TOWNS[:10]} | {13: (1, 12)}    # grid B: 10 of them, and one of its own


def grid(squares, fill=0x7D):
    out = bytearray([fill]) * (GRID_W * GRID_H)
    for sec, (x, y) in squares.items():
        out[y * GRID_W + x] = sec
    return bytes(out)


@pytest.mark.parametrize("grids, found", [
    ([grid(FIRST)], 1),
    ([grid(SECOND), grid(FIRST)], 2),                                       # before
    ([grid(FIRST), grid(SECOND)], 2),                                       # after
    ([grid(SECOND), grid(FIRST), grid(SECOND)], 3),
    ([grid(SECOND, fill=0), grid(FIRST)], 1),                               # not as empty: other data
    ([grid({s: SECOND[s] for s in TOWNS[:7]}), grid(FIRST)], 1),            # too few towns
])
def test_find_layouts(grids, found):
    pad = b"\x11" * 1000
    data = pad + b"".join(grids) + pad
    got = find_layouts(data, 100, FIRST)
    assert len(got) == found and data[got[0]:got[0] + GRID_W * GRID_H] == grid(FIRST)


def test_find_layouts_without_a_grid():
    assert find_layouts(b"\x00" * 5000, 100, FIRST) == [] and find_layouts(b"\x00" * 10, 0, FIRST) == []


def rom_of(*grids):
    """A fake ROM: sMapHealLocations, gRegionMapEntries, then the region maps."""
    heal = bytes(3) + b"".join(bytes((0, s, s)) for s in range(1, 14))
    entries = bytearray(14 * 8)
    for s, (x, y) in (FIRST | {13: (5, 5)}).items():           # 13's table square is on no grid
        entries[s * 8:s * 8 + 4] = bytes((x, y, 1, 1))
    data = b"\xaa" * 64 + heal + b"\xbb" * 25 + bytes(entries) + b"".join(grids) + b"\xcc" * 64
    at = data.index(bytes(entries))
    rom = type("R", (), {"__len__": lambda self: len(data), "bytes_at": lambda self, a, n: data[a - ROM_BASE:][:n]})()
    profile = NS(rom_tables={"region_map_names": {"addr": ROM_BASE + at, "stride": 8}})
    maps = [{"group": 0, "num": s, "mapsec": s, "mapsec_name": f"T{s}"} for s in range(14)]
    setters = {str(100 + s): [{"map": f"0.{s}", "source": "map_script"}] for s in range(1, 14)}
    return find_fly(rom, profile, maps, setters)


def test_each_town_lists_its_square_on_each_grid_that_has_it():
    d = {x["mapsec"]: x for x in rom_of(grid(SECOND), grid(FIRST))["destinations"]}
    assert d[1]["squares"] == [[2, 3], [2, 9]]                  # on both: the fitting grid first
    assert d[11]["squares"] == [[22, 3]]                        # first grid only
    assert d[13]["squares"] == [[1, 12]] and d[13]["square"] == [5, 5]


def test_one_grid_leaves_fly_json_as_it_was():
    out = rom_of(grid(FIRST))
    assert all("squares" not in x for x in out["destinations"]) and len(out["evidence"]) == 3


@pytest.mark.parametrize("breaks, said", [("closed", "the Fly map closed"), ("off_grid", "off the")])
def test_the_aim_stops_at_once_when_the_map_closed_or_the_cursor_reads_off_the_grid(breaks, said):
    class Breaks(RegionGame):
        aims = 0

        def press(self, seq):
            if self.screen != "flymap" or seq[0].keys == ("B",):
                return super().press(seq)
            self.aims += 1
            super().press(seq)
            if breaks == "closed":
                self.screen = "over"
                struct.pack_into("<I", self.iw, GMAIN - IW + 4, 0x08001111)
            else:
                struct.pack_into("<HH", self.ew, REGION - EW + CURSOR_OFF, 0, 0)
            return 0

    g = Breaks({(13, 11): RUSTBORO})
    r = with_squares(fly_exec(g), Rustboro=[[0, 5], [13, 11]]).fly("Rustboro City")
    assert r["status"] == "failed" and r["reason"] == "not_flown" and said in r["hint"], r
    assert g.aims == 1 and g.presses_a == [], r
