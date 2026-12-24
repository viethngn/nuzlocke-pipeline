"""Battle RAM discovery: ``battle_ram`` (gBattleMons and friends), ``bag`` and ``trainer`` steps.

These run only through ``nuz discover <rom> --only battle_ram|battle_bag|trainer``. The pure finders
work on snapshots; the steps drive the client with a handful of button presses and never
select a move or an item. Struct offsets are discovered by value (Seaglass's structs are newer
than the expansion 1.9.3 header, whose offset comments are wrong), never copied from a header.
"""

from __future__ import annotations

import struct
from types import SimpleNamespace
from dataclasses import dataclass, field

from pipeline.battle.screen import is_prompt, stable_overworld
from pipeline.battle.state import TEXT_BYTES
from pipeline.emu.client import EmuClient, KeyPress
from pipeline.rom.charmap import decode_text, encode_text
from pipeline.rom.discover.core import (
    EWRAM, IDLE_FRAMES, ROM_RANGE, SETTLE_FRAMES, Ask, Found, Snapshot, _read, _vanilla,
    snapshot,
)
from pipeline.rom.discover.dialogue import _pick
from pipeline.rom.symbols import pret_tiebreak
from pipeline.rom.layout import load_layout
from pipeline.rom.tables import TYPE_NAMES
from pipeline.state.bag import pocket_order
from pipeline.state.pokemon import PARTY_MON_SIZE, Mon, decode_party_mon

WINDOW = 0x80            # bytes after the species anchor that a BattlePokemon field may sit in
MAX_STRIDE = 0x200
UI_WAIT = 40             # frames to let a menu redraw after a button press
STATS = (("attack", "atk"), ("defense", "def"), ("speed", "spe"),
         ("spAttack", "spa"), ("spDefense", "spd"))
BATTLE_TEXT_SIZE = 400   # sizeof(gDisplayedStringBattle) in expansion; the buffer start is what matters
ENCRYPTION_KEY_PRIOR = 0xAC   # vanilla SaveBlock2.encryptionKey, used only to rank candidates


# -- BattlePokemon ----------------------------------------------------------------------
@dataclass
class BattleMonMatch:
    addr: int
    stride: int | None
    offsets: dict[str, int]
    evidence: dict[str, str]
    missing: list[str] = field(default_factory=list)


def _occ(win: bytes, pat: bytes, align: int = 1) -> list[int]:
    out, i = [], win.find(pat)
    while i != -1:
        if i % align == 0:
            out.append(i)
        i = win.find(pat, i + 1)
    return out


def _u16_at(win: bytes, v: int) -> list[int]:
    return _occ(win, struct.pack("<H", v), 2)


