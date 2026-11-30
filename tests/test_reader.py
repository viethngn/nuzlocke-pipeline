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
