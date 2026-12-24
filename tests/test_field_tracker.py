from pipeline.battle.field import PHRASES, FieldTracker


def feed(t, *lines):
    for ln in lines:
        t.feed(ln)
    return t.export()


def test_field_tracker_weather_start_end():
    t = FieldTracker()
    assert feed(t, "It started to rain!")["weather"] == "rain"
    assert feed(t, "The rain stopped.")["weather"] is None
    assert feed(t, "The sunlight got bright!")["weather"] == "sun"
    assert feed(t, "The sunlight faded.")["weather"] is None
    assert feed(t, "A sandstorm kicked up!")["weather"] == "sand"
    assert feed(t, "The sandstorm subsided.")["weather"] is None
    assert feed(t, "It started to snow!")["weather"] == "snow"
    assert feed(t, "The snow stopped.")["weather"] is None
    assert feed(t, "It started to hail!")["weather"] == "hail"
    assert feed(t, "The hail stopped.")["weather"] is None
    assert feed(t, "A heavy rain began to fall!")["weather"] == "heavy_rain"
    assert feed(t, "The heavy rain has lifted!")["weather"] is None
    assert feed(t, "The sunlight turned\nextremely harsh!")["weather"] == "harsh_sun"
    assert feed(t, "The extreme sunlight faded.")["weather"] is None
    assert feed(t, "A mysterious air current is\nprotecting Flying-type Pokémon!")["weather"] == "strong_winds"
    assert feed(t, "The mysterious strong winds\nhave dissipated!")["weather"] is None
    # terrain and Trick Room
    assert feed(t, "An electric current runs across\nthe battlefield!")["terrain"] == "electric"
    assert feed(t, "The electricity disappeared\nfrom the battlefield.")["terrain"] is None
    assert feed(t, "Grass grew to cover\nthe battlefield!")["terrain"] == "grassy"
    assert feed(t, "The terrain returned to\nnormal!")["terrain"] is None
    assert feed(t, "Mist swirled about\nthe battlefield!")["terrain"] == "misty"
    assert feed(t, "The mist disappeared\nfrom the battlefield.")["terrain"] is None
    assert feed(t, "The battlefield got weird!")["terrain"] == "psychic"
    assert feed(t, "The weirdness disappeared\nfrom the battlefield.")["terrain"] is None
    assert feed(t, "TORCHIC twisted\nthe dimensions!")["trick_room"] is True
    assert feed(t, "The twisted dimensions returned to\nnormal!")["trick_room"] is None


def test_field_tracker_battle_start_weather():
    t = FieldTracker()
    assert t.export()["source"] == "none" and t.export()["known"] is False
    out = feed(t, "Rain continues to fall.")
    assert out["weather"] == "rain" and out["source"] == "text" and out["known"] is True
    assert out["counters"]["weather"] == {"elapsed": None, "lasts": "unknown"}   # start unseen
    # the same upkeep line each turn changes nothing
    assert feed(t, "Rain continues to fall.")["weather"] == "rain"
    assert feed(t, "The sandstorm rages.")["weather"] == "sand"
    assert feed(t, "The downpour continues.")["weather"] == "rain"
    assert feed(t, "The sunlight is strong.")["weather"] == "sun"
    assert feed(t, "Hail continues to fall.")["weather"] == "hail"
    assert feed(t, "Snow continues to fall.")["weather"] == "snow"
    # a line that says nothing about the field is still "seen" (a battle from its start: no weather)
    t2 = FieldTracker()
    t2.feed("Wild ZIGZAGOON appeared!")
    assert t2.export()["weather"] is None and t2.export()["known"] is True