def _resolve_fields(win: bytes, lead: Mon, types: tuple, abilities: tuple, ability_width: int = 2,
                    mystery: int = 10) -> BattleMonMatch | None:
    """Find every BattlePokemon field of ``lead`` inside ``win`` (starting at the species). ``ability_width``: bytes
    of the ability field (expansion u16, vanilla u8); ``mystery``: the ??? type id a third type slot may hold."""
    offs: dict[str, int] = {"species": 0}
    ev: dict[str, str] = {"species": f"found by value: u16 {lead.species} (anchor)"}
    taken: set[int] = {0, 1}
    missing: list[str] = []

    def free(o: int, n: int) -> bool:
        return not any(b in taken for b in range(o, o + n))

    def claim(name: str, o: int, n: int, why: str) -> None:
        offs[name] = o
        ev[name] = why
        taken.update(range(o, o + n))

    def by_value(name: str, pat: bytes, align: int, what: str) -> int | None:
        c = [o for o in _occ(win, pat, align) if free(o, len(pat))]
        if not c:
            return None
        claim(name, c[0], len(pat), f"found by value: {what}"
              + (f" ({len(c)} candidates, first taken)" if len(c) > 1 else ""))
        return c[0]

    # strong, distinctive fields first
    if by_value("nickname", encode_text(lead.nickname)[:-1], 1, f"nickname bytes {lead.nickname!r}") is None:
        return None
    if by_value("personality", struct.pack("<I", lead.personality), 4,
                f"u32 personality 0x{lead.personality:08X}") is None:
        return None
    if by_value("otId", struct.pack("<I", lead.ot_id), 4, f"u32 otId 0x{lead.ot_id:08X}") is None:
        missing.append("otId")
    if by_value("moves", struct.pack("<4H", *lead.moves), 2, f"4 x u16 moves {lead.moves}") is None:
        return None
    if by_value("pp", bytes(lead.pp), 1, f"4 x u8 pp {lead.pp}") is None:
        missing.append("pp")

    stats = [lead.stats[k] for _, k in STATS]
    run = _occ(win, struct.pack("<5H", *stats), 2)
    run = [o for o in run if free(o, 10)]
    if run:
        for i, (name, _) in enumerate(STATS):
            claim(name, run[0] + 2 * i, 2, f"found by value: u16 {stats[i]} (5 consecutive stats)")
        offs["stats"] = run[0]
        ev["stats"] = "found by value: atk, def, spe, spa, spd are consecutive u16"
    else:
        prev = -1
        for (name, k), v in zip(STATS, stats):
            c = [o for o in _u16_at(win, v) if free(o, 2)]
            nxt = [o for o in c if o > prev] or c
            if not nxt:
                missing.append(name)
                continue
            claim(name, nxt[0], 2, f"found by value: u16 {v} (scattered, {len(c)} candidate(s))")
            prev = nxt[0]

    # hp / maxHP: the pair of u16 closest together; full health is a tie broken by header order
    hp_c = [o for o in _u16_at(win, lead.hp) if free(o, 2)]
    mx_c = [o for o in _u16_at(win, lead.max_hp) if free(o, 2)]
    pairs = [(h, m) for h in hp_c for m in mx_c if h != m and (lead.hp != lead.max_hp or h < m)]
    if not pairs:
        return None
    h, m = min(pairs, key=lambda p: (abs(p[0] - p[1]), p[0]))
    tie = lead.hp == lead.max_hp
    claim("hp", h, 2, f"found by value: u16 hp {lead.hp}"
          + ("; hp == maxHP so the pair is told apart by header order (hp first)" if tie else ""))
    claim("maxHP", m, 2, f"found by value: u16 maxHP {lead.max_hp}"
          + ("; header order (after hp)" if tie else ""))

    lv = sorted((o for o in _occ(win, bytes([lead.level])) if free(o, 1)),
                key=lambda o: (abs(o - h), o))
    if not lv:
        return None
    claim("level", lv[0], 1, f"found by value: u8 level {lead.level} ({len(lv)} candidate(s), "
          "nearest to hp)")

    st = [o for o in _occ(win, bytes([6] * 8)) if free(o, 8)]
    if st:
        claim("statStages", st[0], 8, "found by value: 8 x u8 == 6 (neutral stages)")
    else:
        missing.append("statStages")

    tcand = [o for o in _occ(win, bytes(types[:2])) if free(o, 3)]
    tcand = [o for o in tcand if win[o + 2] in (0, mystery)] or tcand
    if tcand:
        claim("types", tcand[0], 3, f"found by value: u8 {types[0]},{types[1]} then third byte "
              f"0x{win[tcand[0] + 2]:02X} ({len(tcand)} candidate(s))")
    else:
        missing.append("types")
    want = {a for a in abilities if a}
    acand = [o for a in want for o in (_u16_at(win, a) if ability_width == 2 else _occ(win, bytes([a])))
             if free(o, ability_width)]
    if acand:
        ref = offs.get("types", offs["pp"] if "pp" in offs else 0)
        o = min(acand, key=lambda x: (abs(x - ref), x))
        claim("ability", o, ability_width, f"found by value: u{8 * ability_width} "
              f"{int.from_bytes(win[o:o + ability_width], 'little')} is one "
              f"of the species' abilities {sorted(want)} ({len(acand)} candidate(s), nearest types)")
    else:
        missing.append("ability")

    # IV bitfield: by value if the IVs are not all zero, else header order after moves
    packed = sum(v << (5 * i) for i, v in enumerate(lead.ivs.values()))
    iv_c = [o for o in range(0, len(win) - 3, 4)
            if packed and struct.unpack_from("<I", win, o)[0] & 0x3FFFFFFF == packed and free(o, 4)]
    if iv_c:
        claim("ivs", iv_c[0], 4, f"found by value: u32 low 30 bits == packed IVs 0x{packed:08X}")
    else:
        _infer(win, offs, ev, taken, "ivs", offs["moves"] + 8, 4, "after moves (header order)")
    # fields that read zero for this mon are placed by header order next to a found neighbour
    if lead.held_item:
        if by_value("item", struct.pack("<H", lead.held_item), 2, f"u16 held item {lead.held_item}") is None:
            missing.append("item")
    else:
        _infer(win, offs, ev, taken, "item", offs["maxHP"] + 2, 2, "right after maxHP (header order)")
    if lead.status:
        if by_value("status1", struct.pack("<I", lead.status), 4, f"u32 status {lead.status:#x}") is None:
            missing.append("status1")
    else:
        _infer(win, offs, ev, taken, "status1", offs["personality"] + 4, 4,
               "right after personality (header order)")
    if "status1" in offs:
        _infer(win, offs, ev, taken, "status2", offs["status1"] + 4, 4,
               "right after status1 (header order)")
    for name in ("ivs", "item", "status1", "status2"):
        if name not in offs:
            missing.append(name)
    return BattleMonMatch(0, None, offs, ev, missing)


