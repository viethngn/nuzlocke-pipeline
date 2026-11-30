"""item_used reads its target's HP/status once the item lands, before any move this turn (1825c8dc, _watch_items).

The fake's nodes set the party on entry ("party"), so each page shows the HP the game holds at that page.
"""
from pipeline.battle.actor import BattleActor
from tests import test_actor_items as ti
from tests import test_doubles_turn as dt
from tests.helpers import fake_battle as fb
from tests.helpers.fake_battle import FakeBattle, bmon, make_profile, text
from tests.test_actor import PARTY4, tables

HOT = ti.HOT
POISON = 1 << 3


def party(**slot0):
    """PARTY4 with slot 0 (HOTWINGS, on the field) changed."""
    p = [dict(m) for m in PARTY4]
    p[0].update(slot0)
    return p


def singles(pages, start_party, items, on_target=None):
    """act -> BAG -> row 1 -> USE (-> party menu) -> pages; each page (msg, party or None)."""
    n = ti.nodes(on_target=on_target or (lambda f: "p0"))
    n["bagsub"]["on"]["A"] = lambda f: "pm" if on_target else "p0"
    for i, (msg, pty) in enumerate(pages):
        n[f"p{i}"] = text(msg, f"p{i + 1}", **({"party": pty} if pty is not None else {}))
    n[f"p{len(pages)}"] = fb.act(None, on={"A": None})
    f = FakeBattle(n, "act", party=start_party, player=bmon(personality=HOT), items=list(items))
    a = BattleActor(f, make_profile(ti.KNOWN, bag=True, items=True, party_menu=True), tables(), reader=f.reader)
    return f, a


def take(f, qty):
    f.items[1] = (f.items[1][0], qty)


def test_tides05_potion_then_foe_hit_logs_the_heal_not_the_hit():
    """tides-05 e001694/e001695: Whirlpool 17 -> 35 -> Rock Tomb back to 17; effect.hp must be [17, 35]."""
    start = party(hp=17, max_hp=40)
    pages = [("You used\nPOTION!", None),
             ("HOTWINGS had its\nHP restored!", party(hp=35, max_hp=40)),
             ("Foe Nosepass\nwoke up!", None),
             ("Foe Nosepass used\nRock Tomb!", party(hp=17, max_hp=40)),
             ("HOTWINGS's Speed\nfell!", None)]

    def on_target(f):
        if f.vals["pcur"] != 0:
            return "bad"
        take(f, 2)
        return "p0"
    f, a = singles(pages, start, [(121, 1), (28, 3)], on_target=on_target)
    r = a.battle_turn({"item": "Potion", "target": 0})
    assert (r["status"], r["reason"]) == ("done", "turn"), r
    assert f.party[0]["hp"] == 17                                  # the end of the call holds the hit
    assert r["item_event"]["effect"]["hp"] == [17, 35], r["item_event"]


def test_potion_on_a_benched_mon_logs_before_and_healed():
    f, r = ti.run({"item": "Potion", "target": 2})
    assert r["item_event"]["effect"] == {"hp": [15, 20], "status": [0, 0]}, r["item_event"]


def test_status_cure_logs_the_cure_even_if_the_foe_reinflicts_it(monkeypatch):
    monkeypatch.setitem(fb.ITEMS, 14, ("Antidote", 1, 1, 1))
    pages = [("You used\nANTIDOTE!", None),
             ("HOTWINGS was cured of\nits poisoning.", party(status=0)),
             ("Wild Wurmple used\nPoison Sting!", party(hp=15, status=POISON)),
             ("HOTWINGS was\npoisoned!", None)]

    def on_target(f):
        take(f, 1)
        return "p0"
    f, a = singles(pages, party(status=POISON), [(121, 1), (14, 2)], on_target=on_target)
    r = a.battle_turn({"item": "Antidote", "target": 0})
    assert (r["status"], r["reason"]) == ("done", "turn"), r
    assert r["item_event"]["effect"] == {"hp": [18, 18], "status": [POISON, 0]}, r["item_event"]