def test_field_tracker_screens_per_side():
    t = FieldTracker()
    out = feed(t, "Ally's Reflect\nraised DEFENSE!", "Foe's Light Screen\nraised SP. DEF!",
               "The tailwind blew from\nbehind your team!", "Foe's party is covered\nby a veil!")
    assert out["side"]["you"] == {"reflect": True, "tailwind": True}
    assert out["side"]["foe"] == {"light_screen": True, "safeguard": True}
    out = feed(t, "Ally's Reflect\nwore off!", "Foe's party is no longer\nprotected by Safeguard!")
    assert out["side"]["you"] == {"tailwind": True}
    assert out["side"]["foe"] == {"light_screen": True}
    out = feed(t, "The foe team's tailwind\npetered out!", "Your team's tailwind\npetered out!",
               "Your team's Light Screen\nstopped working!", "Foe's Light Screen\nstopped working!")
    assert out["side"] == {"you": {}, "foe": {}}
    feed(t, "Ally became\nshrouded in MIST!", "Foe's Aurora Veil\nmade your team stronger")
    assert t.export()["side"]["you"] == {"mist": True}
    assert t.export()["side"]["foe"] == {"aurora_veil": True}
    out = feed(t, "All screens on the field were\ncleansed!")
    assert out["side"] == {"you": {}, "foe": {}}
    # a start line with no side words is ignored rather than guessed
    assert feed(t, "Reflect raised DEFENSE!")["side"] == {"you": {}, "foe": {}}


def test_field_tracker_turn_counts():
    t = FieldTracker()
    feed(t, "It started to rain!", "Ally's Reflect\nraised DEFENSE!", "Foe's Light Screen\nraised SP. DEF!",
         "An electric current runs across\nthe battlefield!", "X twisted\nthe dimensions!")
    for _ in range(3):
        t.end_turn()
    c = t.export()["counters"]
    assert c["weather"] == {"elapsed": 3, "lasts": "5 or 8"}   # rock / Terrain Extender / Light Clay
    assert c["terrain"] == {"elapsed": 3, "lasts": "5 or 8"}
    assert c["trick_room"] == {"elapsed": 3, "lasts": "5"}
    assert c["side"]["you"]["reflect"] == {"elapsed": 3, "lasts": "5 or 8"}
    assert c["side"]["foe"]["light_screen"]["elapsed"] == 3
    # ability weather lasts exactly 5 in Gen 6+
    t2 = FieldTracker()
    feed(t2, "TORKOAL's Drizzle\nmade it rain!")
    assert t2.export()["counters"]["weather"] == {"elapsed": 0, "lasts": "5"}
    # a start unseen stays unknown while others count
    t3 = FieldTracker()
    feed(t3, "Rain continues to fall.")
    t3.end_turn()
    assert t3.export()["counters"]["weather"]["elapsed"] is None
    # ending clears the counter
    feed(t, "The rain stopped.")
    assert t.export()["counters"]["weather"] is None
    # the export is a copy: later turns don't mutate an earlier summary
    snap = t.export()
    t.end_turn()
    assert snap["counters"]["terrain"]["elapsed"] == 3


def test_field_tracker_unmatched_field_text_is_kept():
    t = FieldTracker()
    t.feed("The weather is strange today.")
    assert t.unmatched and "weather" in t.unmatched[0]
    assert all(p.match == p.match.lower() for p in PHRASES)


# -- weather on turn 1 (audit 2026-11-22 finding 2) ---------------------------------------------
def test_battle_start_weather_lines_set_weather_on_turn_1():
    for line, want in (("It is raining.", "rain"), ("A sandstorm is raging.", "sand"),
                       ("It is hailing.", "hail"), ("It is snowing.", "snow")):
        f = feed(FieldTracker(), "BIRD KEEPER COLIN sent out Lickitung!", line)
        assert f["weather"] == want and f["known"], line


class _Mem:
    def __init__(self, mem): self.mem = mem
    def read(self, addr, n): return self.mem.get(addr, b"\0" * n)[:n]
    def read_many(self, ranges): return [self.read(a, n) for a, n in ranges]


WX = 0x02001000


def _wx_profile(**mech):
    from pipeline.rom.profile import Profile, Symbol
    return Profile(rom_id="t", sha1="", base="x", layout="expansion",
                   symbols={"gBattleWeather": Symbol(WX, 2, ["t"])}, mechanics=mech)


def test_weather_from_ram():
    from pipeline.battle.field import weather_from_ram
    from pipeline.rom.profile import Profile
    bare = Profile(rom_id="t", sha1="", base="x", layout="expansion")
    assert weather_from_ram(_Mem({WX: (1).to_bytes(2, "little")}), bare) is None       # no symbol
    assert weather_from_ram(_Mem({WX: b"\0\0"}), _wx_profile()) is None                 # word 0
    assert weather_from_ram(_Mem({WX: (1).to_bytes(2, "little")}), _wx_profile()) == "rain"
    assert weather_from_ram(_Mem({WX: (1 << 4).to_bytes(2, "little")}), _wx_profile()) == "sand"
    over = _wx_profile(weather_bits={"0": "sun"})
    assert weather_from_ram(_Mem({WX: (1).to_bytes(2, "little")}), over) == "sun"