def _infer(win: bytes, offs: dict, ev: dict, taken: set, name: str, o: int, n: int,
           where: str) -> None:
    """Place a zero-valued field by header order, only if the spot is free and reads zero."""
    if o + n > len(win) or any(b in taken for b in range(o, o + n)) or any(win[o:o + n]):
        return
    offs[name] = o
    ev[name] = f"inferred (zero at discovery): {where}"
    taken.update(range(o, o + n))


def find_battle_mons(snap: Snapshot, lead: Mon, types: tuple, abilities: tuple, *,
                     enemy: Mon | None = None, window: int = WINDOW,
                     max_stride: int = MAX_STRIDE, ability_width: int = 2,
                     mystery: int = 10) -> list[BattleMonMatch]:
    """Locate ``gBattleMons`` and its field offsets by the player's lead mon.

    Anchor: a 4-aligned u16 == lead species. Every other field is then found by value inside
    ``window`` bytes. With ``enemy`` (gEnemyParty[0]) the stride is the first 4-aligned
    distance at which entry 1 holds that mon (species, level, hp, maxHP, nickname); an anchor
    with no such entry is rejected.
    """
    pat = struct.pack("<H", lead.species)
    out: list[BattleMonMatch] = []
    for base, data in snap.items():
        i = data.find(pat)
        while i != -1:
            if i % 4 == 0:
                m = _resolve_fields(data[i:i + window], lead, types, abilities, ability_width, mystery)
                if m is not None:
                    m.addr = base + i
                    if enemy is None:
                        out.append(m)
                    else:
                        m.stride = _find_stride(data, i, m.offsets, enemy, max_stride)
                        if m.stride is not None:
                            out.append(m)
            i = data.find(pat, i + 1)
    return sorted(out, key=lambda m: m.addr)


def _find_stride(data: bytes, i: int, offs: dict[str, int], enemy: Mon, max_stride: int) -> int | None:
    name = encode_text(enemy.nickname)[:-1]
    for stride in range(0x20, max_stride + 1, 4):
        e = i + stride
        if e + max(offs.values()) + 4 > len(data):
            break
        if struct.unpack_from("<H", data, e)[0] != enemy.species:
            continue
        if (data[e + offs["level"]] == enemy.level
                and struct.unpack_from("<H", data, e + offs["hp"])[0] == enemy.hp
                and struct.unpack_from("<H", data, e + offs["maxHP"])[0] == enemy.max_hp
                and data[e + offs["nickname"]:e + offs["nickname"] + len(name)] == name):
            return stride
    return None


# -- cursors, signatures, text --------------------------------------------------------
def find_cursor_byte(s0: Snapshot, s1: Snapshot, s2: Snapshot, delta: int,
                     start: int | None = None) -> list[int]:
    """Bytes that read x, x+delta, x across a press and its reverse (x == ``start`` if given)."""
    out: list[int] = []
    for base, d0 in s0.items():
        d1, d2 = s1[base], s2[base]
        for i, (a, b, c) in enumerate(zip(d0, d1, d2)):
            if (start is None or a == start) and b == a + delta and c == a and b < 0x80:
                out.append(base + i)
    return out


def _u32s(data: bytes) -> tuple:
    return struct.unpack_from(f"<{len(data) // 4}I", data)


def _is_rom(v: int) -> bool:
    return ROM_RANGE[0] <= v < ROM_RANGE[1]


def find_controller_signature(action: list[Snapshot], move: list[Snapshot],
                              run: list[Snapshot] | None = None) -> list[tuple[int, int, int]]:
    """``(addr, X, Y)`` for u32 slots that hold the ROM pointer X in every ``action`` snapshot
    and the ROM pointer Y != X in every ``move`` snapshot, with a ROM pointer in the next slot
    (gBattlerControllerFuncs[1]) throughout."""
    out: list[tuple[int, int, int]] = []
    for base in action[0]:
        a = [_u32s(s[base]) for s in action]
        m = [_u32s(s[base]) for s in move]
        for i in range(len(a[0]) - 1):
            x, y = a[0][i], m[0][i]
            # controller funcs are THUMB function pointers: ROM and odd (even ones are data)
            if x == y or not (_is_rom(x) and _is_rom(y) and x & 1 and y & 1):
                continue
            if all(w[i] == x for w in a) and all(w[i] == y for w in m) \
                    and all(_is_rom(w[i + 1]) for w in a + m):
                out.append((base + 4 * i, x, y))
    if run:
        # during "Got away safely!" entry 0 must hold one ROM pointer Z, constant over the
        # snapshots (Z may equal X or Y). Applied only if it leaves something.
        kept = [t for t in out if _run_value(run, t[0]) is not None]
        out = kept or out
    return out


