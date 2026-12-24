"""`--only battle_text`: the ROM's battle strings (gBattleStringsTable) as templates, and a check of every hand phrase.

The table is found by the code that reads it, never by its words: expansion 1.9.3 `BufferStringBattle`
(src/battle_message.c:3049) reads `gBattleStringsTable[stringID - BATTLESTRINGS_TABLE_START]` as
`sub rX, #K; lsl rX, #2; ldr r, [rX, rTable]`, so K is the table's first id. The slots are NULL (ids with no
string) or pointers to 0xFF-terminated strings. The other strings of that function's literal pool (the intros and
send-outs it picks in code, STRINGID_INTROMSG and co) go to `other`; two are named by their placeholders.
Templates keep the 0xFD placeholders as `{B_<name>}` (1.9.3 include/battle_message.h B_TXT_* ids, expanded by
src/battle_message.c:3268 BattleStringExpandPlaceholders) and the breaks as `\\n`, `\\l`, `\\p` (0xFE, 0xFA, 0xFB,
pret's own notation).
"""
from __future__ import annotations

import re
import struct

from pipeline.rom.charmap import (_EN, _EXT_ARGS, EXT_CTRL, ONE_ARG_SINGLES, PLACEHOLDER, REPLACEMENT, TERMINATOR,
                                  encode_text)
from pipeline.rom.engine import load_engine_data

MIN_SLOTS = 500         # 1.9.3 has BATTLESTRINGS_COUNT 713 slots; the other long string-pointer runs lack such a reader
MIN_SLOTS_VANILLA = 300  # pret pokeemerald: BATTLESTRINGS_COUNT 381 - BATTLESTRINGS_TABLE_START 12 = 369 slots
MAX_STRING = 0x400      # a battle string's 0xFF falls within this many bytes
FN_REACH = 0x2000       # bytes searched back to the reader's `push {.., lr}` and forward for its pool loads
BREAKS = {0xFE: "\n", 0xFA: "\\l", 0xFB: "\\p"}
_IDS = load_engine_data("battle_string_ids")
_PLACEHOLDER = {v: k for k, v in _IDS["placeholders"].items()}
# layout "vanilla": pret pokeemerald's STRINGID_* and B_TXT_* ids (data/pokeemerald_battle_string_ids.json); its reader,
# BufferStringBattle (src/battle_message.c:2243), indexes the table the same way
_IDS_VANILLA = load_engine_data("battle_string_ids", "vanilla")
_PLACEHOLDER_VANILLA = {v: k for k, v in _IDS_VANILLA["placeholders"].items()}
# The ids our battle code reads (Task 1 survey Q7: the table entries behind the literals of screen.py, actor.py,
# hits.py, the recorder, and Truant / recharge; the flee and faint lines of actor.py's outcome), plus PKMNGAINEDEXP
USED = tuple(f"STRINGID_{n}" for n in (
    "PKMNGAINEDEXP", "PKMNGREWTOLV", "TRYTOLEARNMOVE1", "TRYTOLEARNMOVE3", "STOPLEARNINGMOVE", "USENEXTPKMN",
    "ENEMYABOUTTOSWITCHPKMN", "GIVENICKNAMECAPTURED", "PKMNDATAADDEDTODEX", "NOPPLEFT", "BUTNOPPLEFT",
    "PKMNHASNOMOVESLEFT", "PKMNMOVEISDISABLED", "PKMNCANTUSEMOVETORMENT", "PKMNCANTUSEMOVETAUNT",
    "PKMNCANTUSEMOVESEALED", "GRAVITYPREVENTSUSAGE", "PKMNCANTUSEMOVETHROATCHOP", "BUTPOKEMONCANTUSETHEMOVE",
    "BUTHOOPACANTUSEIT", "POKEMONCANNOTUSEMOVE", "BELCHCANTSELECT", "CURRENTMOVECANTSELECT", "PKMNGOTENCORE",
    "PKMNENCOREENDED", "PLAYERWHITEOUT", "PLAYERWHITEOUT2", "PLAYERLOSTTOENEMYTRAINER", "PLAYERPAIDPRIZEMONEY",
    "GOTAWAYSAFELY", "WILDPKMNFLED", "PKMNFLEDFROMBATTLE", "PKMNFLEDUSINGITS", "PKMNFLEDUSING", "ATTACKERFAINTED",
    "TARGETFAINTED", "PLAYERDEFEATEDTRAINER1", "TWOENEMIESDEFEATED", "DEFEATEDOPPONENTBYREFEREE", "PLAYERGOTMONEY",
    "SUPEREFFECTIVE", "PKMNABSORBEDNUTRIENTS", "AQUARINGHEAL", "PKMNSITEMRESTOREDHPALITTLE",
    "PKMNSXRESTOREDHPALITTLE2", "PKMNRESTOREDHPUSING", "PKMNSITEMRESTOREDHEALTH", "PKMNLOAFING", "PKMNMUSTRECHARGE",
    "PKMNREGAINEDHEALTH", "PKMNSLEPTHEALTHY"))
