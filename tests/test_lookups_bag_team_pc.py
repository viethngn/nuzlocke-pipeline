"""bag / team / pc lookups, item_info in_bag and the state.json blocks (extracted json of Seaglass; no ROM needed)."""
import json
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace as NS

import pytest

from pipeline.nuzlocke import lookups as L
from pipeline.nuzlocke.ledger import UNUSABLE_GIFT, RunLedger
from pipeline.nuzlocke.rules import Rules
from pipeline.run.state import snapshot_from
from pipeline.state.pokemon import Mon

EXT = Path(__file__).resolve().parent.parent / "roms" / "seaglass-3.0-b9f4d332" / "extracted"
pytestmark = pytest.mark.skipif(not (EXT / "items.json").exists(), reason="extracted json not present")


@pytest.fixture(scope="module")
def ex():
    return L.Extracted(EXT)


def iid(ex, name):
    return next(i for i, v in ex.items.items() if v["name"] == name)


def sid(ex, name):
    return next(i for i, v in ex.species.items() if v["name"] == name)


def contents(ex):
    row = lambda n, q: {"id": iid(ex, n), "name": n, "qty": q}  # noqa: E731
    return {"Items": [row("Potion", 5), row("Antidote", 1)], "Poké Balls": [row("Poké Ball", 10)],
            "TM/HM": [row("Hm03", 1)], "Berries": "not_discovered", "Key Items": []}


def mon(ex, species="Mudkip", personality=100, level=12, slot=0, held=0, status=0, exp=1000, moves=(33,)):
    return Mon(personality=personality, ot_id=1, nickname="Squirt", species=sid(ex, species), held_item=held,
               exp=exp, moves=list(moves), pp=[25] * len(moves), evs=dict(hp=0, atk=0, spe=0, spa=0, spd=0, **{"def": 0}),
               ivs=dict(hp=31, atk=31, **{"def": 31}, spe=31, spa=31, spd=31), ability_slot=slot, is_egg=False,
               level=level, hp=30, max_hp=40, stats=dict(atk=20, spe=15, spa=18, spd=17, **{"def": 19}),
               status=status, shiny=False, nature=3)


class Tables:
    def move(self, i):
        return NS(id=i, name="Tackle", type=1, category=0, power=40, accuracy=100, pp=35)


def test_bag_groups_pockets_with_effects(ex):
    out = L.bag(ex, None, NS(badges=[1, 2, 3]), None, contents=contents(ex),
                flags={"TM/HM": True, "Items": False})
    items = {r["name"]: r for r in out["pockets"]["Items"]["items"]}
    assert items["Potion"]["effect"] == "heals 20 HP" and items["Potion"]["qty"] == 5
    assert items["Antidote"]["effect"] == "cures poison"
    hm = out["pockets"]["TM/HM"]["items"][0]["effect"]
    assert hm.startswith("teaches Surf") and "badge 5" in hm and "not owned" in hm
    assert out["pockets"]["TM/HM"]["unverified"] is True and out["pockets"]["Items"]["unverified"] is False
    assert out["not_discovered"] == ["Berries"] and "Berries" not in out["pockets"]
    assert out["pockets"]["Key Items"]["items"] == []


def test_hm_badge_owned_and_omitted_without_badge_info(ex):
    owned = L.bag(ex, None, NS(badges=[5]), None, contents=contents(ex))["pockets"]["TM/HM"]["items"][0]["effect"]
    assert "owned" in owned and "not owned" not in owned
    none = L.bag(ex, None, None, None, contents=contents(ex))["pockets"]["TM/HM"]["items"][0]["effect"]
    assert none == "teaches Surf"


def test_bag_single_pocket_and_unknown(ex):
    out = L.bag(ex, contents=contents(ex), pocket="poke balls")
    assert list(out["pockets"]) == ["Poké Balls"]
    assert "error" in L.bag(ex, contents=contents(ex), pocket="Nope")