def test_map_sandstorm_word_reads_as_sand():
    """D-191: a map's own sandstorm at battle start is 0x30 (bits 4 and 5) in gBattleWeather."""
    from pipeline.battle.field import weather_from_ram
    sand = _Mem({WX: (0x30).to_bytes(2, "little")})
    assert weather_from_ram(sand, _wx_profile()) == "sand"
    assert weather_from_ram(sand, _wx_profile(weather_bits={"4": "sand", "5": "sand"})) == "sand"


def test_a_weather_bit_the_profile_does_not_list_is_left_to_the_text():
    from types import SimpleNamespace

    from pipeline.battle.actor import BattleActor
    from pipeline.battle.field import weather_from_ram
    verified = {"0": "rain", "4": "sand", "6": "sun"}
    hail = _Mem({WX: (1 << 9).to_bytes(2, "little")})
    assert weather_from_ram(hail, _wx_profile(weather_bits=verified)) is None        # not "no weather" set: unread
    assert weather_from_ram(_Mem({WX: (1 << 6).to_bytes(2, "little")}), _wx_profile(weather_bits=verified)) == "sun"
    a = BattleActor(hail, _wx_profile(weather_bits=verified), None, reader=lambda *x: None)
    a.field.feed("It started to hail!")
    assert a._tracked(SimpleNamespace()).field["weather"] == "hail"                 # the text keeps winning
    a = BattleActor(hail, _wx_profile(weather_bits=verified), None, reader=lambda *x: None)
    a.field.feed("It started to rain!")
    assert a._tracked(SimpleNamespace()).field["weather"] == "rain"                 # never cleared by an unlisted bit


def test_seaglass_profile_weather_bits_are_the_three_verified_weathers():
    from pipeline.battle.mechanics import WEATHER_BITS
    from pipeline.rom.profile import load_profile
    bits = load_profile("seaglass-3.0-b9f4d332").mechanics["weather_bits"]
    assert {int(b): n for b, n in bits.items()} == {b: n for b, n in WEATHER_BITS.items() if n in ("rain", "sand", "sun")}


def test_unverified_ram_weather_only_fills_and_verified_ram_wins():
    from types import SimpleNamespace

    from pipeline.battle.actor import BattleActor
    rain = _Mem({WX: (1).to_bytes(2, "little")})
    # no weather_bits (layout unverified) and no text weather: RAM fills
    a = BattleActor(rain, _wx_profile(), None, reader=lambda *x: None)
    st = a._tracked(SimpleNamespace())
    assert st.field["weather"] == "rain" and st.field["source"] == "ram" and st.conditions.weather == "rain"
    # no weather_bits and text disagrees: text stays
    a = BattleActor(rain, _wx_profile(), None, reader=lambda *x: None)
    a.field.feed("The sunlight got bright!")
    assert a._tracked(SimpleNamespace()).field["weather"] == "sun"
    # weather_bits present (verified) and text disagrees: RAM wins
    a = BattleActor(rain, _wx_profile(weather_bits={"0": "rain"}), None, reader=lambda *x: None)
    a.field.feed("The sunlight got bright!")
    assert a._tracked(SimpleNamespace()).field["weather"] == "rain"
    a.client = _Mem({})                             # word 0: the text is the fallback
    a.field.feed("The sunlight got bright!")
    assert a._tracked(SimpleNamespace()).field["weather"] == "sun"


def test_ram_weather_read_error_is_visible():
    from types import SimpleNamespace

    from pipeline.battle.actor import BattleActor
    a = BattleActor(_Mem({}), _wx_profile(weather_bits={"x": "rain"}), None, reader=lambda *x: None)
    f = a._tracked(SimpleNamespace()).field
    assert f["weather"] is None and "gBattleWeather" in f["ram_error"]


def test_cloud_nine_line_flags_weather_suppressed():
    t = FieldTracker()
    f = feed(t, "It is raining.", "The effects of weather\ndisappeared.")
    assert f["weather"] == "rain" and f["weather_suppressed"] is True     # the rain stays up
    t.reset()
    assert t.export()["weather_suppressed"] is False


