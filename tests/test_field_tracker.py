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