# 1.15.2 on: a USED name that engine no longer has -> its successor, the id the same battle script prints there now;
# None: no successor, the line is never printed (absent, as D-376 writes a vanilla field phrase)
SUCCESSOR = {
    # exp193 data/battle_scripts_1.s:5427,5441 BattleScript_FaintAttacker/Target; exp1152 :4012 BattleScript_FaintBattler
    "STRINGID_ATTACKERFAINTED": "STRINGID_BATTLERFAINTED", "STRINGID_TARGETFAINTED": "STRINGID_BATTLERFAINTED",
    # exp193 :5603 the wild loss's money line; exp1152 :4195
    "STRINGID_PLAYERWHITEOUT2": "STRINGID_PLAYERWHITEOUT2_WILD",
    # exp193 :5610 the trainer loss's prize-money line; exp1152 :4201
    "STRINGID_PLAYERPAIDPRIZEMONEY": "STRINGID_PLAYERWHITEOUT2_TRAINER",
    # exp193 :5607 "lost against <trainer>": exp1152 BattleScript_LocalBattleLost (:4180-4205) prints no such line
    "STRINGID_PLAYERLOSTTOENEMYTRAINER": None,
}
# (phrase kind, value) -> the ids that print it (exp193 and hns src/battle_message.c: the weather, terrain and overworld
# weather id tables; data/battle_scripts_1.s). A name an engine lacks is skipped
FIELD_LINES = {k: tuple(f"STRINGID_{n}" for n in names.split()) for k, names in {
    ("weather_start", "rain"): "STARTEDTORAIN DOWNPOURSTARTED PKMNMADEITRAIN",
    ("weather_start", "sun"): "SUNLIGHTGOTBRIGHT PKMNSXINTENSIFIEDSUN",
    ("weather_start", "sand"): "SANDSTORMBREWED PKMNSXWHIPPEDUPSANDSTORM ASANDSTORMKICKEDUP",
    ("weather_start", "hail"): "STARTEDHAIL SNOWWARNINGHAIL",
    ("weather_start", "snow"): "STARTEDSNOW SNOWWARNINGSNOW",
    ("weather_start", "harsh_sun"): "EXTREMELYHARSHSUNLIGHT",
    ("weather_start", "heavy_rain"): "HEAVYRAIN",
    ("weather_start", "strong_winds"): "MYSTERIOUSAIRCURRENT",
    ("weather_continue", "rain"): "RAINCONTINUES DOWNPOURCONTINUES ITISRAINING",
    ("weather_continue", "sun"): "SUNLIGHTSTRONG SUNLIGHTISHARSH",
    ("weather_continue", "sand"): "SANDSTORMRAGES SANDSTORMISRAGING",
    ("weather_continue", "hail"): "HAILCONTINUES ITISHAILING",
    ("weather_continue", "snow"): "SNOWCONTINUES ITISSNOWING",
    ("weather_suppressed", None): "AIRLOCKACTIVATES",
    ("weather_end", "rain"): "RAINSTOPPED",
    ("weather_end", "sun"): "SUNLIGHTFADED",
    ("weather_end", "sand"): "SANDSTORMSUBSIDED",
    ("weather_end", "hail"): "HAILSTOPPED",
    ("weather_end", "snow"): "SNOWSTOPPED",
    ("weather_end", "harsh_sun"): "EXTREMESUNLIGHTFADED",
    ("weather_end", "heavy_rain"): "HEAVYRAINLIFTED",
    ("weather_end", "strong_winds"): "STRONGWINDSDISSIPATED",
    ("terrain_start", "electric"): "TERRAINBECOMESELECTRIC",
    ("terrain_start", "grassy"): "TERRAINBECOMESGRASSY",
    ("terrain_start", "misty"): "TERRAINBECOMESMISTY",
    ("terrain_start", "psychic"): "TERRAINBECOMESPSYCHIC",
    ("terrain_end", "electric"): "ELECTRICTERRAINENDS",
    ("terrain_end", "grassy"): "GRASSYTERRAINENDS",
    ("terrain_end", "misty"): "MISTYTERRAINENDS",
    ("terrain_end", "psychic"): "PSYCHICTERRAINENDS",
}.items()}
# `other` keys: the reader's pool string whose placeholders are exactly these, in order (1.9.3
# sText_Trainer1WantsToBattle, sText_TwoTrainersWantToBattle); kept only when one pool string has them
NAMED = {"trainer_intro": ("B_TRAINER1_CLASS", "B_TRAINER1_NAME"),
         "two_trainers_intro": ("B_TRAINER1_CLASS", "B_TRAINER1_NAME", "B_TRAINER2_CLASS", "B_TRAINER2_NAME")}
