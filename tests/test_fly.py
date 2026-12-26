"""fly: the extracted Fly destinations, and the tool against a simulated party menu + Fly map."""
import json
import struct
from pathlib import Path
from types import SimpleNamespace as NS

import pytest

from pipeline.exec.fly import GRID_W, _cursor_path
from pipeline.rom.extract.fly import find_heal_table, find_visited_flags
from pipeline.state.reader import GameState
from tests.test_menus import CB_OVER, CB_PARTY, GMAIN, IW, Game, make_exec

CB_FLY = 0x0811F001
TOWNS = [  # name, map, square (the vanilla Emerald layout for the first three towns)
    ("Littleroot Town", "0.9", [4, 11]), ("Oldale Town", "0.10", [4, 9]), ("Rustboro City", "0.3", [0, 5])]
FLY = {"destinations": [{"name": n, "mapsec": i, "map": m, "heal_location": i + 1, "visited_flag": 0x86F + i,
                         "square": sq, "size": [1, 1]} for i, (n, m, sq) in enumerate(TOWNS)]}


# -- extraction ----------------------------------------------------------------------------------
def test_heal_table_is_the_one_run_of_entries_whose_map_has_mapsec_i():
    maps = [{"group": 0, "num": 9 + i, "mapsec": i} for i in range(10)] + [{"group": 0, "num": 30, "mapsec": 10}]
    table = b"".join(bytes((0, 9 + i, i + 1)) for i in range(10)) + bytes((0, 30, 0))
    data = b"\x00\x09\x07" + b"\xaa" * 50 + table + b"\xff" * 20
    got = find_heal_table(data, maps)
    assert got["count"] == 11 and got["addr"] == 0x08000000 + 53 and got["entries"][10] == (0, 30, 0)
    assert "not_found" in find_heal_table(data + table, maps)        # found twice: not taken


def test_visited_flags_need_one_base_set_only_on_each_towns_map():
    towns = ["0.9", "0.10", "0.11"]
    setters = {str(0x86F + i): [{"map": k, "source": "map_script"}] for i, k in enumerate(towns)}
    setters["5"] = [{"map": "0.9", "source": "map_script"}]          # another flag of town 0: no run after it
    assert find_visited_flags(towns, setters) == 0x86F
    setters[str(0x870)].append({"map": "0.2", "source": "object"})   # also set elsewhere: not a visited flag
    assert find_visited_flags(towns, setters) is None


def test_seaglass_fly_data_is_the_vanilla_layout():
    p = Path(__file__).resolve().parents[1] / "roms" / "seaglass-3.0-b9f4d332" / "extracted" / "fly.json"
    if not p.exists():
        pytest.skip("fly.json absent")
    d = {x["name"]: x for x in json.loads(p.read_text())["destinations"]}
    assert len(d) == 16 and d["Littleroot Town"]["square"] == [4, 11] and d["Littleroot Town"]["visited_flag"] == 0x86F
    assert d["Ever Grande City"]["visited_flag"] == 0x87E and d["Rustboro City"]["map"] == "0.3"
    assert d["Mossdeep City"]["square"] == [24, 5] and d["Mossdeep City"]["size"] == [2, 1]


def test_cursor_path_goes_to_the_corner_then_to_the_square():
    path = _cursor_path(4, 11)
    assert path[:GRID_W] == [("Up", "Left")] * GRID_W and len(path) == GRID_W + 11
    assert path.count(("Right", "Down")) == 4 and path.count(("Down",)) == 7