def test_effect_line_fallbacks(ex):
    assert L.effect_line({"effect": {"stat_stage": {"atk": 2}}}) == "+2 Attack in battle"
    assert L.effect_line({"effect": {}, "hold_effect_name": "LEFTOVERS"}) == "held: LEFTOVERS"
    assert L.effect_line({"effect": {}, "hold_effect_name": "NONE", "description": "A tool used for\ncatching."}) \
        == "A tool used for catching."
    assert L.effect_line(ex.items[iid(ex, "Revive")]).startswith("revives")


def test_no_emulator(ex):
    assert L.bag(ex) == {"error": "no emulator"}
    assert L.team(ex) == {"error": "no emulator"}
    assert L.pc(ex) == {"error": "no emulator"}


def test_team_names_everything_and_marks_dead(ex):
    m1, m2 = mon(ex, personality=1, held=iid(ex, "Leftovers") if "Leftovers" in {v["name"] for v in ex.items.values()} else 0), \
        mon(ex, "Poochyena", personality=2, level=30, status=0x40, slot=1)
    led = RunLedger(families=ex.families(None))
    led.dead[2] = "ev9"
    led.party_mons[2] = {"species": m2.species, "family": None, "nickname": "Squirt", "level": 5,
                         "via": "catch", "area_key": "route-102"}
    st = NS(party=[m1, m2], badges=[], map_group=0, map_num=0)
    out = L.team(ex, led, st, Rules(), tables=Tables())
    a, b = out["party"]
    assert (a["slot"], b["slot"]) == (0, 1) and a["species"] == "Mudkip" and a["nature"] == "Adamant"
    assert a["ability"] in ex.species[m1.species]["abilities"] and a["status"] is None
    assert a["moves"][0] == {"id": 33, "pp": 25, "name": "Tackle", "type": "Normal", "category": "Physical",
                             "power": 40, "accuracy": 100, "max_pp": 35}
    assert a["exp_to_next"] > 0 and a["standing"]["dead"] is False
    assert b["status"] == "paralysis" and b["standing"]["dead"] is True
    assert b["standing"]["obtained"]["via"] == "catch" and b["standing"]["obtained"]["area"]
    assert b["standing"]["over_cap"] is True and out["level_cap"] == b["standing"]["level_cap"]
    assert b["ability"] == ex.species[m2.species]["abilities"][1]
    assert "run_over" not in out
    led.run_over = True                         # a lost run: team still answers, and says the run is over
    assert "run has ended" in L.team(ex, led, st, Rules(), tables=Tables())["run_over"]


def test_team_and_get_state_say_to_box_an_unusable_gift_while_it_is_in_the_party(ex, monkeypatch):
    from pipeline import mcp_server
    gift = mon(ex, personality=2)
    led = RunLedger(families=ex.families(None))
    led.unusable.add(2)
    line = UNUSABLE_GIFT.format("Squirt")
    in_party = NS(party=[mon(ex, personality=1), gift], badges=[1], map_group=0, map_num=0)
    assert L.team(ex, led, in_party, Rules(), tables=Tables())["warnings"] == [line]
    monkeypatch.setattr(mcp_server, "_recorder", lambda: NS(engine=NS(ledger=led, species=ex.species, rules=Rules())))
    assert mcp_server._run_over({}, in_party)["warnings"] == [line]
    deposited = NS(party=[mon(ex, personality=1)], badges=[1], map_group=0, map_num=0)
    assert "warnings" not in L.team(ex, led, deposited, Rules(), tables=Tables())
    assert "warnings" not in mcp_server._run_over({}, deposited)


def test_team_shows_an_eggs_steps_to_hatch(ex):
    egg = mon(ex, level=1)
    egg.is_egg, egg.friendship = True, 19
    v = L.team(ex, None, NS(party=[egg], badges=[1], map_group=0, map_num=0), Rules(), tables=Tables())["party"][0]
    assert v["egg"] is True and v["hatch"] == "egg, about 5100 steps to hatch" and "over_cap" not in v.get("standing", {})


def test_team_held_item_effect(ex):
    m = mon(ex, held=iid(ex, "Potion"))
    out = L.team(ex, None, NS(party=[m]), None)
    assert out["party"][0]["held_item"] == {"id": iid(ex, "Potion"), "name": "Potion", "effect": "heals 20 HP"}
    assert "dead" not in out["party"][0].get("standing", {})