# sub rX,#K; lsl rY,rX,#2, at any byte (the even ones are checked in code); the ldr rZ,[..] (register offset) follows
# it directly or after one instruction (Seaglass's second reader has a `mov` there), or an add then ldr [rD, #0]
_READER = re.compile(rb"(?s)(?=.[\x38-\x3f][\x80-\xbf]\x00)")


def decode_template(data: bytes, placeholders: dict[int, str] = _PLACEHOLDER) -> str:
    """A battle string as a template: like charmap.decode_text, but 0xFD <id> is kept as {B_<name>} and 0xFA / 0xFB
    as \\l / \\p."""
    out, i, n = [], 0, len(data)
    while i < n and data[i] != TERMINATOR:
        b = data[i]
        i += 1
        if b in BREAKS:
            out.append(BREAKS[b])
        elif b == PLACEHOLDER:
            if i < n:
                out.append("{%s}" % placeholders.get(data[i], f"B_0x{data[i]:02X}"))
            i += 1
        elif b == EXT_CTRL:
            i += 1 + _EXT_ARGS.get(data[i], 0) if i < n else 0
        elif b in ONE_ARG_SINGLES:
            i += 1
        else:
            out.append(_EN.get(b, REPLACEMENT))
    return "".join(out)


def _string(rom, p: int) -> bytes | None:
    """The 0xFF-terminated string at ROM address p, terminator included, or None."""
    if not rom.contains(p):
        return None
    raw = rom.bytes_at(p, min(MAX_STRING, 0x08000000 + len(rom) - p))
    end = raw.find(b"\xff")
    return raw[:end + 1] if end >= 0 else None


def _slots(rom, t: int) -> int:
    """How many words from t are each NULL or a pointer to a string, up to the last pointer (trailing NULLs are the
    array's unused end, or padding)."""
    n = last = 0
    while rom.contains(t + 4 * n, 4) and ((w := rom.u32(t + 4 * n)) == 0 or _string(rom, w) is not None):
        n += 1
        last = n if w else last
    return last


def find_battle_strings(rom, min_slots: int = MIN_SLOTS, start: int | None = None) -> dict | None:
    """{addr, start, count, basis, reader} of the battle string table, or None when no table, or more than one, has
    a reader of the BufferStringBattle shape (and >= min_slots slots; with `start`, a reader subtracting exactly it)."""
    data = rom.bytes_at(0x08000000, len(rom))
    tables: dict[int, list[tuple[int, int]]] = {}
    for m in _READER.finditer(data):
        o = m.start()
        if o % 2:
            continue
        sub, lsl = struct.unpack_from("<2H", data, o)
        x, k, y = (sub >> 8) & 7, sub & 0xFF, lsl & 7
        if (lsl >> 3) & 7 != x:
            continue
        nxt = struct.unpack_from("<3H", data, o + 4) if o + 10 <= len(data) else ()
        lds = [h for h in nxt[:2] if h >> 9 == 0x2C and y in ((h >> 6) & 7, (h >> 3) & 7)]
        # pret pokeemerald's agbcc build: `add rD, rY, rT; ldr rZ, [rD, #0]` in place of the register-offset ldr
        lds += [h for h, h2 in zip(nxt, nxt[1:]) if h >> 9 == 0x0C and y in ((h >> 6) & 7, (h >> 3) & 7)
                and h2 & 0xFFC0 == 0x6800 and (h2 >> 3) & 7 == h & 7]
        if not lds:
            continue
        rm, rn = (lds[0] >> 6) & 7, (lds[0] >> 3) & 7
        t_reg = rn if rm == y else rm
        for q in range(o - 2, max(o - 18, 0), -2):    # the table's own literal load, a few instructions before
            h = data[q] | data[q + 1] << 8
            if h >> 11 == 0x09 and (h >> 8) & 7 == t_reg:      # ldr rT, [pc, #imm]
                lit = ((q + 4) & ~3) + (h & 0xFF) * 4
                if lit + 4 <= len(data):
                    tables.setdefault(struct.unpack_from("<I", data, lit)[0], []).append((0x08000000 + o, k))
                break
    found = {t: users for t, users in tables.items()
             if t % 4 == 0 and rom.contains(t, 4) and len({k for _, k in users}) == 1 and _slots(rom, t) >= min_slots
             and start in (None, users[0][1])}
    if len(found) != 1:
        return None
    (t, users), = found.items()
    return {"addr": t, "start": users[0][1], "count": _slots(rom, t), "reader": users[0][0],
            "basis": f"the only run of >= {min_slots} string-or-NULL words read as `sub #{users[0][1]}; lsl #2; "
                     f"ldr [table]` (at {', '.join(f'0x{a:08X}' for a, _ in users)})"}