def _run_value(run: list[Snapshot], addr: int) -> int | None:
    vals = {struct.unpack("<I", _read(s, addr, 4))[0] for s in run}
    if len(vals) == 1:
        (z,) = vals
        if _is_rom(z) and z & 1:
            return z
    return None


def choose_controller(cands: list[tuple[int, int, int]], prior: int | None) -> tuple[int, int, int] | None:
    """The only candidate, else the one nearest ``prior`` by the dialogue _pick rule."""
    if len(cands) == 1:
        return cands[0]
    if prior is None or not cands:
        return None
    addr = _pick([t[0] for t in cands], prior)
    return next((t for t in cands if t[0] == addr), None)


def find_battle_text(ewram: bytes, phrase: str = "appeared") -> list[int]:
    """EWRAM addresses of the encoded ``phrase``."""
    pat = encode_text(phrase)[:-1]
    out, i = [], ewram.find(pat)
    while i != -1:
        out.append(EWRAM[0] + i)
        i = ewram.find(pat, i + 1)
    return out


# -- stepping helpers -------------------------------------------------------------------
def _tap(c: EmuClient, key: str, wait: int = UI_WAIT) -> None:
    c.press([KeyPress(keys=(key,), hold=4, release=20)])
    c.advance(wait)


def _cycle(c: EmuClient, fwd: str, back: str, delta: int, start: int | None,
           cycles: int = 2) -> list[int]:
    """Press ``fwd`` then ``back`` ``cycles`` times; bytes that follow x, x+delta, x every time."""
    cands: set[int] | None = None
    for _ in range(cycles):
        c.advance(IDLE_FRAMES)
        s0 = snapshot(c)
        _tap(c, fwd)
        s1 = snapshot(c)
        _tap(c, back)
        s2 = snapshot(c)
        cur = set(find_cursor_byte(s0, s1, s2, delta, start))
        cands = cur if cands is None else cands & cur
    return sorted(cands or ())


def _byte(c: EmuClient, addr: int) -> int:
    return c.read(addr, 1)[0]


def _lead_enemy(c: EmuClient, layout: str, out: Found) -> tuple[Mon, Mon] | None:
    pp, ep = out.symbols.get("gPlayerParty"), out.symbols.get("gEnemyParty")
    if pp is None or ep is None:
        return None
    lead = decode_party_mon(c.read(pp.addr, PARTY_MON_SIZE), layout)
    enemy = decode_party_mon(c.read(ep.addr, PARTY_MON_SIZE), layout)
    if not isinstance(lead, Mon) or not isinstance(enemy, Mon):
        return None
    return lead, enemy


def _cands(addrs: list[int]) -> str:
    return f"{len(addrs)} candidate(s): " + ", ".join(f"0x{a:08X}" for a in addrs[:8])


