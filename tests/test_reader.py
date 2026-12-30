import struct

import pytest

from pipeline.rom.charmap import encode_text
from pipeline.rom.profile import Profile, ProfileError, Symbol
from pipeline.state.reader import check_rom, read_state
from tests.helpers.mon_builder import build_party_mon
from tests.test_nuzlocke_engine import Sink, env, make_engine, st as est  # noqa: F401

SB1, SB2 = 0x02025000, 0x02028000
OVER, BATTLE = 0x08001001, 0x08002001
FP = bytes(range(64))


def sym(addr, size=4):
    return Symbol(addr=addr, size=size, evidence=["t"])


def make_profile(**over):
    syms = {
        "gPlayerParty": sym(0x02000000, 600), "gPlayerPartyCount": sym(0x02000300, 1),
        "gEnemyParty": sym(0x02000400, 600), "gSaveBlock1Ptr": sym(0x03000000),
        "gSaveBlock2Ptr": sym(0x03000004), "gMain": sym(0x03000100, 1084),
        "sb1.pos": sym(0, 4), "sb1.location": sym(4, 8), "sb2.playerName": sym(0, 8),
    }
    syms.update(over.pop("symbols", {}))
    return Profile(rom_id="t-rom", sha1="", base="pokeemerald", layout="vanilla", symbols=syms,
                   mode_signatures={"overworld": OVER, "battle": BATTLE},
                   fingerprint={"offset": 0x100, "hex": FP.hex()}, **over)


class Fake:
    def __init__(self, count=0, cb2=OVER, party=b"", enemy=b"", rom=FP, sb1=SB1):
        self.mem = {}
        self.trips = 0
        self.rom = rom
        w = self.mem
        w[0x03000000] = struct.pack("<I", sb1)
        w[0x03000004] = struct.pack("<I", SB2)
        w[0x02000300] = bytes([count])
        w[0x02000000] = party.ljust(600, b"\0")
        w[0x02000400] = enemy.ljust(600, b"\0")
        w[0x03000100] = struct.pack("<II", 0, cb2)
        w[SB1] = struct.pack("<HH", 7, 9)
        w[SB1 + 4] = bytes([3, 5])
        w[SB2] = encode_text("ABC").split(b"\xff")[0].ljust(7, b"\xff") + b"\xff"

    def _read(self, a, n):
        if a == 0x08000100:
            return self.rom
        for base, data in self.mem.items():
            if base <= a and a + n <= base + len(data):
                return data[a - base : a - base + n]
        raise AssertionError(f"unmapped read {a:#x}+{n}")

    def read_many(self, ranges):
        self.trips += 1
        return [self._read(a, n) for a, n in ranges]

    def batch(self, cmds):
        self.trips += 1
        out = []
        for cmd, args in cmds:
            if cmd == "ping":
                out.append({"frame": 42})
            else:
                out.append([self._read(a, n).hex() for a, n in args["ranges"]])
        return out


def test_empty_party_overworld():
    st = read_state(Fake(), make_profile())
    assert st.party == [] and st.mode == "overworld"
    assert (st.x, st.y, st.map_group, st.map_num, st.frame) == (7, 9, 3, 5, 42)
    assert st.player_name == "ABC"
    assert st.enemy_party is None


def test_unknown_mode_for_unseen_callback():
    assert read_state(Fake(cb2=0x08009999), make_profile()).mode == "unknown"


def test_garbage_count_is_unknown():
    st = read_state(Fake(count=200), make_profile())
    assert st.party == [] and st.mode == "unknown"


def test_bad_checksum_slot_passthrough():
    raw = build_party_mon(checksum_override=0x1234)
    st = read_state(Fake(count=1, party=raw), make_profile())
    assert st.party == [{"bad_checksum": True}]
    assert st.summary()["party"] == [{"bad_checksum": True}]


def test_rom_mismatch_refused():
    with pytest.raises(ProfileError, match="loaded ROM does not match profile t-rom"):
        check_rom(Fake(rom=bytes(64)), make_profile())
    check_rom(Fake(), make_profile())


def test_rom_no_fingerprint():
    p = make_profile()
    p.fingerprint = {}
    with pytest.raises(ProfileError, match="profile t-rom has no fingerprint"):
        check_rom(Fake(), p)


def test_summary_compact_shape():
    raw = build_party_mon(nickname="RALTS", hp=19, max_hp=21)
    st = read_state(Fake(count=1, party=raw), make_profile())
    m = st.summary()["party"][0]
    assert set(m) == {"nick", "species", "lv", "hp", "status"}
    assert m["hp"] == "19/21" and m["nick"] == "RALTS"
    assert set(st.summary()) == {"frame", "mode", "map", "pos", "elevation", "facing", "player", "player_gender", "party",
                                "enemy"}


def test_battle_reads_every_enemy_slot_and_keeps_its_index():
    """A two-trainer double battle: the second trainer's Pokémon sit in slots 3 to 5, after an empty slot 2."""
    empty = bytes(100)       # PARTY_MON_SIZE
    enemy = (build_party_mon(species=263) + build_party_mon(species=264, personality=0x777) + empty
             + build_party_mon(species=265, personality=0x888) + build_party_mon(species=266, personality=0x999))
    st = read_state(Fake(cb2=BATTLE, enemy=enemy), make_profile())
    assert [(m.species, m.slot) for m in st.enemy_party] == [(263, 0), (264, 1), (265, 3), (266, 4)]


def test_battle_decodes_the_enemy_party():
    enemy = build_party_mon(species=263) + build_party_mon(species=264, personality=0x777)
    f = Fake(cb2=BATTLE, enemy=enemy)
    st = read_state(f, make_profile())
    assert st.mode == "battle" and [m.species for m in st.enemy_party] == [263, 264]


