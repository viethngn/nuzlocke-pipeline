"""The battle string table: found by the code that reads it, decoded with placeholders; the hand phrases checked."""
import struct
from pathlib import Path

import pytest

from pipeline.battle.condition_phrases import LOAF, RECHARGE
from pipeline.rom.charmap import encode_text
from pipeline.rom.extract.battle_text import MIN_SLOTS, decode_template, find_battle_strings, read_battle_text
from pipeline.world.rom_image import RomImage

ROM = next(iter((Path(__file__).resolve().parent.parent / "roms").glob("seaglass-*/rom/*.gba")), None)
HNS = next(iter((Path(__file__).resolve().parent.parent / "roms").glob("pokemon-hns-79ee6df0/rom/*.gba")), None)
TABLE, STRS, CODE, POOL = 0x1000, 0x4000, 0x200, 0x220
ATK, T1_CLASS, T1_NAME = 0x0F, 0x1C, 0x1D        # B_TXT_* ids (1.9.3 include/battle_message.h)


def ph(code: int) -> bytes:
    return bytes([0xFD, code])


def make_rom(strings: dict[int, bytes], code=True, extra=b"") -> RomImage:
    """MIN_SLOTS table slots from 0x08001000 (slot k = id k+12), each a made-up string unless `strings` gives it (None
    leaves the slot NULL); with `code`, a function at 0x08000200 that does sub r3,#12; lsl r3,#2; ldr r0,[r3,r2]
    with r2 = the table from its pool, and a second pool word pointing at a made-up trainer intro."""
    data = bytearray(0x20000)
    at = STRS
    for k in range(MIN_SLOTS):
        s = strings.get(k + 12, encode_text(f"Filler line {k}."))
        if s is None:
            continue
        data[at:at + len(s)] = s
        struct.pack_into("<I", data, TABLE + 4 * k, 0x08000000 + at)
        at += len(s)
    intro = ph(T1_CLASS) + encode_text(" ")[:-1] + ph(T1_NAME) + encode_text("\nwants a duel!")
    data[at:at + len(intro)] = intro
    if code:
        # push {r4,lr}; ldr r2,[pc,#0x1C]; sub r3,#12; lsl r3,r3,#2; ldr r0,[r3,r2]; ldr r1,[pc,#0x18]; pop {r4,pc}
        struct.pack_into("<7H", data, CODE, 0xB510, 0x4A07, 0x3B0C, 0x009B, 0x5898, 0x4906, 0xBD10)
        struct.pack_into("<2I", data, POOL, 0x08000000 + TABLE, 0x08000000 + at)
    data[0x18000:0x18000 + len(extra)] = extra
    return RomImage.from_bytes(bytes(data))


def test_the_table_is_found_by_its_reader_and_null_slots_are_allowed():
    got = find_battle_strings(make_rom({20: None, 21: None}))
    assert (got["addr"], got["start"], got["count"]) == (0x08001000, 12, MIN_SLOTS)
    assert "sub" in got["basis"]


def with_reader(rom: RomImage, at: int, k: int, table: int, copy_from: int | None = None) -> RomImage:
    """The ROM with a second reader at `at` (sub r3,#k, then a `mov r0,r6` between its lsl and ldr) of `table`, and
    with `copy_from`, the table's MIN_SLOTS words copied there."""
    data = bytearray(rom.bytes_at(0x08000000, len(rom)))
    # push {r4,lr}; ldr r2,[pc,#0xC]; sub r3,#k; lsl r3,r3,#2; lsl r0,r6,#0; ldr r0,[r3,r2]; pop {r4,pc}
    struct.pack_into("<7HxxI", data, at, 0xB510, 0x4A03, 0x3B00 | k, 0x009B, 0x0030, 0x5898, 0xBD10,
                     0x08000000 + table)
    if copy_from is not None:
        data[table:table + 4 * MIN_SLOTS] = data[copy_from:copy_from + 4 * MIN_SLOTS]
    return RomImage.from_bytes(bytes(data))


def test_every_reader_votes_even_with_an_instruction_before_its_ldr():
    got = find_battle_strings(with_reader(make_rom({}), 0x300, 12, TABLE))
    assert got["start"] == 12 and "0x08000304" in got["basis"] and "0x08000204" in got["basis"]


def test_readers_that_disagree_on_the_first_id_refuse():
    assert find_battle_strings(with_reader(make_rom({}), 0x300, 13, TABLE)) is None


def test_two_tables_each_with_a_reader_refuse():
    assert find_battle_strings(with_reader(make_rom({}), 0x300, 12, 0x10000, copy_from=TABLE)) is None


def test_no_reader_no_table():
    assert find_battle_strings(make_rom({}, code=False)) is None


def test_a_template_keeps_its_placeholders_and_breaks():
    s = ph(ATK) + encode_text(" zips\nby!")[:-1] + b"\xfb\xff"
    assert decode_template(s) == "{B_ATK_NAME_WITH_PREFIX} zips\nby!\\p"
    rom = make_rom({13: s})
    out = read_battle_text(rom)
    assert out["table"] == {"addr": "0x08001000", "start": 12, "count": MIN_SLOTS}
    assert out["strings"]["STRINGID_PKMNGAINEDEXP"] == "{B_ATK_NAME_WITH_PREFIX} zips\nby!\\p"


def test_the_intro_comes_from_the_readers_pool_by_its_placeholders():
    out = read_battle_text(make_rom({}))
    assert out["other"]["trainer_intro"]["template"] == "{B_TRAINER1_CLASS} {B_TRAINER1_NAME}\nwants a duel!"