# -- battle_ram ------------------------------------------------------------------------
def step_battle_ram(c: EmuClient, ask: Ask, layout: str, tables, out: Found) -> bool:
    """Wild battle: find gBattleMons (+ layout), gDisplayedStringBattle, the two cursors and the
    controller-function signatures; then leave through RUN. Never selects a move or a bag item.

    ``tables`` needs ``species(id)`` with ``.types`` and ``.abilities`` (RomTables)."""
    ask("Walk into tall grass until a wild battle starts and the FIGHT menu shows, then press Enter")
    pair = _lead_enemy(c, layout, out)
    if pair is None:
        out.pending["gBattleMons"] = "needs gPlayerParty and gEnemyParty in the profile"
        return False
    lead, enemy = pair
    sp = tables.species(lead.species)
    a_snaps = [snapshot(c)]
    snap = a_snaps[0]
    ok = True

    # gBattleMons ------------------------------------------------------------------------
    # ability width and the ??? type id from the ROM's own layout and type names (vanilla: u8 ability, Mystery 9)
    # the window: the engine's compiled BattlePokemon size when its layout has one (1.15.2: 136, otId at 0x80)
    structs = load_layout(getattr(tables, "profile", None) or SimpleNamespace(layout=layout)).structs
    width = structs["species"].get("abilities_width", 2)
    mystery = next(i for i, n in getattr(tables, "type_names", TYPE_NAMES).items() if n == "???")
    mons = find_battle_mons(snap, lead, tuple(sp.types), tuple(sp.abilities), enemy=enemy,
                            ability_width=width, mystery=mystery,
                            window=structs.get("battle_pokemon", {}).get("size", WINDOW))
    pret = pret_tiebreak(out.sha1, "gBattleMons", [m.addr for m in mons])
    if pret is not None:
        mons = [m for m in mons if m.addr == pret[0]]
    if len(mons) != 1:
        out.pending["gBattleMons"] = (f"anchor species {lead.species}, level {lead.level}, hp "
                                      f"{lead.hp}, nickname {lead.nickname!r}; "
                                      + _cands([m.addr for m in mons]) + "; need exactly one")
        ok = False
    else:
        m = mons[0]
        out.pending.pop("gBattleMons", None)
        fields = {k: v for k, v in m.offsets.items()}
        out.layouts["BattlePokemon"] = fields
        out.layouts["BattlePokemon.evidence"] = dict(m.evidence)
        out.layouts["BattlePokemon.stride"] = m.stride
        ev = [f"u16 species {lead.species} + level/hp/maxHP/stats/moves/pp/nickname/personality "
              f"matched the lead mon at +0x{fields['species']:X}..; entry 1 at +0x{m.stride:X} "
              f"holds gEnemyParty[0] (species {enemy.species}, level {enemy.level})",
              f"layout discovered by value, not from the 1.9.3 header: "
              + ", ".join(f"{k}@0x{v:X}" for k, v in sorted(fields.items(), key=lambda kv: kv[1])),
              "inferred (zero at discovery): "
              + (", ".join(k for k, e in m.evidence.items() if e.startswith("inferred")) or "none")]
        if m.missing:
            ev.append(f"not placed: {', '.join(m.missing)}")
        if pret is not None:
            ev.append(pret[1])
        out.add("gBattleMons", m.addr, 4 * m.stride, *ev)

    # gDisplayedStringBattle -------------------------------------------------------------
    # At the FIGHT menu the buffer holds "What will <name> do?" (Seaglass makes you press A past
    # "Wild X appeared!"); that string starts at the hit. Fall back to the "appeared" line.
    ew = snap[EWRAM[0]]
    hits = find_battle_text(ew, "What will")
    pick, how = hits, "'What will' prompt starts here"
    if not hits:
        hits = find_battle_text(ew, "appeared")
        prefix = encode_text(f"Wild {enemy.nickname} ")[:-1]
        starts = []
        for h in hits:
            s0 = h - len(prefix)
            starts.append(s0 if s0 >= EWRAM[0] and ew[s0 - EWRAM[0]:h - EWRAM[0]] == prefix else h)
        full = [s0 for s0, h in zip(starts, hits) if s0 != h]
        pick = full or starts
        how = "string starts 'Wild <name> ' here" if full else "start not confirmed"
    if len(pick) == 1:
        out.pending.pop("gDisplayedStringBattle", None)
        out.add("gDisplayedStringBattle", pick[0], BATTLE_TEXT_SIZE,
                f"EWRAM buffer holds the encoded battle text ({_cands(hits)}); {how}")
    else:
        out.pending["gDisplayedStringBattle"] = (
            "encoded 'What will' / 'appeared' " + _cands(hits) + "; need exactly one" if hits
            else "no 'What will' or 'appeared' text in the first battle snapshot")

    # action menu: cursor + controller signature, all in the same menu ------------------
    for _ in range(2):
        c.advance(15)
        a_snaps.append(snapshot(c))
    act = _cycle(c, "Right", "Left", 1, 0)
    if len(act) != 1:
        out.pending["gActionSelectionCursor"] = ("u8 0 -> +1 on Right -> 0 on Left, twice; "
                                                 + _cands(act))
        out.pending["gBattlerControllerFuncs"] = "move-menu snapshots need a verified action cursor"
        out.pending["gMoveSelectionCursor"] = "needs a verified action cursor before pressing A"
        return False
    act_addr = act[0]
    out.pending.pop("gActionSelectionCursor", None)
    out.add("gActionSelectionCursor", act_addr, 1,
            "u8 0 at the FIGHT menu, +1 after Right, back to 0 after Left (2 cycles); " + _cands(act))

    # move menu ---------------------------------------------------------------------------
    if _byte(c, act_addr) != 0:
        out.pending["gMoveSelectionCursor"] = "action cursor not at FIGHT; refusing to press A"
        return False
    n_moves = sum(1 for mv in lead.moves if mv)
    fwd, back, delta = ("Down", "Up", 2) if n_moves >= 3 else ("Right", "Left", 1)
    _tap(c, "A", 60)                          # FIGHT: opens the move list, selects nothing
    c.advance(IDLE_FRAMES)
    m_snaps = [snapshot(c)]
    for _ in range(2):
        c.advance(15)
        m_snaps.append(snapshot(c))
    mv = _cycle(c, fwd, back, delta, 0)
    if len(mv) == 1:
        out.pending.pop("gMoveSelectionCursor", None)
        out.add("gMoveSelectionCursor", mv[0], 1,
                f"u8 0 in the move menu, +{delta} after {fwd}, back to 0 after {back} (2 cycles); "
                f"lead has {n_moves} move(s)" + ("" if delta == 2 else
                                                 " (fewer than 3, so Right/Left used instead of Down/Up)")
                + "; " + _cands(mv))
    else:
        out.pending["gMoveSelectionCursor"] = f"+{delta} on {fwd}; " + _cands(mv)
        ok = False
    # leave: B out of the move menu (never a move); entry 0 must read X again ---------------
    _tap(c, "B", 60)
    if _byte(c, act_addr) != 0:
        out.pending["run"] = "action cursor not back at FIGHT after B; left the battle running"
        out.pending["gBattlerControllerFuncs"] = "run phase not reached"
        return False
    a_snaps.append(snapshot(c))
    _tap(c, "Right")
    _tap(c, "Down")
    if _byte(c, act_addr) != 3:
        out.pending["run"] = "action cursor did not reach RUN (3); not pressing A"
        out.pending["gBattlerControllerFuncs"] = "run phase not reached"
        return False
    c.press([KeyPress(keys=("A",), hold=4, release=20)])   # RUN; snapshots follow immediately
    r_snaps = []
    for _ in range(3):                      # "Got away safely!" text runs here
        c.advance(10)
        r_snaps.append(snapshot(c))
    sigs = find_controller_signature(a_snaps, m_snaps, r_snaps)
    pick = choose_controller(sigs, _vanilla("gBattlerControllerFuncs"))
    if pick is not None:
        addr, x, y = pick
        z = _run_value(r_snaps, addr)
        out.pending.pop("gBattlerControllerFuncs", None)
        out.battle_signatures = {"action_menu": x, "move_menu": y}
        out.add("gBattlerControllerFuncs", addr, 16,
                f"u32 [0] is ROM pointer 0x{x:08X} in the action menu (also after B from the move "
                f"menu) and 0x{y:08X} in the move menu, constant across {len(a_snaps)} / "
                f"{len(m_snaps)} snapshots over 30 frames; [1] is a ROM pointer throughout; "
                + (f"constant 0x{z:08X} during the RUN text" if z is not None
                   else "RUN-text value not constant (filter not applied)")
                + f"; {len(sigs)} candidate(s) after narrowing")
    else:
        desc = "; ".join(
            f"0x{a:08X} X=0x{x:08X} Y=0x{y:08X} Z="
            + (f"0x{_run_value(r_snaps, a):08X}" if _run_value(r_snaps, a) is not None else "varies")
            for a, x, y in sigs)
        out.pending["gBattlerControllerFuncs"] = (
            f"{len(sigs)} candidate(s), no unique pick and no vanilla prior nearby: {desc}")
        ok = False
    why = _finish_battle(c, out, pick[1:] if pick else None, pick[0] if pick else None)
    if why:
        out.pending["run"] = why
        ok = False
    return ok