def test_degrades_without_optional_symbols():
    p = make_profile()
    for n in ("gSaveBlock2Ptr", "gEnemyParty"):
        del p.symbols[n]
    st = read_state(Fake(cb2=BATTLE), p)
    assert st.player_name == "" and st.enemy_party is None


def test_missing_required_symbol():
    p = make_profile()
    del p.symbols["gMain"]
    with pytest.raises(ProfileError):
        read_state(Fake(), p)


def test_read_state_two_roundtrips_max():
    f = Fake(count=1, party=build_party_mon(), cb2=BATTLE, enemy=build_party_mon())
    read_state(f, make_profile())
    assert f.trips <= 2


def test_garbage_saveblock_pointer_unknown():
    f = Fake(count=2, sb1=0x00000000)
    st = read_state(f, make_profile())
    assert st.mode == "unknown"
    assert st.party == [] and st.enemy_party is None
    assert (st.x, st.y, st.map_group, st.map_num) == (0, 0, 0, 0)
    assert f.trips == 1


def _obj(flags=1, gfx=0, local=1, elev=3, cx=10, cy=12, facing=1):
    o = bytearray(0x24)
    struct.pack_into("<I", o, 0, flags)
    struct.pack_into("<H", o, 4, gfx)
    o[8] = local
    o[0x0B] = (0xA0 | elev)
    struct.pack_into("<hh", o, 0x10, cx, cy)
    struct.pack_into("<H", o, 0x18, 0xF0 | facing)
    return bytes(o)


def _objs(*slots):
    return b"".join(slots).ljust(0x240, b"\0")


def test_object_decode_follower_flag():
    from pipeline.state.reader import decode_objects
    raw = _objs(_obj(flags=1 | 1 << 16, elev=2, facing=3, cx=9, cy=9),
                _obj(local=0xFE, gfx=5, cx=8, cy=9),
                _obj(flags=0, local=4),
                _obj(local=2, gfx=77, cx=7, cy=7, elev=1))
    objs, elev, facing = decode_objects(raw)
    assert (elev, facing) == (2, "left")
    assert [(o.local_id, o.x, o.y, o.is_follower) for o in objs] == [(0xFE, 1, 2, True), (2, 0, 0, False)]
    assert objs[1].graphics_id == 77 and objs[1].elevation == 1


def test_facing_names():
    from pipeline.state.reader import decode_objects
    for n, name in ((1, "down"), (2, "up"), (3, "left"), (4, "right")):
        assert decode_objects(_objs(_obj(flags=1 | 1 << 16, facing=n)))[2] == name


def test_read_state_objects_in_round_trip_one():
    f = Fake()
    f.mem[0x02000800] = _objs(_obj(flags=1 | 1 << 16, facing=2, elev=4), _obj(local=9, cx=10, cy=11))
    p = make_profile(symbols={"gObjectEvents": sym(0x02000800, 0x240)})
    st = read_state(f, p)
    assert f.trips <= 2
    assert (st.elevation, st.facing) == (4, "up") and len(st.objects) == 1
    assert (st.objects[0].x, st.objects[0].y) == (3, 4)
    assert st.summary()["facing"] == "up" and st.summary()["elevation"] == 4


def _flag_profile():
    syms = {"sb1.flags": sym(0x100, 300), "sb1.money": sym(0x40, 4),
            "sb2.encryptionKey": sym(0xAC, 4)}
    return make_profile(symbols=syms, mechanics={"badge_flags": [2151, 2152, 2153]})


