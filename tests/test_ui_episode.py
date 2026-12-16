from pipeline.ui.episode import card_shown_at, new_episode, on_event, tick

SPECIES = {7: ("Wobblefin", "/sprites/icons/7/icon-0.png")}


def species(sid):
    return SPECIES.get(sid, (f"#{sid}", None))


def view():
    return {"header": {"badges": 2, "episode": 3, "cap": 21}, "team": [{"nickname": "Bramble", "level": 20}],
            "end": None, "last_id": None}


def ev(n, kind, **data):
    return {"id": f"e{n:06d}", "type": kind, "data": data}


def run(events, ep=None, v=None, now=0.0, live_started=True):
    ep, v = ep or new_episode(), v or view()
    for e in events:
        ep, v = on_event(ep, v, e, now, species, live_started)
    return ep, v


def test_badge_then_narration_shows_card_with_goodbye():
    _, v = run([ev(1, "badge", badge=3, new_cap=30),
                ev(2, "narration", text="See you next stream", mood="happy")])
    assert v["end"]["result"] == "badge"
    assert v["end"]["badge"] == 3 and v["end"]["episode"] == 3
    assert v["end"]["goodbye"] == "See you next stream"
    assert v["end"]["team"] == view()["team"]


def test_events_between_trigger_and_narration_do_not_cancel():
    ep, v = run([ev(1, "badge", badge=3, new_cap=30), ev(2, "dialogue", text="Congrats!"),
                 ev(3, "goal_start", tool="advance_dialog", args={})])
    assert v["end"] is None and ep["pending"]
    _, v = run([ev(4, "goal_end", tool="advance_dialog"), ev(5, "narration", text="Bye all", mood=None)], ep, v)
    assert v["end"]["goodbye"] == "Bye all"


def test_fallback_after_60s():
    ep, v = run([ev(1, "badge", badge=3, new_cap=30)])
    ep, v = tick(ep, v, 59.9)
    assert v["end"] is None
    ep, v = tick(ep, v, 60.0)
    assert v["end"]["badge"] == 3 and v["end"]["goodbye"] is None


def test_run_end_won_and_lost():
    _, v = run([ev(1, "run_end", status="won"), ev(2, "narration", text="We did it", mood=None)])
    assert v["end"]["result"] == "won" and v["end"]["episode"] == 3 and v["end"]["badge"] == 2
    _, v = run([ev(1, "run_end", status="lost"), ev(2, "narration", text="It's over", mood=None)])
    assert v["end"]["result"] == "lost"


def test_episode_tallies_reset_per_episode():
    _, v = run([ev(1, "catch", nickname="Alder", species=7),
                ev(2, "death", nickname="Birch", species=7, level=12),
                ev(3, "badge", badge=1, new_cap=15), ev(4, "narration", text="One down", mood=None),
                ev(5, "goal_start", tool="travel_to", args={"place": "Elsewhere"}),
                ev(6, "catch", nickname="Cedar", species=7),
                ev(7, "badge", badge=2, new_cap=21), ev(8, "narration", text="Two down", mood=None)])
    assert v["end"]["badge"] == 2
    assert v["end"]["catches"] == ["Cedar"] and v["end"]["deaths"] == []


def test_death_resolves_species_and_icon():
    _, v = run([ev(1, "death", nickname="Birch", species=7, level=12),
                ev(2, "badge", badge=3, new_cap=30), ev(3, "narration", text="Rest well", mood="sad")])
    assert v["end"]["deaths"] == [{"nickname": "Birch", "species": "Wobblefin",
                                   "icon": "/sprites/icons/7/icon-0.png"}]


def test_next_goal_start_hides_card():
    ep, v = run([ev(1, "badge", badge=3, new_cap=30), ev(2, "narration", text="Bye", mood=None)])
    assert v["end"] is not None
    ep, v = run([ev(3, "goal_start", tool="advance_dialog", args={})], ep, v)
    assert v["end"] is None and card_shown_at(ep) is None


def test_card_shown_at_is_the_show_time():
    ep, v = run([ev(1, "badge", badge=3, new_cap=30)], now=10.0)
    assert card_shown_at(ep) is None
    ep, v = on_event(ep, v, ev(2, "narration", text="Bye", mood=None), 25.0, species)
    assert card_shown_at(ep) == 25.0


def test_replayed_history_never_shows_a_card_when_live_started_false():
    ep, v = run([ev(1, "catch", nickname="Alder", species=7), ev(2, "badge", badge=3, new_cap=30),
                 ev(3, "catch", nickname="Cedar", species=7)], live_started=False)
    assert v["end"] is None and ep["pending"] is None
    assert ep["catches"] == ["Cedar"]
    ep, v = tick(ep, v, 1000.0)
    assert v["end"] is None
    ep, v = run([ev(4, "goal_start", tool="travel_to", args={"place": "Elsewhere"})], ep, v)
    assert v["end"] is None and card_shown_at(ep) is None


def test_play_moving_on_shows_card_without_goodbye():
    ep, v = run([ev(1, "badge", badge=3, new_cap=30)])
    ep, v = on_event(ep, v, ev(2, "goal_start", tool="travel_to", args={"place": "Elsewhere"}), 5.0, species)
    assert v["end"]["badge"] == 3 and v["end"]["goodbye"] is None
    assert card_shown_at(ep) == 5.0
    ep, v = run([ev(3, "goal_start", tool="walk_to", args={})], ep, v)
    assert v["end"] is None


def test_advance_dialog_while_pending_keeps_waiting():
    ep, v = run([ev(1, "badge", badge=3, new_cap=30), ev(2, "goal_start", tool="advance_dialog", args={}),
                 ev(3, "goal_start", tool="advance_dialog", args={})])
    assert v["end"] is None and ep["pending"]["badge"] == 3 and ep["since"] == 0.0
