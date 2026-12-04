"""Independent checks of D-346 (shop stalls on outdoor maps are marts; a shop variant shut now does not sell; closed_marts
for the asked town) over the Seaglass extract: the real places.json, script_events.json and world_graph.json, the real
MartMixin._reach_clerk with travel and walking stubbed, and the ROM grids for the stand tiles."""
import json
from types import SimpleNamespace as NS

import pytest

from pipeline import paths
from pipeline.exec.field import FieldMixin
from pipeline.exec.mart import MartMixin
from pipeline.exec.travel import Nav
from pipeline.state.reader import GameState
from pipeline.world import place_names
from tests.test_world_graph import ROM_FILE, SEAGLASS, needs_rom

EXTRACTED = paths.rom_dir(SEAGLASS) / "extracted"
BADGES = tuple(range(2151, 2159))
POTION, CHOICE_BAND, LEFTOVERS, TM10, MAX_REVIVE = 28, 442, 472, 591, 34
STALLS = {("0.0", 10), ("0.0", 11), ("0.1", 24), ("0.1", 25), ("0.1", 36), ("0.15", 4)}


def _json(name):
    return json.loads((EXTRACTED / name).read_text())


@pytest.fixture(scope="module")
def nav():
    return Nav.load(EXTRACTED)


def _state(key, x=0, y=0, flags=None, elevation=0):
    g, n = map(int, key.split("."))
    if flags is None:
        flags = bytearray(300)
        for f in BADGES:
            flags[f // 8] |= 1 << f % 8
    return GameState(frame=0, mode="overworld", map_group=g, map_num=n, x=x, y=y, objects=[], badges=[],
                     flags=bytes(flags), elevation=elevation)


def _flags(*ns, size=300):
    fl = bytearray(size)
    for n in ns:
        fl[n // 8] |= 1 << n % 8
    return bytes(fl)


class _Buyer(FieldMixin, MartMixin):
    """The real _reach_clerk / _clerks / _shut / _sellers / _shut_for / _front_spot over the Seaglass extract; travel_to
    and walk_to only record their call and stop; _routes ranks the candidate maps by ``steps``."""

    profile = NS(rom_id=SEAGLASS)
    client = rom = None

    def __init__(self, nav, s, steps=None, world=None):
        self.nav_, self.s, self.steps, self.world = nav, s, steps or {}, world
        self.travels, self.walks = [], []
        self.world_cache = NS(get=lambda *a: self.world)

    def _nav(self):
        return self.nav_

    def _state(self):
        return self.s

    def _graph_stale(self):
        return False

    def _routes(self, keys, s, limit=5):
        return sorted(({"map": k, "steps": self.steps[k], "trainers_on_path": []} for k in keys if k in self.steps),
                      key=lambda r: r["steps"])[:limit]

    def travel_to(self, target, **kw):
        self.travels.append((target, kw))
        return {"status": "interrupted", "reason": "battle", "hint": "stub"}

    def walk_to(self, x, y, **kw):
        self.walks.append(((x, y), kw))
        return {"status": "interrupted", "reason": "encounter_at_risk", "hint": "stub"}

    def reach(self, iid, town=None, confirm=False):
        def res(status, reason, st=None, hint=None, **kw):
            return {"status": status, "reason": reason, "hint": hint, **kw}
        return self._reach_clerk({"type": "buy"}, self.s, res, iid, town, confirm=confirm, shop={}, trip={})


# -- claim 6: the regenerated places.json is what find_places gives now ---------------------------------------------
@needs_rom
def test_the_committed_places_json_is_what_find_places_gives_from_the_rom():
    from pipeline.rom.extract.maps import list_maps
    from pipeline.rom.extract.places import find_places
    from pipeline.rom.profile import load_profile
    from pipeline.world.rom_image import RomImage

    prof, rom = load_profile(SEAGLASS), RomImage(ROM_FILE)
    res = find_places(rom, prof, list_maps(rom, prof), _json("script_events.json"))
    stored = _json("places.json")
    assert res["places"] == stored["places"] and res["signs"] == stored["signs"]
    assert res["info"]["marts on an outdoor map (stalls, `outdoor`)"] == 6
    assert res["info"]["maps skipped (unreadable header)"] == []
    marts = [p for p in res["places"] if p["kind"] == "mart"]
    assert len(marts) == 42 and {(p["map"], p["object"]["local_id"]) for p in marts if p.get("outdoor")} == STALLS


def test_outdoor_is_set_exactly_on_marts_of_maps_with_connections():
    conn = {e[k].split(":")[0] for e in _json("world_graph.json")["edges"] if e["kind"] == "connection" for k in ("from", "to")}
    for p in _json("places.json")["places"]:
        if p["kind"] == "mart":
            assert bool(p.get("outdoor")) == (p["map"] in conn), p
        else:
            assert "outdoor" not in p, p


def test_stall_when_is_the_merge_of_its_shop_variants_and_none_when_one_is_unread():
    shops = [e for e in _json("script_events.json") if e.get("type") == "shop"]
    for p in _json("places.json")["places"]:
        if p["kind"] != "mart" or not p.get("outdoor"):
            continue
        vs = [e for e in shops if (e["map"], e["object_id"]) == (p["map"], p["object"]["local_id"])]
        assert vs, p
        if any("when" not in e for e in vs):
            assert "when" not in p, p                       # Slateport's market and Pacifidlog: an unread variant
        else:
            merged = []
            for e in vs:
                merged += [w for w in e["when"] if w not in merged]
            assert p["when"] == merged


# -- other consumers of places.json marts ----------------------------------------------------------------------------
def test_a_stall_does_not_rename_its_street_and_travel_to_mart_never_ends_on_a_street(nav):
    names = place_names.load(EXTRACTED)
    for key in ("0.0", "0.1", "0.15"):
        assert names[key]["derived"] is False and "Mart" not in names[key]["name"], names[key]
    assert not nav.resolve("mart")["maps"] & {m for m, _ in STALLS}
    for town, indoor in (("Petalburg City", "8.6"), ("Slateport City", "9.13")):
        assert nav.resolve(f"{town} Mart")["maps"] == {indoor}
    r = nav.resolve("Pacifidlog Town Mart")                 # its only mart is the stall: a refusal naming real towns
    assert "error" in r and "Pacifidlog Town" not in r["towns"]


# -- claim 3: every stall clerk has a stand tile the town's main land region reaches ---------------------------------
def _main_tile(key):
    n = max((n for n in _json("world_graph.json")["nodes"] if n["map"] == key and n["kind"] == "land"),
            key=lambda n: n["tiles_count"])
    return tuple(n["sample_tile"])


@needs_rom
@pytest.mark.parametrize("key,local,spot", [
    ("0.0", 10, ((10, 11), "up")), ("0.0", 11, ((11, 11), "up")),           # across the counter (y=10)
    ("0.1", 24, ((11, 46), "down")), ("0.1", 25, ((5, 46), "down")), ("0.1", 36, ((11, 50), "down")),  # no counter:
    ("0.15", 4, ((3, 13), "right"))])                                       # a plain free neighbour, the shortest walk
def test_every_stall_clerk_has_a_stand_tile_reached_from_the_town(key, local, spot):
    from tests.test_grid_ball_hint_independent import _Rom

    world = _Rom()._map_world(key)
    clerk = next(p["object"] for p in _json("places.json")["places"]
                 if p["kind"] == "mart" and p["map"] == key and p["object"]["local_id"] == local)
    x, y = _main_tile(key)
    s = NS(x=x, y=y, elevation=world.tile(x, y)[2], objects=[])
    assert FieldMixin._nurse_spot(None, world, s, clerk) == spot


# -- claim 5: shop variants shut now, unread checks, closed_marts ---------------------------------------------------
def test_unread_flags_drop_no_variant(nav):
    b = _Buyer(nav, None)
    for flags in (b"", _flags(size=100)):          # nothing read; 612 read but the badges (2151+) past the bytes read
        s = _state("0.0", flags=flags)
        assert [o["local_id"] for o in b._clerks("0.0", LEFTOVERS, s)] == [11]
        assert "0.0" in b._sellers(LEFTOVERS, s) and b._shut_for(LEFTOVERS, s, b._shut(s), {"0.0"}) == []


def test_an_item_sold_nowhere_ever_in_a_town_names_no_shut_mart_and_no_flag(nav):
    b = _Buyer(nav, _state("2.0"), steps={"8.6": 10})
    r = b.reach(MAX_REVIVE, town="Petalburg City")
    assert r["reason"] == "not_sold_here" and "closed_marts" not in r and "story step" not in r["hint"], r
    assert b.travels == [] and b.walks == []


@pytest.mark.xfail(strict=True, reason="D-346 bug: with no town, not_sold_here's closed_marts keeps every shut clerk "
                   "(Rustboro 11.1, flag 272) and the hint says the item is not sold 'that is open now (`closed_marts`: "
                   "shut until a story step)', though no variant of 11.1 lists the item: a gate is invented for an item "
                   "sold nowhere ever (and for Leftovers, sold only at Petalburg's stall)")
@pytest.mark.parametrize("iid", [MAX_REVIVE, LEFTOVERS])
def test_no_town_names_only_shut_marts_that_list_the_item(nav, iid):
    b = _Buyer(nav, _state("2.0"), steps={"8.6": 10})
    r = b.reach(iid)
    assert r["reason"] == "not_sold_here" and b.travels == []
    shops = [e for e in _json("script_events.json") if e.get("type") == "shop"]
    for c in r.get("closed_marts", []):
        assert any(e["map"] == c["map"] and any(x["item"] == iid for x in e["items"]) for e in shops), c
    if iid == MAX_REVIVE:
        assert "story step" not in r["hint"]


def test_leftovers_in_petalburg_with_eight_badges_names_its_stall_and_the_hall_of_fame_flag(nav):
    s = _state("2.0")
    b = _Buyer(nav, s, steps={"8.6": 10, "0.0": 5})
    r = b.reach(LEFTOVERS, town="Petalburg City")
    assert r["reason"] == "not_sold_here" and b.travels == [] and b.walks == []
    assert [(c["map"], c["town"]) for c in r["closed_marts"]] == [("0.0", "Petalburg City")]
    assert "2175" in r["closed_marts"][0]["opens"]
    r = b.reach(LEFTOVERS)                                 # no town: the stall is among the shut ones named
    assert "0.0" in [c["map"] for c in r["closed_marts"]] and b.travels == []
    b.s = _state("2.0", flags=_flags(*BADGES, 2175))
    b.reach(LEFTOVERS, town="Petalburg City")
    assert [t for t, _ in b.travels] == ["0.0"]


def _on_street(nav, key, **kw):
    """A _Buyer on map ``key``'s main land tile with its ROM world."""
    from tests.test_grid_ball_hint_independent import _Rom

    world = _Rom()._map_world(key)
    x, y = _main_tile(key)
    return _Buyer(nav, _state(key, x, y, elevation=world.tile(x, y)[2], **kw), world=world)


@needs_rom
def test_choice_band_walks_to_the_stall_across_the_counter_with_the_callers_confirm(nav):
    for confirm in (False, True):
        b = _on_street(nav, "0.0")
        r = b.reach(CHOICE_BAND, confirm=confirm)
        assert b.travels == [] and r["reason"] == "encounter_at_risk"
        assert b.walks == [((11, 11), {"confirm": confirm, "detour_limit": None})]


# -- a town with an indoor mart and a stall selling the same item -----------------------------------------------------
def test_slateport_tm10_is_sold_at_the_stall_and_the_mart_and_the_nearer_is_taken(nav):
    s = _state("0.17", flags=_flags(*BADGES[:4]))          # four badges: 9.13's TM clerk lists Tm10, so does stall 24
    b = _Buyer(nav, s, steps={"0.1": 20, "9.13": 35})     # 9.13 is entered from 0.1: its walk is never shorter
    assert {"0.1", "9.13"} <= set(b._sellers(TM10, s))
    b.reach(TM10, town="Slateport City")
    assert [t for t, _ in b.travels] == ["0.1"]
    b = _Buyer(nav, _state("9.13", flags=_flags(*BADGES[:4])))      # inside the Mart: its TM clerk, no travel
    b._front_spot = lambda world, s, o: (((o["x"], o["y"] + 1), "up"), s, [])
    b.reach(TM10)
    assert b.travels == [] and [w for w, _ in b.walks] == [(1, 3)]


# -- regression: a street with a stall is not "in a Mart" for an item the stall does not sell --------------------------
@pytest.mark.xfail(strict=True, reason="D-346 bug: _reach_clerk counts the player's street map as 'in a Mart' once a "
                   "stall stands on it (key in open_marts), so buy without a town skips the seller search and refuses "
                   "not_sold_here ('no clerk in this mart') instead of walking to the town's indoor Mart next door")
@pytest.mark.parametrize("street,mart", [("0.0", "8.6"), ("0.1", "9.13")])
def test_buy_on_a_street_with_a_stall_still_walks_to_the_indoor_mart_that_sells_it(nav, street, mart):
    b = _Buyer(nav, _state(street), steps={mart: 8, street: 0})
    r = b.reach(POTION)
    assert [t for t, _ in b.travels] == [mart], r


def test_buy_with_the_town_on_a_street_with_a_stall_does_walk_to_the_indoor_mart(nav):
    b = _Buyer(nav, _state("0.0"), steps={"8.6": 8, "0.0": 0})
    b.reach(POTION, town="Petalburg City")
    assert [t for t, _ in b.travels] == ["8.6"]


# -- sell -------------------------------------------------------------------------------------------------------------
@needs_rom
def test_sell_on_a_street_with_a_stall_walks_to_a_stall_clerk(nav):
    b = _on_street(nav, "0.1")
    assert b.reach(None)["reason"] == "encounter_at_risk" and b.travels == []
    assert b.walks[0][0] in {(11, 46), (5, 46), (11, 50)}


def test_sell_elsewhere_with_nothing_shut_travels_to_a_mart_building(nav):
    b = _Buyer(nav, _state("2.0", flags=_flags(*BADGES, 272)))
    assert b._shut(b.s) == {}
    b.reach(None)
    assert [t for t, _ in b.travels] == ["mart"]
