"""The Short's overlay page: text pages, hook, and the timed parts drawn from a clip's frames."""
import json
import re
from datetime import datetime, timezone
from html import unescape

import pytest

from pipeline.shorts.page import default_hook, index, pages, render
from pipeline.shorts.timeline import clip_frames

T0 = 1_760_000_000.0
NAMES = {7: "Wobblefin", 8: "Mossback", 9: "Emberkit"}
PART = re.compile(r'^    <div id="([^"]+)" class="clip ([^"]*)" data-start="([^"]+)" data-duration="([^"]+)" '
                  r'data-track-index="(\d+)"[^>]*>(.*)</div>$', re.M)
MON = {"personality": 11, "species": 7, "nickname": "Bramble", "level": 9}


def ev(at, kind, /, **data):
    return {"id": f"e{at}", "type": kind, "data": data, "stream_safe": True,
            "t": datetime.fromtimestamp(T0 + at, timezone.utc).isoformat()}


def say(at, text):
    return ev(at, "narration", text=text)


def party(at, hp="20/40"):
    return ev(at, "decision", kind="step", context={"state": {"party": [
        {"nick": "Bramble", "species": 7, "lv": 9, "hp": hp}, {"nick": "Thistle", "species": 9, "lv": 8, "hp": "30/30"}]}})


def battle(at, kind="wild", hp=30):
    return ev(at, "battle_start", kind=kind, opponent=[{"species": 8, "level": 8}],
              party=[{**MON, "hp": hp, "max_hp": hp and 40}])


def turn(at, ko=None, hp=None, move="Splashdown"):
    return ev(at, "turn", active=11, action={"move": 0}, preview={
        "mine": [{"move": move, "minPct": 40, "maxPct": 50, "ko": ko}],
        "theirs": [{"maxPct": 20}], **({"hp": hp} if hp else {})})


def clip(*events, length=30.0, story="testsea"):
    return clip_frames(list(events), {"story": story}, lambda sid: (NAMES.get(sid, f"#{sid}"), None), T0, length)


def parts(html, lane=None):
    """[(id, class, start, end, inner markup)] of one kind ("call") or all."""
    out = [(i, c, float(s), float(s) + float(d), body) for i, c, s, d, _, body in PART.findall(html)]
    assert len(out) == html.count('class="clip ')  # none missed by the pattern
    return [p for p in out if lane is None or p[0].startswith(lane)]


def draw(frames, length=30.0, hook=None):
    return render(frames, length, hook, lambda url: None)


def text(markup):
    return unescape(re.sub(r"<[^>]+>", " ", markup))


def at(html, lane, t):
    return next((p for p in parts(html, lane) if p[2] <= t < p[3]), None)


# pages

def test_pages_cut_at_sentence_ends_and_lose_no_word():
    long = " ".join(f"Sentence number {n} says a little more about the plan." for n in range(12))
    got = pages(long)
    assert len(got) > 1 and all(len(p) <= 215 and p.endswith(".") for p in got)
    assert " ".join(got) == long


@pytest.mark.parametrize("raw", ["word " * 100, "Short one. " + "word " * 80 + "end. Last one.", "x" * 500])
def test_pages_of_a_sentence_too_long_for_one(raw):
    got = pages(raw)
    assert all(0 < len(p) <= 215 for p in got)
    assert "".join("".join(got).split()) == "".join(raw.split())


def test_pages_edges():
    assert pages("") == pages("  \n ") == []
    assert pages("a" * 215) == ["a" * 215]
    assert pages("one\n two") == ["one two"]


# hook

@pytest.mark.parametrize("events, want", [
    ([ev(-90, "badge", badge=2)], "Badge 2 won"),
    ([ev(-90, "run_end", status="lost")], "Run lost"),
    ([ev(-1, "death", species=7, nickname="Bramble")], "Bramble the Wobblefin fell"),
    ([ev(-1, "badge", badge=1)], "Badge 1 won"),
    ([battle(-2), turn(-1)], "Wobblefin vs Mossback"),
    ([ev(-2, "map_enter", name="Salt Road")], "Salt Road"),
    ([], "testsea"),
])
def test_default_hook(events, want):
    assert default_hook(clip(*events)[0]) == want


def test_hook_is_the_given_one_else_the_clips_strongest_moment():
    frames = clip(say(-1, "hm"), ev(5, "death", species=7, nickname="Bramble"))
    [(_, cls, start, end, body)] = parts(draw(frames), "hook")
    assert (text(body).strip(), start, end) == ("Bramble the Wobblefin fell", 0, 30) and "death" in cls.split()
    assert text(parts(draw(frames, hook="Oh no"), "hook")[0][4]).strip() == "Oh no"


# render

def test_parts_of_a_busy_clip_never_overlap():
    events = [party(-5), battle(-3), turn(-1)]
    for n in range(40):
        events.append(say(n * 0.7, f"Thought {n}. " + "It goes on for a while longer. " * (n % 12)))
    events += [turn(28.1, hp={"you": "1/40", "foe": "1/9"}), ev(28.2, "death", species=7, nickname="Bramble", personality=11),
               ev(28.21, "battle_end"), ev(28.9, "badge", badge=1), say(29.4, "Bye. " * 100)]
    events.sort(key=lambda e: e["t"])
    html = draw(clip(*events))
    every = parts(html)
    assert len({p[0] for p in every}) == len(every) > 20
    for lane in ("hook", "call", "voice", "team", "run"):
        got = parts(html, lane)
        assert got and all(0 <= s < e <= 30.0005 for _, _, s, e, _ in got), lane
        assert all(a[3] <= b[2] + 0.0005 for a, b in zip(got, got[1:])), lane