# 1.15.2's direct read: lsl rY, rX, #2 then ldr rZ, [rY, rT] (register offset)
_DIRECT = re.compile(rb"(?s)(?=[\x80-\xbf]\x00.[\x58\x59])")


def find_battle_strings_direct(rom, count: int) -> dict | None:
    """1.15.2 on: BufferStringBattle reads gBattleStringsTable[stringID] with no BATTLESTRINGS_TABLE_START (exp1152
    src/battle_message.c:2837), as `ldr rT, =table` a few instructions before `lsl rY, rX, #2; ldr rZ, [rY, rT]`.
    The table: the only one so read whose string-or-NULL slots number exactly `count`, the engine's STRINGID_COUNT
    (a sound-effect name table of 675 slots, read the 1.9.3 way, is no candidate)."""
    data = rom.bytes_at(0x08000000, len(rom))
    tables: dict[int, list[int]] = {}
    for m in _DIRECT.finditer(data):
        o = m.start()
        if o % 2:
            continue
        lsl, ldr = struct.unpack_from("<2H", data, o)
        y = lsl & 7
        rm, rn = (ldr >> 6) & 7, (ldr >> 3) & 7
        if y not in (rm, rn):
            continue
        t_reg = rn if rm == y else rm
        for q in range(o - 2, max(o - 10, 0), -2):    # the table's own literal load, a few instructions before
            h = data[q] | data[q + 1] << 8
            if h >> 11 == 0x09 and (h >> 8) & 7 == t_reg:
                lit = ((q + 4) & ~3) + (h & 0xFF) * 4
                if lit + 4 <= len(data):
                    tables.setdefault(struct.unpack_from("<I", data, lit)[0], []).append(0x08000000 + o)
                break
    found = {t: users for t, users in tables.items()
             if t % 4 == 0 and rom.contains(t, 4) and _slots(rom, t) == count}
    if len(found) != 1:
        return None
    (t, users), = found.items()
    return {"addr": t, "start": 0, "count": count, "reader": min(users),
            "basis": f"the only run of exactly {count} string-or-NULL words (STRINGID_COUNT) read as `lsl #2; "
                     f"ldr [table]`, indexed by the id directly (at {', '.join(f'0x{a:08X}' for a in sorted(users))})"}


def _pool_strings(rom, reader: int, skip: set[int], placeholders: dict[int, str] = _PLACEHOLDER) -> dict[int, str]:
    """Address -> template of each string the reader's function loads from its literal pools (not in `skip`): the
    function runs from the `push {.., lr}` before the reader to the next one, its pool words stepped over."""
    # shortcut: the function is bounded by `push {.., lr}` halfwords: a next function without one (a leaf) adds its
    # pool strings, a jump-table word 0x..B5.. cuts the walk short, no push within FN_REACH starts it mid-function;
    # upgrade to ending at the `pop {.., pc}` / `bx lr` after the last pool word seen if a ROM shows one of these
    start = reader
    while start > reader - FN_REACH and rom.u16(start) >> 8 != 0xB5:
        start -= 2
    lits, out, a = set(), {}, start + 2
    while a < start + FN_REACH and rom.contains(a, 2):
        if a in lits:
            a += 4
            continue
        h = rom.u16(a)
        if h >> 8 == 0xB5:
            break
        if h >> 11 == 0x09:
            lit = ((a + 4) & ~3) + (h & 0xFF) * 4
            lits.add(lit)
            w = rom.u32(lit) if rom.contains(lit, 4) else 0
            raw = _string(rom, w) if w not in skip else None
            if raw and len(raw) > 1 and REPLACEMENT not in (t := decode_template(raw, placeholders)):
                out[w] = t
        a += 2
    return out