FINISH_PRESSES = 5
_stable_overworld = stable_overworld   # shared with the battle actor (pipeline.battle.screen)


def _finish_battle(c: EmuClient, out: Found, xy: tuple[int, int] | None,
                   ctrl: int | None) -> str | None:
    """After A on RUN: press A only on a battle text page (mode battle, neither menu up, the text
    not a question) until the overworld is stable. Anything else, or anything unreadable, stops
    with nothing pressed. Returns why it failed, or None."""
    gm = out.symbols.get("gMain")
    text = out.symbols.get("gDisplayedStringBattle")
    over, bat = out.mode_signatures.get("overworld"), out.mode_signatures.get("battle")
    if gm is None or over is None or bat is None:
        return "cannot confirm leaving the battle: needs gMain and overworld/battle mode_signatures"
    cb2 = gm.addr + 4
    for i in range(FINISH_PRESSES + 1):
        c.advance(60)
        if _stable_overworld(c, cb2, over):
            return None
        if i == FINISH_PRESSES:
            break
        if struct.unpack("<I", c.read(cb2, 4))[0] != bat:
            continue
        if xy is None or ctrl is None or text is None:
            return ("after RUN the battle controller or battle text is unresolved, so nothing was "
                    "pressed: finish the battle by hand")
        if struct.unpack("<I", c.read(ctrl, 4))[0] in xy:
            return ("after RUN a battle menu is back (escape failed?); RUN not pressed again: "
                    "finish the battle by hand")
        t = decode_text(c.read(text.addr, TEXT_BYTES))
        if is_prompt(t):
            return f"after RUN the battle asks {' '.join(t.split())!r}; not answered: finish the battle by hand"
        c.press([KeyPress(keys=("A",), hold=4, release=20)])   # dismisses the battle text
    return (f"after RUN the overworld (callback2 0x{over:08X}) was not stable after "
            f"{FINISH_PRESSES} A presses; left as is")


