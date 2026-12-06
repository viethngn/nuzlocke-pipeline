"""An Egg's hatch (D-164 open item 2), on fake clients: the walk stops with egg_hatching and presses nothing more;
advance_dialog pages "Oh?" and waits through the scene to its nickname question; answer_prompt answers it and reaches
the keyboard; an undiscovered ROM fails safe with the hand steps; the rules log `hatch` and `nickname_missing`."""
import struct
from types import SimpleNamespace as NS

from pipeline.exec.executor import Executor
from pipeline.rom.charmap import encode_text
from pipeline.rom.discover.core import Found
from pipeline.rom.discover.egg_hatch import step_egg_hatch
from pipeline.rom.profile import Profile, Symbol
from pipeline.state.reader import GameState
from tests.test_executor import Sim as WalkSim, make, make_world
from tests.test_nuzlocke_engine import Sink, env, make_engine, mon, st  # noqa: F401 - env is a fixture

GMAIN, MENU, TEXT, WIN = 0x03000100, 0x02000800, 0x02000A00, 0x02000200
OVER, BATTLE, HATCH = 0x08001001, 0x08002001, 0x080AB0C1
QUESTION = "Would you like to nickname the newly\nhatched Wynaut?"


def egg(due=True, hatched=False):
    return NS(personality=77, species=360, level=1, hp=10, max_hp=10, status=0, nickname="Wynaut" if hatched else "EGG",
              is_egg=not hatched, friendship=0 if due else 5)


def profile(discovered=True):
    syms = {n: Symbol(a, 4, ["t"]) for n, a in (("gMain", GMAIN), ("sMenu", MENU), ("gWindows", WIN),
                                                ("gStringVar4", TEXT))}
    sigs = {"overworld": OVER, "battle": BATTLE, "naming_screen": 0x08003001}
    if discovered:
        sigs["egg_hatch"] = HATCH
    return Profile(rom_id="t", sha1="", base="x", layout="expansion", symbols=syms, mode_signatures=sigs)


class Game:
    """"Oh?" -> fade -> hatch scene (SCENE_FRAMES) -> the YES/NO question -> keyboard (A) or field (B)."""
    SCENE_FRAMES = 500

    def __init__(self, phase="oh"):
        self.phase, self.cursor, self.frames, self.presses, self.blind = phase, 0, 0, [], []

    def press(self, seq):
        k = seq[0].keys[0]
        self.presses.append(k)
        if self.phase == "oh" and k == "A":
            self.phase, self.frames = "fade", 0
        elif self.phase == "question" and k == "Up":
            self.cursor = 0
        elif self.phase == "question" and k == "A" and self.cursor == 0:
            self.phase = "keyboard"
        elif self.phase == "question" and k == "B":
            self.phase = "field"
        else:
            self.blind.append((self.phase, k))           # a press on a screen the test did not expect

    def advance(self, n):
        self.frames += n
        if self.phase == "fade" and self.frames >= 40:
            self.phase, self.frames = "scene", 0
        elif self.phase == "scene" and self.frames >= self.SCENE_FRAMES:
            self.phase = "question"

    def read(self, a, n):
        cb2 = {"oh": OVER, "fade": OVER, "field": OVER, "keyboard": 0x08003001}.get(self.phase, HATCH)
        q = self.phase == "question"
        wins = bytearray(b"\xff" * 12 * 32)
        if q:
            wins[12:17] = bytes([0, 1, 1, 6, 4])         # window 1: the YES/NO box, 4 tiles high
        mem = {GMAIN: struct.pack("<II", 0, cb2), MENU: bytes([0, 0, self.cursor, 0, 1, 1]) + bytes(6),
               TEXT: encode_text(QUESTION if self.phase in ("scene", "question") else "Oh?").ljust(0x100, b"\xff"),
               WIN: bytes(wins)}
        for base, d in mem.items():
            if base <= a and a + n <= base + len(d):
                return d[a - base:a - base + n]
        raise AssertionError(hex(a))

    def state(self, c, p):
        mode = {"oh": "dialogue", "fade": "dialogue", "field": "overworld"}.get(self.phase, "unknown")
        hatched = self.phase not in ("oh", "fade")
        return GameState(frame=0, mode=mode, map_group=0, map_num=0, x=0, y=0,
                         text="Oh?" if self.phase == "oh" else "", party=[egg(hatched=hatched)])