def _flag_fake(set_flags=(), money=3556, key=0x9827B342):
    f = Fake()
    fl = bytearray(300)
    for n in set_flags:
        fl[n // 8] |= 1 << (n % 8)
    f.mem[SB1 + 0x100] = bytes(fl)
    f.mem[SB1 + 0x40] = struct.pack("<I", money ^ key)
    f.mem[SB2 + 0xAC] = struct.pack("<I", key)
    return f


def test_badges_money_flag():
    f = _flag_fake({1000, 2152})
    st = read_state(f, _flag_profile())
    assert f.trips <= 2
    assert st.badges == [2] and st.money == 3556
    assert st.flag(1000) and st.flag(2152) and not st.flag(2151) and not st.flag(5000)


def test_no_badges():
    st = read_state(_flag_fake(), _flag_profile())
    assert st.badges == [] and st.money == 3556


def test_badges_money_none_without_profile_symbols():
    st = read_state(Fake(), make_profile())
    assert st.badges is None and st.money is None and st.flag(1) is False


def _far_badge_state(badge_flags):
    p = make_profile(symbols=_flag_profile().symbols, mechanics={"badge_flags": badge_flags})
    return read_state(_flag_fake({2151, 2152}), p)


def test_badge_flag_past_the_bytes_read_makes_badges_unknown():
    # flag 2400 lies in byte 300, past the 300 bytes read: unknown, never "not owned"
    assert _far_badge_state([2151, 2152, 2400]).badges is None
    assert _far_badge_state([2151, 2152, 2153]).badges == [1, 2]       # in range: unchanged


def test_game_state_battle_format():
    flags_at = 0x02000900

    class Rec(Fake):
        def _read(self, a, n):
            self.seen.append(a)
            return super()._read(a, n)

    def run(cb2):
        f = Rec(cb2=cb2)
        f.seen = []
        f.mem[flags_at] = struct.pack("<I", 0x9)
        st = read_state(f, make_profile(symbols={"gBattleTypeFlags": sym(flags_at)}))
        return st, f

    st, f = run(BATTLE)
    assert st.battle_format == "double" and flags_at in f.seen and f.trips <= 2
    assert "battle_format" not in st.summary()
    st, f = run(OVER)
    assert st.battle_format is None and flags_at not in f.seen
    assert read_state(Fake(cb2=BATTLE), make_profile()).battle_format is None   # no flags symbol: unknown


def test_engine_with_badges_past_the_read_gives_unknown_cap(env):  # noqa: F811
    after = est()
    after.badges = _far_badge_state([2151, 2400]).badges
    eng, s = make_engine(env), Sink()
    r = eng.after("walk_to", {}, {}, est(), after, [], s)
    assert eng._badges(after) is None and eng.cap(eng._badges(after)) is None
    assert not s.of("badge") and r.get("cap") is None


def test_an_unread_facing_is_none_not_down():
    """No player object (or an unknown facing value): facing None, so interact turns first instead of trusting "down"."""
    from pipeline.state.reader import decode_objects
    assert decode_objects(_objs(_obj(local=2)))[2] is None                         # no player object
    assert decode_objects(_objs(_obj(flags=1 | 1 << 16, facing=9)))[2] is None     # a value that is no direction
    p = make_profile()
    p.symbols.pop("gObjectEvents", None)
    assert read_state(Fake(), p).facing is None


def test_player_gender_from_the_profile_symbol_only():
    p = make_profile(symbols={"sb2.playerGender": sym(8, 1)})
    for byte, want in ((0, "male"), (1, "female"), (2, None), (0xFF, None)):
        f = Fake()
        f.mem[SB2 + 8] = bytes([byte])
        st = read_state(f, p)
        assert st.player_gender == want and st.summary()["player_gender"] == want   # null says it is unread
        assert f.trips <= 2
    assert read_state(Fake(), make_profile()).player_gender is None     # no symbol: unknown, never guessed


def test_the_exp_setting_is_read_as_its_factor_or_left_unread():
    """Heart & Soul's own symbol and factors: bits 0-1 of one byte; the other bits are other settings."""
    import dataclasses
    import json

    from pipeline.paths import rom_dir
    from pipeline.state.reader import EXP_SETTING
    raw = json.loads((rom_dir("pokemon-hns-79ee6df0") / "profile.json").read_text())
    s, mech = raw["symbols"][EXP_SETTING], {"exp_cap": raw["mechanics"]["exp_cap"]}
    symbol = Symbol(addr=int(s["addr"], 16), size=1, mask=int(s["mask"], 16), evidence=["t"])

    def read(byte, mechanics=mech, symbols={EXP_SETTING: symbol}):  # noqa: B006
        f = Fake()
        if byte is not None:
            f.mem[symbol.addr] = bytes([byte])
        st = read_state(f, make_profile(symbols=symbols, mechanics=mechanics))
        assert f.trips <= 2 and st.mode == "overworld"
        return st
    assert [read(n).exp_setting for n in range(4)] == [1, 1.5, 2, 0]
    assert [read(0xFC | n).exp_setting for n in range(4)] == [1, 1.5, 2, 0]
    assert read(3, {"exp_cap": {"setting_factors": [1, 1.5, 2]}}).exp_setting is None       # a value with no factor
    assert read(0, {}).exp_setting is None and read(0, {"exp_cap": {"setting_max": 2}}).exp_setting is None
    assert read(None, symbols={}).exp_setting is None       # no symbol: nothing is read (Fake refuses an unmapped read)
    st = read(0)
    assert "exp_setting" not in dataclasses.asdict(st) and dataclasses.replace(st).exp_setting is None    # unread, not wrong


def test_the_player_objects_previous_elevation_is_the_one_a_step_trigger_compares():
    from pipeline.state.reader import player_last_elevation
    raw = _objs(_obj(local=2), _obj(flags=1 | 1 << 16, elev=0))           # 0x0B = 0xA0: current 0, previous 10
    assert player_last_elevation(raw) == 10 and player_last_elevation(_objs(_obj(local=2))) is None


def _vars_fake(values):
    f = _flag_fake({0x609})
    arr = bytearray(512)
    for n, v in values.items():
        struct.pack_into("<H", arr, 2 * (n - 0x4000), v)
    f.mem[SB1 + 0x14EC] = bytes(arr)
    return f


def test_vars_read_from_the_profile_symbol_only():
    p = make_profile(symbols={"sb1.vars": sym(0x14EC, 512)})
    f = _vars_fake({0x4072: 3})
    s = read_state(f, p)
    assert f.trips <= 2 and len(s.vars) == 512
    assert s.var(0x4072) == 3 and s.var(0x4000) == 0
    assert s.var(0x8004) is None and s.var(0x4000 + 256) is None and s.var(0x3FFF) is None
    assert "vars" not in s.summary()
    import dataclasses
    assert not {"vars", "trainer_flags_start"} & set(dataclasses.asdict(s))   # get_state(detail=True) is JSON
    s = read_state(_vars_fake({0x4072: 3}), make_profile())     # no symbol: unread, never 0
    assert s.vars == b"" and s.var(0x4072) is None


def test_trainer_beaten_from_the_profile_flag_base():
    syms = _flag_profile().symbols
    p = make_profile(symbols=syms, mechanics={"flag_bases": {"trainer_flags_start": 0x500}})
    s = read_state(_vars_fake({}), p)
    assert s.trainer_flags_start == 0x500
    assert s.trainer_beaten(265) is True and s.trainer_beaten(264) is False
    assert s.trainer_beaten(0x10000) is None                            # past the flags read: unknown
    s = read_state(_vars_fake({}), make_profile(symbols=syms))           # no flag_bases: unknown
    assert s.trainer_flags_start is None and s.trainer_beaten(265) is None
    s = read_state(Fake(), make_profile(mechanics={"flag_bases": {"trainer_flags_start": 0x500}}))
    assert s.trainer_beaten(265) is None                                 # flags unread


def test_vanilla_profile_seeds_the_engine_flag_bases():
    from pipeline.rom.profile import load_reference
    fb = load_reference("BPEE_vanilla").mechanics["flag_bases"]
    assert (fb["trainer_flags_start"], fb["system_flags"]) == (0x500, 0x860) and fb["evidence"]


# -- the Match Call window (fix round 5 task 7) ----------------------------------------------------------------------
CALL_PIX, PRINTERS = 0x0200A000, 0x02009000
CALL_TEXT = "… … … beep! ROXANNE: Oh, hello"
STALE = "Registered GYM LEADER ROXANNE in the POKéNAV."


def _call(text=CALL_TEXT, template=None, drawn=True, char=None, active=1, state=1, printer_proof=True):
    """The field locked, window 0 cleared, window 1 a Match Call window (1.9.3 sMatchCallTextWindow) and its printer."""
    from pipeline.state.reader import MATCH_CALL_WINDOW
    from tests.test_dialogue import BOX_BYTES, TEXT, WIN, Mem, profile
    m = Mem(lock=1, text=text, box=b"\x11" * BOX_BYTES)
    wins = bytearray(m.mem[WIN])
    wins[12:24] = (template or MATCH_CALL_WINDOW) + struct.pack("<I", CALL_PIX)
    m.mem[WIN] = bytes(wins)
    m.mem[CALL_PIX] = (b"\x88" * 40 + b"\xae\xea" if drawn else b"").ljust(28 * 4 * 32, b"\x88")
    prn = bytearray(2 * 0x24)
    prn[0x24:0x28] = struct.pack("<I", TEXT + 12 if char is None else char)
    prn[0x24 + 4], prn[0x24 + 0x1B], prn[0x24 + 0x1C] = 1, active, state
    m.mem[PRINTERS] = bytes(prn)
    p = profile()
    if printer_proof:
        p.mechanics["battle_text_wait"] = {"kind": "verified", "printer": hex(PRINTERS), "evidence": ["t"]}
    return read_state(m, p), m


def test_a_match_call_is_read_from_its_own_window():
    st, m = _call()
    assert st.mode == "dialogue" and st.screen == "match_call" and st.text == CALL_TEXT and st.call_waits
    assert st.box_sig is not None and m.trips == 2


def test_a_match_call_window_without_a_glyph_has_no_text():
    st, _ = _call(drawn=False)
    assert st.screen == "match_call" and st.text == "" and not st.call_waits


def test_the_calls_ellipsis_page_waits_for_a_but_never_shows_the_stale_field_message():
    st, _ = _call(text=STALE, char=0x08A00000)          # the printer reads the ROM "……\\p", gStringVar4 is old
    assert st.screen == "match_call" and st.text == "" and st.call_waits


def test_a_call_page_still_printing_does_not_wait_and_a_printed_message_does():
    assert not _call(state=0)[0].call_waits
    assert _call(active=0, state=0)[0].call_waits       # PrintMessage waits for A once its printer is done


def test_a_window_of_the_same_shape_but_another_template_is_no_call():
    from pipeline.state.reader import MATCH_CALL_WINDOW
    st, _ = _call(template=MATCH_CALL_WINDOW[:5] + bytes([12]) + MATCH_CALL_WINDOW[6:])   # palette 12, same geometry
    assert st.mode == "dialogue" and st.screen is None and st.text == ""


def test_without_a_verified_printer_a_call_reads_as_today():
    st, _ = _call(printer_proof=False)
    assert st.mode == "dialogue" and st.screen is None and st.text == ""


# -- expansion 1.15.2: printers in a linked list (sFirstTextPrinter), a script's list in a task (gTasks) ---------------
LIST_HEAD, NODES, TASKS, ITEMS, NAMES = 0x02001000, 0x02030000, 0x03006140, 0x02031000, 0x02032000


def _listed_profile():
    from tests.test_dialogue import profile
    p = profile()
    p.symbols.update(sFirstTextPrinter=sym(LIST_HEAD), gTasks=sym(TASKS, 640))
    p.layouts["TextPrinter"] = {"current_char": 0, "next": 44}
    return p


def _listed_call(printers, text=CALL_TEXT, drawn=True):
    """`_call` on that engine; `printers`: (window, currentChar, state) of the live ones, in list order."""
    from tests.test_dialogue import TEXT
    m = _call(text=text, drawn=drawn)[1]
    m.mem[LIST_HEAD] = struct.pack("<I", NODES if printers else 0)
    m.mem[TASKS] = bytes(640)
    m.read = m._r
    for i, (win, char, state) in enumerate(printers):
        nxt = NODES + 48 * (i + 1) if i + 1 < len(printers) else 0
        m.mem[NODES + 48 * i] = struct.pack("<I4xB26xBB7xI", char or TEXT + 12, win, 0x40, state, nxt)
    return read_state(m, _listed_profile())


@pytest.mark.parametrize("printers, kw, text, waits", [
    ([(1, 0, 0)], {}, CALL_TEXT, False),                               # still printing
    ([(5, 0x08A00000, 1), (1, 0, 1)], {}, CALL_TEXT, True),            # ours comes second; its page waits for A
    ([], {}, CALL_TEXT, True),                                         # printed: the engine frees the printer
    ([(1, 0x08A00000, 1)], {"text": STALE}, "", True),                 # the "……" page, from the ROM
    ([], {"text": STALE, "drawn": False}, "", False),                  # ringing: nothing drawn yet
])
def test_a_call_is_read_and_paged_on_the_linked_list_of_printers(printers, kw, text, waits):
    st = _listed_call(printers, **kw)
    assert (st.mode, st.screen, st.text, st.call_waits, st.call_unread) == ("dialogue", "match_call", text, waits, False)
    assert ("note" in st.summary()) is (not text)


def test_a_call_no_printer_tells_of_is_said_to_be_unread():
    st, _ = _call(printer_proof=False)
    assert st.call_unread and "phone call" in st.summary()["note"] and "look" in st.summary()["note"]
    assert st.summary()["text"] == ""                                   # never the stale buffer


def _list(names, row=0, scroll=0, shown=4, active=1, window=5, dynamic=False):
    """The field locked, sMenu left from a closed menu (cursor 1), and a list_menu.c task with these entries."""
    from tests.test_dialogue import MENU, WIN, Mem
    m = Mem(lock=1, bg=0, text="Which one?")
    wins = bytearray(m.mem[WIN])
    wins[window * 12: window * 12 + 5] = bytes((0, 15, 1, 12, 2 * shown))
    m.mem[WIN] = bytes(wins)
    m.mem[LIST_HEAD] = bytes(4)
    other = struct.pack("<IB3x32x", 0x08100001, 1)                      # an ordinary task before it
    data = struct.pack("<4I", ITEMS, 0x08101001, 0, len(names) | min(shown, len(names)) << 12) + bytes(
        [window] + [0] * 6 + [0x80 * dynamic]) + struct.pack("<2H4x", scroll, row)
    m.mem[TASKS] = (other + struct.pack("<IB3x", 0x08102001, active) + data).ljust(640, b"\0")
    m.mem[ITEMS] = b"".join(struct.pack("<Ii", NAMES + 64 * i, i) for i in range(len(names)))
    m.mem[NAMES] = b"".join(encode_text(n).ljust(64, b"\xff") for n in names)
    m.read = m._r
    assert MENU in m.mem
    return m


FLOORS = ["B1F", "1F", "2F", "3F", "4F", "Exit"]


def test_a_scripts_scrolling_list_is_an_open_prompt_with_its_names_and_its_own_cursor():
    for scroll, row in ((0, 0), (0, 3), (2, 3)):
        st = read_state(_list(FLOORS, row, scroll), _listed_profile())
        assert st.prompt_open and st.list_menu and (st.cursor, st.choices) == (scroll + row, 6)
        out = st.summary()
        assert out["options"] == FLOORS and out["cursor"] == scroll + row and "note" not in out
    out = read_state(_list(FLOORS, dynamic=True), _listed_profile()).summary()
    assert out["prompt_open"] and "options" not in out and "6 options" in out["note"] and "cannot be read" in out["note"]


def test_a_finished_list_task_or_a_removed_window_is_no_open_list():
    from tests.test_dialogue import WIN
    gone = _list(FLOORS, 2)
    gone.mem[WIN] = gone.mem[WIN][:60] + b"\xff" + gone.mem[WIN][61:]
    for m in (_list(FLOORS, 2, active=0), gone, _list(FLOORS, 5), _list(FLOORS, 3, scroll=4)):   # the last two: no such row
        st = read_state(m, _listed_profile())
        assert not st.prompt_open and not st.list_menu and "cursor" not in st.summary() and "options" not in st.summary()


def test_choose_reaches_an_entry_of_a_scrolled_list():
    from pipeline.exec.executor import Executor
    m, pos, keys = _list(FLOORS), [0], []

    def press(seq):
        key = seq[0].keys[0]
        keys.append(key)
        if key == "A":
            m.mem[0x03000F2C] = b"\0"                                    # the script goes on: controls free
            m.mem[TASKS] = bytes(640)
            return
        pos[0] += 1 if key == "Down" else -1
        row = min(pos[0], 2)
        at = 40 + 8 + 24
        t = m.mem[TASKS]
        m.mem[TASKS] = t[:at] + struct.pack("<2H", pos[0] - row, row) + t[at + 4:]
    m.press, m.advance = press, lambda n: None
    r = Executor(m, _listed_profile(), None).choose(4)
    assert keys == ["Down"] * 4 + ["A"] and r["status"] == "done", r


def test_a_held_field_with_no_message_says_so_and_one_with_a_message_does_not():
    from tests.test_dialogue import BOX_BYTES, Mem, profile
    empty = read_state(Mem(lock=1, text=STALE, box=b"\x11" * BOX_BYTES), profile()).summary()
    assert empty["mode"] == "dialogue" and empty["text"] == "" and "no message" in empty["note"]
    for m in (Mem(lock=1, text="Hello"), Mem(lock=1, bg=1, n=2, box=None), Mem(lock=0, box=None)):
        assert "note" not in read_state(m, profile()).summary()          # a message, a yes/no, the open field


TITLE, MAIN_MENU = 0x08104311, 0x08106551


def test_the_title_screen_and_main_menu_are_named_by_their_signatures_and_the_mode_stays_unknown():
    p = make_profile()
    p.mode_signatures.update(title=TITLE, main_menu=MAIN_MENU)
    for cb2, name in ((TITLE, "title"), (MAIN_MENU, "main_menu")):
        st = read_state(Fake(cb2=cb2), p)
        assert (st.mode, st.screen, st.summary()["screen"]) == ("unknown", name, name)
    assert read_state(Fake(cb2=TITLE, sb1=0x1234), p).screen == "title"     # a fresh boot: no save block yet
    assert read_state(Fake(cb2=TITLE), make_profile()).screen is None        # no signature: today's behaviour
    assert "screen" not in read_state(Fake(), p).summary()


def test_an_open_pokenav_is_named_by_its_signature_and_the_mode_stays_unknown():     # note 344
    p = make_profile()
    p.mode_signatures["pokenav"] = 0x081C4F21
    st = read_state(Fake(cb2=0x081C4F21), p)
    assert (st.mode, st.screen, st.summary()["screen"]) == ("unknown", "pokenav", "pokenav")
    assert read_state(Fake(cb2=0x081C4F21), make_profile()).screen is None


# -- live check on expansion 1.15 -------------------------------------------------------------------------------------
def test_a_party_read_while_a_catch_is_swapped_in_is_whole_or_says_it_is_not():
    team = [build_party_mon(personality=100 + i) for i in range(6)]
    st = read_state(Fake(count=3, party=b"".join(team)), make_profile())        # the count lags at the new one's slot
    assert [m.personality for m in st.party] == list(range(100, 106)) and "party_note" not in st.summary()
    team[2] = bytes(100)                                                        # its slot is empty for a moment
    st = read_state(Fake(count=6, party=b"".join(team)), make_profile())
    assert st.party_gap and "incomplete" in st.summary()["party_note"]
    partner = team[:2] + [bytes(100)] + [build_party_mon(personality=9, ot_id=77)]
    st = read_state(Fake(count=2, party=b"".join(partner)), make_profile())     # a tag partner's is not the player's
    assert len(st.party) == 2 and not st.party_gap


def test_the_pokenav_and_the_buy_list_are_named_with_what_drives_them():
    from pipeline.state.reader import POKENAV_CALL_WINDOW
    from tests.test_dialogue import WIN, Mem, profile
    p = profile()
    p.mode_signatures["mart_list"] = 0x08005001
    st = read_state(Mem(cb2=0x08005001), p)
    assert (st.mode, st.screen) == ("unknown", "mart_list") and "buy(item, qty)" in st.summary()["note"]
    m = Mem(cb2=0x08006001)
    assert read_state(m, p).screen is None
    wins = bytearray(m.mem[WIN])
    wins[12:20] = POKENAV_CALL_WINDOW
    m.mem[WIN] = bytes(wins)
    st = read_state(m, p)
    assert (st.mode, st.screen) == ("unknown", "pokenav") and "press_buttons A" in st.summary()["note"]


def test_the_pc_lists_own_entry_is_not_the_question_on_screen():
    from tests.test_dialogue import Mem, profile
    st = read_state(Mem(lock=1, bg=1, text="ABC's PC", n=3, shape=(11, 6)), profile())
    assert st.prompt_open and st.text == "" and "3 options" in st.summary()["note"]
    assert read_state(Mem(lock=1, text="ABC's PC"), profile()).text == ""       # nor is it once the list has closed
    assert read_state(Mem(lock=1, text="ABC's PC is on.", n=3, shape=(11, 6)), profile()).text == "ABC's PC is on."


def _pc_menu_state(rom_id, n, flag=None, text="ABC's PC", flag_bytes=304, **kw):
    """The PC's open list of ``n`` on ``rom_id``'s own PCStorage layout, the storage-name flag 2199 set when ``flag``."""
    from pipeline.rom.profile import load_profile
    from tests.test_dialogue import SB1, Mem, profile, sym
    p = profile()
    p.layouts["PCStorage"] = load_profile(rom_id).layouts["PCStorage"]
    p.symbols["sb1.flags"] = sym(0x100, flag_bytes)
    m = Mem(lock=1, bg=1, text=text, n=n, shape=(11, 2 * n), **kw)
    raw = bytearray(flag_bytes)
    if flag and flag_bytes > 2199 // 8:
        raw[2199 // 8] |= 1 << 2199 % 8
    m.mem[SB1 + 0x100] = bytes(raw)
    return read_state(m, p)


HNS = "pokemon-hns-79ee6df0"


@pytest.mark.parametrize("n,flag,storage,rest", [
    (4, True, "BILL'S PC", ["CHALLENGES", "LOG OFF"]), (4, False, "SOMEONE'S PC", ["CHALLENGES", "LOG OFF"]),
    (5, True, "BILL'S PC", ["HALL OF FAME", "CHALLENGES", "LOG OFF"])])
def test_heart_and_souls_pc_menu_gives_its_question_and_names(n, flag, storage, rest):
    s = _pc_menu_state(HNS, n, flag).summary()
    assert s["text"] == "Which PC should be accessed?" and s["options"] == [storage, "ABC's PC", *rest] and "note" not in s


@pytest.mark.parametrize("rom_id,n,kw", [(HNS, 3, {}), (HNS, 6, {}), (HNS, 4, {"flag_bytes": 274}),   # flag 2199 is in byte 274
                                         ("emerald-us-f3ae0881", 3, {}), ("seaglass-3.0-b9f4d332", 4, {})])
def test_a_pc_menu_whose_names_are_not_known_says_so(rom_id, n, kw):
    st = _pc_menu_state(rom_id, n, True, **kw)
    assert st.options is None and f"the PC's menu ({n} options)" in st.summary()["note"], st.summary()


def test_the_pc_names_stay_off_every_other_list():
    from tests.test_dialogue import BOX_BYTES
    for kw in ({"text": "ABC's PC is on."}, {"text": "XYZ's PC"}, {"box": b"\x11" * BOX_BYTES}):     # a message, another's PC, a closed box
        st = _pc_menu_state(HNS, 4, True, **kw)
        assert st.options is None and not st.pc_menu and "Which PC" not in st.text, kw
    from tests.test_dialogue import TEXT
    m = _list(FLOORS[:4])                                                      # a script's own list, the PC's string left over
    m.mem[TEXT] = encode_text("ABC's PC").ljust(1000, b"\xff")
    st = read_state(m, _listed_profile())
    assert st.options == FLOORS[:4] and not st.pc_menu


@pytest.mark.parametrize("rom_id", [HNS, "emerald-us-f3ae0881", "seaglass-3.0-b9f4d332"])
def test_only_the_bag_a_script_opened_to_choose_from_is_bag_choose(rom_id):
    """gBagPosition.location (item_menu.h ITEMMENULOCATION_*): 0 the START menu's bag, 1 a battle's, 2 GIVE, 3 the shop's, 4 a script's."""
    from pipeline.rom.profile import load_profile
    real, p = load_profile(rom_id), make_profile()
    p.mode_signatures["bag"] = p.mode_signatures["field_bag"] = 0x08003001
    bag = {k: real.symbols[k] for k in ("gBagPosition", "gBagPosition.pocket")}

    def at(location, cb2=0x08003001, syms=bag):
        p.symbols = {**make_profile().symbols, **syms}
        m = Fake(cb2=cb2)
        m.mem[bag["gBagPosition"].addr] = bytes((0, 0, 0, 0, location)) + bytes(27)
        m.read = m._read
        return read_state(m, p)
    st = at(4)
    assert (st.mode, st.screen) == ("unknown", "bag_choose") and "use_item(item)" in st.summary()["note"]
    assert not [n for n in range(13) if n != 4 and at(n).screen]
    assert at(4, cb2=OVER).screen is None and at(4, cb2=BATTLE).screen is None      # the byte is left over once it closes
    assert at(4, syms={}).screen is None


# -- a plain script list, on Heart & Soul's own profile and ROM ---------------------------------------------------------
REPEL_WAIT, ITEM_VARS = 0x083646FA, (0x0200177A, 0x02001778, 0x02001776)       # after callnative, waitstate; 0x8004 on
SCRIPT_CTX = 0x03001FE0


def _hns_rom():
    from pipeline.paths import rom_dir
    f = next((rom_dir(HNS) / "rom").glob("*.gba"), None)
    return f.read_bytes() if f else None


HNS_ROM = _hns_rom()
needs_hns = pytest.mark.skipif(HNS_ROM is None, reason="Heart & Soul ROM not present")


def _script_state(n, at, ids=(), mode=1, lists=True, rom=HNS_ROM, **kw):
    """A dialogue with an open list of ``n``, the script stopped at ROM address ``at``."""
    from pipeline.rom.profile import load_profile
    from tests.test_dialogue import Mem, profile
    p, hns = profile(), load_profile(HNS)
    p.rom_id, p.layout, p.mechanics, p.rom_tables = HNS, "expansion", hns.mechanics, hns.rom_tables
    if lists:
        p.layouts["ScriptLists"], p.symbols["sGlobalScriptContext"] = hns.layouts["ScriptLists"], hns.symbols["sGlobalScriptContext"]
    m = Mem(lock=1, bg=1, n=n, shape=(12, 2 * n), **{"text": "Use another?", **kw})
    m.mem[SCRIPT_CTX] = bytes((0, mode, 0, 0)) + bytes(4) + struct.pack("<I", at)
    for a, i in zip(ITEM_VARS, ids):
        m.mem[a] = i.to_bytes(2, "little")
    ram = m._r
    m._r = lambda a, k: rom[a - 0x08000000:a - 0x08000000 + k] if a >= 0x08000000 else ram(a, k)
    m.read = m._r
    return read_state(m, p)


@needs_hns
@pytest.mark.parametrize("ids, names", [((116, 0, 0), ["MAX REPEL"]), ((114, 116, 115), ["REPEL", "MAX REPEL"]),   # 0x8006 is stale
                                        ((114, 115, 116), ["REPEL", "SUPER REPEL", "MAX REPEL"])])
def test_the_repels_offered_when_one_wears_off_are_named_from_the_variables(ids, names):
    s = _script_state(len(names) + 1, REPEL_WAIT, ids).summary()
    assert s["options"] == [*names, "CANCEL"] and s["text"] == "Use another?" and "note" not in s


@needs_hns
@pytest.mark.parametrize("n, ids, kw", [(5, (114, 115, 116), {}), (3, (114, 0, 0), {}), (2, (60000, 0, 0), {}),
                                        (2, (114, 0, 0), {"mode": 0}), (2, (114, 0, 0), {"mode": 2}), (2, (114, 0, 0), {"lists": False})])
def test_a_list_the_variables_do_not_fit_is_not_named(n, ids, kw):
    st, plain = _script_state(n, REPEL_WAIT, ids, **kw), _script_state(n, 0x08000000)
    assert st.options is None and st.summary() == plain.summary() and st.prompt_open


@needs_hns
def test_a_multichoice_is_named_by_its_id_in_the_roms_list_table():
    """One command of each opcode in the ROM's scripts, and a yes/no and an id past the table, which name nothing."""
    from pipeline.rom.profile import load_profile
    n_lists = load_profile(HNS).layouts["ScriptLists"]["count"]
    free, names = 0x440000, ["PETALBURG", "SLATEPORT", "EXIT"]                       # list 0

    def after(cmd: bytes, n: int):
        rom = HNS_ROM[:free] + b"\x02" * 8 + cmd + HNS_ROM[free + 8 + len(cmd):]
        return _script_state(n, 0x08000000 + free + 8 + len(cmd), rom=rom).options
    for op, tail in ((0x6F, b"\0"), (0x70, b"\0\0"), (0x71, b"\2\0")):           # x, y, id, then its own arguments
        assert after(bytes((op, 0, 0, 0)) + tail, 3) == names, hex(op)
        assert after(bytes((op, 0, 0, 0)) + tail, 4) is None                       # not the open menu's count
        assert after(bytes((op, 0, 0, n_lists)) + tail, 3) is None
    yes_no = [i + 3 for i in range(0x280000, free) if HNS_ROM[i] == 0x6E and HNS_ROM[i + 1] < 30 and HNS_ROM[i + 2] < 20]
    assert yes_no and all(_script_state(2, 0x08000000 + i).options is None for i in yes_no)


def _party_state(slots, count, **kw):
    return read_state(Fake(count=count, party=b"".join(s or bytes(100) for s in slots), **kw), make_profile())


def test_a_slot_past_the_count_is_only_ever_the_players_own():
    a, b, c = (build_party_mon(personality=p) for p in (1, 2, 3))
    mate = [build_party_mon(personality=p, ot_id=77) for p in (7, 8, 9)]
    bad = build_party_mon(personality=5, checksum_override=0x1234)
    for slots, count, want in (
            ([a, b], 3, [1, 2]),                            # the count lags behind a slot the game emptied
            ([a, b, None, *mate], 2, [1, 2]), ([a, b, c, *mate], 3, [1, 2, 3]),     # a tag partner's three
            ([a, b, bad], 2, [1, 2]),                       # bytes that are no Pokémon
            ([a], 0, []),                                   # no party counted yet (a new game, a wipe)
            ([a, b, None, c], 2, [1, 2, 3])):
        st = _party_state(slots, count)
        assert [m.personality for m in st.party] == want, (count, want)
        assert st.party_gap == (want == [1, 2, 3] and slots[2] is None), (count, want)


def test_a_traded_member_past_a_lagging_count_is_read_or_said_to_be_missing():
    team = [build_party_mon(personality=i, ot_id=77 if i == 5 else 0x10002) for i in range(1, 6)]
    st = _party_state(team, 4)                              # a catch was just swapped into slot 4 of a party of five
    assert len(st.party) == 5 or st.party_gap
    flags = make_profile(symbols={"gBattleTypeFlags": sym(0x03000600)})      # three and one: only the battle's kind tells
    for kind, gap in ((0, True), (1 << 22, False)):
        f = Fake(count=3, cb2=BATTLE, party=b"".join(team[1:]))
        f.mem[0x03000600] = struct.pack("<I", kind)
        assert read_state(f, flags).party_gap is gap, kind


def test_a_battles_party_menu_in_battle_order_is_no_moving_party():
    from tests.test_battle_flag import PARTY
    a, b, c = (build_party_mon(personality=p) for p in (1, 2, 3))
    p = make_profile(symbols={"gMain.inBattle": Symbol(addr=0x03000539, size=1, evidence=["t"], mask=2)})
    p.mode_signatures["party_menu"] = PARTY

    def read(cb2, *slots):
        f = Fake(count=3, cb2=cb2, party=b"".join(slots))
        f.mem[0x03000539] = b"\x02"
        return read_state(f, p)
    read(OVER, a, b, c)
    st = read(PARTY, b, a, c)                               # the one sent out is listed first
    assert [m.personality for m in st.party] == [1, 2, 3] and st.party_order == "team"
    assert not st.party_gap and "party_note" not in st.summary()


# -- a game option that replaces some species' first ability ------------------------------------------------------
ABILITY = 0x02000700


def _ability_state(byte, species=249, slot=0, setting=True):
    symbols = {"gSaveblock3.abilitySetting": Symbol(addr=ABILITY, size=1, mask=0x02, evidence=["t"])} if setting else {}
    mech = {"ability_setting": {"by_species": {"249": "Marvel Scale"}}} if setting else {}
    f = Fake(count=1, party=build_party_mon(species=species, ability_slot=slot))
    f.mem[ABILITY] = bytes([byte])
    return read_state(f, make_profile(symbols=symbols, mechanics=mech))


@pytest.mark.parametrize("byte, species, slot, setting, name", [
    (0x02, 249, 0, True, "Marvel Scale"), (0xFF, 249, 0, True, "Marvel Scale"),
    (0x00, 249, 0, True, None), (0xFD, 249, 0, True, None),          # the option off: the byte's other bits are not it
    (0x02, 249, 1, True, None), (0x02, 280, 0, True, None),          # another slot, another species
    (0x02, 249, 0, False, None)])                                    # a ROM without the setting
def test_the_ability_setting_replaces_a_listed_species_first_ability(byte, species, slot, setting, name):
    st = _ability_state(byte, species, slot, setting)
    assert st.party[0].ability_name == name
    assert st.ability_overrides == ({249: "Marvel Scale"} if setting and byte & 0x02 else {})


def test_the_replaced_ability_is_what_status_checks_and_an_incoming_switch_use():
    from types import SimpleNamespace as NS

    from pipeline.battle.preview import _incoming
    from pipeline.exec.status import StatusMixin
    on, off = (_ability_state(b).party[0] for b in (0x02, 0x00))
    tables = NS(species=lambda i: NS(name="Lugia", types=(1, 1), abilities=(46, 0, 0), gender_ratio=255),
                ability=lambda i: NS(name="Pressure"), type_name=lambda i: "Normal",
                move=lambda i: NS(name=f"M{i}", type=1, category=0, power=40, accuracy=100, pp=35), type_chart=dict)
    ex = StatusMixin()
    ex.battle = NS(tables=tables)
    assert (ex._ability(on), ex._ability(off)) == ("Marvel Scale", "Pressure")
    assert (_incoming(on, tables).ability, _incoming(off, tables).ability) == ("Marvel Scale", "Pressure")


@pytest.mark.parametrize("win, menu", [
    ((0, 2, 13, 8, 2), False),          # 1.15.2's speaker-name box over a message or a call
    ((0, 2, 13, 12, 2), False),         # its width follows the name
    ((0, 2, 13, 8, 4), True),           # a two-entry menu drawn in the same place
    ((0, 21, 13, 5, 2), True), ((0, 2, 9, 8, 2), True), ((1, 2, 13, 8, 2), True),
])
def test_the_speaker_name_box_is_not_a_choice_menu(win, menu):
    from pipeline.state.reader import menu_window_ok
    assert menu_window_ok(bytes(win).ljust(12, b"\0")) is menu