def storage(ex, n=14):
    boxes = [{"index": i, "name": f"BOX{i + 1}", "mons": []} for i in range(n)]
    boxes[0]["mons"].append({"slot": 3, "mon": mon(ex, personality=7, level=9, status=0)})
    boxes[n - 1]["mons"].append({"slot": 0, "mon": mon(ex, "Poochyena", personality=8)})
    return {"current_box": 0, "boxes": boxes}


def test_pc_marks_graveyard_last_by_default(ex):
    led = RunLedger()
    led.dead[8] = "ev1"
    out = L.pc(ex, led, None, Rules(), storage=storage(ex), tables=Tables())
    assert out["graveyard_box"] == {"box": 13, "name": "BOX14"} and out["current_box"] == 0
    assert out["counts"] == {"total": 2, "boxes": 14}
    grave = [b for b in out["boxes"] if b["graveyard"]]
    assert [g["box"] for g in grave] == [13] and grave[0]["mons"][0]["standing"]["dead"] is True
    boxed = out["boxes"][0]["mons"][0]       # the box keeps its HP (expansion); this ROM heals it on withdrawal
    assert (boxed["hp"], boxed["max_hp"], boxed["status"], boxed["slot"]) == (40, 40, None, 3)
    assert (boxed["stored_hp"], boxed["stored_status"]) == (30, None)


def test_pc_does_not_show_a_boxed_mon_at_zero_hp_as_not_dead(ex):
    st_ = storage(ex)
    st_["boxes"][0]["mons"][0]["mon"] = replace(st_["boxes"][0]["mons"][0]["mon"], hp=0)
    row = L.pc(ex, RunLedger(), None, Rules(), storage=st_, tables=Tables())["boxes"][0]["mons"][0]
    assert row["hp"] == 0 and row["standing"]["dead"] is not False


def test_pc_graveyard_from_rules_and_box_detail(ex):
    rules = Rules.from_dict({"pc": {"graveyard_box": "box3"}})
    out = L.pc(ex, None, None, rules, box=0, storage=storage(ex))
    assert out["graveyard_box"]["box"] == 2 and len(out["boxes"]) == 1
    assert "exp_to_next" in out["boxes"][0]["mons"][0]
    assert L.pc(ex, None, None, Rules.from_dict({"pc": {"graveyard_box": 2}}), storage=storage(ex))["graveyard_box"]["box"] == 1   # rules.yaml counts from 1
    assert L.pc(ex, None, None, rules, box="BOX14", storage=storage(ex))["boxes"][0]["box"] == 13
    assert "error" in L.pc(ex, None, None, rules, box=14, storage=storage(ex))     # the old count-from-1 last box
    assert "error" in L.pc(ex, None, None, rules, box=99, storage=storage(ex))
    assert "error" in L.pc(ex, None, None, rules, storage={"current_box": "not_discovered", "boxes": "not_discovered"})


def test_pc_box_goes_through_the_server_as_a_number_or_text(ex, monkeypatch):
    import asyncio

    from pipeline import mcp_server
    monkeypatch.setattr(mcp_server, "_lookup", lambda name, live=None, box=None: L.pc(
        ex, None, None, Rules(), box=box, storage=storage(ex)))
    for box, want in ((0, 0), ("0", 0), ("BOX14", 13), (14, None), ("14", None), ("-1", None), ("1.5", None),
                      ("\u00b2", None), ("\uff11", None)):
        out = json.loads(asyncio.run(mcp_server.mcp.call_tool("pc", {"box": box})).content[0].text)
        assert [b["box"] for b in out["boxes"]] == [want] if want is not None else "error" in out, (box, out)


def test_rules_template_has_graveyard():
    assert Rules.from_dict({}).graveyard_box == "last"


def test_item_info_and_find_item_in_bag(ex):
    counts = L.bag_counts(contents(ex))
    assert L.item_info(ex, name="Potion", bag=counts)["in_bag"] == 5
    assert L.item_info(ex, name="Revive", bag=counts)["in_bag"] == 0
    assert L.find_item(ex, name="Potion", bag=counts)["in_bag"] == 5
    assert "in_bag" not in L.item_info(ex, name="Potion")
    assert L.bag_counts({"Items": "not_discovered"}) is None


