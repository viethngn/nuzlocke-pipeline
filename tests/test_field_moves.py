import struct
from collections import Counter
from types import SimpleNamespace

from pipeline.exec.travel import GateView
from pipeline.rom.field_moves import BASE_BASIS, field_move_badges, field_move_rule, field_moves, find_field_moves
from pipeline.world import graph as G
from pipeline.world.rom_image import ROM_BASE, RomImage

GEN3 = {"Cut": 1, "Flash": 2, "Rock Smash": 3, "Strength": 4, "Surf": 5, "Fly": 6, "Dive": 7, "Waterfall": 8}
SURF = {"from": "0.0:0", "to": "0.0:1", "kind": "gate", "gate": "surf", "at": [0, 0], "map": "0.0"}


def _obstacle_rom(check: bytes) -> RomImage:
    # checkflag 2153; <check>; setfieldeffectargument 0, VAR_RESULT; end
    script = b"\x2b" + struct.pack("<H", 2153) + check + b"\x9d\x00" + struct.pack("<H", 0x800D) + b"\x02"
    return RomImage.from_bytes(bytes(0x100) + script + bytes(0x100))


def _obstacles(monkeypatch, check: bytes):
    monkeypatch.setattr(G, "_hm_and_move_names", lambda rom, p: ({687: "Rock Smash"}, {249: "Rock Smash"}.get))
    profile = SimpleNamespace(rom_tables={}, mechanics={"badge_flags": [2149 + i for i in range(8)]})
    return G.obstacle_script_map(_obstacle_rom(check), profile, Counter({ROM_BASE + 0x100: 3}))


def test_an_obstacle_script_gives_its_move_the_badge_its_own_flag_stands_for(monkeypatch):
    found, ev = _obstacles(monkeypatch, b"\x47" + struct.pack("<HH", 687, 1))      # checkitem HM06, 1
    assert found == {ROM_BASE + 0x100: "rock_smash"}
    (s,) = ev["scripts"]
    assert (s["move"], s["badge_flag"], s["badge"], s["check"], s["hm_item"]) == ("Rock Smash", "0x869", 5, "checkitem", 687)
    fm = find_field_moves(ev["scripts"])
    assert fm["badges"]["Rock Smash"] == 5 and fm["rule"] == "hm_in_bag"
    assert fm["evidence"]["Surf"] == BASE_BASIS and "0x869" in fm["evidence"]["Rock Smash"]


def test_a_script_that_checks_the_party_gives_the_party_rule(monkeypatch):
    _found, ev = _obstacles(monkeypatch, b"\x7c" + struct.pack("<H", 249))          # checkpartymove ROCK_SMASH
    assert ev["scripts"][0]["check"] == "checkpartymove" and "hm_item" not in ev["scripts"][0]
    assert find_field_moves(ev["scripts"])["rule"] == "party_knows"


def test_no_single_rule_and_disagreeing_scripts_take_the_latest_badge():
    a = {"script": "0x1", "move": "Cut", "badge": 2, "badge_flag": "0x868", "check": "checkitem"}
    b = {"script": "0x2", "move": "Cut", "badge": 3, "badge_flag": "0x869", "check": "checkpartymove"}
    fm = find_field_moves([a, b])
    assert fm["rule"] is None and fm["badges"]["Cut"] == 3 and "disagree" in fm["evidence"]["Cut"]   # never the earlier
    assert find_field_moves([])["rule"] is None and find_field_moves([])["badges"] == GEN3


def test_a_profile_without_field_moves_reads_the_base_reference_and_says_so():
    old = SimpleNamespace(mechanics={})
    assert field_move_badges(old) == GEN3 and field_moves(old)["basis"] == BASE_BASIS
    assert field_move_rule(old) == "party_knows" and field_move_badges(None) == GEN3
    mine = SimpleNamespace(mechanics={"field_moves": {"rule": "hm_in_bag", "badges": {**GEN3, "Surf": 3}, "evidence": {}}})
    assert field_move_badges(mine)["Surf"] == 3 and field_move_rule(mine) == "hm_in_bag"


def test_a_surf_gate_follows_the_rule_the_rom_uses():
    def gv(rule, bag, knows, badges=GEN3):
        return GateView(badges={5}, hm={"Surf": bag}, rule=rule, party_knows={"Surf": knows}, hm_badges=badges)
    # hm_in_bag (the game checks badge + bag only): no member that knows or can learn Surf is needed
    assert gv("hm_in_bag", True, False).check(SURF) == (True, None)
    assert gv("hm_in_bag", False, True).check(SURF) == (False, "Surf needs its HM in the bag (not there)")
    # party_knows: the bag is not checked, a member must know it
    assert gv("party_knows", False, True).check(SURF) == (True, None)
    assert gv("party_knows", True, False).check(SURF) == (False, "Surf needs a party member that knows it (none does)")
    assert not gv("party_knows", True, None).check(SURF)[0]                          # party unread: not guessed
    # no single rule read: both
    assert not gv(None, True, False).check(SURF)[0] and gv(None, True, True).check(SURF) == (True, None)
    # the badge is the profile's
    assert gv("hm_in_bag", True, True, {**GEN3, "Surf": 6}).check(SURF) == (False, "Surf needs badge 6 (you have 1)")


def test_field_move_table_and_the_unlocks_say_the_same_why(monkeypatch):
    from pipeline.rom.field_moves import field_move_table, find_field_move_unlocks
    from tests.test_menus import FIELD_MOVE_IDS, LOOK_ALIKE, fake_tables, field_move_info, info_rom
    t, one = fake_tables(monkeypatch), field_move_info()
    zero = "0 gFieldMoveInfo candidate(s) holding " + ", ".join(field_move_badges(None)) + " once each"
    cases = [((one,), 0x3000, FIELD_MOVE_IDS, "gFieldMoveInfo at 0x08003000, 14 entries"),
             ((LOOK_ALIKE + one,), 0x3000, [1, *FIELD_MOVE_IDS], "gFieldMoveInfo at 0x08003000, 15 entries"),
             ((one, one), None, [], zero.replace("0 ", "2 ", 1)), ((one[12:],), None, [], zero)]
    for blobs, at, ids, why in cases:
        rom = info_rom(*blobs)
        o, run, said = field_move_table(rom, t)
        assert (o, [m for _, m in run], said) == (at, ids, why)
        assert find_field_move_unlocks(rom, t, []) == ({}, why)      # the functions are empty: no badge is claimed
    assert run == () and find_field_move_unlocks(info_rom(one), fake_tables(monkeypatch, layout=False), []) == (
        {}, "the layout has no field_move_info")