def test_phrase_check_true_only_for_a_fragment_in_some_template():
    loaf = encode_text(LOAF[1].replace("\\n", "\n"))
    out = read_battle_text(make_rom({100: ph(ATK) + encode_text(" ")[:-1] + loaf}))
    assert out["phrase_check"]["loaf"] is True and out["phrase_check"]["recharge"] is False
    assert all(k.startswith(("field.", "conditions.")) or k in ("loaf", "recharge") for k in out["phrase_check"])


def test_a_fragments_line_break_matches_a_scroll_or_page_break():
    loaf = encode_text(LOAF[1].replace("\\n", "\n")).replace(b"\xfe", b"\xfa")
    assert read_battle_text(make_rom({100: ph(ATK) + encode_text(" ")[:-1] + loaf}))["phrase_check"]["loaf"] is True


def test_a_fragment_stored_with_a_space_for_its_line_break_is_found():
    out = read_battle_text(make_rom({100: ph(ATK) + encode_text(" fell for the Taunt!")}))["phrase_check"]
    assert out["conditions.taunt.fell for the taunt!"] is True
    assert out["conditions.encore.got an encore!"] is False and out["field.weather_start.it started to rain"] is False


def test_a_phrase_is_not_confirmed_by_a_line_its_tracker_rejects():
    out = read_battle_text(make_rom({100: ph(ATK) + encode_text(" was\nidentified!")}))["phrase_check"]
    assert out["conditions.foresight.was identified!"] is True and out["conditions.foresight.identified"] is False


def test_a_wording_the_rom_replaced_is_absent_only_when_the_tracker_reads_every_line_of_its_event():
    key = "field.weather_start.sunlight got bright"
    turned, rays = encode_text("The sunlight turned harsh!"), encode_text("intensified the sun's rays!")
    check = lambda slots, **kw: read_battle_text(make_rom(slots, **kw))["phrase_check"][key]      # noqa: E731
    assert check({240: turned, 331: rays}) is None                                      # SUNLIGHTGOTBRIGHT, Drought
    assert check({240: encode_text("The sun is blazing!"), 331: rays}) is False         # sun could go unseen
    assert check({}) is False                                                           # no line of the event known
    # the old wording's bytes outside the table: something else may print them
    assert check({240: turned, 331: rays}, extra=encode_text("The sunlight got bright!")) is False


def test_a_replaced_wording_stays_unconfirmed_when_its_line_reads_as_another_event():
    rays = encode_text("intensified the sun's rays!")
    check = lambda slots: read_battle_text(make_rom(slots))["phrase_check"]      # noqa: E731
    sun, misty = "field.weather_start.sunlight got bright", "field.terrain_start.mist swirled about"
    assert check({240: encode_text("It started to rain!"), 331: rays})[sun] is False            # another weather
    assert check({240: encode_text("The sunlight is harsh!"), 331: rays})[sun] is False         # up already, no start
    assert check({240: encode_text("The sunlight turned\nextremely harsh!"), 331: rays})[sun] is False
    assert check({496: encode_text("The battlefield got weird!")})[misty] is False              # another terrain
    assert check({496: encode_text("Mist swirled around\nthe battlefield!")})[misty] is None


@pytest.mark.skipif(HNS is None, reason="Heart & Soul ROM not present")
def test_heart_and_soul_words_every_weather_and_terrain_line_as_the_tracker_reads_it():
    from pipeline.battle.field import FieldTracker
    from pipeline.rom.profile import load_profile
    check = read_battle_text(RomImage(HNS), load_profile("pokemon-hns-79ee6df0"))["phrase_check"]
    assert not [k for k, ok in check.items() if ok is False and k.startswith(("field.weather", "field.terrain"))]

    def out(*lines):
        t = FieldTracker(check)
        for ln in lines:
            t.feed(ln)
        return t.export()
    calm = out("Wild Pidgey appeared!")
    assert (calm["weather"], calm["weather_may_be"], calm["terrain_may_be"], calm["source"]) == (None, [], [], "text")
    # its own lines, the ones shown at battle start included
    for line, w in (("The sunlight turned harsh!", "sun"), ("The sunlight is harsh!", "sun"), ("It's raining!", "rain"),
                    ("A sandstorm kicked up!", "sand"), ("The hail is crashing down.", "hail")):
        assert (out(line)["weather"], out(line)["weather_may_be"]) == (w, []), line
    for line, t in (("An electric current is running across the battlefield!", "electric"),
                    ("The battlefield is covered with grass!", "grassy"),
                    ("Mist swirls around the battlefield!", "misty"), ("The battlefield seems weird!", "psychic")):
        assert (out(line)["terrain"], out(line)["terrain_may_be"]) == (t, []), line
        assert out(line)["counters"]["terrain"]["elapsed"] is None      # already up: its start was not seen


def test_without_a_table_the_check_reads_the_whole_rom():
    out = read_battle_text(make_rom({}, code=False, extra=encode_text(RECHARGE[1].replace("\\n", "\n"))))
    assert out["table"] is None and out["strings"] == {} and out["other"] == {}
    assert out["phrase_check"]["recharge"] is True and out["phrase_check"]["loaf"] is False


@pytest.mark.skipif(ROM is None, reason="Seaglass ROM not present")
def test_seaglass():
    out = read_battle_text(RomImage(ROM))
    assert out["table"] == {"addr": "0x084C9A44", "start": 12, "count": 701}
    assert "gained" in out["strings"]["STRINGID_PKMNGAINEDEXP"]
    assert out["phrase_check"]["loaf"] and out["phrase_check"]["recharge"]
    assert "would like to battle" in out["other"]["trainer_intro"]["template"]
    assert "0x08086FA0" in out["basis"] and "0x08088" in out["basis"]       # both readers vote (survey Q7)
