from collections import Counter

import pytest

from pipeline.exec.travel import Nav
from pipeline.rom.extract.places import heal_evidence, pick_nurse_call
from pipeline.rom.extract.script import Cmd
from test_travel import AREAS, GRAPH, NAMES, Sim


def cmd(name, *args):
    return Cmd(0, 0, name, list(args), 1)


HEAL = [cmd("lock"), cmd("dofieldeffect", 25), cmd("waitfieldeffect", 25), cmd("special", 0),
        cmd("incrementgamestat", 15), cmd("end")]


def test_heal_evidence_needs_the_whole_sequence():
    assert heal_evidence(HEAL) == {"field_effect": 25, "special": 0, "gamestat": 15}
    assert heal_evidence([c for c in HEAL if c.name != "incrementgamestat"]) is None
    assert heal_evidence([c for c in HEAL if c.name != "waitfieldeffect"]) is None
    assert heal_evidence([cmd("dofieldeffect", 25), cmd("waitfieldeffect", 26), cmd("special", 0),
                          cmd("incrementgamestat", 1)]) is None


def test_pick_nurse_call_takes_the_most_shared_call_with_the_heal_sequence():
    calls = {1: [0x10], 2: [0x10], 3: [0x10], 4: [0x10], 5: [0x10, 0x20], 6: [0x20] * 2, 7: [0x30]}
    counts = Counter({1: 1, 2: 1, 3: 1, 4: 1, 5: 1, 6: 40, 7: 1})
    walks = {0x10: HEAL, 0x20: [cmd("message", 1), cmd("end")], 0x30: HEAL}
    t, ev, n = pick_nurse_call(calls, counts, lambda a: walks[a])
    # 0x20 is the most shared target but has no heal sequence; 0x10 has five objects
    assert t == 0x10 and n == 5 and ev["special"] == 0


def test_pick_nurse_call_needs_enough_nurses():
    assert pick_nurse_call({1: [0x10]}, Counter({1: 2}), lambda a: HEAL) is None


def test_a_map_with_a_bad_header_pointer_is_skipped_not_fatal():
    from types import SimpleNamespace as NS

    from pipeline.rom.extract.places import find_places
    from pipeline.world.rom_image import RomImage

    rom = RomImage.from_bytes(bytes(0x100))
    maps = [NS(group=0, num=0, header_addr=0x09F00000, mapsec_name="Nowhere")]
    events = [{"type": "shop", "source": "object", "map": "0.0", "object_id": 1, "x": 1, "y": 1}]
    res = find_places(rom, NS(rom_tables={}), maps, events)
    assert res["places"] == [] and res["info"]["maps skipped (unreadable header)"][0].startswith("0.0:")


PLACES = [{"kind": "pokemon_center", "map": "0.1", "town": "Oldale Town", "object": {"x": 3, "y": 2, "local_id": 1}},
          {"kind": "pokemon_center", "map": "0.4", "town": "Cave", "object": {"x": 1, "y": 1, "local_id": 1}},
          {"kind": "mart", "map": "0.4", "town": "Cave", "object": {"x": 2, "y": 1, "local_id": 2}},
          {"kind": "mart", "map": "9.9", "town": "Nowhere", "object": {"x": 2, "y": 1, "local_id": 2}}]


def nav_with_places():
    return Nav(GRAPH, map_names=NAMES, areas=AREAS, places=PLACES)


@pytest.mark.parametrize("target,maps", [
    ("pokemon_center", {"0.1", "0.4"}), ("Pokémon Center", {"0.1", "0.4"}),
    ("Oldale Town Pokémon Center", {"0.1"}), ("oldale town pokemon center", {"0.1"}),
    ("mart", {"0.4"}), ("Poké Mart", {"0.4"}), ("Cave Mart", {"0.4"})])
def test_place_targets(target, maps):
    r = nav_with_places().resolve(target)
    assert r["maps"] == maps and r["tile"] is None


def test_a_street_stall_is_no_mart_to_travel_to():
    stall = {"kind": "mart", "map": "0.0", "town": "Oldale Town", "object": {"x": 5, "y": 5, "local_id": 3},
             "outdoor": True}
    nav = Nav(GRAPH, map_names=NAMES, areas=AREAS, places=PLACES + [stall])
    assert nav.resolve("mart")["maps"] == {"0.4"}
    assert nav._resolve_place("oldale town mart")["towns"] == ["Cave", "Nowhere"]


