import struct
from types import SimpleNamespace as NS

from pipeline.battle.screen import read_screen
from pipeline.battle.seats import BATTLE_TYPE_INGAME_PARTNER
from pipeline.battle.state import read_battle, read_field
from pipeline.rom.charmap import encode_text
from pipeline.rom.profile import Profile, Symbol

OVER, BATTLE, ACT, MOVE = 0x08001001, 0x08002001, 0x0805CD35, 0x0805D5CD
LAY = {"species": 0, "attack": 2, "defense": 4, "speed": 6, "spAttack": 8, "spDefense": 10,
       "moves": 12, "ivs": 20, "statStages": 24, "ability": 32, "types": 34, "pp": 37,
       "hp": 42, "level": 44, "maxHP": 46, "item": 48, "nickname": 50, "personality": 76,
       "status1": 80, "status2": 84, "otId": 88, "stats": 2}
STRIDE = 0x60
BM, GMAIN, CTRL, ACURS, MCURS, TEXT = 0x02000360, 0x03001000, 0x03002244, 0x02000834, 0x02000838, 0x020000CC
MENU, WINS = 0x02018AD4, 0x0203B9C0


def sym(a, n=4):
    return Symbol(addr=a, size=n, evidence=["t"])


def profile(**kw):
    s = {"gBattleMons": sym(BM, 384), "gMain": sym(GMAIN, 1084), "gBattlerControllerFuncs": sym(CTRL, 16),
         "gActionSelectionCursor": sym(ACURS, 1), "gMoveSelectionCursor": sym(MCURS, 1),
         "gDisplayedStringBattle": sym(TEXT, 400), "sMenu": sym(MENU, 12), "gWindows": sym(WINS, 384)}
    return Profile(rom_id="t", sha1="", base="x", layout="expansion", symbols=s,
                   mode_signatures={"overworld": OVER, "battle": BATTLE},
                   layouts={"BattlePokemon": dict(LAY), "BattlePokemon.stride": STRIDE},
                   battle_signatures={"action_menu": ACT, "move_menu": MOVE}, **kw)


def mon(species=263, level=5, hp=18, max_hp=20, moves=(10, 45, 0, 0), pp=(32, 40, 0, 0), types=(11, 11, 10),
        stages=(6,) * 8, status1=0, status2=0, personality=0x12345603, ivs=(1, 2, 3, 4, 5, 6), item=0, ability=66):
    b = bytearray(STRIDE)
    struct.pack_into("<H", b, 0, species)
    for k, v in zip(("attack", "defense", "speed", "spAttack", "spDefense"), (11, 9, 12, 13, 10)):
        struct.pack_into("<H", b, LAY[k], v)
    for i, m in enumerate(moves):
        struct.pack_into("<H", b, LAY["moves"] + 2 * i, m)
    packed = sum(v << (5 * i) for i, v in enumerate(ivs))
    struct.pack_into("<I", b, LAY["ivs"], packed)
    b[LAY["statStages"]:LAY["statStages"] + 8] = bytes(stages)
    struct.pack_into("<H", b, LAY["ability"], ability)
    b[LAY["types"]:LAY["types"] + 3] = bytes(types)
    b[LAY["pp"]:LAY["pp"] + 4] = bytes(pp)
    struct.pack_into("<H", b, LAY["hp"], hp)
    b[LAY["level"]] = level
    struct.pack_into("<H", b, LAY["maxHP"], max_hp)
    struct.pack_into("<H", b, LAY["item"], item)
    b[LAY["nickname"]:LAY["nickname"] + 12] = encode_text("Hotwings").split(b"\xff")[0].ljust(12, b"\xff")
    struct.pack_into("<I", b, LAY["personality"], personality)
    struct.pack_into("<I", b, LAY["status1"], status1)
    struct.pack_into("<I", b, LAY["status2"], status2)
    return bytes(b)


class Tables:
    def species(self, i):
        return NS(name=f"Sp{i}", gender_ratio=127 if i == 263 else 255)

    def move(self, i):
        return NS(name=f"Mv{i}", type=11, category=1, power=40, accuracy=100)

    def ability(self, i):
        return NS(name=f"Ab{i}")

    def item(self, i):
        return NS(name=f"It{i}")