def test_full_restore_logs_hp_and_status_restored_each_once_it_lands(monkeypatch):
    monkeypatch.setitem(fb.ITEMS, 19, ("Full Restore", 1, 1, 1))
    pages = [("You used\nFULL RESTORE!", None),
             ("HOTWINGS had its\nHP restored!", party(hp=20, status=POISON)),      # HP first, status a page later
             ("HOTWINGS was cured of\nits poisoning.", party(hp=20, status=0)),
             ("Wild Wurmple used\nPoison Sting!", party(hp=12, status=POISON))]

    def on_target(f):
        take(f, 0)
        return "p0"
    f, a = singles(pages, party(hp=5, status=POISON), [(121, 1), (19, 1)], on_target=on_target)
    r = a.battle_turn({"item": "Full Restore", "target": 0})
    assert (r["status"], r["reason"]) == ("done", "turn"), r
    assert r["item_event"]["effect"] == {"hp": [5, 20], "status": [POISON, 0]}, r["item_event"]


def test_x_item_logs_hp_and_status_unchanged_not_the_foes_damage():
    items = [(28, 3), (121, 2)]                                    # X Attack on row 1
    pages = [("You used\nX ATTACK!", None),
             ("HOTWINGS's Attack\nrose!", None),
             ("Wild Wurmple used\nTackle!", party(hp=10))]
    f, a = singles(pages, party(), items)
    n = f.nodes
    n["bagsub"]["on"]["A"] = lambda f: (take(f, 1), "p0")[1]
    r = a.battle_turn({"item": "X Attack"})
    assert (r["status"], r["reason"]) == ("done", "turn") and "pm" not in f.visited, r
    assert f.party[0]["hp"] == 10
    assert r["item_event"]["effect"] == {"hp": [18, 18], "status": [0, 0]}, r["item_event"]


def test_doubles_item_event_logs_the_heal_not_the_hit_after_it():
    knot = lambda hp: [dict(m, hp=hp) if m["nickname"] == "KNOT" else dict(m) for m in dt.PARTY]   # noqa: E731
    n = dt.nodes(u1=text("You used\nPOTION!", "h1"),
                 h1=text("KNOT had its\nHP restored!", "t1", party=knot(20)),
                 t2=text("KNOT used\nTackle!", "t3"),
                 t3=text("Foe FOEA used\nTackle!", "nxt", party=knot(11)))
    n["pmi"]["on"]["A"] = lambda f: (setattr(f, "items", [(28, 2)]), "w2")[1] if f.vals["pcur"] == 1 else "bad"
    n["tgt2"]["on"]["A"] = "u1"
    f, a = dt.mk(n, party=knot(8), items=[(28, 3)])
    r = a.battle_turn({"orders": [dict(dt.POTION_L, target=1), dt.TACKLE_R]})
    assert (r["status"], r["reason"]) == ("done", "turn"), r
    [ev] = r["item_events"]
    assert ev["personality"] == 0xA2 and ev["effect"]["hp"] == [8, 20], ev
    assert a._item_watch == []


def test_refused_item_logs_no_event_and_leaves_no_watch():
    f = FakeBattle(ti.nodes(on_target=lambda f: "pmno"), "act", party=[dict(m) for m in PARTY4],
                   player=bmon(personality=HOT), items=list(ti.ITEMS))
    a = BattleActor(f, make_profile(ti.KNOWN, bag=True, items=True, party_menu=True), tables(), reader=f.reader)
    r = a.battle_turn({"item": "Potion", "target": 2})
    assert (r["status"], r["reason"]) == ("failed", "no_effect"), r
    assert "item_event" not in r and a._item_watch == []


def test_no_page_read_falls_back_to_the_end_of_call_read(monkeypatch):
    pages = [("You used\nPOTION!", party(hp=20)), ("Wild Wurmple used\nTackle!", party(hp=12))]

    def on_target(f):
        take(f, 2)
        return "p0"
    f, a = singles(pages, party(), list(ti.ITEMS), on_target=on_target)
    monkeypatch.setattr(a, "_watch_items", lambda raw: None)          # no page reaches the watch
    r = a.battle_turn({"item": "Potion", "target": 0})
    assert (r["status"], r["reason"]) == ("done", "turn"), r
    assert r["item_event"]["effect"] == {"hp": [18, 12], "status": [0, 0]}, r["item_event"]