def ex(game, discovered=True):
    e = Executor(game, profile(discovered), None, reader=game.state)
    e._naming_cache = NS(on_keyboard=lambda: game.phase == "keyboard")
    return e


# -- the walk --------------------------------------------------------------------------------------------------------
def _walk_into_hatch(party):
    sim = WalkSim(make_world())
    sim.s.party = party

    def hook(sim, key):
        sim.step(key)
        if sim.s.x == 2:
            sim.s.mode, sim.s.text = "dialogue", "Oh?"
        return True

    sim.hook = hook
    return sim


def test_a_walk_into_a_hatch_stops_with_egg_hatching_and_presses_nothing_more():
    sim = _walk_into_hatch([egg()])
    r = make(sim).walk_to(4, 0)
    assert r["status"] == "interrupted" and r["reason"] == "egg_hatching"
    assert sim.presses == ["Right", "Right"]                     # the two steps, nothing on "Oh?"
    assert "advance_dialog" in r["hint"] and "answer_prompt" in r["hint"]
    assert "nuz discover" in r["hint"]                           # this profile has no egg_hatch: the hand steps too


def test_an_oh_without_an_egg_due_is_plain_dialogue():
    for party in ([egg(due=False)], []):
        r = make(_walk_into_hatch(party)).walk_to(4, 0)
        assert r["reason"] == "dialogue", party


# -- advance_dialog and answer_prompt, discovered ----------------------------------------------------------------------
def test_advance_dialog_pages_oh_waits_through_the_scene_and_stops_at_the_question():
    g = Game()
    r = ex(g).advance_dialog()
    assert r["status"] == "interrupted" and r["reason"] == "hatch_nickname_prompt"
    assert g.presses == ["A"] and g.blind == []                  # A on "Oh?" only, nothing in the scene
    assert "answer_prompt" in r["hint"] and "nickname" in r["hint"]


def test_answer_yes_reaches_the_keyboard():
    g = Game("question")
    g.cursor = 1                                                 # on NO: Up first, read back
    r = ex(g).answer_prompt("yes")
    assert r["status"] == "interrupted" and r["reason"] == "naming_keyboard" and "nickname(" in r["hint"]
    assert g.presses == ["Up", "A"] and g.blind == []


def test_answer_no_goes_back_to_the_field_and_says_the_rule():
    g = Game("question")
    r = ex(g).answer_prompt("no")
    assert r["status"] == "done" and g.presses == ["B"] and "nickname" in r["hint"]


def test_answer_prompt_presses_nothing_while_the_scene_plays():
    g = Game("scene")
    r = ex(g).answer_prompt("yes")
    assert r["status"] == "failed" and r["reason"] == "no_prompt" and g.presses == []
    assert "advance_dialog" in r["hint"]


def test_a_scene_that_never_asks_stops_bounded():
    g = Game()
    g.SCENE_FRAMES = 10 ** 9
    r = ex(g).advance_dialog()
    assert r["reason"] == "egg_hatching" and g.presses == ["A"] and g.blind == []


# -- undiscovered: fail safe ------------------------------------------------------------------------------------------
def test_undiscovered_rom_stops_at_the_scene_with_the_hand_steps():
    g = Game()
    r = ex(g, discovered=False).advance_dialog()
    assert r["status"] == "interrupted" and r["reason"] == "egg_hatching"
    assert g.presses == ["A"] and g.blind == []
    assert "press_buttons A" in r["hint"] and "nuz discover" in r["hint"]
    g = Game("question")
    r = ex(g, discovered=False).answer_prompt("yes")
    assert r["status"] == "failed" and r["reason"] == "not_discovered" and g.presses == []
    assert "press_buttons A" in r["hint"]