def test_state_blocks():
    c = contents(NS(items=L.Extracted(EXT).items) if False else L.Extracted(EXT))
    assert L.bag_block(c) == {"Items": [["Potion", 5], ["Antidote", 1]], "Poké Balls": [["Poké Ball", 10]],
                              "TM/HM": [["Hm03", 1]], "Key Items": []}
    ex = L.Extracted(EXT)
    led = RunLedger()
    led.dead[1] = "e"
    team = L.team_block(ex, NS(party=[mon(ex, personality=1)]), led)
    assert team == [{"nickname": "Squirt", "species": "Mudkip", "level": 12, "hp": 30, "max_hp": 40,
                     "status": None, "dead": True, "unusable": False}]
    pcb = L.pc_block(storage(ex), Rules())
    assert pcb["current_box"] == 1 and pcb["graveyard"]["name"] == "BOX14" and pcb["counts"]["BOX1"] == 1
    snap = snapshot_from(NS(frame=1, mode="overworld", map_group=0, map_num=0, x=0, y=0, party=[]), None, None,
                         {}, None, None, extra={"bag": {"Items": []}, "team": [], "pc": None})
    assert snap["bag"] == {"Items": []} and snap["team"] == [] and "pc" not in snap


def test_recorder_state_json_blocks_keep_previous(ex, tmp_path):
    from pipeline.run.recorder import Recorder

    class Client:
        fail = False

        def read_many(self, r):
            raise RuntimeError("boom")

    rec = Recorder.__new__(Recorder)
    rec._lookup_ex = None
    rec.client, rec.profile, rec.engine = Client(), NS(symbols={}, layouts={}), None
    rec.run = NS(rom_id="seaglass-3.0-b9f4d332", dir=tmp_path)
    rec._blocks = {"bag": {"Items": [["Potion", 1]]}}
    out = rec._lookup_blocks(NS(party=[mon(ex)]))
    assert out["bag"] == {"Items": [["Potion", 1]]}          # read failed: previous value kept
    assert out["team"][0]["species"] == "Mudkip"              # team needs no extra read


def test_pp_bonuses_decoded_and_max_pp(ex):
    import struct
    from pipeline.state import pokemon as P

    key = 0
    sub = {c: bytearray(12) for c in "GAEM"}
    sub["G"][0:2] = struct.pack("<H", 258)
    sub["G"][8] = 0b00_00_11_01            # moves: 1, 3, 0, 0
    sub["A"][0:2] = struct.pack("<H", 33)
    order = P.SUBSTRUCT_ORDER[0]           # personality 0
    data = b"".join(bytes(sub[c]) for c in order)
    raw = bytearray(100)
    struct.pack_into("<II", raw, 0, 0, 0)
    raw[32:80] = data
    struct.pack_into("<H", raw, 28, sum(struct.unpack("<24H", data)) & 0xFFFF)
    m = P.decode_party_mon(bytes(raw), "vanilla")
    assert m.pp_bonuses == [1, 3, 0, 0]
    m2 = mon(ex)
    m2.pp_bonuses = [3, 0, 0, 0]
    out = L.team(ex, None, NS(party=[m2]), None, tables=Tables())
    assert out["party"][0]["moves"][0]["max_pp"] == 35 * 8 // 5      # 56


def test_status_name_shares_the_battle_decoder_and_knows_frostbite():
    from pipeline.nuzlocke.lookups import status_name
    assert status_name(1 << 12) == "frostbite"
    assert [status_name(s) for s in (0, 3, 1 << 3, 1 << 4, 1 << 5, 1 << 6, (1 << 7) | (1 << 3) | (2 << 8))] == \
        [None, "sleep", "poison", "burn", "freeze", "paralysis", "bad poison"]


