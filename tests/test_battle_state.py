import struct
from types import SimpleNamespace as NS

from pipeline.battle.state import read_battle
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
    assert (st.action_cursor, st.move_cursor, st.text) == (1, 2, "Hi")


def test_gender_male_and_dual_type():
    c = Fake(m1=mon(personality=0x12345600 | 0xC0, types=(11, 3, 3)))
    f = read_battle(c, profile(), Tables()).foe
    assert f.gender == "M" and f.types == ["Fire", "Flying"]


def test_boosts_centered():
    c = Fake(m1=mon(stages=(6, 12, 0, 6, 7, 5, 6, 9)))
    b = read_battle(c, profile(), Tables()).foe.boosts
    assert b == {"atk": 6, "def": -6, "spe": 0, "spa": 1, "spd": -1, "acc": 0, "eva": 3}


def test_phase_from_signatures():
    pr = profile()
    assert read_battle(Fake(ctrl=ACT), pr, Tables()).phase == "action_menu"
    assert read_battle(Fake(ctrl=MOVE), pr, Tables()).phase == "move_menu"
    assert read_battle(Fake(ctrl=0x080666D1), pr, Tables()).phase == "busy"
    busy = Fake(ctrl=0x080666D1, menu_win=3, win_bg=2, text="Hotwings used\nScratch!")
    assert read_battle(busy, pr, Tables()).phase == "busy" and busy.trips == 1
    q = "Hotwings is trying to learn Ember.\nBut Hotwings can't learn more than four moves!\nDelete a move to make room for Ember?"
    assert read_battle(Fake(ctrl=0x080666D1, text=q), pr, Tables()).phase == "prompt"
    assert read_battle(Fake(ctrl=ACT, text=q), pr, Tables()).phase == "action_menu"
    c = Fake(cb2=OVER, ctrl=ACT)
    assert read_battle(c, pr, Tables(), was_in_battle=True).phase == "ended"
    c = Fake(ctrl=ACT)
    read_battle(c, pr, Tables())
    assert c.trips == 1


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
        assert read_battle(Fake(ctrl=0x0805CC2D, text=t), pr, Tables()).phase == "busy", t
    q = "Give a nickname to the\ncaptured Lotad?"
    assert read_battle(Fake(ctrl=0x0805CC2D, text=q), pr, Tables()).phase == "prompt"


def test_unknown_question_text_is_a_prompt_like_the_screen_reader():
    pr = profile()
    assert read_battle(Fake(ctrl=0x0805CC2D, text="Do you want to\nswap places?"), pr, Tables()).phase == "prompt"
    assert read_battle(Fake(ctrl=0x0805CC2D, text="What will\nHOTWINGS do?"), pr, Tables()).phase == "busy"