# -- the tool --------------------------------------------------------------------------------------
class FlyGame(Game):
    """Game plus a Fly user whose submenu has two field-move entries (Cut, Fly) and a Fly map with a blind cursor."""

    def __init__(self, refuse=None, step=1, sub=(0, 7, 12, 1, 3, 6), **kw):
        super().__init__(held=(0, 0), **kw)
        self.map, self.cx, self.cy, self.refuse, self.step, self.sub = (0, 20), 9, 7, refuse, step, list(sub)
        self.keys = []

    def sync(self):
        super().sync()
        if self.screen == "flymap":
            struct.pack_into("<I", self.iw, GMAIN - IW + 4, CB_FLY)

    def press(self, seq):
        if self.screen != "flymap":
            return super().press(seq)
        for s in seq:
            self.keys.append(tuple(s.keys))
            for k in s.keys:
                dx, dy = {"Left": (-1, 0), "Right": (1, 0), "Up": (0, -1), "Down": (0, 1)}.get(k, (0, 0))
                self.cx = max(0, min(27, self.cx + dx * self.step))
                self.cy = max(0, min(14, self.cy + dy * self.step))
                if k == "A":
                    hit = next((m for _, m, sq in TOWNS if sq == [self.cx, self.cy]), None)
                    if hit:
                        self.map, self.screen = tuple(map(int, hit.split("."))), "over"
                elif k == "B":
                    self.screen = "party"
        self.sync()
        return 0

    def on_party(self, k):
        super().on_party(k)
        if self.screen == "sub" and self.pcur == 1:
            self.sub_ids = list(self.sub)       # default: SUMMARY, Cut (7 + 0), Fly (7 + 5), SWITCH, ITEM, CANCEL

    def on_sub(self, k):
        if k == "A" and self.sub_ids[self.cur] >= 7:
            if self.sub_ids[self.cur] != 12:
                self.bad.append(f"field move {self.sub_ids[self.cur]}")
            elif self.refuse:
                self.screen, self.msg = "party", self.refuse
            else:
                self.screen = "flymap"
            return
        super().on_sub(k)


