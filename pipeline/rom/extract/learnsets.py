"""Per-species learnsets: level-up, TM/HM and tutor moves, evolutions.

Seaglass `SpeciesInfo` (208-byte entries) pointer fields, confirmed on the Torchic entry:
  +0x8c levelUpLearnset (move,level pairs)   +0x90 teachableLearnset (u16 moves, 0xFFFF end)
  +0x94 eggMoveLearnset (not output)         +0x98 evolutions
`teachableLearnset` is ONE list holding TM/HM moves and tutor moves; `tm` is its intersection with
the moves the TM/HM items teach, `tutor` is the rest.

Vanilla pokeemerald (layout "vanilla") has bit sets instead: gTMHMLearnsets (u32[2] per species, bit k =
sTMHMMoves[k], FOREACH_TMHM order) and sTutorLearnsets (u32, bit n = gTutorMoves[n]); `teachable` is tm + tutor.
"""
from __future__ import annotations

from pipeline.rom.extract.items import tm_moves
from pipeline.world.rom_image import ROM_BASE

MAX_LIST = 200


def read_u16_list(rom, p: int) -> list[int] | None:
    """u16 list ending 0xFFFF at ROM address `p`; None if it runs off the ROM or is unterminated."""
    out: list[int] = []
    end = ROM_BASE + len(rom)
    while len(out) < MAX_LIST and p + 2 <= end:
        v = rom.u16(p)
        if v == 0xFFFF:
            return out
        out.append(v)
        p += 2
    return None


def find_teachable_field(rom, tables, tm_set: set[int]) -> int | None:
    """Offset of teachableLearnset: on the Torchic entry, the pointer (not levelUp/evolutions)
    to a 0xFFFF-ended move list with the most TM/HM moves, at least 8 of them and >= 40%."""
    sp = tables.profile.rom_tables["species"]
    torchic = next((i for i in range(1, int(sp.get("count", 0)))
                    if tables.species(i).name.lower() == "torchic"), None)
    if torchic is None:
        return None
    addr, stride, _ = tables._t("species")
    ent = addr + torchic * stride
    known = {int(v) for k, v in (sp.get("fields") or {}).items() if k != "teachableLearnset"}
    best = None
    for off in range(0, stride - 3, 4):
        if off in known:
            continue
        v = rom.u32(ent + off)
        if not ROM_BASE <= v < ROM_BASE + len(rom) - 2:
            continue
        lst = read_u16_list(rom, v)
        if not lst:
            continue
        hits = len(set(lst) & tm_set)
        if hits >= 8 and hits / len(lst) >= 0.4 and (best is None or hits > best[0]):
            best = (hits, off)
    return best[1] if best else None


def split_teachable(teachable: list[int], tm_set: set[int]) -> tuple[list[int], list[int]]:
    """(tm, tutor): teachable moves that a TM/HM item teaches, and the rest, each in ROM order."""
    return ([m for m in teachable if m in tm_set], [m for m in teachable if m not in tm_set])


def _bits(rom, t, table: str, sid: int, moves_table: str) -> list[int]:
    """Move ids of the set bits of species `sid`'s entry in `table` (little-endian, bit k -> moves_table[k])."""
    a, stride = t._check(table, sid)
    v = int.from_bytes(rom.bytes_at(a, stride), "little")
    m0, mstride, mcount = t._t(moves_table)
    return [rom.u16(m0 + k * mstride) for k in range(mcount) if v >> k & 1]


