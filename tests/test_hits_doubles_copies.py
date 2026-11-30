"""FieldHitTracker: KOs of trainer-data copies that share a personality (notes 354, 368; commit bd58edf7)."""
from pipeline.battle.hits_doubles import FieldHitTracker
from tests.test_hits import MOVES
from tests.test_hits_doubles import mon

US = {"left": mon("left", "UNDERTOW", 20, 0xA0), "right": mon("right", "SEABREEZE", 20, 0xA2)}


def page(fl=None, fr=None):
    """Our two at full HP; each foe seat (species, personality, hp) or None for empty."""
    s = dict(US)
    for pos, f in (("foe_left", fl), ("foe_right", fr)):
        s[pos] = mon(pos, f[0], f[2], f[1]) if f else None
    return s


def tracker():
    return FieldHitTracker(lambda: None, lambda m: "EFFECT_HIT", move_row=MOVES.get)


def feed(t, turn, pages):
    t.turn = turn
    return [e for text, s in pages for e in t.feed(text, s)]


def kos(ev):
    return [e for e in ev if e["type"] in ("ko", "faint_unknown")]


def test_second_minun_sent_to_the_other_seat_is_attributed():
    """tides-05 e003797-e003838: copy 1 fainted at foe_right, copy 2 sent to foe_left."""
    t = tracker()
    ko1, = kos(feed(t, 3, [("Undertow used Mud Shot!", page(("PLUSLE", 0xC1, 20), ("MINUN", 0xC0, 20))),
                           ("Foe Minun fainted!", page(("PLUSLE", 0xC1, 20), ("MINUN", 0xC0, 0)))]))
    assert (ko1["type"], ko1["pos"]) == ("ko", "foe_right")
    ko2, = kos(feed(t, 4, [("Foe Minun was sent out!", page(("MINUN", 0xC0, 20), None)),
                           ("Undertow used Mud Shot!", page(("MINUN", 0xC0, 20), None)),
                           ("It's super effective!", page(("MINUN", 0xC0, 0), None)),
                           ("Foe Minun fainted!", page(("MINUN", 0xC0, 0), None))]))
    assert (ko2["type"], ko2["pos"], ko2["personality"]) == ("ko", "foe_left", 0xC0)
    assert ko2["attacker"]["nickname"] == "UNDERTOW" and ko2["hit"]["move"] == "Mud Shot"
    assert ko2["hit"]["side"] == "you" and "attacker" not in ko2["unknown"]


def test_second_spinda_ko_is_the_live_one_not_the_old_body():
    """tides-05 e005000-e005024: foe_left's Spinda fainted turn 1 and its body stays at 0 HP beside the other copy."""
    t = tracker()
    ko1, = kos(feed(t, 1, [("Undertow used Mud Shot!", page(("SPINDA", 0xD0, 20), ("SPINDA", 0xD0, 20))),
                           ("Foe Spinda fainted!", page(("SPINDA", 0xD0, 0), ("SPINDA", 0xD0, 20)))]))
    assert ko1["pos"] == "foe_left"
    body = ("SPINDA", 0xD0, 0)
    ko2, = kos(feed(t, 3, [("Seabreeze used Bullet Seed!", page(body, ("SPINDA", 0xD0, 14))),
                           ("Hit 2 time(s)!", page(body, ("SPINDA", 0xD0, 8))),
                           ("Undertow used Mud Shot!", page(body, ("SPINDA", 0xD0, 8))),
                           ("Foe Spinda fainted!", page(body, ("SPINDA", 0xD0, 0)))]))
    assert (ko2["type"], ko2["pos"], ko2["personality"]) == ("ko", "foe_right", 0xD0)
    assert ko2["attacker"]["nickname"] == "UNDERTOW" and ko2["hit"]["move"] == "Mud Shot"


def test_distinct_personalities_unchanged():
    t = tracker()
    ko1, = kos(feed(t, 1, [("Seabreeze used Tackle!", page(("ZUBAT", 0xB0, 20), ("WURMPLE", 0xB2, 20))),
                           ("Foe Zubat fainted!", page(("ZUBAT", 0xB0, 0), ("WURMPLE", 0xB2, 20)))]))
    ko2, = kos(feed(t, 2, [("Undertow used Mud Shot!", page(("ZUBAT", 0xB0, 0), ("WURMPLE", 0xB2, 20))),
                           ("Foe Wurmple fainted!", page(("ZUBAT", 0xB0, 0), ("WURMPLE", 0xB2, 0)))]))
    assert [(k["type"], k["pos"], k["personality"], k["attacker"]["nickname"], k["hit"]["move"]) for k in (ko1, ko2)] == [
        ("ko", "foe_left", 0xB0, "SEABREEZE", "Tackle"), ("ko", "foe_right", 0xB2, "UNDERTOW", "Mud Shot")]


def test_copy_never_seen_alive_stays_unattributed():
    """Known limit: copy 2 takes copy 1's seat and faints before any page shows it alive: it reads as the old faint."""
    t = tracker()
    feed(t, 1, [("Undertow used Mud Shot!", page(("MINUN", 0xC0, 20), ("PLUSLE", 0xC1, 20))),
                ("Foe Minun fainted!", page(("MINUN", 0xC0, 0), ("PLUSLE", 0xC1, 20)))])
    ev = feed(t, 2, [("Undertow used Mud Shot!", page(("MINUN", 0xC0, 0), ("PLUSLE", 0xC1, 20))),
                     ("Foe Minun fainted!", page(("MINUN", 0xC0, 0), ("PLUSLE", 0xC1, 20)))])
    ko, = kos(ev)
    assert ko["pos"] is None and "pos" in ko["unknown"]