def fly_exec(g, visited=(0, 1, 2), map_type=3, badges=(1, 2, 3, 4, 5, 6), known=("Cut", "Tackle", "Fly"),
             learnsets=None):
    flags = bytearray(0x120)
    for i in visited:
        f = 0x86F + i
        flags[f // 8] |= 1 << (f % 8)
    names = [["Tackle"], list(known)]

    def state(c, p):
        mons = [NS(personality=m["p"], held_item=0, nickname=f"M{i}", species=i + 1, level=30, hp=20, max_hp=20, status=0,
                   is_egg=False, moves=[1, 2, 3][:len(names[i])], names=names[i]) for i, m in enumerate(g.party)]
        return GameState(frame=0, mode="overworld" if g.screen == "over" else "unknown", map_group=g.map[0],
                         map_num=g.map[1], x=0, y=0, party=mons, flags=bytes(flags), badges=list(badges))
    ex = make_exec(g)
    ex._read = state
    ex._fly_cache = FLY
    ex._fly_move_names = lambda m: m.names
    ex._fly_learnsets = lambda: learnsets or {}
    ex.world_cache = NS(get=lambda *a: NS(map=NS(map_type=map_type)))
    return ex


def test_fly_picks_the_fly_entry_moves_the_cursor_blind_and_checks_the_arrival():
    g = FlyGame()
    r = fly_exec(g).fly("rustboro")
    assert r["status"] == "done" and r["reason"] == "flew" and r["destination"] == "Rustboro City", r
    assert g.map == (0, 3) and g.screen == "over" and g.bad == [] and r["user"] == "M1"
    assert r["fly_map"]["cb2"] == hex(CB_FLY) and "unverified" in r["fly_map"]
    assert g.keys[-1] == ("A",) and g.keys[:GRID_W] == [("Up", "Left")] * GRID_W


def test_fly_refusals_press_nothing():
    cases = [(dict(), "atlantis", "bad_target"), (dict(visited=(0, 1)), "Rustboro City", "not_visited"),
             (dict(map_type=8), "Oldale", "fly_not_allowed_here"), (dict(), "oldale town", None)]
    for kw, dest, why in cases:
        g = FlyGame()
        if why is None:                                   # already on Oldale's map
            g.map, why = (0, 10), "already_there"
        r = fly_exec(g, **kw).fly(dest)
        assert r["status"] == "failed" and r["reason"] == why and g.log == [] and g.keys == [], (dest, r)
    r = fly_exec(FlyGame(), visited=(0, 1)).fly("x")
    assert r["flyable"] == ["Littleroot Town", "Oldale Town"]


def test_fly_with_no_user_presses_nothing():
    g = FlyGame()
    ex = fly_exec(g)
    ex._fly_move_names = lambda m: ["Tackle"]
    r = ex.fly("Rustboro City")
    assert r["reason"] == "no_fly_user" and g.log == []


def test_the_games_refusal_in_the_party_menu_is_reported_and_the_menus_closed():
    g = FlyGame(refuse="Can't use that here.")
    r = fly_exec(g).fly("Rustboro City")
    assert r["status"] == "failed" and r["reason"] == "fly_refused" and "use that here" in r["hint"].lower()
    assert g.screen == "over" and g.keys == []


def test_a_missed_cursor_is_not_called_a_flight_and_the_fly_map_is_closed():
    g = FlyGame(step=2)                                     # two squares a press: the cursor misses Rustboro (0, 5)
    r = fly_exec(g).fly("Rustboro City")
    assert r["status"] == "failed" and r["reason"] == "not_flown", r      # (0, 10) after Down x5: no town there
    assert g.map == (0, 20) and g.screen == "over" and "closed it with B" in r["hint"]


def test_fly_is_a_play_tool_so_a_lost_run_refuses_it():
    from pipeline.nuzlocke.engine import PLAY_TOOLS
    assert "fly" in PLAY_TOOLS


def test_cb_constants_differ():
    assert len({CB_FLY, CB_OVER, CB_PARTY}) == 3


def test_a_fly_arrival_is_logged_as_a_map_enter(tmp_path):
    """odyssey-01 stretch 19: a Fly by hand (press_buttons) had no map_enter; the fly tool's call spans the landing."""
    from tests.test_run_recorder import events, make, st
    rec, d = make(tmp_path, [st(), st(map_=(0, 16))])
    rec.around("fly", {"destination": "Route 101"}, lambda: {"status": "done", "reason": "flew"})
    (me,) = [e for e in events(d) if e["type"] == "map_enter"]
    assert me["data"]["from"] == [0, 9] and me["data"]["to"] == [0, 16]


def test_a_missing_fly_json_is_not_cached(tmp_path, monkeypatch):
    from pipeline import paths
    monkeypatch.setattr(paths, "rom_dir", lambda rom_id: tmp_path)
    ex = fly_exec(FlyGame())
    ex._fly_cache = None
    assert ex._fly_data() is None
    (tmp_path / "extracted").mkdir()
    (tmp_path / "extracted" / "fly.json").write_text(json.dumps(FLY))     # `nuz extract` ran mid-session
    assert ex._fly_data() == FLY


def test_fly_map_closed_without_a_map_change_presses_nothing_more():
    g = FlyGame()
    real = g.press

    def press(seq):
        if g.screen == "flymap" and any("A" in s.keys for s in seq):
            g.keys.append(("A",))
            g.screen = "over"                       # the Fly map closed, the map did not change
            g.sync()
            return 0
        return real(seq)
    g.press = press
    r = fly_exec(g).fly("Rustboro City")
    assert r["status"] == "failed" and r["reason"] == "not_flown" and "nothing more was pressed" in r["hint"], r
    assert "closed it with B" not in r["hint"] and [k for k, _ in g.log].count("B") == 0 and g.map == (0, 20)


def test_an_unexpected_fly_screen_names_the_screen_left_open():
    g = FlyGame()
    ex = fly_exec(g)
    ex.profile.mode_signatures["fly_map"] = CB_FLY + 2
    r = ex.fly("Rustboro City")
    assert r["status"] == "interrupted" and r["reason"] == "menu_desync", r
    assert "Fly map" in r["hint"] and "party menu" not in r["hint"] and g.screen == "flymap" and g.keys == []


def test_fly_map_unverified_is_dropped_once_the_profile_has_its_id():
    g = FlyGame()
    ex = fly_exec(g)
    ex.profile.mode_signatures["fly_map"] = CB_FLY
    r = ex.fly("Rustboro City")
    assert r["reason"] == "flew" and "unverified" not in r["fly_map"], r


def test_extra_field_entries_after_the_known_ones():
    """Seaglass (run-live-checks-4): a Fly user with HM01 in the bag shows Fly, then Cut it has not learned."""
    g = FlyGame(sub=(0, 12, 7, 1, 3, 6))
    r = fly_exec(g, known=("Fly", "Tackle")).fly("Rustboro City")
    assert r["reason"] == "flew" and g.bad == [], r


def test_fewer_field_entries_than_known_moves_refuses():
    g = FlyGame(sub=(0, 12, 1, 3, 6))
    r = fly_exec(g, known=("Cut", "Fly", "Surf")).fly("Rustboro City")
    assert r["reason"] == "entry_not_found" and g.bad == [] and g.keys == [], r


def test_field_entries_named_from_the_roms_field_move_table(monkeypatch):
    from pipeline.exec.menus import FIELD_MOVES
    from pipeline.rom import tables
    from pipeline.world.rom_image import ROM_BASE, RomImage
    from tests.test_menus import make_rom
    monkeypatch.setattr(tables, "RomTables", lambda rom, p: NS(move=lambda m: NS(name={15: "Cut", 19: "Fly"}.get(m, "X"))))
    g = FlyGame(sub=(0, 7, 12, 1, 3, 6))            # Cut (not known) first: only the names place Fly
    ex = fly_exec(g, known=("Fly", "Tackle"))
    data = bytearray(make_rom().bytes_at(ROM_BASE, 0x4000))
    data[0x3800:0x3800 + len(FIELD_MOVES)] = FIELD_MOVES
    ex.rom = RomImage.from_bytes(bytes(data))
    r = ex.fly("Rustboro City")
    assert r["reason"] == "flew" and g.bad == [], r


def test_a_refusal_drawn_outside_gstringvar4_does_not_quote_the_old_prompt():
    g = FlyGame(refuse="Do what with this PKMN?")    # the buffer still holds the submenu's prompt
    g.msg = "Do what with this PKMN?"
    r = fly_exec(g).fly("Rustboro City")
    assert r["reason"] == "fly_refused" and "text unread" in r["hint"] and "do what" not in r["hint"].lower(), r


# -- who can fly: learnsets, the menu, the profile's unlearned_hm_use (D-320) -------------------------------------------
LS = {"2": {"teachable": [19, 15], "teachable_names": ["Fly", "Cut"], "tm": [19, 15]}}     # M1's species
HM02 = {339: {"id": 339, "name": "HM02", "pocket": "TMs & HMs", "tm_move_name": "Fly"}}


def named_rom(ex, monkeypatch):
    """Field-move entries named from the ROM's sFieldMoves (Cut = 7 + 0, Fly = 7 + 5)."""
    from pipeline.exec.menus import FIELD_MOVES
    from pipeline.rom import tables
    from pipeline.world.rom_image import ROM_BASE, RomImage
    from tests.test_menus import make_rom
    monkeypatch.setattr(tables, "RomTables", lambda rom, p: NS(move=lambda m: NS(name={15: "Cut", 19: "Fly"}.get(m, "X"))))
    data = bytearray(make_rom().bytes_at(ROM_BASE, 0x4000))
    data[0x3800:0x3800 + len(FIELD_MOVES)] = FIELD_MOVES
    ex.rom = RomImage.from_bytes(bytes(data))


def untaught(sub, fact=None, bag=(), learnsets=LS):
    g = FlyGame(sub=sub)
    ex = fly_exec(g, known=("Tackle",), learnsets=learnsets)
    ex._items_cache = {**ex._items_cache, **HM02}
    ex._read_bag = lambda: {"TMs & HMs": [{"id": i, "name": "HM02", "qty": 1} for i in bag]}
    if fact is not None:
        ex.profile.mechanics = {**(ex.profile.mechanics or {}), "field_moves": {
            "rule": None, "badges": {}, "evidence": {}, "unlearned_hm_use": fact}}
    return g, ex


def test_a_compatible_untaught_user_flies_when_its_menu_lists_fly(monkeypatch):
    g, ex = untaught((0, 12, 1, 3, 6))
    named_rom(ex, monkeypatch)
    r = ex.fly("Rustboro City")
    assert r["reason"] == "flew" and r["user"] == "M1" and g.bad == [], r


def test_fly_not_listed_for_an_untaught_user_refuses_and_closes_the_menus():
    g, ex = untaught((0, 1, 3, 6))
    r = ex.fly("Rustboro City")
    assert r["status"] == "failed" and r["reason"] == "fly_not_learned" and "HM02" in r["hint"], r
    assert g.screen == "over" and g.keys == []


def info_named(ex, monkeypatch, *blobs):
    """A 1.15.2 ROM: no sFieldMoves, the entries named from gFieldMoveInfo."""
    from tests.test_menus import fake_tables, field_move_info, info_rom
    fake_tables(monkeypatch)
    ex.rom = info_rom(*(blobs or (field_move_info(),)))


@pytest.mark.parametrize("sub", [(0, 12, 8, 1, 3, 6), (0, 8, 12, 1, 3, 6)])       # FLY, FLASH in either order
def test_an_untaught_user_on_1_15_picks_fly_and_never_flash(monkeypatch, sub):
    g, ex = untaught(sub)
    info_named(ex, monkeypatch)
    r = ex.fly("Rustboro City")
    assert r["reason"] == "flew" and r["user"] == "M1" and g.map == (0, 3) and g.bad == [], r


def test_fly_not_offered_on_1_15_chooses_nothing_and_closes_the_menus(monkeypatch):
    g, ex = untaught((0, 8, 1, 3, 6))                                             # Flash only
    info_named(ex, monkeypatch)
    r = ex.fly("Rustboro City")
    assert r["status"] == "failed" and r["reason"] == "fly_not_learned" and "Flash" in r["hint"], r
    assert g.screen == "over" and g.bad == [] and g.keys == [] and "sub" not in [s for k, s in g.log if k == "A"]


def test_fly_with_a_doubtful_1_15_table_chooses_nothing_and_closes_the_menus(monkeypatch):
    from tests.test_menus import LOOK_ALIKE, field_move_info
    g, ex = untaught((0, 12, 8, 1, 3, 6))
    info_named(ex, monkeypatch, LOOK_ALIKE + field_move_info())
    r = ex.fly("Rustboro City")
    assert r["status"] == "failed" and r["reason"] == "entry_not_found" and "<field move>" in r["hint"], r
    assert g.screen == "over" and g.bad == [] and g.keys == [] and "sub" not in [s for k, s in g.log if k == "A"]


def test_knowers_come_before_compatible_ones():
    r = fly_exec(FlyGame(), learnsets={"1": LS["2"]}).fly("Rustboro City")   # M0 can learn Fly, M1 knows it
    assert r["reason"] == "flew" and r["user"] == "M1", r


def test_nobody_compatible_presses_nothing():
    g, ex = untaught((0, 12, 1, 3, 6), learnsets={"2": {"teachable": [15], "teachable_names": ["Cut"], "tm": [15]}})
    r = ex.fly("Rustboro City")
    assert r["reason"] == "no_fly_user" and "can learn" in r["hint"] and g.log == [], r


def test_without_learnsets_only_knowers_count():
    g, ex = untaught((0, 12, 1, 3, 6), learnsets={})
    r = ex.fly("Rustboro City")
    assert r["reason"] == "no_fly_user" and "learnsets.json is missing" in r["hint"] and g.log == [], r


def test_profile_says_hms_need_learning_refuses_up_front():
    g, ex = untaught((0, 12, 1, 3, 6), fact=False, bag=(339,))
    r = ex.fly("Rustboro City")
    assert r["reason"] == "fly_not_learned" and g.log == [], r


def test_profile_says_unlearned_use_needs_the_hm_in_the_bag(monkeypatch):
    g, ex = untaught((0, 12, 1, 3, 6), fact=True)
    r = ex.fly("Rustboro City")
    assert r["reason"] == "hm_not_in_bag" and "HM02" in r["hint"] and g.log == [], r
    g, ex = untaught((0, 12, 1, 3, 6), fact=True, bag=(339,))
    named_rom(ex, monkeypatch)
    assert ex.fly("Rustboro City")["reason"] == "flew"


@pytest.mark.parametrize("sub, listed", [((0, 12, 1, 3, 6), True), ((0, 1, 3, 6), False)])
def test_discovery_records_whether_an_unlearned_hm_move_is_listed(monkeypatch, sub, listed):
    from pipeline.rom.discover import hm_unlearned
    from pipeline.rom.discover.core import Found
    from tests.test_menus import make_profile
    g = FlyGame(sub=sub)
    party = [NS(personality=1, nickname="M0", species=1, moves=[1], is_egg=False),
             NS(personality=2, nickname="M1", species=2, moves=[1], is_egg=False)]
    monkeypatch.setattr(hm_unlearned, "read_state", lambda c, p: NS(mode="overworld", party=party))
    monkeypatch.setattr(hm_unlearned, "read_bag", lambda c, p, i: {"TMs & HMs": [{"id": 339, "qty": 1}]})
    ex = NS()
    named_rom(ex, monkeypatch)
    out = Found()
    items = {"339": {**HM02[339], "tm_move": 19}}
    assert hm_unlearned.step_hm_unlearned(g, out, make_profile(), ex.rom, items, {"2": {"tm": [19]}}) is True
    fm = out.mechanics["field_moves"]
    assert fm["unlearned_hm_use"] is listed and "M1" in fm["evidence"]["unlearned_hm_use"] and fm["badges"]
    assert g.screen == "over" and g.bad == []
