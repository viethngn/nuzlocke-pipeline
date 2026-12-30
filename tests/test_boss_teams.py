"""A boss whose script picks one of several teams: every team is shown, and the cap is the one of the team that applies.

Written from the requirement (Heart & Soul's Chuck, Jasmine and Pryce have three first-fight teams each), not from the
code."""
import copy
import json
import re
import shutil
import struct
from collections import Counter
from types import SimpleNamespace as NS

import pytest

from pipeline import mcp_server
from pipeline.exec.travel import when_holds
from pipeline.names import norm_words
from pipeline.nuzlocke import lookups as L
from pipeline.nuzlocke.engine import RulesEngine
from pipeline.nuzlocke.ledger import RunLedger
from pipeline.nuzlocke.rules import Rules, load_rules
from pipeline.paths import rom_dir
from pipeline.rom.extract import story as S
from pipeline.rom.extract.output import Report
from pipeline.rom.extract.script import cmds_for, decode_at, tb_trainers
from pipeline.run.recap import recap
from pipeline.run.state import snapshot_from
from pipeline.ui import view
from pipeline.world.rom_image import ROM_BASE, RomImage
from tests.test_nuzlocke_engine import PARTY, Sink, _seaglass_catch, env, mon, st  # noqa: F401

HNS, SEAGLASS, EMERALD = "pokemon-hns-79ee6df0", "seaglass-3.0-b9f4d332", "emerald-us-f3ae0881"
ROMS = (HNS, SEAGLASS, EMERALD)
CHUCK, JASMINE, PRYCE = 555, 556, 557          # the flag each one's script sets beside its badge
BADGE = {5: CHUCK, 6: JASMINE, 7: PRYCE}
CHAMP = Rules(league_cap="champion")

pytestmark = pytest.mark.skipif(not all((rom_dir(r) / "extracted" / "bosses.json").exists() for r in ROMS),
                                reason="extracted json not present")


def _json(rom_id, name):
    return json.loads((rom_dir(rom_id) / "extracted" / f"{name}.json").read_text())


@pytest.fixture(scope="module")
def exs():
    return {r: L.Extracted(rom_dir(r) / "extracted") for r in ROMS}


@pytest.fixture(scope="module")
def hns(exs):
    return exs[HNS]


