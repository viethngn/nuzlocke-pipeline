"""Independent checks of D-339 (level_cap.league "champion": checked once, lifted from the first Elite Four battle)
against the real Seaglass extracted data and every cap consumer. Strict xfails mark gaps found."""
import json
from pathlib import Path
from types import SimpleNamespace as NS

import pytest

from pipeline.nuzlocke import lookups as L
from pipeline.nuzlocke.ledger import RunLedger
from pipeline.nuzlocke.rules import Rules, cap_lifted, level_cap
from tests.test_league_cap_consumers import champ_engine, lvmon, sidney
from tests.test_nuzlocke_engine import Sink, env, mon, st  # noqa: F401

EXT = Path(__file__).parent.parent / "roms" / "seaglass-3.0-b9f4d332" / "extracted"
CHAMP = Rules(league_cap="champion")
LEAGUE_IDS = (261, 262, 263, 264, 335)
real = pytest.mark.skipif(not (EXT / "trainers.json").exists(), reason="seaglass extracted data is not in this checkout")


def _real():
    b = json.loads((EXT / "bosses.json").read_text())
    return b["segments"], b["bosses"], json.loads((EXT / "trainers.json").read_text())


def _led(*battles):
    """A ledger at 8 badges with these (trainer text or None, lead species, outcome or None: open) trainer battles."""
    led = RunLedger()
    led.badges = 8
    for i, (text, lead, out) in enumerate(battles):
        led.apply({"id": f"s{i}", "type": "battle_start", "data": {
            "kind": "trainer", "opponent": [{"species": lead}] if lead else [], **({"trainer": text} if text else {})}})
        if out:
            led.apply({"id": f"x{i}", "type": "battle_end", "data": {"outcome": out}})
    return led


def _lifted(led, segs, bosses):
    return cap_lifted(segs, CHAMP, 8, bosses, led.trainer_begun)


# 2: detection on the real data ---------------------------------------------------------------------------------------
@real
def test_real_league_leads_and_non_league_trainers_sharing_them():
    segs, bosses, trainers = _real()
    ids = {s["boss"] for s in segs if s.get("kind") in ("elite_four", "champion")}
    leads = {b["team"][0]["species"]: b["name"] for b in bosses if b["id"] in ids}
    assert leads == {262: "Sidney", 356: "Phoebe", 87: "Glacia", 230: "Drake", 321: "Wallace"}
    share = sorted(t["id"] for t in trainers
                   if t["party"] and t["party"][0]["species"] in leads and t["id"] not in LEAGUE_IDS)
    # none on Victory Road (24.43-45) or in Ever Grande; these are elsewhere (fightable after badge 8 if skipped)
    assert share == [6, 25, 30, 34, 328, 457, 466, 510, 567, 602, 721, 729]
    vr = [t for t in trainers if any(m in ("24.43", "24.44", "24.45") for m in t["maps"])]
    assert vr and not any(t["party"] and t["party"][0]["species"] in leads for t in vr)


@real
def test_named_non_league_battles_never_lift_and_text_never_cross_matches():
    segs, bosses, trainers = _real()
    for t in trainers:
        if t["id"] in LEAGUE_IDS or not t["party"]:
            continue
        name = f"{t['class_name']} {t['name']}".upper()          # the party-match name a battle_start carries
        assert not _lifted(_led((name, t["party"][0]["species"], "won")), segs, bosses), name
    for t in ("LEADER JUAN", "AQUA LEADER ARCHIE", "PKMN TRAINER WALLY", "COOLTRAINER ALBERT"):
        assert not _lifted(_led((t, 321, "won")), segs, bosses)


@real
@pytest.mark.parametrize("lead,who", [(321, "Sailor Hudson, Route 134"), (87, "Swimmer Kara, Route 131"),
                                      (262, "Aqua/Magma grunt, Seafloor Cavern/Magma Hideout")])
def test_unnamed_non_league_battle_with_a_league_lead_lifts_early(lead, who):
    """Risk, by design of the lead fallback: after badge 8, a skipped earlier trainer whose party did not match the ROM
    data and whose intro was unread lifts the cap. Documented here as the current behaviour."""
    segs, bosses, _ = _real()
    assert _lifted(_led((None, lead, "won")), segs, bosses), who


@real
@pytest.mark.parametrize("text", ["ELITE FOUR SIDNEY", "Elite Four Sidney", "SIDNEY and PHOEBE ELITE FOUR"])
def test_real_elite_four_start_lifts_open_and_after(text):
    segs, bosses, _ = _real()
    assert _lifted(_led((text, None, None)), segs, bosses)           # open: from the start
    assert _lifted(_led((text, 262, "won")), segs, bosses)
    assert level_cap(segs, CHAMP, 8, bosses, (), _led((text, None, None)).trainer_begun) is None


@real
def test_a_lost_league_battle_keeps_the_lift():
    segs, bosses, _ = _real()
    assert _lifted(_led(("ELITE FOUR SIDNEY", 262, "lost")), segs, bosses)


@real
@pytest.mark.xfail(strict=True, reason="a misread Elite Four name with the right lead does not lift: text wins, "
                                       "the lead fallback is only for no text (rules.py cap_lifted)")