class Fake:
    def __init__(self, cb2=BATTLE, ctrl=ACT, m0=None, m1=None, menu_win=0xFF, win_bg=0xFF, text="Hi"):
        self.trips = 0
        self.mem = {
            GMAIN: struct.pack("<II", 0, cb2),
            BM: (m0 or mon(species=255)) + (m1 or mon()) + bytes(2 * STRIDE),
            CTRL: struct.pack("<I", ctrl) + bytes(12), ACURS: b"\x01", MCURS: b"\x02",
            TEXT: encode_text(text).ljust(400, b"\xff"),
            MENU: bytes([0, 0, 0, 0, 0, menu_win]) + bytes(6),
        }
        wins = bytearray(b"\xff" * 0 + bytes(384))
        wins[menu_win * 12 if menu_win < 32 else 0] = win_bg
        self.mem[WINS] = bytes(wins)

    def read_many(self, ranges):
        self.trips += 1
        out = []
        for a, n in ranges:
            for base, d in self.mem.items():
                if base <= a and a + n <= base + len(d):
                    out.append(d[a - base:a - base + n])
                    break
            else:
                raise AssertionError(f"unmapped {a:#x}+{n}")
        return out


def test_battle_mon_decode():
    c = Fake(m0=mon(species=255, status1=(1 << 7) | (3 << 8), status2=(1 << 24) | 2, item=7, stages=(6, 8, 6, 3, 6, 6, 6, 6)))
    st = read_battle(c, profile(), Tables())
    p, f = st.player, st.foe
    assert (p.species_id, p.level, p.hp, p.max_hp) == (255, 5, 18, 20)
    assert p.types == ["Fire"] and p.ability == "Ab66" and p.item == "It7"
    assert p.stats == {"atk": 11, "def": 9, "spe": 12, "spa": 13, "spd": 10}
    assert p.moves[0] == {"id": 10, "name": "Mv10", "pp": 32, "type": "Fire", "category": "Special",
                          "power": 40, "accuracy": 100}
    assert len(p.moves) == 2
    assert p.status == {"name": "tox", "sleep_turns": 0, "toxic_counter": 3}
    assert p.volatile["substitute"] and p.volatile["confusion_turns"] == 2 and not p.volatile["flinched"]
    assert p.gender is None
    assert p.ivs == {"hp": 1, "atk": 2, "def": 3, "spe": 4, "spa": 5, "spd": 6}
    assert p.nickname == "Hotwings"
    assert f.species_id == 263 and f.name == "Sp263" and f.gender == "F"  # 0x03 < 127
    assert f.nature == "Naughty"  # 0x12345603 % 25 == 4
    assert st.field["known"] is False and st.is_trainer is None
    assert c.trips == 1


def test_gender_male_and_dual_type():
    c = Fake(m1=mon(personality=0x12345600 | 0xC0, types=(11, 3, 3)))
    f = read_battle(c, profile(), Tables()).foe
    assert f.gender == "M" and f.types == ["Fire", "Flying"]


def test_boosts_centered():
    c = Fake(m1=mon(stages=(6, 12, 0, 6, 7, 5, 6, 9)))
    b = read_battle(c, profile(), Tables()).foe.boosts
    assert b == {"atk": 6, "def": -6, "spe": 0, "spa": 1, "spd": -1, "acc": 0, "eva": 3}


def test_phase_from_signatures():
    """The phase rule lives in screen.read_screen only (read_battle reads the battlers)."""
    pr = profile()
    assert read_screen(Fake(ctrl=ACT), pr).phase == "action_menu"
    assert read_screen(Fake(ctrl=MOVE), pr).phase == "move_menu"
    assert read_screen(Fake(ctrl=0x080666D1), pr).phase == "busy"
    busy = Fake(ctrl=0x080666D1, menu_win=3, win_bg=2, text="Hotwings used\nScratch!")
    assert read_screen(busy, pr).phase == "busy" and busy.trips == 1
    q = "Hotwings is trying to learn Ember.\nBut Hotwings can't learn more than four moves!\nDelete a move to make room for Ember?"
    assert read_screen(Fake(ctrl=0x080666D1, text=q), pr).phase == "prompt"
    assert read_screen(Fake(ctrl=ACT, text=q), pr).phase == "action_menu"
    assert read_battle(Fake(cb2=OVER, ctrl=ACT), pr, Tables(), was_in_battle=True) is not None