def flags(*on, size=600):
    b = bytearray(size)
    for f in on:
        b[f // 8] |= 1 << f % 8
    return bytes(b)


def state(owned, fl="as owned", party=(), mode="overworld", enemy=None):
    """A read state with these badges; its flags are those the beaten leaders' scripts set, unless given."""
    s = st(mode, party=party, enemy=enemy)
    s.badges, s.money = sorted(owned), 0
    s.flags = flags(*(BADGE[n] for n in owned if n in BADGE)) if fl == "as owned" else fl
    return s


def hns_engine(tmp_path, badges, **rules):
    run = tmp_path / "run"
    run.mkdir(exist_ok=True)
    (run / "run.json").write_text(json.dumps({"status": "active", "ended": None}))
    (run / "rules.yaml").write_text(json.dumps({"level_cap": {"league": "champion"}, **rules}))
    eng = RulesEngine(run, load_rules(run), rom_dir(HNS) / "extracted")
    for n in range(1, badges + 1):
        eng.ledger.apply({"id": f"b{n}", "type": "badge", "data": {"badge": n}})
    return eng


def teams_of(out) -> Counter:
    """Every team in an answer, whatever its place in it, as its sorted (species, level) pairs."""
    found = Counter()
    for t in [out, *(out.get("sheets") or []), *(out.get("other_teams") or []), *(out.get("matches") or [])]:
        if t.get("team"):
            found[tuple(sorted((p["species"], p["level"]) if isinstance(p, dict) else
                               (re.match(r"(.+?) Lv(\d+)", p)[1], int(re.match(r"(.+?) Lv(\d+)", p)[2]))
                               for p in t["team"]))] += 1
    return found


def want_teams(ex, name) -> Counter:
    return Counter(tuple(sorted((p["species_name"], p["level"]) for p in b["team"]))
                   for b in ex.bosses if norm_words(b["name"]) == norm_words(name))


# -- 1: the committed data and the ROM's own script bytes ---------------------------------------------------------------
LEADERS = {     # script, {(first flag, second flag): trainer}, top level by trainer
    "badge-5": (0x083C277B, (JASMINE, PRYCE), (418, 420, 421), (31, 36, 38)),
    "badge-6": (0x083BF006, (CHUCK, PRYCE), (414, 416, 417), (36, 36, 38)),
    "badge-7": (0x083C3215, (CHUCK, JASMINE), (410, 412, 413), (33, 35, 38)),
}
OWN = {"badge-5": CHUCK, "badge-6": JASMINE, "badge-7": PRYCE}


def picked(teams, on, var=lambda n: None):
    """The trainers of the rows whose `when` holds with exactly these flags set."""
    return [t["boss"] for t in teams if when_holds(t["when"], var, lambda n: n in on, lambda i: None)]


@pytest.mark.parametrize("seg_id", LEADERS)
def test_a_leaders_three_teams_and_the_condition_of_each(hns, seg_id):
    _, pair, ids, tops = LEADERS[seg_id]
    seg = next(s for s in hns.segments if s["id"] == seg_id)
    assert [(int(t["boss"].split("-")[1]), t["cap"]) for t in seg["teams"]] == list(zip(ids, tops))
    assert seg["cap"] == min(tops)
    for n, on in ((0, ()), (1, pair[:1]), (1, pair[1:]), (2, pair)):
        assert [int(b.split("-")[1]) for b in picked(seg["teams"], on)] == [ids[n]], on
    by = {b["id"]: b for b in hns.bosses}
    for t in seg["teams"]:
        b = by[t["boss"]]
        assert (b["segment"], b["cap"], b["when"]) == (seg_id, t["cap"], t["when"]) and "rematch" not in b
        assert max(p["level"] for p in b["team"]) == t["cap"]


def _rom(rom_id):
    f = next((rom_dir(rom_id) / "rom").glob("*.gba"), None)
    return RomImage(f) if f else pytest.skip(f"{rom_id}: ROM not present")


def play(rom, cmds, pc, on, var=None):
    """Runs a script from its bytes with these flags set, up to its first trainerbattle: its trainers. A small interpreter of its own, so that the extractor's path reader is not checked against itself."""
    conds = [{0}, {1}, {2}, {0, 1}, {1, 2}, {0, 2}]        # <, ==, >, <=, >=, != (a set flag reads as ==)
    cond, var = 0, var or {}
    for _ in range(300):
        c = decode_at(rom, pc, cmds)
        nxt = c.addr + c.length
        if c.name == "trainerbattle":
            return tb_trainers(c)
        if c.name == "checkflag":
            cond = int(c.args[0] in on)
        elif c.name == "compare_var_to_value":
            v = var.get(c.args[0], 0)
            cond = 0 if v < c.args[1] else 1 if v == c.args[1] else 2
        elif c.name == "goto" or c.name == "goto_if" and cond in conds[c.args[0]]:
            nxt = c.args[-1]
        elif c.name in ("end", "return"):
            return None
        pc = nxt
    raise AssertionError("no battle reached")


HNS_ENGINE = NS(rom_id=HNS, layout="expansion", mechanics={"engine": "pokeemerald-expansion 1.15.2"})


@pytest.mark.parametrize("seg_id", LEADERS)
def test_the_scripts_bytes_pick_the_same_team(hns, seg_id):
    rom, cmds = _rom(HNS), cmds_for(HNS_ENGINE)
    script, pair, ids, _ = LEADERS[seg_id]
    seg = next(s for s in hns.segments if s["id"] == seg_id)
    talk = {0xC6}                                       # Chuck fights only once his waterfall is off (flag 0xC6)
    for on in (set(), {pair[0]}, {pair[1]}, set(pair)):
        assert play(rom, cmds, script, on | talk) == [ids[len(on)]] == \
            [int(b.split("-")[1]) for b in picked(seg["teams"], on)], (seg_id, on)


@pytest.mark.parametrize("seg_id", LEADERS)
def test_the_picking_flag_is_set_right_beside_the_badge_flag(hns, seg_id):
    """No gap at the badge event: `setflag <badge>` and `setflag <picking flag>` follow each other in the bytes."""
    rom, badge = _rom(HNS), next(s["flag"] for s in hns.segments if s["id"] == seg_id)
    raw = struct.pack("<BHBH", 0x29, badge, 0x29, OWN[seg_id])
    start = LEADERS[seg_id][0]
    assert raw in bytes(rom.u8(a) for a in range(start, start + 0x100))


def test_league_and_saffron_teams_are_rematches_and_move_no_cap(hns):
    placed = {t["boss"] for s in hns.segments for t in s.get("teams") or [{"boss": s["boss"]}]}
    for b in hns.bosses:
        if b["kind"] in ("elite_four", "champion") and b["id"] not in placed or \
                b["maps"] == ["18.4"]:
            assert b["rematch"] is True and b["segment"] is None and b["cap"] is None, b["id"]
    assert {b["name"]: sum(x["name"] == b["name"] and x.get("rematch") is True for x in hns.bosses)
            for b in hns.bosses if b["kind"] in ("elite_four", "champion")} == \
        dict.fromkeys(("Will", "Koga", "Bruno", "Karen", "Lance"), 2)
    for s in hns.segments:
        assert "teams" not in s or s["id"] in LEADERS, s["id"]
        assert s["cap"] == max(p["level"] for b in hns.bosses if b["id"] == s["boss"] for p in b["team"])
    assert [s["cap"] for s in hns.segments[8:13]] == [50, 52, 54, 55, 56]
    # with every flag set (the league won and its rematch open) the caps of the league stay the first fights'
    for f in (flags(), b"\xff" * 600, None):
        nb = L.next_boss(hns, None, state(range(1, 9), f), CHAMP)
        assert nb["cap"] == 56, f and f[:1]


@pytest.mark.parametrize("rom_id", (SEAGLASS, EMERALD))
def test_the_other_games_have_one_team_per_leader(exs, rom_id):
    ex = exs[rom_id]
    assert [s["cap"] for s in ex.segments] == [15, 19, 24, 29, 31, 33, 42, 46, 49, 51, 53, 55, 58]
    assert not any("teams" in s for s in ex.segments) and not any("when" in b for b in ex.bosses)


@pytest.mark.parametrize("rom_id", ROMS)
def test_a_fresh_extraction_gives_the_committed_bosses(rom_id):
    from pipeline.rom.extract.maps import list_maps
    from pipeline.rom.profile import load_profile
    from pipeline.rom.tables import RomTables

    rom, prof = _rom(rom_id), load_profile(rom_id)
    anchors = rom_dir(rom_id) / "anchors.json"
    story = json.loads(anchors.read_text()).get("story") if anchors.exists() else None
    events, stored = _json(rom_id, "script_events"), _json(rom_id, "bosses")
    facts = S.boss_facts(rom, prof, list_maps(rom, prof), events, RomTables(rom, prof), story)
    out = S.build_bosses(_json(rom_id, "trainers"), events, Report(), {**(story or {}), **facts},
                         prof.mechanics.get("boss_classes"))
    for s in stored["segments"]:
        s.pop("rom_cap", None)          # check_caps adds it later
    assert out["segments"] == stored["segments"]
    fresh = {b["trainer"]: b for b in out["bosses"]}
    for b in stored["bosses"]:          # Seaglass's stored file may keep a row the rules now drop
        assert b["trainer"] not in fresh or fresh[b["trainer"]] == b, b["id"]


# -- 2: the cap table, through every reader ---------------------------------------------------------------------------
OWNED4 = (1, 2, 3, 4)
TABLE = [(OWNED4, 31, "Chuck", {"chuck-418": 31, "chuck-420": 36, "chuck-421": 38}),
         ((*OWNED4, 5), 35, "Pryce", {"pryce-410": 33, "pryce-412": 35, "pryce-413": 38}),
         ((*OWNED4, 5, 6), 38, "Pryce", {"pryce-410": 33, "pryce-412": 35, "pryce-413": 38}),
         ((*OWNED4, 5, 6, 7), 45, "Clair", None),
         ((*OWNED4, 7), 36, "Chuck", {"chuck-418": 31, "chuck-420": 36, "chuck-421": 38})]
# flags unread: the lowest team of each unbeaten leader, and the lowest of those
UNREAD = {OWNED4: 31, (*OWNED4, 5): 33, (*OWNED4, 5, 6): 33, (*OWNED4, 5, 6, 7): 45, (*OWNED4, 7): 31}
SPECIES = lambda i: (f"#{i}", None)  # noqa: E731 - the overlay's name lookup


def readers(tmp_path, monkeypatch, ex, owned, fl) -> dict:
    """{reader: (cap, what it says of an unsure cap)} for one state, by the functions the tools call."""
    eng = hns_engine(tmp_path, len(owned))
    s = state(owned, fl, party=[mon(100, 1, 30)])
    for k in ("status", "nature", "ability_slot", "held_item", "exp"):
        setattr(s.party[0], k, 0)
    for k in ("moves", "pp", "pp_bonuses"):
        setattr(s.party[0], k, [])
    for k in ("stats", "ivs", "evs"):
        setattr(s.party[0], k, None)
    led, rules, out = eng.ledger, eng.rules, {}
    out["engine"] = (eng.state_cap(s), None)
    out["lookups.level_cap"] = (L.level_cap(ex, rules, len(owned), led, s), None)
    t = L.team(ex, led, s, rules)
    out["team"] = (t["level_cap"], t.get("level_cap_unsure"))
    out["team standing"] = (t["party"][0]["standing"]["level_cap"], None)
    for name, got in (("species_info", L.species_info(ex, led, s, rules, name="Mareep")),
                      ("boss_info", L.boss_info(ex, led, s, rules, name_or_id="Pryce")),
                      ("boss_info id", L.boss_info(ex, led, s, rules, name_or_id="pryce-410"))):
        out[name] = (got["level_cap"], got.get("level_cap_unsure"))
    nb = L.next_boss(ex, led, s, rules)
    out["next_boss"] = (nb["cap"], nb.get("cap_unsure"))
    snap = snapshot_from(NS(**{**vars(s), "party": []}), NS(), None, {"bosses": _json(HNS, "bosses")}, None, "e000001",
                         rules=rules, ledger=led)
    out["state.json"] = (snap["level_cap"], snap.get("level_cap_unsure"))
    run = tmp_path / "run"
    (run / "state.json").write_text(json.dumps(snap))
    rc = recap(run, ex, led)
    out["recap"] = (rc["level_cap"], rc.get("level_cap_unsure"))
    out["overlay"] = (view.with_state(view.new_view({}, SPECIES), {**snap, "party": []}, SPECIES)["header"]["cap"], None)
    monkeypatch.setitem(mcp_server._ctx, "recorder", NS(engine=eng))
    monkeypatch.setattr(mcp_server, "_get_ctx", lambda: (None, None, None))
    monkeypatch.setattr(mcp_server, "read_state", lambda c, p: s)
    out["grind"] = (mcp_server._level_cap_now(), None)
    up = mcp_server._with_level_cap({"packet": {"upcoming": {}}})["packet"]["upcoming"]
    out["learn packet"] = (up["level_cap"], up.get("level_cap_unsure"))
    return out


@pytest.mark.parametrize("owned, cap, boss, by_team", TABLE)
def test_every_reader_gives_the_cap_of_the_team_that_applies(tmp_path, monkeypatch, hns, owned, cap, boss, by_team):
    got = readers(tmp_path, monkeypatch, hns, owned, "as owned")
    assert got == dict.fromkeys(got, (cap, None))
    assert L.next_boss(hns, None, state(owned), CHAMP)["boss"]["name"] == boss


SAYS_UNSURE = {"team", "species_info", "boss_info", "boss_info id", "next_boss", "state.json", "recap", "learn packet"}


@pytest.mark.parametrize("fl", (None, b"", flags(size=60)), ids=("none", "empty", "too short"))
@pytest.mark.parametrize("owned", UNREAD)
def test_unread_flags_give_the_lowest_cap_and_say_so(tmp_path, monkeypatch, hns, owned, fl):
    got = readers(tmp_path, monkeypatch, hns, owned, fl)
    assert {k: c for k, (c, _) in got.items()} == dict.fromkeys(got, UNREAD[owned])
    for k in SAYS_UNSURE:
        if len(owned) == 7:             # Clair has one team: nothing to be unsure of
            assert got[k][1] is None, k
        else:
            want = {5: "pryce", 6: "pryce"}.get(len(owned) if 7 not in owned else 0, "chuck")
            assert got[k][1]["why"] and min(got[k][1]["by_team"].values()) == UNREAD[owned], k
            assert len(got[k][1]["by_team"]) == 3 and all(b.startswith(want) for b in got[k][1]["by_team"]), k


@pytest.mark.parametrize("owned, new, cap", [(OWNED4, 5, 35), ((*OWNED4, 5), 6, 38), ((*OWNED4, 5, 6), 7, 45),
                                             (OWNED4, 7, 36), (OWNED4, 6, 35)])
def test_the_badge_events_new_cap(tmp_path, owned, new, cap):
    eng, s = hns_engine(tmp_path, len(owned)), Sink()
    before, after = state(owned, party=PARTY), state((*owned, new), party=PARTY)
    eng.after("battle_turn", {}, {}, before, after, [], s)
    eng.after("walk_to", {}, {}, after, after, [], s)        # a badge out of order waits for a second read
    (_, data, *_), = s.of("badge")
    assert data["badge"] == len(owned) + 1 and data["new_cap"] == cap == eng.state_cap(after)
    v = view.apply(view.new_view({}, SPECIES), {"id": "e1", "type": "badge", "data": data}, SPECIES)
    assert v["header"]["cap"] == cap


def test_a_picking_flag_read_late_settles_on_the_next_read(tmp_path):
    eng = hns_engine(tmp_path, 5)
    assert eng.state_cap(state((*OWNED4, 5), flags())) == 33            # Chuck's badge read, his flag not yet
    assert eng.state_cap(state((*OWNED4, 5))) == 35


def test_a_stale_read_of_every_flag_never_lifts_the_cap(tmp_path):
    """0xFF bytes read as every badge and every flag. The badge count is guarded by the ledger; the team is not."""
    eng = hns_engine(tmp_path, 4)
    assert eng.state_cap(state(range(1, 17), b"\xff" * 600)) == 31


# -- 3: no team is ever missing ----------------------------------------------------------------------------------------
def _states(ex):
    n = sum(s["kind"] == "badge" for s in ex.segments)
    yield None, None
    for k in range(0, n + 1):
        for f in (flags(), b"\xff" * 600, None):
            yield None, state(range(1, k + 1), f)
    led = RunLedger()
    led.badges = 4
    yield led, state(OWNED4)


@pytest.mark.parametrize("rom_id", ROMS)
def test_boss_info_by_name_shows_every_entry_of_that_name(exs, rom_id):
    ex = exs[rom_id]
    for led, s in _states(ex):
        for name in sorted({b["name"] for b in ex.bosses}):
            out = L.boss_info(ex, led, s, CHAMP, name_or_id=name)
            assert teams_of(out) == want_teams(ex, name), (name, s and (s.badges, s.flags and s.flags[:1]))


@pytest.mark.parametrize("rom_id", ROMS)
def test_boss_info_by_name_shows_every_entry_when_its_fights_are_behind(exs, rom_id):
    ex = exs[rom_id]
    for name in sorted({b["name"] for b in ex.bosses}):
        for wins in (1, 2, 9):
            led = RunLedger()
            text = next(f"{b['class_name']} {name}" for b in ex.bosses if b["name"] == name)
            led.trainer_battles = [(0, text, "won", None)] * wins
            assert teams_of(L.boss_info(ex, led, None, CHAMP, name_or_id=name)) == want_teams(ex, name), (name, wins)


@pytest.mark.parametrize("rom_id", ROMS)
def test_next_boss_shows_every_entry_of_its_boss(exs, rom_id):
    ex, seen = exs[rom_id], set()
    for led, s in _states(ex):
        out = L.next_boss(ex, led, s, CHAMP)
        if out.get("boss"):
            seen.add(out["boss"]["name"])
            assert teams_of(out["boss"]) == want_teams(ex, out["boss"]["name"]), out["boss"]["name"]
    assert len(seen) >= 8


@pytest.mark.parametrize("rom_id", ROMS)
def test_boss_info_by_id_gives_that_team_and_names_the_others_of_its_fight(exs, rom_id):
    ex = exs[rom_id]
    fights = {t["boss"]: {x["boss"] for x in s["teams"]} - {t["boss"]} for s in ex.segments for t in s.get("teams") or []}
    for b in ex.bosses:
        out = L.boss_info(ex, None, state(OWNED4), CHAMP, name_or_id=b["id"])
        assert out["id"] == b["id"] and [(p["species"], p["level"]) for p in out["team"]] == \
            [(p["species_name"], p["level"]) for p in b["team"]]
        others = {t["id"]: t["what"] for t in out.get("other_teams", ())}
        assert set(others) == {x["id"] for x in ex.bosses if x["name"] == b["name"]} - {b["id"]}, b["id"]
        assert fights.get(b["id"], set()) <= {i for i, w in others.items() if w == "same fight"}, b["id"]


def test_boss_info_by_id_shows_the_other_teams_of_its_fight(hns):
    out = L.boss_info(hns, None, state((*OWNED4, 5, 6)), CHAMP, name_or_id="pryce-410")
    assert "Cloyster" in json.dumps(out) and "Mamoswine" in json.dumps(out)


def test_a_team_that_does_not_apply_is_still_a_full_sheet(hns):
    for fl, applies in ((flags(), [True, False, False]), (flags(CHUCK), [False, True, False]),
                        (flags(CHUCK, JASMINE), [False, False, True]), (None, [None] * 3)):
        out = L.boss_info(hns, None, state((*OWNED4, 5, 6), fl), CHAMP, name_or_id="Pryce")
        assert [s["id"] for s in out["sheets"]] == ["pryce-410", "pryce-412", "pryce-413"]
        assert [s["applies"] for s in out["sheets"]] == applies
        for s in out["sheets"]:
            assert s["when"] and all(p["moves"] and p["level"] and "item" in p for p in s["team"])


def test_rematches_are_labelled_with_their_moves_and_items(hns):
    by = {b["id"]: b for b in hns.bosses}
    for name in ("Pryce", "Will", "Lance", "Falkner"):
        others = L.boss_info(hns, None, state(OWNED4), CHAMP, name_or_id=name)["other_teams"]
        others = [t for t in others if t["segment"] is None]     # Falkner's first fight is behind: listed too
        assert len(others) == 2
        for t in others:
            assert by[t["id"]]["rematch"] is True and t["what"].startswith("rematch")
            for line, p in zip(t["team"], by[t["id"]]["team"], strict=True):
                assert all(m in line for m in p["move_names"] if m) and (p.get("item_name") or "") in line


def test_a_name_with_several_plain_trainers_carries_their_teams(hns):
    out = L.boss_info(hns, None, state(OWNED4), CHAMP, name_or_id="Ariana")
    trs = [t for t in _json(HNS, "trainers") if t["name"] == "Ariana" and t["party"]]
    assert len(out["matches"]) == len(trs) == 2
    assert teams_of(out) == Counter(tuple(sorted((p["species_name"], p["level"]) for p in t["party"])) for t in trs)


@pytest.mark.parametrize("name", ("Brendan", "May"))
def test_seaglass_rivals_by_starter_and_gender_all_stay(exs, name):
    ex = exs[SEAGLASS]
    out = L.boss_info(ex, None, state(()), CHAMP, name_or_id=name)
    assert {s["for_starter"] for s in out["sheets"]} == {"Mudkip", "Treecko", "Torchic"}
    ids = [t["id"] for t in out["sheets"] + out["other_teams"]]
    assert sorted(ids) == sorted(b["id"] for b in ex.bosses if b["name"] == name) and len(ids) > 12
    assert not any("applies" in s or "when" in s for s in out["sheets"])


# -- 4: a hack whose condition is a variable or cannot be read ----------------------------------------------------------
def hack(tmp_path, when, setters=None):
    """Two gyms; Bea (badge 2) has three teams (top levels 25, 30, 35) picked by `when`: {trainer: paths or None}."""
    def tr(i, name, lv, m):
        return {"id": i, "class_name": "Leader", "name": name, "maps": [m],
                "party": [{"species": 1, "species_name": "X", "level": lv, "move_names": ["Tackle"], "moves": [33]}]}
    trainers = [tr(1, "Ann", 12, "1.0"), *(tr(i, "Bea", lv, "2.0") for i, lv in ((20, 25), (21, 30), (22, 35)))]
    events = [{"type": "badge", "badge": n, "flag": 2150 + n, "map": f"{n}.0", "script": f"0x{n}"} for n in (1, 2)]
    events += [{"type": "trainer_battle", "trainer": t, "script": sc, "map": m} for t, sc, m in
               ((1, "0x1", "1.0"), (20, "0x2", "2.0"), (21, "0x2", "2.0"), (22, "0x2", "2.0"))]
    report = Report()
    out = S.build_bosses(trainers, events, report, {"picks": {"0x2": when}, "flag_setters": setters or {}})
    d = tmp_path / "extracted"
    d.mkdir()
    for n, v in (("bosses", out), ("trainers", trainers), ("script_events", events),
                 ("species", {"1": {"name": "X", "family": 1}}), ("areas", {"areas": []})):
        (d / f"{n}.json").write_text(json.dumps(v))
    return L.Extracted(d), out, report


VAR = {20 + k: [[{"var": 0x4100, "op": "==", "value": k}]] for k in range(3)}
UNREADABLE = dict.fromkeys((20, 21, 22))


def var_state(value):
    s = state([1], flags())
    s.var = lambda n: value if n == 0x4100 else 0
    return s


@pytest.mark.parametrize("when", (VAR, UNREADABLE), ids=("variable", "unreadable"))
def test_an_unknown_condition_still_shows_every_team_and_says_not_known(tmp_path, when):
    ex, out, report = hack(tmp_path, when)
    assert {b["trainer"]: b.get("rematch", "-") for b in out["bosses"]} == {1: "-", 20: "-", 21: None, 22: None}
    assert [s["cap"] for s in out["segments"]] == [12, 25]
    for got in (L.boss_info(ex, None, var_state(2), Rules(), name_or_id="Bea"),
                L.next_boss(ex, None, var_state(2), Rules())["boss"]):
        assert teams_of(got) == want_teams(ex, "Bea")
        assert all("not known" in t["what"] for t in got["other_teams"]) and len(got["other_teams"]) == 2


STORY = {20: [[{"flag": 300, "set": False}]], 21: [[{"flag": 300, "set": True}]]}


@pytest.mark.parametrize("when, now", ((VAR, state([1], flags())), (VAR, var_state(2)), (UNREADABLE, var_state(0)),
                                       (STORY, state([1], flags(300)))),
                         ids=("variable unread", "variable picks the highest", "unreadable", "flag of a story script"))
def test_an_unknown_condition_does_not_pass_the_lowest_cap_as_certain(tmp_path, when, now):
    ex, *_ = hack(tmp_path, when, {"300": [{"map": "9.9", "script": "0x99"}]})
    out = L.next_boss(ex, None, now, Rules())
    assert out.get("cap_unsure") or out["cap"] > 25


def test_a_flag_set_by_an_unbeaten_gym_or_only_later_tells_first_fight_from_rematch(tmp_path):
    def when(f):
        return {20: [[{"flag": f, "set": False}]], 21: [[{"flag": f, "set": True}]]}
    for script, rematch in (("0x1", False), ("0x2", True), ("0x99", None)):
        d = tmp_path / script
        d.mkdir()
        ex, out, _ = hack(d, when(300), {"300": [{"map": "9.9", "script": script}]})
        b = next(b for b in out["bosses"] if b["trainer"] == 21)
        assert b.get("rematch", False) is rematch, script
        assert ("teams" in out["segments"][1]) is (rematch is False)


def _script(code: bytes):
    data = bytearray(0x1000)
    data[0x100:0x100 + len(code)] = code
    return RomImage.from_bytes(bytes(data))


def _two_teams(check: bytes):
    """`check`, goto_if == B; A: battle 20, end; B: battle 21, end (vanilla opcodes, a no-intro battle)."""
    battle = [struct.pack("<BBHHI", 0x5C, 3, t, 0, ROM_BASE) + b"\x02" for t in (20, 21)]
    at_b = ROM_BASE + 0x100 + len(check) + 6 + len(battle[0])
    return _script(check + struct.pack("<BBI", 0x06, 1, at_b) + b"".join(battle))


def test_team_picks_reads_a_variable_and_owns_up_to_a_random_pick():
    from pipeline.rom.extract.script import walk
    cmds = cmds_for(NS(rom_id="x", layout="vanilla", mechanics={}))
    e = ROM_BASE + 0x100
    rom = _two_teams(struct.pack("<BHH", 0x21, 0x4100, 2))                                # compare VAR_x, 2
    got = S.team_picks(rom, e, walk(rom, e, cmds).cmds, cmds, None)
    for v, tid in ((2, 21), (0, 20)):
        assert [t for t, w in got.items() if when_holds(w, lambda n: v, lambda n: None, lambda i: None)] == [tid]
    rom = _two_teams(struct.pack("<BH", 0x8F, 2) + struct.pack("<BHH", 0x21, 0x800D, 1))  # random 2; compare RESULT, 1
    assert S.team_picks(rom, e, walk(rom, e, cmds).cmds, cmds, None) == {20: None, 21: None}


# -- 5: a bosses.json from before the new fields -----------------------------------------------------------------------
def test_an_old_bosses_json_still_loads(tmp_path, hns):
    d = copy.deepcopy(_json(HNS, "bosses"))
    lead = {s["boss"] for s in d["segments"]}
    for s in d["segments"]:
        s.pop("teams", None)
    for b in d["bosses"]:
        if "when" in b and b["id"] not in lead:
            b["segment"] = b["cap"] = None
        b.pop("when", None)
        b.pop("rematch", None)
    ext = tmp_path / "extracted"
    ext.mkdir()
    for f in ("species", "trainers", "areas", "maps", "script_events"):
        shutil.copy(rom_dir(HNS) / "extracted" / f"{f}.json", ext)
    (ext / "bosses.json").write_text(json.dumps(d))
    ex = L.Extracted(ext)
    for owned, cap in ((OWNED4, 31), ((*OWNED4, 5, 6), 33), ((*OWNED4, 5, 6, 7), 45)):
        s = state(owned)
        assert L.next_boss(ex, None, s, CHAMP)["cap"] == cap
        assert snapshot_from(s, NS(), None, {"bosses": d}, None, None, rules=CHAMP)["level_cap"] == cap
    out = L.boss_info(ex, None, state(OWNED4), CHAMP, name_or_id="Pryce")
    assert teams_of(out) == want_teams(hns, "Pryce")
    assert {t["what"] for t in out["other_teams"]} == {"not known when it is fought"}


# -- 6: the limits that use the cap --------------------------------------------------------------------------------------
@pytest.mark.parametrize("owned, cap, boss, by_team", TABLE)
def test_rare_candy_stops_at_the_live_cap(tmp_path, owned, cap, boss, by_team):
    eng = hns_engine(tmp_path, len(owned))
    use = {"item": "Rare Candy", "slot": 1}
    assert eng.check("use_item", use, state(owned, party=[mon(100, 1, cap - 1)])) is None
    assert f"level cap {cap}" in eng.check("use_item", use, state(owned, party=[mon(100, 1, cap)]))
    if by_team:                                                    # unread flags: the strict side
        low = UNREAD[owned]
        assert f"level cap {low}" in eng.check("use_item", use, state(owned, None, party=[mon(100, 1, low)]))


@pytest.mark.parametrize("fl, cap", (("as owned", 38), (None, 33)))
def test_exp_over_cap_counts_against_the_live_cap(env, fl, cap):
    eng, b = _seaglass_catch(env, 0)
    shutil.copy(rom_dir(HNS) / "extracted" / "bosses.json", env[0] / "bosses.json")
    eng = RulesEngine(env[1], load_rules(env[1]), env[0])
    for n in range(1, 7):
        eng.ledger.apply({"id": f"b{n}", "type": "badge", "data": {"badge": n}})
    eng.exp_share_reader = lambda: {"have": True, "on": False, "kind": "party"}
    eng.bag_reader = lambda: {}
    eng.ledger.battle_kind = "wild"
    top = b.party[0]
    top.level, top.exp = cap, (cap + 1) ** 3 - 5                   # 5 exp short of the level past the cap
    live = state((*OWNED4, 5, 6), fl)
    b.party, b.badges, b.flags = [top], live.badges, live.flags
    note = eng.exp_cap_note(b, battlers=[1])
    assert note["members"][0]["cap"] == cap and note["members"][0]["passes_cap"]
    assert [r["cap"] for r in eng.boss_exp(b, [NS(species=30, level=38)], False)["members"]] == [cap]


# -- a game option that replaces some species' first ability holds for a trainer's Pokémon too ------------------
ARTICUNO = 144


def _sheet(ex, state_, led=None):
    out = L.boss_info(ex, led, state_, CHAMP, name_or_id="blue-432")
    return next(t for t in out["team"] if t["species_id"] == ARTICUNO)


def _matchup_row(ex, state_):
    """boss_info's sheet as `vs_party` computes it (boss_matchup reads the sheet's ability)."""
    from pipeline.battle.matchup import boss_matchup
    from tests.test_matchup import R9, FakeCalc, Tables, member

    class AnySpecies(Tables):
        def species(self, i):
            return super().species(1)

    row = boss_matchup({"team": [_sheet(ex, state_)]}, [member(51, "Tern", [12])], AnySpecies(), FakeCalc(), R9)[0]
    return row.get("ability") or row.get("ability_one_of")


def _with_option(owned, on=True):
    s = state(owned)
    if on:
        s.ability_overrides = {ARTICUNO: "Water Veil"}
    return s


def test_boss_info_and_vs_party_use_the_option_s_ability_for_slot_0(hns):
    assert _sheet(hns, _with_option(OWNED4))["ability_one_of"] == ["Water Veil"]
    assert _matchup_row(hns, _with_option(OWNED4)) == ["Water Veil"]
    for plain in (_with_option(OWNED4, on=False), None):          # the option off; no live state
        assert _sheet(hns, plain)["ability_one_of"] == ["Pressure"]
        assert _matchup_row(hns, plain) == ["Pressure"]


def test_boss_info_keeps_the_option_s_ability_while_a_badge_read_is_unconfirmed(hns):
    """The option is no badge or flag: a badge the run has not confirmed yet hides those, not the ability."""
    led = RunLedger()                                             # no badge logged; the state claims four
    assert _sheet(hns, _with_option(OWNED4), led)["ability_one_of"] == ["Water Veil"]


@pytest.mark.parametrize("set_ability, said", [("Pressure", "Water Veil"), ("Snow Cloak", "Snow Cloak")])
def test_a_trainer_mon_s_set_ability_is_replaced_only_when_it_is_the_first(set_ability, said):
    from types import SimpleNamespace as NS
    ex = NS(species={ARTICUNO: {"abilities": ["Pressure", "Snow Cloak"]}})
    got = L._sheet_ability(ex, {"species": ARTICUNO, "ability_name": set_ability},
                           NS(ability_overrides={ARTICUNO: "Water Veil"}))
    assert got == {"ability": said}
    assert L._sheet_ability(ex, {"species": ARTICUNO, "ability_name": set_ability}, None) == {"ability": set_ability}