def test_misread_elite_four_name_with_the_right_lead_lifts():
    segs, bosses, _ = _real()
    assert _lifted(_led(("ELITE FOUR SIONEY", 262, None)), segs, bosses)


@real
def test_refold_from_events_matches_the_live_ledger():
    segs, bosses, _ = _real()
    evs = [{"id": "b", "type": "badge", "data": {"badge": 8}},
           {"id": "s", "type": "battle_start", "data": {"kind": "trainer", "opponent": [{"species": 262}]}},
           {"id": "i", "type": "battle_info", "data": {"trainer": "ELITE FOUR SIDNEY"}}]
    live = RunLedger()
    for e in evs:
        live.apply(e)
    refold = RunLedger.from_events(evs)
    assert live.trainer_begun == refold.trainer_begun
    assert _lifted(refold, segs, bosses) and _lifted(live, segs, bosses)
    # an unnamed start whose later intro names a non-league trainer: lifted at first by the lead, then not
    evs2 = evs[:2] + [{"id": "i", "type": "battle_info", "data": {"trainer": "TEAM AQUA GRUNT"}}]
    assert _lifted(RunLedger.from_events(evs[:2]), segs, bosses)
    assert not _lifted(RunLedger.from_events(evs2), segs, bosses)


# 3: consumers while lifted ---------------------------------------------------------------------------------------------
def test_the_call_that_starts_sidney_reports_no_over_cap(env):
    """battle_start is applied before the cap is taken (engine.after), so the starting call is already lifted."""
    eng, sink = champ_engine(env), Sink()
    party = [lvmon(100, 59, "Big")]
    ev = {"id": "e9", "type": "battle_start",
          "data": {"kind": "trainer", "trainer": "ELITE FOUR SIDNEY", "opponent": [{"species": 262}], "party": []}}
    res = eng.after("interact", {}, {}, st(party=party, badges=8),
                    st("battle", party=party, enemy=[mon(9, 262, 46)], badges=8), [ev], sink)
    assert res["cap"] is None and res["over_cap"] == [] and not sink.of("rule_note")
    assert not any("cap" in w for w in res["warnings"])


def test_preview_exp_and_catch_notes_are_dropped_while_lifted(env):
    eng = sidney(champ_engine(env))
    b = st("battle", party=[lvmon(1, 58, "Capped", exp=59 ** 3 - 5)], enemy=[mon(9, 262, 46)], badges=8)
    assert eng.exp_cap_note(b, battlers=[1]) is None             # singles, catch and doubles all go through this
    assert eng.exp_cap_note(b, battlers=[1, 9]) is None
    assert eng.boss_exp(b, [NS(species=262, level=46)], False) is None


def test_rare_candy_not_refused_past_58_while_lifted(env):
    eng = sidney(champ_engine(env))
    assert eng.check("use_item", {"item": "Rare Candy", "slot": 1}, st(party=[lvmon(level=70)], badges=8)) is None


def test_grind_has_no_cap_and_no_cap_unknown_while_lifted(env, monkeypatch):
    from pipeline import mcp_server
    eng = sidney(champ_engine(env))
    monkeypatch.setitem(mcp_server._ctx, "recorder", NS(engine=eng))
    monkeypatch.setattr(mcp_server, "_get_ctx", lambda: (None, None, None))
    monkeypatch.setattr(mcp_server, "read_state", lambda c, p: st(party=[lvmon(level=60)], badges=8))
    assert mcp_server._level_cap_now() is None and mcp_server._level_cap_unread(eng) is False


def test_species_info_reports_lifted_not_unknown(env):
    eng = sidney(champ_engine(env))
    ex = L.Extracted(env[0])
    out = L.species_info(ex, eng.ledger, st(party=[lvmon(level=60)], badges=8), eng.rules, 1)
    assert out.get("level_cap") is None and "level_cap" not in out.get("unknown", []) and "level_cap_lifted" in out


@pytest.mark.xfail(strict=True, reason="lifted by the ledger, but a failed badge read (badges None) makes "
                                       "cap_lifted False (rules.py _past_badges) so Rare Candy is refused cap_unknown")
def test_lifted_survives_an_unread_badge_read(env):
    eng = sidney(champ_engine(env))
    s = st(party=[lvmon(level=60)], badges=8)
    s.badges = None
    assert eng.check("use_item", {"item": "Rare Candy", "slot": 1}, s) is None


# 4: before the lift ---------------------------------------------------------------------------------------------------
def test_before_the_lift_58_holds_and_per_boss_steps(env):
    eng = champ_engine(env)
    assert eng.cap(8) == 58
    assert eng.check("bench", {"slot": 2}, st(party=[mon(100, level=5), lvmon(level=59)], badges=8)) is None
    assert "cap is 58" in eng.check("bench", {"slot": 2}, st(party=[mon(100, level=5), lvmon(level=58)], badges=8))
    assert champ_engine(env, "per_boss").cap(8) == 49
    assert sidney(champ_engine(env, "per_boss"), "won").cap(8) == 51
    assert sidney(champ_engine(env, "per_boss")).cap_unread(8) is False