def _phrases() -> dict:
    """phrase_check key -> the field or condition phrase, of every one that has a `rom` fragment."""
    from pipeline.battle import condition_phrases as cp
    from pipeline.battle.field import PHRASES
    return {f"field.{p.kind}.{p.match}": p for p in PHRASES if p.rom} | \
        {f"conditions.{p.name}.{p.match}": p for p in cp.ALL if p.rom}


def _fold(s: str) -> str:
    """As the live trackers read a line: lowercase, any line, scroll or page break one space."""
    return " ".join(s.replace("\\l", " ").replace("\\p", " ").lower().split())


def _fragments() -> dict[str, str]:
    """phrase_check key -> the `rom` fragment (\\n a line break) of every hand phrase that has one."""
    from pipeline.battle import condition_phrases as cp
    frags = {k: p.rom for k, p in _phrases().items()}
    for kind, rows in (("switch_in", cp.SWITCH_IN), ("switch_out", cp.SWITCH_OUT)):
        frags |= {f"conditions.{kind}.{m}": r for m, _, r in rows if r}
    frags |= {f"conditions.dragged_in.{cp.DRAGGED_IN[0]}": cp.DRAGGED_IN[1], "loaf": cp.LOAF[1],
              "recharge": cp.RECHARGE[1]}
    return {k: v.replace("\\n", "\n") for k, v in frags.items()}


def _in_rom(data: bytes, frag: str) -> int | None:
    """Where the fragment's bytes first occur in the ROM, or None (also when it cannot be encoded)."""
    try:
        o = data.find(encode_text(frag)[:-1])
    except ValueError:
        return None
    return 0x08000000 + o if o >= 0 else None


def _reworded(p, ids: dict, table: dict) -> bool:
    """Every line this ROM prints for field phrase `p`'s event (any value for None) is one the tracker reads as that
    event by another phrase: `p` is a wording the ROM does not use, not a change that can go unseen."""
    from pipeline.battle.field import PHRASES
    lines = [(v, _fold(table[ids[n]])) for (kind, v), names in FIELD_LINES.items()
             if kind == p.kind and p.value in (None, v) for n in names if ids.get(n) in table]
    return bool(lines) and all(any((q.kind, q.value) == (p.kind, v) and all(w in s for w in (q.match, *q.also))
                                   for q in PHRASES) for v, s in lines)