def test_a_new_text_ends_the_running_voice_part():
    first = "The first long thought keeps going on. " * 12
    html = draw(clip(say(0, first), say(4, "Second.")))
    voice = parts(html, "voice")
    assert voice[-1][2:4] == (4, 30) and "Second." in text(voice[-1][4])
    assert voice[-2][3] == pytest.approx(4) and "Second." not in text(voice[-2][4])
    assert "1/3" in text(voice[0][4])


def test_text_is_escaped():
    evil = '<img src=x onerror="boo()"> & \'co\''
    frames = clip(ev(-9, "party_change", party=[{**MON, "nickname": evil}]), battle(-8), turn(-7, move=evil),
                  say(-6, evil), ev(5, "battle_end"), ev(8, "death", species=7, nickname=evil), story=evil)
    html = draw(frames, hook=evil)
    assert "<img" not in html and 'onerror="' not in html
    assert text(parts(html, "hook")[0][4]).strip() == evil
    for lane, t in (("call", 1), ("voice", 1), ("run", 1), ("call", 9)):
        assert evil in " ".join(text(at(html, lane, t)[4]).split()), (lane, t)
    variables = re.search(r'data-composition-variables="([^"]*)"', html)[1]
    assert json.loads(unescape(variables))[0]["default"] == evil


def test_ko_label_is_printed_as_given():
    html = draw(clip(battle(-2), turn(-1, ko="37.5% chance to 2HKO")))
    assert '<span class="ko">2HKO?</span>' in at(html, "call", 0)[4]


def test_badge_moment_shows_the_episode_that_just_ended():
    html = draw(clip(say(-1, "a"), ev(5, "badge", badge=1, new_cap=20), say(20, "Bye."),
                     ev(25, "goal_start", tool="travel_to", args={})))
    # the moment, the wait for the goodbye, the end card, then play goes on
    assert [re.search(r"Ep \d", text(at(html, "run", t)[4]))[0] for t in (4, 6, 15, 22, 26)] == ["Ep 1"] * 4 + ["Ep 2"]
    assert "Badge 1" in text(at(html, "call", 6)[4]) and "Level cap is now 20" in text(at(html, "call", 6)[4])


def test_a_moment_wins_the_call_over_the_end_card():
    html = draw(clip(ev(5, "badge", badge=1), say(7, "Goodbye.")))
    assert "Badge 1" in text(at(html, "call", 8)[4])
    assert "Nobody fell this episode" in text(at(html, "call", 14)[4])
    assert "Goodbye." in text(at(html, "voice", 8)[4])
    html = draw(clip(ev(5, "death", species=7, nickname="Bramble"), ev(6, "run_end", status="lost"), say(7, "Goodbye.")))
    assert "1st death of the run" in text(at(html, "call", 8)[4])
    assert "Fell this episode" in text(at(html, "call", 14)[4])


def test_a_death_marks_its_slot_dying_once():
    html = draw(clip(party(-5), ev(5, "death", species=7, nickname="Bramble"), party(9, hp="0/40"),
                     ev(12, "party_change", party=[{**MON}])))
    slots = [re.findall(r'<div class="(slot[^"]*)">', p[4]) for p in parts(html, "team")]
    assert slots[0] == ["slot", "slot"]
    assert slots[1] == ["slot dead dying", "slot"]
    assert 'style="width:50.0%"' in parts(html, "team")[1][4]  # drains from its last HP, 20/40
    assert not any("dying" in s for later in slots[2:] for s in later)


@pytest.mark.parametrize("events", [
    [battle(-1, kind="trainer")],
    [party(-3, hp="?"), battle(-2, hp=None), turn(-1)],
    [party(-3), battle(-2), ev(-1, "turn", action={"move": 0}, preview={"mine": [{"move": None}]})],
    [battle(-2), ev(-1, "turn", action={"run": True})],
])
def test_missing_battle_data_is_never_shown_as_null(events):
    html = draw(clip(*events))
    shown = " ".join(text(p[4]) for p in parts(html))
    assert not re.search(r"\b(None|null|nan)\b", shown), shown
    assert at(html, "call", 0)


def test_trainer_battle_before_its_first_turn():
    html = draw(clip(battle(-1, kind="trainer")))
    assert text(at(html, "call", 0)[4]).strip() == "Trainer battle" and "Mossback" not in html


def test_states_under_a_tenth_apart_do_not_flicker():
    html = draw(clip(say(-1, "zero"), say(5, "one"), say(5.03, "two"), say(5.06, "three"), say(9, "four")))
    voice = parts(html, "voice")
    assert [(p[2], text(p[4]).split()[-1]) for p in voice] == [(0, "zero"), (5, "three"), (9, "four")]


def test_a_state_in_the_last_tenth_is_left_out():
    html = draw(clip(say(-1, "zero"), say(29.8, "one"), say(29.95, "two")))
    voice = parts(html, "voice")
    assert [(p[2], p[3], text(p[4]).split()[-1]) for p in voice] == [(0, 29.8, "zero"), (29.8, 30, "one")]


def test_index_holds_the_footage_with_sound():
    html = index(12.5)
    video = re.search(r"<video[^>]*>", html)[0]
    assert 'id="game"' in video and 'data-has-audio="true"' in video and 'data-duration="12.5"' in video