def test_weather_start_queues_a_discovery_pair_and_resolves():
    from pipeline.battle.condition_discovery import resolve_pairs
    from pipeline.battle.conditions import ConditionsTracker
    t = ConditionsTracker()
    t.feed("It started to rain!")
    assert {"name": "weather_rain", "side": None, "kind": "weather"} in t.start_events
    t.start_events.clear()
    t.feed("Rain continues to fall.")
    assert t.start_events == []
    base = 0x02000400
    pair = lambda name, before, after: {"item": name, "side": None, "base": base, "text": "x",   # noqa: E731
                                        "before": bytes(before).hex(), "after": bytes(after).hex()}
    calm = pair("leech_seed", bytes(64), bytes(64))       # a non-weather pair where nothing changed
    w = bytearray(64)
    w[0x22:0x24] = (1).to_bytes(2, "little")
    # one weather pair alone is not enough: no negative evidence
    assert "gBattleWeather" in resolve_pairs([pair("weather_rain", bytes(64), w)])["pending"]
    r = resolve_pairs([pair("weather_rain", bytes(64), w), calm])
    assert r["gBattleWeather"]["addr"] == base + 0x22 and r["gBattleWeather"]["size"] == 2
    # sand replaces rain at the same word: still that word
    s = bytearray(64)
    s[0x22:0x24] = (1 << 4).to_bytes(2, "little")
    r = resolve_pairs([pair("weather_rain", bytes(64), w), pair("weather_sand", w, s), calm])
    assert r["gBattleWeather"]["addr"] == base + 0x22
    # two words flip in one weather pair: pending
    two = bytearray(w)
    two[0x30:0x32] = (2).to_bytes(2, "little")
    r = resolve_pairs([pair("weather_rain", bytes(64), two), calm])
    assert "gBattleWeather" not in r and "2 candidates" in r["pending"]["gBattleWeather"]
    # the second word also changed in a non-weather pair: rejected, the true word remains
    busy = bytearray(64)
    busy[0x30:0x32] = (1 << 14).to_bytes(2, "little")      # not a weather word: bit 14 is unmapped (fog)
    r = resolve_pairs([pair("weather_rain", bytes(64), two), pair("leech_seed", bytes(64), busy)])
    assert r["gBattleWeather"]["addr"] == base + 0x22
    # the only candidate changed in a non-weather pair: pending
    junk = bytearray(64)
    junk[0x22:0x24] = (1 << 15).to_bytes(2, "little")
    r = resolve_pairs([pair("weather_rain", bytes(64), w), pair("leech_seed", bytes(64), junk)])
    assert "gBattleWeather" not in r
    # the rain ends inside a non-weather pair: the true word (rain -> 0) is no evidence, the coincidental word
    # stays calm; both remain, so pending (never the wrong word)
    ended = bytearray(two)
    ended[0x22:0x24] = bytes(2)
    r = resolve_pairs([pair("weather_rain", bytes(64), two), pair("leech_seed", two, ended)])
    assert "gBattleWeather" not in r and "2 candidates" in r["pending"]["gBattleWeather"]
    # no pair: pending, never guessed
    assert "gBattleWeather" in resolve_pairs([])["pending"]