# -- the discovery step -----------------------------------------------------------------------------------------------
def _found():
    out = Found()
    for n, a in (("gMain", GMAIN), ("sMenu", MENU), ("gWindows", WIN), ("gStringVar4", TEXT)):
        out.symbols[n] = Symbol(a, 4, ["t"])
    out.mode_signatures.update({"overworld": OVER, "battle": BATTLE})
    return out


def test_discovery_records_the_scene_at_the_question_and_presses_nothing():
    g = Game("question")
    g.press = None                                              # any press raises
    out = _found()
    assert step_egg_hatch(g, lambda q: "", out) and out.mode_signatures["egg_hatch"] == HATCH
    assert out.mechanics["egg_hatch"]["kind"] == "verified"


def test_discovery_writes_nothing_off_the_question():
    for phase in ("scene", "oh", "field"):
        out = _found()
        assert not step_egg_hatch(Game(phase), lambda q: "", out), phase
        assert "egg_hatch" not in out.mode_signatures and "egg_hatch" in out.pending


# -- the rules --------------------------------------------------------------------------------------------------------
def test_a_gift_without_a_nickname_is_noted_until_named(env):
    eng, s = make_engine(env), Sink()
    eng.after("advance_dialog", {}, {}, st(party=[]), st(party=[mon(100, 1, nick="Bulbasaur")]), [], s)
    assert [c[1]["note"] for c in s.of("rule_note")] == ["nickname_missing"]
    assert eng.ledger.summary()["unnamed"] == [1]
    eng.ledger.apply({"id": "e9", "type": "nickname", "data": {"personality": 100, "species": 1, "name": "Bowline"}})
    assert "unnamed" not in eng.ledger.summary()
    s2 = Sink()                                       # a gift that comes with its own name gets no note
    make_engine(env).after("advance_dialog", {}, {}, st(party=[]), st(party=[mon(5, 10, nick="Gale")]), [], s2)
    assert not s2.of("rule_note")


def test_an_egg_gift_then_its_hatch(env):
    eng, s = make_engine(env), Sink()
    starter, e = mon(100, 1, nick="Bowline"), mon(77, 10, level=1, nick="EGG")
    e.is_egg = True
    eng.after("advance_dialog", {}, {}, st(party=[starter]), st(party=[starter]), [], s)
    eng.after("advance_dialog", {}, {}, st(party=[starter]), st(party=[starter, e]), [], s)
    gift = s.of("gift")[-1][1]
    assert gift["egg"] is True and gift["personality"] == 77
    assert not [c for c in s.of("rule_note") if c[1].get("personality") == 77]     # an Egg cannot be named yet
    area = eng.ledger.party_mons[77]["area_key"]
    hatched = mon(77, 10, level=1, nick="PIDGEY")                                    # only its species name
    eng.after("advance_dialog", {}, {}, st(party=[starter, e]), st("unknown", party=[starter, hatched]), [], s)
    (h,) = s.of("hatch")
    assert h[1]["personality"] == 77 and h[1]["species"] == 10 and h[2] is True      # with a screenshot
    notes = [c[1] for c in s.of("rule_note") if c[1].get("personality") == 77]
    assert [n["note"] for n in notes] == ["nickname_missing"]
    rec = eng.ledger.party_mons[77]
    assert rec["via"] == "gift" and rec["area_key"] == area and rec["egg"] is False   # received where the Egg was
    eng.after("advance_dialog", {}, {}, st(party=[starter, hatched]), st(party=[starter, hatched]), [], s)
    assert len(s.of("hatch")) == 1                                                   # once
    assert eng.check("nickname", {"name": "Bowline"}, st(party=[starter, hatched])).startswith("rule_blocked")


def test_vanilla_huh_is_a_hatch_only_with_an_egg_due():
    from pipeline.exec.hatch import looks_like_hatch
    assert looks_like_hatch("Huh?", [egg(due=True)], [egg(due=True)])            # pret pokeemerald's hatch message
    assert not looks_like_hatch("Huh?", [egg(due=False)], [egg(due=False)])