# -- bag ---------------------------------------------------------------------------------
def find_ball_slots(sb1: bytes, sb2: bytes, ball_id: int, count: int) -> list[tuple[int, int, int]]:
    """``(sb1 offset, sb2 key offset, key16)``: a u16 item slot == ball_id whose u16 quantity,
    XORed with the low 16 bits of a SaveBlock2 u32 (encryptionKey), equals ``count``. Ranked
    with the vanilla key offset first."""
    keys: dict[int, list[int]] = {}
    for o in range(0, len(sb2) - 3, 4):
        keys.setdefault(struct.unpack_from("<H", sb2, o)[0], []).append(o)
    out: list[tuple[int, int, int]] = []
    for o in range(0, len(sb1) - 3, 2):
        iid, q = struct.unpack_from("<HH", sb1, o)
        if iid != ball_id:
            continue
        key16 = q ^ count
        for ko in keys.get(key16, ()):
            out.append((o, ko, key16))
    return sorted(out, key=lambda t: (t[1] != ENCRYPTION_KEY_PRIOR, t[0], t[1]))


def step_bag(c: EmuClient, ask: Ask, tables, out: Found) -> bool:
    """In a wild battle with Poke Balls: BAG (Right, A), find the pocket and cursor bytes, find the
    Poke Balls pocket in SaveBlock1 and the encryption key, then B out and Left back to FIGHT."""
    need = [n for n in ("gSaveBlock1Ptr", "gSaveBlock2Ptr") if n not in out.symbols]
    if need:
        out.pending["sb1.bagPokeBalls"] = f"needs {', '.join(need)} in the profile"
        return False
    ask("In a wild battle with the FIGHT menu showing (you have Poke Balls), press Enter")
    count_s = ask("How many POKé BALLs do you have? (type the number)").strip()
    ball_id = tables.item_id("POKé BALL")
    if not count_s.isdigit() or ball_id is None:
        out.pending["sb1.bagPokeBalls"] = f"count {count_s!r} / ball id {ball_id}"
        return False
    count = int(count_s)
    sb1 = struct.unpack("<I", c.read(out.symbols["gSaveBlock1Ptr"].addr, 4))[0]
    sb2 = struct.unpack("<I", c.read(out.symbols["gSaveBlock2Ptr"].addr, 4))[0]
    d1, d2 = c.read(sb1, 0x4000), c.read(sb2, 0x1000)
    slots = find_ball_slots(d1, d2, ball_id, count)
    cur = out.symbols.get("gActionSelectionCursor")
    if cur is not None:
        if _byte(c, cur.addr) != 0:
            out.pending["gBagPosition.pocket"] = "action cursor not at FIGHT; refusing to open the bag"
            return False
        _tap(c, "Right")
        if _byte(c, cur.addr) != 1:
            out.pending["gBagPosition.pocket"] = "action cursor did not reach BAG; not pressing A"
            return False
        _tap(c, "A", 90)
    else:
        ask("Open the BAG yourself (Right, then A on BAG), then press Enter")
    ok = True
    gm = out.symbols.get("gMain")
    if gm is not None:                          # the bag screen's callback2, what catch() waits for
        out.mode_signatures["bag"] = struct.unpack("<I", c.read(gm.addr + 4, 4))[0]
        out.pending.pop("mode_signatures.bag", None)
    else:
        out.pending["mode_signatures.bag"] = "needs gMain in the profile"
        ok = False
    shown = ask("Is the bag showing the POKé BALLS pocket right now? (type y; if not, press Left/Right "
                "until it is, then type y)").strip().lower()
    plus, minus = _cycle(c, "Right", "Left", 1, None), _cycle(c, "Left", "Right", -1, None)
    pocket = sorted(set(plus) & set(minus)) if plus and minus else (plus or minus)
    cursor = [a for a in (_cycle(c, "Down", "Up", 1, None) or _cycle(c, "Up", "Down", -1, None))
              if a not in pocket]
    pairs = [(pk, cu) for pk in pocket for cu in cursor if cu == pk + 3 + 2 * _byte(c, pk)]
    counts = f"{len(pocket)} pocket and {len(cursor)} cursor candidate(s)"
    if len(pairs) == 1:
        pk, cu = pairs[0]
        for name in ("gBagPosition.pocket", "gBagPosition.cursor", "gBagPosition"):
            out.pending.pop(name, None)
        out.add("gBagPosition.pocket", pk, 1,
                f"battle bag: byte +/-1 on Right/Left and restored; structural: cursorPosition[pocket] "
                f"== pocket+3+2*pocket (pocket {_byte(c, pk)}); {counts}")
        out.add("gBagPosition.cursor", cu, 2,
                f"battle bag: byte +/-1 on Down/Up and restored; structural: cursorPosition[pocket] "
                f"== pocket+3+2*pocket; {counts}")
        n = len(pocket_order(getattr(tables, "profile", None)))    # the size is where every reader takes the pocket count
        out.add("gBagPosition", pk - 5, 8 + 4 * n,
                f"structural: struct BagPosition base = pocket byte 0x{pk:08X} - 5, {n} pockets; {counts}")
    else:
        for name, got in (("gBagPosition.pocket", pocket), ("gBagPosition.cursor", cursor)):
            out.pending[name] = (f"pocket/cursor bytes cycling on the bag keys with cursor == pocket+3+2*pocket"
                                 f" (struct BagPosition); {len(pairs)} pair(s); {counts}; " + _cands(got))
        ok = False
    psym = out.symbols.get("gBagPosition.pocket")
    if shown.startswith("y") and psym is not None:
        out.layouts.setdefault("Bag", {})["balls_pocket"] = _byte(c, psym.addr)
        out.pending.pop("layouts.Bag.balls_pocket", None)
    else:
        out.pending["layouts.Bag.balls_pocket"] = "the Poke Balls pocket was not confirmed on screen"
        ok = False
    if len(slots) == 1 or (len(slots) > 1 and slots[0][1] == ENCRYPTION_KEY_PRIOR
                           and slots[1][1] != ENCRYPTION_KEY_PRIOR):
        off, ko, key16 = slots[0]
        out.pending.pop("sb1.bagPokeBalls", None)
        out.add("sb1.bagPokeBalls", off, 4,
                f"u16 item id {ball_id} (POKé BALL) at SaveBlock1+0x{off:X}; quantity XOR "
                f"key16 0x{key16:04X} == {count} (the in-game count); {len(slots)} candidate(s)")
        out.add("sb2.encryptionKey", ko, 4,
                f"u32 at SaveBlock2+0x{ko:X} has low 16 bits 0x{key16:04X}, the key that makes the "
                f"ball quantity read {count}" + ("; vanilla offset" if ko == ENCRYPTION_KEY_PRIOR else ""))
    else:
        out.pending["sb1.bagPokeBalls"] = (
            f"item id {ball_id} x{count}: {len(slots)} (slot, key) candidate(s) "
            + ", ".join(f"sb1+0x{o:X}/sb2+0x{k:X}" for o, k, _ in slots[:6]))
        ok = False
    _tap(c, "B", 90)                           # leave the bag, nothing selected
    if cur is not None and _byte(c, cur.addr) == 1:
        _tap(c, "Left")
    return ok