def decode_vanilla_learnsets(ctx) -> dict:
    rom, t = ctx.rom, ctx.tables
    missing = [n for n in ("tmhm_learnsets", "tmhm_moves", "tutor_learnsets", "tutor_moves")
               if n not in ctx.profile.rom_tables]
    if missing:
        ctx.report.check("vanilla TM/HM and tutor tables found", False, f"no {missing} in profile; run `nuz tables`")
        return {}
    out: dict = {}
    for sid in range(1, int(ctx.profile.rom_tables["species"].get("count", 0))):
        s = t.species(sid)
        if not s.name:
            continue
        tm = _bits(rom, t, "tmhm_learnsets", sid, "tmhm_moves")
        tutor = _bits(rom, t, "tutor_learnsets", sid, "tutor_moves")
        out[str(sid)] = {
            "name": s.name,
            "level_up": [[lv, m, t.move(m).name] for lv, m in t.learnset(sid)],
            "teachable": tm + tutor,
            "teachable_names": [t.move(m).name for m in tm + tutor],
            "tm": tm,
            "tutor": tutor,
            "evolutions": t.evolutions(sid),
        }
    return out


def decode_learnsets(ctx) -> dict:
    rom, t = ctx.rom, ctx.tables
    if getattr(t, "vanilla", False):
        return decode_vanilla_learnsets(ctx)
    tm_set = set(tm_moves(rom, t).values())
    sp = ctx.profile.rom_tables["species"]
    off = (sp.get("fields") or {}).get("teachableLearnset")
    if off is None:
        off = find_teachable_field(rom, t, tm_set)
        if off is None:
            ctx.report.check("teachableLearnset field found", False,
                             "no Torchic pointer decodes to a TM-heavy move list")
            return {}
        sp.setdefault("fields", {})["teachableLearnset"] = off
        sp.setdefault("evidence", []).append(
            f"teachableLearnset @{off:#x}: Torchic pointer to a 0xFFFF-ended move list mostly of TM/HM moves")
    if getattr(t, "from_layout", False):     # the ROM-found offset must be the engine layout's
        ctx.report.check(f"teachableLearnset @{off:#x} is the layout's", off == t._L["species"]["teachable_learnset"])
    base, stride, _ = t._t("species")
    count = int(sp.get("count", 0))
    out: dict = {}
    for sid in range(1, count):
        s = t.species(sid)
        if not s.name:
            continue                                   # blank name = unused id
        p = rom.u32(base + sid * stride + off)
        teach: list[int] = []
        if ROM_BASE <= p < ROM_BASE + len(rom):
            lst = read_u16_list(rom, p)
            if lst is None:
                ctx.report.undecoded("teachable", base + sid * stride + off,
                                     f"species {sid} ({s.name}) teachable list not 0xFFFF-ended")
            else:
                teach = lst
        tm, tutor = split_teachable(teach, tm_set)
        out[str(sid)] = {
            "name": s.name,
            "level_up": [[lv, m, t.move(m).name] for lv, m in t.learnset(sid)],
            "teachable": teach,
            "teachable_names": [t.move(m).name for m in teach],
            "tm": tm,
            "tutor": tutor,
            "evolutions": t.evolutions(sid),
        }
    return out


def step_learnsets(ctx) -> None:
    from pipeline.rom.extract.output import write_json
    from pipeline.rom.profile import save_profile

    data = decode_learnsets(ctx)
    if not data:
        return
    save_profile(ctx.profile)
    ctx.data["learnsets"] = data
    write_json(ctx.rom_id, "learnsets", data)
    ctx.report.table("learnsets", {
        "species": len(data), "tm_hm_moves": len(tm_moves(ctx.rom, ctx.tables)),
        "note": "gTMHMLearnsets bits -> sTMHMMoves, sTutorLearnsets bits -> gTutorMoves; teachable = tm + tutor"
        if getattr(ctx.tables, "vanilla", False) else "teachableLearnset is one list (TM/HM + tutor); tm = teachable in the TM/HM item "
                                   "moves, tutor = the rest"})
    tor = next((v for v in data.values() if v["name"].lower() == "torchic"), None)
    ctx.report.check("Torchic level-up has Scratch and Growl",
                     bool(tor) and {"SCRATCH", "GROWL"} <= {x[2].upper() for x in tor["level_up"][:4]})
    ctx.report.check("Torchic has TM/HM moves", bool(tor and tor["tm"]))