@pytest.mark.parametrize("fmt", ["partner", "double", "single"])
def test_the_partners_rows_carry_no_standing_and_ours_do(ex, fmt):
    """team and state.json's team in a battle: slots 3-5 are the partner's beside a partner only."""
    from types import SimpleNamespace
    party = [mon(ex, personality=p, level=60) for p in range(1, 7)]
    led = RunLedger(families=ex.families(None))
    for m in party if fmt != "partner" else party[:3]:
        led.apply({"id": f"g{m.personality}", "type": "gift", "data": {"personality": m.personality, "species": m.species}})
    led.dead[2] = led.dead[4] = "e1"
    st = SimpleNamespace(party=party, badges=[], map_group=0, map_num=0, battle_format=fmt, party_order="team")
    rows, block = L.team(ex, led, st, Rules(), tables=Tables())["party"], L.team_block(ex, st, led)
    n = 3 if fmt == "partner" else 6
    for r, b in zip(rows[:n], block[:n]):
        assert "partner" not in r and "partner" not in b and r["standing"]["over_cap"] is True and "unusable" in b
    assert [r["standing"]["dead"] for r in rows[:n]] == [b["dead"] for b in block[:n]] == [False, True, False, True, False, False][:n]
    for r, b in zip(rows[n:], block[n:]):
        assert r["partner"] is b["partner"] is True and "standing" not in r and not {"dead", "unusable"} & set(b)
        assert r["level"] == b["level"] == 60


def test_team_says_when_its_list_is_in_the_menus_order(ex):
    from pipeline.state.reader import MENU_ORDER, PARTY_GAP
    st = NS(party=[mon(ex)], badges=[1], map_group=0, map_num=0, party_order="menu")
    assert L.team(ex, None, st, Rules(), tables=Tables())["party_note"] == MENU_ORDER
    st.party_gap = True
    assert L.team(ex, None, st, Rules(), tables=Tables())["party_note"] == PARTY_GAP      # an incomplete list comes first
    st.party_gap, st.party_order = False, "team"
    assert "party_note" not in L.team(ex, None, st, Rules(), tables=Tables())


# -- two items with one name (H&S has two Sitrus Berries) ---------------------------------------------------------
def _twins():
    ex = L.Extracted(EXT)
    for i in (900, 901):
        ex.items[i] = {"id": i, "name": "Twin Berry", "pocket": "Berries", "price": 20}
    return ex


@pytest.mark.parametrize("have, iid", [
    ({900: 2}, 900), ({901: 2}, 901),                   # only one carried
    ({900: 1, 901: 3}, 901), ({900: 2, 901: 2}, 900),   # both: the larger stack, else the lower id
    ({}, None), (None, None),                           # neither, bag unread: no guess, the ids are listed
])
def test_a_name_two_items_share_means_the_one_in_the_bag(have, iid):
    ex = _twins()
    for look in (L.item_info, L.find_item):
        out = look(ex, name="Twin Berry", bag=have)
        if iid is None:
            assert "more than one item" in out["error"] and out["did_you_mean"] == ["Twin Berry (900)", "Twin Berry (901)"]
        else:
            assert (out["id"], out["in_bag"], out["same_name"]) == (iid, have[iid], [901 if iid == 900 else 900])


def test_an_id_asks_for_that_twin_and_a_single_name_has_no_namesake():
    ex = _twins()
    for look in (L.item_info, L.find_item):
        out = look(ex, name="901", bag={900: 4})
        assert (out["id"], out["in_bag"], out["same_name"]) == (901, 0, [900])
        out = look(ex, name="Potion", bag={iid(ex, "Potion"): 5})
        assert out["in_bag"] == 5 and "same_name" not in out


def test_bag_counts_and_pick_id_go_by_item_id():
    from pipeline.state.bag import pick_id
    rows = lambda *r: [{"id": i, "name": "Twin Berry", "qty": q} for i, q in r]  # noqa: E731
    assert L.bag_counts({"Berries": rows((900, 1), (901, 2)), "Items": rows((900, 4)), "Key Items": "not_discovered"}) \
        == {900: 5, 901: 2}
    assert L.bag_counts({"Items": []}) == {} and L.bag_counts(None) is None
    assert pick_id([901, 900], {}) == 900 and pick_id([900, 901], {901: 1}) == 901 and pick_id([], {}) is None