def test_unknown_town_lists_the_towns():
    r = nav_with_places().resolve("Dewford Town Pokémon Center")
    assert "error" in r and r["towns"] == ["Cave", "Oldale Town"]


def test_no_places_says_so():
    r = Nav(GRAPH, map_names=NAMES, areas=AREAS).resolve("pokemon_center")
    assert "error" in r and "places.json" in r["error"]


def test_town_name_means_its_outdoor_map_and_its_center_the_center():
    assert nav_with_places().resolve("Oldale Town")["maps"] == {"0.0"}
    assert nav_with_places().resolve("Oldale Town Pokemon Center")["maps"] == {"0.1"}


def test_travel_plans_to_the_nearest_center():
    sim = Sim()
    sim._travel_nav = nav_with_places()
    nav = sim._nav()
    goals = {n for m in nav.resolve("pokemon_center")["maps"] for n in nav.by_map[m]}
    p = nav.plan(sim._locate(sim.s, sim.world), goals, sim._gate_view(sim.s))
    assert p["edges"][0]["kind"] == "warp" and p["edges"][0]["to"] == "0.1:0"


from pathlib import Path  # noqa: E402

ROM = next(iter((Path(__file__).resolve().parent.parent / "roms").glob("seaglass-*/rom/*.gba")), None)


@pytest.mark.skipif(ROM is None, reason="Seaglass ROM not present")
def test_seaglass_places_from_the_rom():
    import json

    from pipeline.rom.extract.maps import list_maps
    from pipeline.rom.extract.places import find_places
    from pipeline.rom.profile import load_profile
    from pipeline.world.rom_image import RomImage

    rid = ROM.parent.parent.name
    prof, rom = load_profile(rid), RomImage(ROM)
    ev = json.loads((ROM.parent.parent / "extracted" / "script_events.json").read_text())
    res = find_places(rom, prof, list_maps(rom, prof), ev)
    centers = [p for p in res["places"] if p["kind"] == "pokemon_center"]
    assert len(centers) >= 15 and all(p["object"]["local_id"] for p in centers)
    assert any(p["town"] == "Rustboro City" for p in centers)
    assert any(p["kind"] == "mart" and p["town"] == "Rustboro City" for p in res["places"])


def test_find_pc_tiles_takes_the_pc_behaviour_tiles():
    from types import SimpleNamespace as NS

    from pipeline.rom.extract.places import find_pc_tiles

    md = NS(width=3, behavior=lambda mt: 0x83 if mt == 7 else 0)
    # collision/elevation bits above the metatile id must not matter
    assert find_pc_tiles(md, [1, 2, 3, 4, 7 | (1 << 10), 6, 7, 0, 0]) == [(1, 1), (0, 2)]


def _sign_rom(script: bytes, text: str, lead: bytes = b"") -> tuple:
    from pipeline.rom.charmap import encode_text
    from pipeline.world.rom_image import ROM_BASE, RomImage

    data = bytearray(0x200)
    data[0x10:0x10 + len(script)] = script
    t = lead + encode_text(text)
    data[0x100:0x100 + len(t)] = t
    return RomImage.from_bytes(bytes(data)), ROM_BASE + 0x10