# -- trainer ---------------------------------------------------------------------------
def find_battle_type_flags(wild: Snapshot, trainer: Snapshot) -> list[int]:
    """Aligned u32 whose trainer-battle value has bit 3 (TRAINER) set, no bit above 0xFFFFFF, and
    whose wild-battle value is the same with bit 3 clear (bit 2 is set in every local battle, and
    the value persists after a battle, so neither is 0 in the wild)."""
    out: list[int] = []
    for base, t in trainer.items():
        w = _u32s(wild[base])
        for i, v in enumerate(_u32s(t)):
            if v & 8 and v <= 0xFFFFFF and w[i] == v & ~8:
                out.append(base + 4 * i)
    return out


def step_trainer(c: EmuClient, ask: Ask, out: Found) -> bool:
    ask("Start a wild battle and wait until the FIGHT menu shows, then press Enter")
    c.advance(IDLE_FRAMES)
    wild = snapshot(c)
    ask("Finish the wild battle, start a trainer battle, wait until the FIGHT menu shows, then "
        "press Enter")
    trainer = snapshot(c)
    cands = find_battle_type_flags(wild, trainer)
    pick = cands
    bm = out.symbols.get("gBattleMons")
    if len(cands) > 1 and bm is not None:
        near = [a for a in cands if EWRAM[0] <= a < bm.addr and bm.addr - a <= 0x1000]
        if len(near) == 1:
            pick = near
    pret = pret_tiebreak(out.sha1, "gBattleTypeFlags", cands) if len(pick) != 1 else None
    if pret is not None:
        pick = [pret[0]]
    if len(pick) != 1:
        out.pending["gBattleTypeFlags"] = ("u32 with bit 3 set in the trainer battle and the same "
                                           "value minus bit 3 in the wild battle; " + _cands(cands))
        return False
    out.pending.pop("gBattleTypeFlags", None)
    addr = pick[0]
    v = struct.unpack("<I", _read(trainer, addr, 4))[0]
    w = struct.unpack("<I", _read(wild, addr, 4))[0]
    others = [a for a in cands if a != addr]
    how = "pret symbol" if pret is not None else "nearest below gBattleMons"
    note = (f"; {len(cands)} candidate(s), {how} chosen over "
            + ", ".join(f"0x{a:08X}" for a in others)) if others else "; 1 candidate"
    out.add("gBattleTypeFlags", addr, 4,
            f"u32 0x{w:X} in a wild battle, 0x{v:X} (bit 3, BATTLE_TYPE_TRAINER, set) in a "
            "trainer battle" + note, *([pret[1]] if pret is not None else []))
    return True