def test_none_outside_battle():
    assert read_battle(Fake(cb2=OVER), profile(), Tables()) is None
    assert read_battle(Fake(cb2=0x08009999), profile(), Tables(), was_in_battle=True) is None
    assert read_battle(Fake(m1=mon(species=0)), profile(), Tables()) is None


def test_trainer_flag_when_profile_has_it():
    pr = profile()
    pr.symbols["gBattleTypeFlags"] = sym(0x02000900)
    c = Fake()
    c.mem[0x02000900] = struct.pack("<I", 8)
    assert read_battle(c, pr, Tables()).is_trainer is True


def test_idle_controller_with_text_is_busy_and_with_question_is_prompt():
    """Recorded live (Seaglass, 2026-11-18): the controller idles at 0x0805CC2D both on text pages ("Wild Lotad used
    Growl!", "Aargh! Almost had it!", the Pokedex page) and on the nickname yes/no. Only the text tells them apart."""
    pr = profile()
    pr.battle_signatures["yes_no"] = 0x0805CC2D
    for t in ("Wild Lotad used\nGrowl!", "Aargh!\nAlmost had it!", "Wild Lotad fainted!", "Can't escape!",
              "Lotad's data was\nadded to the POKéDEX.\n"):
        assert read_screen(Fake(ctrl=0x0805CC2D, text=t), pr).phase == "busy", t
    q = "Give a nickname to the\ncaptured Lotad?"
    assert read_screen(Fake(ctrl=0x0805CC2D, text=q), pr).phase == "prompt"


def test_unknown_question_text_is_a_prompt_like_the_screen_reader():
    pr = profile()
    assert read_screen(Fake(ctrl=0x0805CC2D, text="Do you want to\nswap places?"), pr).phase == "prompt"
    assert read_screen(Fake(ctrl=0x0805CC2D, text="What will\nHOTWINGS do?"), pr).phase == "busy"


PRINTERS = 0x0203B51C


def test_question_mark_text_waiting_for_a_press_is_text_not_a_prompt():
    """A trailing "?" is not a yes/no box: when the message printer (B_WIN_MSG) is active and waiting for A/B
    (RENDER_STATE_WAIT / CLEAR / SCROLL_START), the page is paged by A. Known prompts stay prompts; without the
    verified `mechanics.battle_text_wait` mark nothing changes (an unknown '?' line is an unknown prompt)."""
    msg = PRINTERS + 0x24
    pr = profile()
    pr.symbols["gTextPrinters"] = sym(PRINTERS, 32 * 0x24)
    pr.mechanics["battle_text_wait"] = {"kind": "verified", "printer": f"0x{msg:08X}", "evidence": ["t"]}

    def scr(text, active, state, p=pr):
        c = Fake(ctrl=0x0805CC2D, text=text)
        c.mem[msg] = bytes(0x1B) + bytes([active, state]) + bytes(0x24 - 0x1D)
        return read_screen(c, p)

    karen = "I'm in shock--I lost?"
    for state in (1, 2, 3):
        s = scr(karen, 1, state)
        assert s.phase == "busy" and s.paging is True, state
    assert scr(karen, 1, 0).phase == "printing"                    # still printing: neither a question nor a page yet
    assert scr(karen, 0, 1).phase == "prompt"                      # printer done: a yes/no box may be up
    for q in ("Give a nickname to the\ncaptured Lotad?", "Use next POKéMON?", "Will you change\nPOKéMON?",
              "Delete a move to make\nroom for Ember?", "Stop learning\nEmber?"):
        assert scr(q, 0, 0).phase == "prompt", q                   # every real prompt kind stays a prompt
        assert scr(q, 1, 1).phase == "prompt", q                   # known prompt texts never need the printer
    s = read_screen(Fake(ctrl=0x0805CC2D, text=karen), profile())
    assert s.phase == "prompt" and s.paging is None                # unreadable: an unknown prompt, as before
    for mark in (None, {"kind": "candidate", "printer": f"0x{msg:08X}", "evidence": ["t"]},
                 {"kind": "verified", "printer": f"0x{msg:08X}", "evidence": []}):
        unproven = profile()
        unproven.symbols["gTextPrinters"] = sym(PRINTERS, 32 * 0x24)   # the symbol alone proves nothing
        if mark:
            unproven.mechanics["battle_text_wait"] = mark
        s = scr(karen, 1, 1, unproven)
        assert s.phase == "prompt" and s.paging is None, mark