def test_an_unconfirmed_phrase_leaves_its_weather_or_terrain_open():
    # rain's start may print otherwise on this ROM: rain may be up while the text shows none
    t = FieldTracker({"field.weather_start.it started to rain": False})
    out = feed(t, "Wild ZIGZAGOON appeared!")
    assert out["weather"] is None and out["weather_may_be"] == ["rain"]
    assert out["source"] == "text (unconfirmed phrases: it started to rain)"
    # the rain seen up by another line: nothing else is open
    out = feed(t, "Rain continues to fall.")
    assert out["weather_may_be"] == [] and out["source"] == "text"
    # a RAM weather wins over the text: no weather is left open
    t.ram_weather("rain", True)
    assert t.export()["weather_may_be"] == []
    # an end not confirmed: the weather up may be gone (None = no weather)
    t = FieldTracker({"field.weather_end.the rain stopped": False})
    assert feed(t, "It started to rain!")["weather_may_be"] == [None]
    assert feed(t, "It started to rain!")["source"] == "text (unconfirmed phrases: the rain stopped)"
    assert feed(t, "The sunlight got bright!")["weather_may_be"] == []
    # the general terrain end (the one false phrase on Seaglass): open only while a terrain is up
    t = FieldTracker({"field.terrain_end.the terrain returned to normal": False})
    assert feed(t, "Wild ZIGZAGOON appeared!")["source"] == "text"
    out = feed(t, "Grass grew to cover\nthe battlefield!")
    assert out["terrain_may_be"] == [None]
    assert out["source"] == "text (unconfirmed phrases: the terrain returned to normal)"
    # no battle_text.json, or every phrase confirmed: today's export
    for check in (None, {"field.weather_start.it started to rain": True}):
        out = feed(FieldTracker(check), "Wild ZIGZAGOON appeared!")
        assert out["source"] == "text" and out["weather_may_be"] == [] and out["terrain_may_be"] == []


def test_a_ram_read_with_no_weather_reopens_the_texts_doubt():
    # RAM read rain; the rain ends by a line this ROM may word otherwise and the word goes 0 (no ram_weather call)
    t = FieldTracker({"field.weather_end.the rain stopped": False})
    t.feed("It started to rain!")
    t.ram_weather("rain", True)
    assert t.export()["weather_may_be"] == []        # the read right before says rain
    t.ram_read = False                               # the next read gave no weather (the actor's `_tracked`)
    assert t.export()["weather_may_be"] == [None]    # the rain may be gone


def test_the_reads_weather_holds_whichever_tracker_exports_first():
    from pipeline.battle.conditions import ConditionsTracker
    t = FieldTracker({"field.weather_end.the rain stopped": False})
    c = ConditionsTracker(t)
    t.feed("It started to rain!")
    t.ram_weather("rain", True)
    c.export()                                       # ConditionsTracker.export exports the field too
    assert t.export()["weather_may_be"] == []


def test_the_other_wording_of_weather_terrain_and_screens_sets_the_same_state():
    for line, weather in (("It's raining!", "rain"), ("It's hailing!", "hail"), ("It's snowing!", "snow"),
                          ("The hail is crashing down!", "hail"),
                          ("Mysterious strong winds are protecting Flying-type Pokémon!", "strong_winds")):
        assert feed(FieldTracker(), line)["weather"] == weather, line
    assert feed(FieldTracker(), "Mist swirled around the battlefield!")["terrain"] == "misty"
    assert feed(FieldTracker(), "The effects of the weather disappeared.")["weather_suppressed"]
    out = feed(FieldTracker(), "Reflect made your team stronger against physical moves!",
               "Light Screen made the opposing team stronger against special moves!",
               "The opposing team cloaked itself in a mystical veil!")
    assert out["side"] == {"you": {"reflect": True}, "foe": {"light_screen": True, "safeguard": True}}
    assert out["counters"]["side"]["you"]["reflect"] == {"elapsed": 0, "lasts": "5 or 8"}


def test_names_and_moves_with_the_new_wordings_words_set_nothing():
    out = feed(FieldTracker(), "Your Kelpie used Reflect!", "The opposing Reflect made a substitute!", "Mist is confused!",
               "The opposing Kelpie used Light Screen!", "Snowing used Mist!", "You encountered a wild Hail!")
    assert out["weather"] is None and out["terrain"] is None and out["side"] == {"you": {}, "foe": {}}


def test_a_terrain_already_up_replaces_another_and_keeps_its_own_count():
    t = FieldTracker()
    assert feed(t, "Grass grew to cover the battlefield!")["terrain"] == "grassy"
    t.end_turn()
    out = feed(t, "The battlefield is covered with grass!")
    assert (out["terrain"], out["counters"]["terrain"]) == ("grassy", {"elapsed": 1, "lasts": "5 or 8"})
    out = feed(t, "Mist swirls around the battlefield!")
    assert (out["terrain"], out["counters"]["terrain"]) == ("misty", {"elapsed": None, "lasts": "unknown"})
    assert feed(t, "The grass disappeared from the battlefield.")["terrain"] == "misty"      # the old one's end
    assert feed(t, "The mist disappeared from the battlefield.")["terrain"] is None