def test_sign_text_is_the_first_message_first_line():
    """Task 24: msgbox (loadword 0 + callstd), past a flag branch; the first line, trimmed."""
    from pipeline.rom.charmap import encode_text
    from pipeline.rom.extract.places import sign_text
    from pipeline.rom.extract.script import load_cmds
    from pipeline.world.rom_image import ROM_BASE, RomImage

    ptr = (ROM_BASE + 0x100).to_bytes(4, "little")
    branch = bytes([0x2B, 0x64, 0x08, 0x06, 0x01]) + (ROM_BASE + 0x1F0).to_bytes(4, "little")   # checkflag; goto_if
    rom, at = _sign_rom(bytes([0x69]) + branch + bytes([0x0F, 0x00]) + ptr + bytes([0x09, 0x03, 0x02]),
                        "  DEVON CORP. \nRUSTBORO")
    assert sign_text(rom, at, load_cmds()) == "DEVON CORP."
    rom, at = _sign_rom(bytes([0x67]) + ptr + bytes([0x02]), "STERN'S SHIPYARD")      # message <ptr>
    assert sign_text(rom, at, load_cmds()) == "STERN'S SHIPYARD"
    rom, at = _sign_rom(bytes([0x67]) + ptr + bytes([0x02]), " HOUSE", lead=bytes([0xFD, 0x01]))   # {PLAYER} HOUSE
    assert sign_text(rom, at, load_cmds()) == "Player HOUSE"
    gender = bytes([0x2B, 0x64, 0x08, 0x06, 0x01]) + (ROM_BASE + 0x40).to_bytes(4, "little")
    other = bytes([0x67]) + (ROM_BASE + 0x180).to_bytes(4, "little") + bytes([0x02])
    for second, want in (("MAY'S HOUSE", None), ("DEVON CORP.\nannex", "DEVON CORP.")):
        rom, at = _sign_rom(gender + bytes([0x67]) + ptr + bytes([0x02]), "DEVON CORP.\nmain")
        data = bytearray(rom.bytes_at(ROM_BASE, 0x200))
        data[0x40:0x40 + len(other)] = other
        t = encode_text(second)
        data[0x180:0x180 + len(t)] = t
        rom = RomImage.from_bytes(bytes(data))
        assert sign_text(rom, at, load_cmds()) == want, second      # branches that start differently name nothing
    rom, at = _sign_rom(bytes([0x02]), "X")                                           # no text at all
    assert sign_text(rom, at, load_cmds()) is None


# -- a mart place's `when`: the clerk's shop variants merged (find_places over faked maps) ------------------------------
def _marts(monkeypatch, shops):
    """find_places over interior maps 0.1..0.3 with no objects; ``shops``: shop events as (map, object_id, when|None)."""
    from types import SimpleNamespace as NS

    from pipeline.rom.extract import places as P

    maps = [NS(group=0, num=n, header_addr=0, mapsec_name=f"Map{n}") for n in (1, 2, 3)]
    monkeypatch.setattr("pipeline.world.mapdata.decode_map_header", lambda rom, raw, fmt=None: NS(objects=[], connections=[]))
    monkeypatch.setattr("pipeline.world.graph.event_scripts", lambda *a: [])
    rom = NS(bytes_at=lambda *a: b"")
    events = [{"type": "shop", "source": "object", "map": m, "object_id": o, "x": 1, "y": 1,
               **({"when": w} if w is not None else {})} for m, o, w in shops]
    res = P.find_places(rom, NS(rom_tables={}), maps, events)
    return {(p["map"], p["object"]["local_id"]): p for p in res["places"] if p["kind"] == "mart"}


A, B_ = [[{"flag": 272, "set": True}]], [[{"flag": 273, "set": True}]]


def test_a_mart_whose_every_shop_variant_is_gated_carries_the_merged_paths(monkeypatch):
    m = _marts(monkeypatch, [("0.1", 1, A), ("0.1", 1, B_), ("0.1", 1, A), ("0.2", 1, A)])
    assert m[("0.1", 1)]["when"] == A + B_                           # both variants' paths, none twice
    assert m[("0.2", 1)]["when"] == A


def test_a_mart_with_one_free_shop_variant_has_no_when(monkeypatch):
    for order in ([A, None], [None, A]):                             # a free variant before or after a gated one
        m = _marts(monkeypatch, [("0.1", 1, w) for w in order] + [("0.3", 2, None)])
        assert "when" not in m[("0.1", 1)] and "when" not in m[("0.3", 2)]


def test_each_clerk_of_a_map_gets_its_own_when(monkeypatch):
    m = _marts(monkeypatch, [("0.1", 1, A), ("0.1", 2, None)])
    assert m[("0.1", 1)]["when"] == A and "when" not in m[("0.1", 2)]


def test_seaglass_rustboro_z_crystal_clerk_is_gated_by_flag_272():
    import json
    from pathlib import Path

    f = Path(__file__).resolve().parent.parent / "roms" / "seaglass-3.0-b9f4d332" / "extracted" / "places.json"
    if not f.exists():
        pytest.skip("seaglass places.json not extracted")
    marts = [p for p in json.loads(f.read_text())["places"] if p["kind"] == "mart" and p["map"] == "11.1"]
    assert [p["when"] for p in marts] == [[[{"flag": 272, "set": True}]]]