def test_printer_state_decides_an_unknown_question_and_never_a_known_one():
    """Task 1 measurement (Kaleb, frames 652190-652198): "Have you no compassion or pity?" read active 1 state 0 while
    it printed (the tool stopped at a yes/no that was not there), then active 1 state 1. "Use next POKéMON?" read
    active 0 state 0: a real yes/no."""
    msg = PRINTERS + 0x24
    pr = profile()
    pr.mechanics["battle_text_wait"] = {"kind": "verified", "printer": f"0x{msg:08X}", "evidence": ["t"]}

    def scr(text, active, state):
        c = Fake(ctrl=0x0805CC2D, text=text)
        c.mem[msg] = bytes(0x1B) + bytes([active, state]) + bytes(0x24 - 0x1D)
        return read_screen(c, pr)

    kaleb = "Have you no compassion\nor pity?"
    s = scr(kaleb, 1, 0)
    assert (s.phase, s.printer, s.paging) == ("printing", "printing", False)
    s = scr(kaleb, 1, 1)
    assert (s.phase, s.printer, s.paging) == ("busy", "paging", True)
    assert scr(kaleb, 0, 0).phase == "prompt"                      # idle: a box may be up
    assert scr("Wild Minun used\nSpark!", 1, 0).phase == "printing"
    assert scr("Wild Minun used\nSpark!", 0, 0).phase == "busy"
    for active, state in ((0, 0), (1, 0), (1, 1), (1, 3)):
        assert scr("Use next POKéMON?", active, state).phase == "prompt", (active, state)
    s = read_screen(Fake(ctrl=0x0805CC2D, text=kaleb), profile())  # no verified mark: today's rule, nothing read
    assert (s.phase, s.printer, s.paging) == ("prompt", None, None)
    assert read_screen(Fake(ctrl=0x0805CC2D, text="Wild Minun used\nSpark!"), profile()).phase == "busy"


FLAGS, PCOUNT, PARTY = 0x02000900, 0x02000A00, 0x02000B00


def field_fake(flags=0x9, b3_hp=18, party=(0xB2, 0xB0)):
    """Four battlers (personality 0xB0..0xB3); the live party lists `party` personalities in order."""
    c = Fake()
    c.mem[BM] = b"".join(mon(species=300 + i, personality=0xB0 + i, hp=b3_hp if i == 3 else 18)
                         for i in range(4))
    c.mem[FLAGS] = struct.pack("<I", flags)
    c.mem[PCOUNT] = bytes([len(party)])
    c.mem[PARTY] = b"".join(struct.pack("<I", pv).ljust(100, b"\0") for pv in party).ljust(600, b"\0")
    return c


def field_profile():
    pr = profile()
    pr.symbols.update({"gBattleTypeFlags": sym(FLAGS), "gPlayerPartyCount": sym(PCOUNT, 1),
                       "gPlayerParty": sym(PARTY, 600)})
    return pr


def test_read_field_four_battlers():
    c = field_fake()
    fs = read_field(c, field_profile(), Tables())
    assert [b.name for b in fs.battlers] == ["Sp300", "Sp301", "Sp302", "Sp303"]
    assert fs.format == "double" and fs.is_trainer is True and fs.two_opponents is False
    assert fs.party_slots == [1, None, 0, None]
    rows = fs.rows()
    assert rows[2]["seat"] == "you" and rows[2]["pos"] == "right" and rows[2]["party_slot"] == 0
    assert rows[0] == {"pos": "left", "seat": "you", "name": "Hotwings", "species": "Sp300", "level": 5,
                       "hp": "18/20", "status": None, "party_slot": 1}
    assert "party_slot" not in rows[1] and rows[1]["seat"] == "foe"
    assert fs.alive() == {0, 1, 2, 3}
    pair = fs.pair(2, 3)
    assert (pair.player.name, pair.foe.name, pair.is_trainer) == ("Sp302", "Sp303", True)
    assert pair.conditions.vol == {"you": {}, "foe": {}}      # RAM tier only: no tracker attached
    assert pair.field == fs.field     # a copy: its sides are the pair's own (test_pair_sides_follow_each_battler)
    assert c.trips == 1


