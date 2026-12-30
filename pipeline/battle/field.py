"""FieldTracker: weather, terrain, screens and Trick Room from battle text (D-061).

The weather comes from `gBattleWeather` once discovery found it (`weather_from_ram`, it wins); otherwise,
and for the rest of the field, the source is the battle text, which announces every start and end.
`FieldTracker.feed(text)` updates the field from one text line;
`end_turn()` advances the turn counters; `export()` gives the dict `BattleState.field` expects
(`source: "text"`; `"text (unconfirmed phrases: ...)"` while a phrase the ROM's battle strings do not confirm
leaves the weather or terrain open, with the states it may be in under `weather_may_be` / `terrain_may_be`). Every phrase carries the ROM fragment it was confirmed against
(`rom`, the longest placeholder-free piece of the string as stored in Seaglass 3.0, with `\\n` for
a line break) or None when it is only a fallback for a hack or expansion wording that Seaglass
does not contain. `tests/test_field_phrases_rom.py` re-checks every `rom` fragment against the ROM.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from pipeline.battle.mechanics import weather_bits

# Side words in the rendered text. The ROM builds side names from placeholders ("Ally"/"Foe",
# "Your team"/"The foe's"), so both wordings are accepted.
FOE_WORDS = ("foe", "opposing", "enemy")
YOU_WORDS = ("your", "ally")
SCREENS = ("reflect", "light_screen", "aurora_veil", "tailwind", "safeguard", "mist")
SCREEN_WORDS = {"reflect": "reflect", "light screen": "light_screen", "aurora veil": "aurora_veil",
                "tailwind": "tailwind", "safeguard": "safeguard", "mist": "mist"}
LASTS = {"reflect": "5 or 8", "light_screen": "5 or 8", "aurora_veil": "5 or 8", "tailwind": "4",
         "safeguard": "5", "mist": "5"}


@dataclass(frozen=True)
class Phrase:
    kind: str          # weather_start | weather_continue | weather_suppressed | weather_end | terrain_start
    #                    | terrain_continue | terrain_end | screen_start | screen_end | trick_start | trick_end | clear_screens
    match: str         # lowercase substring of the whitespace-normalised line
    value: str | None  # weather / terrain / screen name
    lasts: str | None  # "5", "5 or 8", "4" or "permanent"
    rom: str | None    # ROM fragment this was confirmed against (None = fallback only)
    also: tuple = ()   # extra substrings that must all be present


P = Phrase
PHRASES: tuple[Phrase, ...] = (
    # -- weather start
    P("weather_start", "it started to rain", "rain", "5 or 8", "It started to rain!"),
    P("weather_start", "a downpour started", "rain", "5 or 8", "A downpour started!"),
    P("weather_start", "made it rain", "rain", "5", "made it rain!"),
    P("weather_start", "sunlight got bright", "sun", "5 or 8", "The sunlight got bright!"),
    P("weather_start", "sunlight turned harsh", "sun", "5 or 8", None),
    P("weather_start", "intensified the sun", "sun", "5", None),
    P("weather_start", "a sandstorm brewed", "sand", "5 or 8", "A sandstorm brewed!"),
    P("weather_start", "a sandstorm kicked up", "sand", "5 or 8", "A sandstorm kicked up!"),
    P("weather_start", "whipped up a sandstorm", "sand", "5", None),
    P("weather_start", "started to hail", "hail", "5 or 8", "It started to hail!"),
    P("weather_start", "started to snow", "snow", "5 or 8", "It started to snow!"),
    P("weather_start", "made it hail", "hail", "5", None),
    P("weather_start", "made it snow", "snow", "5", None),
    P("weather_start", "sunlight turned extremely harsh", "harsh_sun", "permanent",
      "The sunlight turned\\nextremely harsh!"),
    P("weather_start", "heavy rain began to fall", "heavy_rain", "permanent",
      "A heavy rain began to fall!"),
    P("weather_start", "mysterious air current is protecting", "strong_winds", "permanent",
      "A mysterious air current is\\nprotecting Flying-type Pokémon!"),
    P("weather_start", "strong winds are protecting", "strong_winds", "permanent", None),
    # -- weather already up (battle start, or the end-of-turn upkeep line)
    P("weather_continue", "rain continues to fall", "rain", None, "Rain continues to fall."),
    P("weather_continue", "the downpour continues", "rain", None, "The downpour continues."),
    P("weather_continue", "the sunlight is strong", "sun", None, "The sunlight is strong."),
    P("weather_continue", "the sandstorm rages", "sand", None, "The sandstorm rages."),
    P("weather_continue", "it is raining", "rain", None, "It is raining."),
    P("weather_continue", "sandstorm is raging", "sand", None, "A sandstorm is raging."),
    P("weather_continue", "it is hailing", "hail", None, None),     # expansion wording; not in the ROM checked
    #                                                                  by test_field_phrases_rom
    P("weather_continue", "it is snowing", "snow", None, None),
    P("weather_continue", "hail continues to fall", "hail", None, "Hail continues to fall."),
    P("weather_continue", "snow continues to fall", "snow", None, "Snow continues to fall."),
    P("weather_continue", "it's raining", "rain", None, None),
    P("weather_continue", "it's hailing", "hail", None, None),
    P("weather_continue", "it's snowing", "snow", None, None),
    P("weather_continue", "hail is crashing down", "hail", None, None),
    P("weather_continue", "the sunlight is harsh", "sun", None, None),
    # -- Cloud Nine / Air Lock: the weather stays up but has no effect while the holder is in
    P("weather_suppressed", "the effects of weather disappeared", None, None,
      "The effects of weather\\ndisappeared."),
    P("weather_suppressed", "the effects of the weather disappeared", None, None, None),
    # -- weather end
    P("weather_end", "the rain stopped", "rain", None, "The rain stopped."),
    P("weather_end", "the sunlight faded", "sun", None, "The sunlight faded."),
    P("weather_end", "the sandstorm subsided", "sand", None, "The sandstorm subsided."),
    P("weather_end", "the hail stopped", "hail", None, "The hail stopped."),
    P("weather_end", "the snow stopped", "snow", None, "The snow stopped."),
    P("weather_end", "extreme sunlight faded", "harsh_sun", None, "The extreme sunlight faded."),
    P("weather_end", "harsh sunlight faded", "harsh_sun", None, None),
    P("weather_end", "heavy rain has lifted", "heavy_rain", None, "The heavy rain has lifted!"),
    P("weather_end", "strong winds have dissipated", "strong_winds", None,
      "The mysterious strong winds\\nhave dissipated!"),
    # -- terrain
    P("terrain_start", "electric current runs across", "electric", "5 or 8",
      "An electric current runs across\\nthe battlefield!"),
    P("terrain_start", "electric current ran across", "electric", "5 or 8", None),
    P("terrain_start", "grass grew to cover", "grassy", "5 or 8", "Grass grew to cover\\nthe battlefield!"),
    P("terrain_start", "mist swirled about", "misty", "5 or 8", "Mist swirled about\\nthe battlefield!"),
    P("terrain_start", "mist swirled around", "misty", "5 or 8", None),
    P("terrain_start", "the battlefield got weird", "psychic", "5 or 8", "The battlefield got weird!"),
    # -- terrain already up at battle start (1.15.2)
    P("terrain_continue", "electric current is running across", "electric", None, None),
    P("terrain_continue", "the battlefield is covered with grass", "grassy", None, None),
    P("terrain_continue", "mist swirls around the battlefield", "misty", None, None),
    P("terrain_continue", "the battlefield seems weird", "psychic", None, None),
    P("terrain_end", "the electricity disappeared", "electric", None,
      "The electricity disappeared\\nfrom the battlefield."),
    P("terrain_end", "the grass disappeared", "grassy", None, "The grass disappeared\\nfrom the battlefield."),
    P("terrain_end", "the mist disappeared", "misty", None, "The mist disappeared\\nfrom the battlefield."),
    P("terrain_end", "the weirdness disappeared", "psychic", None,
      "The weirdness disappeared\\nfrom the battlefield."),
    P("terrain_end", "the terrain returned to normal", None, None, "The terrain returned to\\nnormal!"),
    # -- screens (the side comes from the Ally/Foe or Your team/Opposing wording on the line)
    P("screen_start", "reflect", "reflect", LASTS["reflect"], "raised DEFENSE!", ("raised defense",)),
    P("screen_start", "light screen", "light_screen", LASTS["light_screen"], "raised SP. DEF!",
      ("raised sp. def",)),
    P("screen_start", "reflect made", "reflect", LASTS["reflect"], None, ("stronger",)),
    P("screen_start", "light screen made", "light_screen", LASTS["light_screen"], None, ("stronger",)),
    P("screen_start", "aurora veil", "aurora_veil", LASTS["aurora_veil"], None, ("made",)),
    P("screen_start", "party is covered by a veil", "safeguard", LASTS["safeguard"],
      "party is covered\\nby a veil!"),
    P("screen_start", "cloaked itself in a mystical veil", "safeguard", LASTS["safeguard"], None),
    P("screen_start", "shrouded in mist", "mist", LASTS["mist"], "became\\nshrouded in MIST!"),
    P("screen_start", "tailwind blew from behind", "tailwind", LASTS["tailwind"],
      "The tailwind blew from\\nbehind"),
    P("screen_end", "no longer protected by safeguard", "safeguard", None,
      "party is no longer\\nprotected by Safeguard!"),
    P("screen_end", "tailwind petered out", "tailwind", None, "team's tailwind\\npetered out!"),
    P("screen_end", "wore off", None, None, "wore off!"),      # "<side>'s Reflect wore off!"
    P("screen_end", "stopped working", None, None, "stopped working!"),  # Brick Break and co
    P("clear_screens", "all screens on the field were cleansed", None, None,
      "All screens on the field were\\ncleansed!"),
    # -- Trick Room
    P("trick_start", "twisted the dimensions", None, "5", "twisted\\nthe dimensions!"),
    P("trick_start", "the dimensions were twisted", None, "5", "The dimensions were\\ntwisted!"),
    P("trick_end", "twisted dimensions returned to normal", None, None,
      "The twisted dimensions returned to\\nnormal!"),
)


def _copy(c: dict | None) -> dict | None:
    return dict(c) if c else None


def normalize(text: str) -> str:
    return " ".join(text.lower().split())


def turns_left(counter: dict | None) -> list[int] | None:
    """Turns a counter may still have, one per length its effect can have, shortest first; 0 = that length has passed.
    None: the start was not seen or the length is not known."""
    if not counter or counter["elapsed"] is None:
        return None
    return [max(int(n) - counter["elapsed"], 0) for n in re.findall(r"\d+", counter["lasts"])] or None


def _may_be_over(counter: dict | None) -> bool:
    """Its shortest length has passed: the end line may have been missed (a page can go by unread)."""
    left = turns_left(counter)
    return left is not None and left[0] == 0


def line_side(t: str) -> str | None:
    """"you" / "foe" from the side words on one normalised line; foe words win ("your foe")."""
    words = set(re.findall(r"[a-z']+", t))
    if any(w.rstrip("'s") in FOE_WORDS or w in FOE_WORDS for w in words):
        return "foe"
    if any(w in YOU_WORDS or w.rstrip("'s") in YOU_WORDS for w in words):
        return "you"
    return None


class FieldTracker:
    def __init__(self, phrase_check: dict | None = None) -> None:
        # battle_text.json's phrase_check: a phrase whose `rom` fragment is false there may print otherwise on this
        # ROM, so its weather / terrain change can go unseen; null there = the ROM never prints it.
        # None (no file): every phrase counts as confirmed
        self.phrase_check = phrase_check or {}
        self.reset()

    def reset(self) -> None:
        self.weather: str | None = None
        self.terrain: str | None = None
        self.trick_room: bool | None = None
        self.side: dict[str, dict] = {"you": {}, "foe": {}}
        self.counters: dict = {"weather": None, "terrain": None, "trick_room": None,
                               "side": {"you": {}, "foe": {}}}
        self.seen = False          # any battle line fed since reset
        self.upkeep = False        # this turn printed the weather's upkeep line
        self.upheld = False        # the turn just ended did: the weather is up now, whatever its count
        self.ram = False           # the weather was read from gBattleWeather since reset
        self.ram_read = False      # the latest read gave a weather the tracker took (the actor resets it per read)
        self.ram_error: str | None = None   # why the last gBattleWeather read failed (text was used)
        # shortcut: a holder leaving is not tracked, so it stays set for the battle; the preview treats it as
        # "weather may or may not apply".
        self.weather_suppressed = False
        self.unmatched: list[str] = []   # lines with field-ish words but no phrase (for the log)

    # -- counters
    @staticmethod
    def _counter(lasts: str | None, elapsed: int | None = 0) -> dict:
        return {"elapsed": elapsed, "lasts": lasts or "unknown"}

    def end_turn(self) -> None:
        """One full turn passed: advance every counter with a known start, and end each screen and Trick Room whose
        longest length has passed (its end line was missed). Weather and terrain stay, in doubt (`_may_be`): an
        ability's weather has no end on some ROMs."""
        self.upheld, self.upkeep = self.upkeep, False

        def bump(c):
            if c and c["elapsed"] is not None:
                c["elapsed"] += 1
        bump(self.counters["weather"])
        bump(self.counters["terrain"])
        bump(self.counters["trick_room"])
        for s in ("you", "foe"):
            for n, c in list(self.counters["side"][s].items()):
                bump(c)
                if not any(turns_left(c) or [1]):
                    del self.side[s][n], self.counters["side"][s][n]
        if not any(turns_left(self.counters["trick_room"]) or [1]):
            self.trick_room = self.counters["trick_room"] = None

    def ram_weather(self, w: str, verified: bool) -> None:
        """gBattleWeather's weather: it wins over the text when its bit layout is `verified` (the profile's
        `weather_bits`), else it only fills a weather the text has not seen. The counter is the text's while they
        agree."""
        if not verified and self.weather not in (None, w):
            return
        self.ram = self.ram_read = True
        if self.weather != w:
            self.weather = w
            self.counters["weather"] = self._counter(None, None)

    # -- feed
    def feed(self, text: str) -> list[str]:
        """Apply every phrase found in `text`; returns the changes made (for the log)."""
        t = normalize(text)
        changes: list[str] = []
        if not t:
            return changes
        self.seen = True
        hit = False
        for p in PHRASES:
            if p.match not in t or not all(a in t for a in p.also):
                continue
            hit = True
            ch = self._apply(p, t)
            if ch:
                changes.append(ch)
        if not hit and re.search(r"weather|terrain|screen|rain|sandstorm|hail|snow|sunlight|dimension", t):
            if t not in self.unmatched:
                self.unmatched.append(t)
        return changes

    def _apply(self, p: Phrase, t: str) -> str | None:
        k = p.kind
        if k == "weather_start":
            self.weather = p.value
            self.counters["weather"] = self._counter(p.lasts)
            return f"weather {p.value}"
        if k == "weather_continue":
            self.upkeep = True
            if self.weather != p.value:
                self.weather = p.value
                self.counters["weather"] = self._counter(None, None)   # start unseen
                return f"weather {p.value} (already up)"
            c = self.counters["weather"]
            if turns_left(c):      # drop the lengths over by now even for a start after a turn's upkeep
                c["lasts"] = " or ".join(n for n in re.findall(r"\d+", c["lasts"])
                                         if int(n) > c["elapsed"]) or "unknown"
            return None
        if k == "weather_suppressed":
            self.weather_suppressed = True
            return "weather suppressed"
        if k == "weather_end":
            self.upkeep = self.upheld = False
            if self.weather is None:
                return None
            self.weather, self.counters["weather"] = None, None
            return "weather ended"
        if k == "terrain_start":
            self.terrain = p.value
            self.counters["terrain"] = self._counter(p.lasts)
            return f"terrain {p.value}"
        if k == "terrain_continue":
            if self.terrain != p.value:
                self.terrain = p.value
                self.counters["terrain"] = self._counter(None, None)   # start unseen
                return f"terrain {p.value} (already up)"
            return None
        if k == "terrain_end":
            if p.value is not None and self.terrain not in (None, p.value):
                return None
            had = self.terrain
            self.terrain, self.counters["terrain"] = None, None
            return "terrain ended" if had else None
        if k == "trick_start":
            self.trick_room = True
            self.counters["trick_room"] = self._counter(p.lasts)
            return "trick room"
        if k == "trick_end":
            self.trick_room, self.counters["trick_room"] = None, None
            return "trick room ended"
        if k == "clear_screens":
            for s in ("you", "foe"):
                self.side[s].clear()
                self.counters["side"][s].clear()
            return "screens cleared"
        # screens
        who = line_side(t)
        if k == "screen_start":
            if who is None:
                return None
            self.side[who][p.value] = True
            self.counters["side"][who][p.value] = self._counter(p.lasts)
            return f"{who} {p.value}"
        if k == "screen_end":
            names = [p.value] if p.value else [v for w, v in SCREEN_WORDS.items() if w in t]
            if not names or who is None:
                return None
            out = []
            for n in names:
                if self.side[who].pop(n, None):
                    self.counters["side"][who].pop(n, None)
                    out.append(f"{who} {n} ended")
            return ", ".join(out) or None
        return None

    def _may_be(self, kind: str, now: str | None) -> tuple[list, list[str]]:
        """(the other states `kind` (weather / terrain) may be in, None = none up; the unconfirmed phrases behind
        them): a start of another value, or an end of the one up, that this ROM may word unseen; none too once the
        shortest length of the one up has passed."""
        over = now is not None and _may_be_over(self.counters[kind]) and not (kind == "weather" and self.upheld)
        alts, names = [None] if over else [], []
        for p in PHRASES:
            if not p.rom or self.phrase_check.get(f"field.{p.kind}.{p.match}") is not False:
                continue
            if p.kind in (f"{kind}_start", f"{kind}_continue") and p.value != now:
                alt = p.value
            elif p.kind == f"{kind}_end" and now is not None and p.value in (None, now):
                alt = None
            else:
                continue
            names.append(p.match)
            if alt not in alts:
                alts.append(alt)
        return alts, names

    # -- export
    def export(self) -> dict:
        counters = {
            "weather": _copy(self.counters["weather"]), "terrain": _copy(self.counters["terrain"]),
            "trick_room": _copy(self.counters["trick_room"]),
            "side": {s: {n: dict(c) for n, c in self.counters["side"][s].items()}
                     for s in ("you", "foe")},
        }
        # a read with no weather (word 0, or a bit the profile does not map) leaves the text's doubt open: the actor's
        # `_tracked` sets ram_read on every read, so any number of exports (ConditionsTracker's too) see that read
        weather_may_be, w_names = self._may_be("weather", self.weather) if self.seen and not self.ram_read else ([], [])
        terrain_may_be, t_names = self._may_be("terrain", self.terrain) if self.seen else ([], [])
        unconfirmed = ", ".join(w_names + t_names)
        over = {s: [n for n, c in self.counters["side"][s].items() if _may_be_over(c)] for s in ("you", "foe")}
        return {"weather": self.weather, "terrain": self.terrain, "trick_room": self.trick_room,
                # a screen that may be over is taken as whichever is worse for us: ours as over, the foe's as up
                "side": {"you": {n: v for n, v in self.side["you"].items() if n not in over["you"]},
                         "foe": dict(self.side["foe"])},
                "screens_may_be_over": over,
                "known": self.seen or self.ram,
                "source": (f"text (unconfirmed phrases: {unconfirmed})" if unconfirmed else "text") if self.seen
                else "ram" if self.ram else "none",
                "weather_may_be": weather_may_be, "terrain_may_be": terrain_may_be,
                "counters": counters, "weather_suppressed": self.weather_suppressed, "ram_error": self.ram_error}


def weather_from_ram(client, profile) -> str | None:
    """The battle weather in gBattleWeather, by the profile's `weather_bits` (only the weathers verified on that ROM)
    or the engine's (mechanics.weather_bits); None when the profile has no such symbol, the word is 0 or its set bit is not in the
    profile's map: None leaves the text's weather as it is, never "no weather"."""
    sym = profile.symbols.get("gBattleWeather") if profile is not None else None
    if sym is None or not sym.evidence:
        return None
    word = int.from_bytes(client.read(sym.addr, sym.size), "little")
    bits = profile.mechanics.get("weather_bits")
    names = {int(b): n for b, n in bits.items()} if bits else weather_bits(profile)
    return next((names[b] for b in sorted(names) if word >> b & 1), None)