def read_battle_text(rom, profile=None) -> dict:
    """The content of extracted/battle_text.json (see the module doc); `basis` and `missing` are for the report.
    `profile` (or a layout string): layout "vanilla" reads pret pokeemerald's ids; a USED id that engine does not have
    (Gen 4+ moves) is not missing. 1.15.2 on: the engine's ids with the ROM's patch, the table read directly, and a
    USED name that engine dropped read from its SUCCESSOR (null when none)."""
    from pipeline.rom.tables import from_layout
    layout = profile if profile is None or isinstance(profile, str) else getattr(profile, "layout", None)
    vanilla, direct = layout == "vanilla", not isinstance(profile, str) and profile is not None and from_layout(profile)
    ids_data, ph = (_IDS_VANILLA, _PLACEHOLDER_VANILLA) if vanilla else (_IDS, _PLACEHOLDER)
    if direct:
        ids_data = load_engine_data("battle_string_ids", profile)
        ph = {v: k for k, v in ids_data["placeholders"].items()}
    # vanilla: gMoveDescriptionPointers (354 slots, read as [move - 1]) is long enough too; the start id tells them apart
    found = find_battle_strings(rom, MIN_SLOTS_VANILLA, ids_data["ids"]["STRINGID_TRAINER1LOSETEXT"]) if vanilla \
        else find_battle_strings_direct(rom, max(ids_data["ids"].values()) + 1) if direct \
        else find_battle_strings(rom)
    frags = _fragments()
    if found is None:
        data = rom.bytes_at(0x08000000, len(rom))
        return {"table": None, "strings": {}, "other": {},
                "phrase_check": {k: _in_rom(data, f) is not None for k, f in frags.items()}}
    t, start, count = found["addr"], found["start"], found["count"]
    words = [rom.u32(t + 4 * k) for k in range(count)]
    table = {start + k: decode_template(_string(rom, w), ph) for k, w in enumerate(words) if w}
    ids = ids_data["ids"]
    strings = {n: table[ids[n]] for n in USED if n in ids and ids[n] in table}
    if direct:
        strings |= {n: table.get(ids.get(s)) for n, s in SUCCESSOR.items() if n not in ids and (s is None or s in ids)}
    pool = _pool_strings(rom, found["reader"], set(words) | {t}, ph)
    other = {}
    for key, want in NAMED.items():
        hits = [a for a, s in pool.items() if tuple(re.findall(r"\{(B_\w+)\}", s)) == want]
        if len(hits) == 1:
            other[key] = {"addr": f"0x{hits[0]:08X}", "template": pool.pop(hits[0])}
    other |= {f"pool.0x{a:08X}": {"addr": f"0x{a:08X}", "template": s} for a, s in sorted(pool.items())}
    # a build breaks its lines anywhere, or not at all (1.15.2 wraps them when it prints: Heart & Soul stores spaces)
    lines, rows = [_fold(s) for s in list(table.values()) + [o["template"] for o in other.values()]], _phrases()
    # confirmed: the fragment is in a line, or the words the tracker itself looks for are (the fragment's rest differs);
    # never by a line whose words make the tracker reject it
    check = {k: any((_fold(f) in s or k in rows and all(w in s for w in (rows[k].match, *rows[k].also)))
                    and not any(w in s for w in getattr(rows.get(k), "not_", ())) for s in lines)
             for k, f in frags.items()}
    if vanilla:
        # pret's table holds every field message (weather, screens) a vanilla build prints, so a field phrase it lacks
        # is absent (None), not worded otherwise
        check = {k: ok or (None if k.startswith("field.") else False) for k, ok in check.items()}
    else:
        # a wording the ROM replaced by one the tracker reads too is absent as well, unless its bytes are elsewhere in
        # the ROM (Seaglass's "The terrain returned to normal!"): something outside the table may print those
        data = rom.bytes_at(0x08000000, len(rom))
        check = {k: None if ok is False and k.startswith("field.") and _reworded(rows[k], ids, table)
                 and _in_rom(data, frags[k]) is None and _in_rom(data, frags[k].replace("\n", " ")) is None else ok
                 for k, ok in check.items()}
    return {"table": {"addr": f"0x{t:08X}", "start": start, "count": count},
            "strings": strings, "other": other,
            "phrase_check": check,
            "basis": found["basis"], "missing": [n for n in USED if n in ids and n not in strings]
            + [n for n in SUCCESSOR if direct and n not in ids and strings.get(n) is None and SUCCESSOR[n]]}


def step_battle_text(ctx) -> None:
    from pipeline.rom.extract.output import write_json

    out = read_battle_text(ctx.rom, ctx.profile)
    basis, missing = out.pop("basis", None), out.pop("missing", [])
    write_json(ctx.rom_id, "battle_text", out)
    ctx.report.check("battle string table found by its reader", out["table"] is not None,
                     basis or "no table: phrase_check reads the whole ROM's bytes")
    if out["table"]:
        ctx.report.table("battle_text", out["table"] | {"strings": len(out["strings"]), "other": len(out["other"]),
                                                        "evidence": [basis]})
        ctx.report.check("every battle string our code reads has a template", not missing,
                         f"no template (NULL slot or id past the table) for {', '.join(missing)}" if missing else "")
        for key in NAMED:
            if key not in out["other"]:
                ctx.report.note(f"battle_text: no single pool string of the table's reader has {key}'s placeholders "
                                f"{NAMED[key]}: its rule keeps the fallback")
    data = ctx.rom.bytes_at(0x08000000, len(ctx.rom))
    frags = _fragments()
    for key, ok in out["phrase_check"].items():
        if ok is None and out["table"] and ctx.profile.layout != "vanilla":
            ctx.report.note(f"phrase {key}: this ROM words it otherwise, in lines the field tracker reads")
        elif not ok:
            where = _in_rom(data, frags[key])
            ctx.report.note(f"phrase {key} {frags[key]!r} is in no battle string of this ROM"
                            + (f"; its bytes are at 0x{where:08X}, outside the battle strings" if where
                               else "; nowhere in the ROM"))