def test_read_field_marks_empty():
    fs = read_field(field_fake(b3_hp=0), field_profile(), Tables())
    assert fs.rows()[3]["empty"] is True and "empty" not in fs.rows()[1]
    assert 3 not in fs.alive() and fs.empty(3) and not fs.empty(1)


def test_read_field_none_in_single():
    assert read_field(field_fake(flags=0x8), field_profile(), Tables()) is None
    pr = field_profile()
    del pr.symbols["gBattleTypeFlags"]
    assert read_field(field_fake(), pr, Tables()) is None
    over = field_fake()
    over.mem[GMAIN] = struct.pack("<II", 0, OVER)
    assert read_field(over, field_profile(), Tables()) is None


def test_read_field_partner_seat():
    fs = read_field(field_fake(flags=0x9 | BATTLE_TYPE_INGAME_PARTNER), field_profile(), Tables())
    assert fs.format == "partner" and fs.rows()[2]["seat"] == "partner"


def test_a_question_line_whose_page_waits_for_a_is_never_a_yes_no_prompt():
    """Task 30 fault 6: a two-trainer double's defeat line ("...?") waits for A by a code in its string; after that A the
    buffer keeps the line, the printer idle, while the next trainer slides in: no yes/no box was ever up. A real
    question (no wait code after it) with the printer idle stays a prompt; a known question always is one."""
    from pipeline.battle.screen import waits_for_press
    msg = PRINTERS + 0x24
    pr = profile()
    pr.mechanics["battle_text_wait"] = {"kind": "verified", "printer": f"0x{msg:08X}", "evidence": ["t"]}

    def scr(raw, active, state, p=pr):
        c = Fake(ctrl=0x0805CC2D)
        c.mem[TEXT] = raw.ljust(400, b"\xff")
        c.mem[msg] = bytes(0x1B) + bytes([active, state]) + bytes(0x24 - 0x1D)
        return read_screen(c, p)

    line = encode_text("Why did we lose\nto a kid?")[:-1]
    for wait in (b"\xfb", b"\xfa", b"\xfc\x09", b"\xfc\x09\xfe"):
        raw = line + wait + b"\xff"
        assert waits_for_press(raw), wait
        assert scr(raw, 0, 0).phase == "busy", wait                        # after its A: the printer idle
        assert scr(raw, 1, 1).phase == "busy", wait                        # waiting for that A
        c = Fake(ctrl=0x0805CC2D)
        c.mem[TEXT] = raw.ljust(400, b"\xff")
        assert read_screen(c, profile()).phase == "busy", wait             # no printer read: the code alone tells
    assert scr(line + b"\xff", 0, 0).phase == "prompt"                     # no wait after it: a box may be up
    assert scr(encode_text("Done!")[:-1] + b"\xfb" + line + b"\xff", 0, 0).phase == "prompt"   # the wait is before it
    assert scr(line + b"\xfc\x01\x09\xff", 0, 0).phase == "prompt"         # a colour code whose argument is 9: no wait
    known = encode_text("Use next POKéMON?")[:-1] + b"\xfb\xff"
    assert scr(known, 0, 0).phase == "prompt"


def test_read_field_numbers_two_picks_and_the_partners_as_the_party_lists_do():
    """[ours, ours, empty, theirs x3] beside a partner with the count at 2: no gap, and past the count."""
    from tests.helpers.mon_builder import build_party_mon
    row = [0xA9, 0xB0, None, 0xB2, 0xC1, 0xC2]

    def slots(flags):
        c = field_fake(flags=flags)
        c.mem[PCOUNT] = b"\x02"
        c.mem[PARTY] = b"".join(bytes(100) if v is None else build_party_mon(personality=v, layout=field_profile().layout)
                                for v in row)
        return read_field(c, field_profile(), Tables()).party_slots
    assert slots(0x9 | BATTLE_TYPE_INGAME_PARTNER) == [1, None, 2, None]
    assert slots(0x9) == [1, None, None, None]                    # a double battle: the count's
