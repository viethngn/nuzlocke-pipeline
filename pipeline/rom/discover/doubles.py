"""Double-battle discovery: ``battle_doubles`` (``nuz discover --only battle_doubles``; refused on a real run).

At the left Pokemon's action menu of a trainer double battle it finds the target picker's controller signature and
its cursor byte (gMultiUsePlayerCursor), the show-targets / show-field signatures when the left knows such a move,
and the party menu's controller signature; then it widens the per-battler cursor symbols to u8[4].

A is pressed only on FIGHT, on POKéMON and on a move whose screen `seats.screen_for` names (it opens that screen):
never in the picker, a show screen or the party menu, so nothing is ever confirmed. Every screen is left with B and
read back; on anything unexpected the step stops with nothing more pressed.
"""

from __future__ import annotations

from pipeline.battle.field_screen import read_field_screen
from pipeline.battle.screen import BATTLE_TYPE_DOUBLE
from pipeline.battle.mechanics import target_of
from pipeline.battle.seats import reachable, screen_for
from pipeline.battle.state import read_field
from pipeline.emu.client import EmuClient
from pipeline.rom.discover.battle import _cands, _is_rom, _tap
from pipeline.rom.discover.core import Ask, Found, Snapshot, snapshot
from pipeline.rom.extract.battle_script import _handler_reads
from pipeline.rom.profile import ProfileError

# 1.9.3 battle_controller_player.c sTargetIdentities: the picker cursor's battler order (Right/Down step one way);
# pret pokeemerald's is the same (src/battle_controller_player.c:184), and its picker starts on the foe's left too
TARGET_CYCLE = (0, 2, 3, 1)
STABLE, STEP, LIMIT = 30, 10, 240     # frames: a screen counts once (callback2, controller) holds for STABLE
FIGHT, POKEMON = 0, 2
KEYS = {"picker": ("gMultiUsePlayerCursor", "battle_signatures.target_picker"),
        "show_targets": ("battle_signatures.show_targets",), "show_field": ("battle_signatures.show_field",),
        "party_select": ("battle_signatures.party_select",)}
WIDEN = "widened to u8[4]: 1.9.3 u8[MAX_BATTLERS_COUNT]; entry 0 discovered earlier; every use is read back"


class _Stop(Exception):
    """An unexpected screen: the step stops with nothing more pressed."""


def find_target_cursor(snaps: list[Snapshot], values: list[int]) -> list[int]:
    """Addresses whose byte equals ``values[i]`` in ``snaps[i]``."""
    out: list[int] = []
    first = bytes([values[0]])
    for base, d0 in snaps[0].items():
        ds = [s[base] for s in snaps]
        i = d0.find(first)
        while i != -1:
            if all(d[i] == v for d, v in zip(ds, values)):
                out.append(base + i)
            i = d0.find(first, i + 1)
    return out


def _pend(out: Found, names, why: str) -> bool:
    for n in names:
        out.pending[n] = why
    return False


def _settle(c: EmuClient, out: Found, ready=lambda s: True):
    """The screen once ``ready`` and (callback2, left controller) constant for STABLE frames; None within LIMIT."""
    key, since, t = None, 0, 0
    while True:
        s = read_field_screen(c, out)
        k = (s.cb2, s.ctrls[0])
        if not ready(s):
            key = None
        elif k != key:
            key, since = k, t
        elif t - since >= STABLE:
            return s
        if t >= LIMIT:
            return None
        c.advance(STEP)
        t += STEP


def _to(c: EmuClient, out: Found, which: str, target: int) -> bool:
    """Move the left battler's action or move cursor (2x2 grid) to ``target``; True when it reads back."""
    def cur() -> int | None:
        s = read_field_screen(c, out)
        return (s.action_cursors if which == "action" else s.move_cursors)[0]
    v = cur()
    if v is None:
        return False
    # Left/Up first: the game blocks a step into a missing move's cell, and the lower cells always exist
    if v % 2 and not target % 2:
        _tap(c, "Left")
    if v // 2 and not target // 2:
        _tap(c, "Up")
    if target % 2 and not v % 2:
        _tap(c, "Right")
    if target // 2 and not v // 2:
        _tap(c, "Down")
    return cur() == target


def _back(c: EmuClient, out: Found, *menus: str) -> None:
    """B once per menu name; each must read back (battle mode, the left controller == that signature)."""
    for want in menus:
        _tap(c, "B")
        sig = out.battle_signatures[want]
        if _settle(c, out, lambda s: s.mode == "battle" and s.ctrls[0] == sig) is None:
            raise _Stop(f"B did not return to the {want}")


def _move_for(fs, tables, kind: str):
    alive = fs.alive()
    for i, m in enumerate(fs.battlers[0].moves):
        if m["pp"] and screen_for(target_of(tables.move(m["id"])), 0, alive) == kind:
            return i, m
    return None


def _open_move(c: EmuClient, out: Found, i: int, m: dict):
    """From the left action menu: FIGHT, A, the move cursor to ``i``, A. Returns the settled new screen."""
    sigs = out.battle_signatures
    act, mov = sigs["action_menu"], sigs["move_menu"]
    if not _to(c, out, "action", FIGHT):
        raise _Stop("the action cursor did not read back FIGHT (0); A not pressed")
    _tap(c, "A")                                   # FIGHT: opens the move list, selects nothing
    if _settle(c, out, lambda s: s.mode == "battle" and s.ctrls[0] == mov) is None:
        raise _Stop("A on FIGHT did not open the move menu")
    if not _to(c, out, "move", i):
        _back(c, out, "action_menu")
        raise _Stop(f"the move cursor did not read back {i} ({m['name']}); A not pressed")
    _tap(c, "A")                                   # the move: opens its target screen (seats.screen_for)
    s = _settle(c, out, lambda s: s.mode == "battle" and s.ctrls[0] not in (act, mov))
    if s is None:
        raise _Stop(f"A on {m['name']} opened no new stable screen")
    if s.ctrls[2] == act:
        raise _Stop(f"A on {m['name']} confirmed it (the right battler's action menu is up): finish the turn by hand")
    v = s.ctrls[0]
    if not (_is_rom(v) and v & 1):
        raise _Stop(f"after A on {m['name']} the left controller 0x{v:08X} is not a THUMB ROM function")
    return s


def _picker(c, out: Found, fs, tables) -> bool:
    hit = _move_for(fs, tables, "picker")
    if hit is None:
        return _pend(out, KEYS["picker"], "the left battler knows no single-target move with PP")
    i, m = hit
    v = _open_move(c, out, i, m).ctrls[0]
    out.battle_signatures["target_picker"] = v
    out.pending.pop("battle_signatures.target_picker", None)
    alive = fs.alive()
    ring = [b for b in TARGET_CYCLE if b in reachable(target_of(tables.move(m["id"])), 0, alive)]
    start = 1 if 1 in alive else 3                 # 1.9.3: the foe's left, or the right when the left is gone
    snaps = [snapshot(c)]
    for _ in range(2):
        _tap(c, "Right")
        snaps.append(snapshot(c))
    if read_field_screen(c, out).ctrls[0] != v:
        raise _Stop("the target picker is no longer up after Right; no B pressed")
    found: dict[int, str] = {}
    if start in ring:
        for how, order in (("Right steps forward", ring), ("Right steps back", ring[::-1])):
            j = order.index(start)
            vals = [order[(j + k) % len(order)] for k in range(3)]
            for a in find_target_cursor(snaps, vals):
                found.setdefault(a, f"u8 battler ids {vals} over Right, Right ({how})")
    _back(c, out, "move_menu", "action_menu")
    if len(found) > 1:                             # a copy follows it too: the picker's own code names the real one
        lits = _handler_reads(tables.rom, v & ~1)[0]
        named = {a: f"{how}, the only one of {_cands(sorted(found))} its code names"
                 for a, how in found.items() if a in lits}
        found = named if len(named) == 1 else found
    if len(found) != 1:
        return _pend(out, ["gMultiUsePlayerCursor"],
                     f"picker of {m['name']} from battler {start} over {ring}: " + _cands(sorted(found)))
    (a, how), = found.items()
    out.pending.pop("gMultiUsePlayerCursor", None)
    out.add("gMultiUsePlayerCursor", a, 1,
            f"{how} in the target picker of {m['name']} (controller 0x{v:08X}); 1.9.3 cursor order {TARGET_CYCLE} "
            f"over the reachable battlers {ring}, starting on battler {start}; " + _cands([a]))
    return True


def _show(c, out: Found, fs, tables, kind: str) -> bool:
    hit = _move_for(fs, tables, kind)
    if hit is None:
        return _pend(out, KEYS[kind], "the left battler knows no such move (with PP); those moves stay refused")
    out.battle_signatures[kind] = _open_move(c, out, *hit).ctrls[0]
    out.pending.pop(f"battle_signatures.{kind}", None)
    _back(c, out, "move_menu", "action_menu")
    return True


def _party(c, out: Found) -> bool:
    if "party_menu" not in out.mode_signatures:
        return _pend(out, KEYS["party_select"], "needs mode_signatures.party_menu (the field_menus step)")
    if not _to(c, out, "action", POKEMON):
        raise _Stop("the action cursor did not read back POKéMON (2); A not pressed")
    _tap(c, "A")                                   # POKéMON: opens the party menu, selects nothing
    s = _settle(c, out, lambda s: s.mode == "party_menu")
    if s is None:
        raise _Stop("A on POKéMON did not open a stable party menu")
    v, ok = s.ctrls[0], True
    if _is_rom(v) and v & 1 and v != out.battle_signatures["action_menu"]:
        out.battle_signatures["party_select"] = v
        out.pending.pop("battle_signatures.party_select", None)
    else:
        ok = _pend(out, KEYS["party_select"], f"left controller 0x{v:08X} in the party menu is not a new THUMB function")
    _back(c, out, "action_menu")
    return ok


def step_battle_doubles(c: EmuClient, ask: Ask, out: Found, tables) -> bool:
    """Trainer double battle, left action menu, test run: picker, show screens and party menu, each backed out with B.

    ``tables`` is RomTables (``move(id).target``; read_field's decoding)."""
    ask("On a TEST run, in a trainer double battle, wait for the left Pokémon's action menu "
        "(FIGHT / BAG / POKéMON / RUN), then press Enter")
    every = [k for ks in KEYS.values() for k in ks]
    try:
        s = read_field_screen(c, out)
    except ProfileError as e:
        return _pend(out, every, f"needs the battle_ram symbols ({e}); nothing pressed")
    why = ("not in a battle" if s.mode != "battle"
           else "needs gBattleTypeFlags (the trainer step)" if s.flags is None
           else "not a double battle" if not s.flags & BATTLE_TYPE_DOUBLE
           else "the left battler's action menu is not up" if s.ctrls[0] != out.battle_signatures.get("action_menu")
           else None)
    fs = None if why else read_field(c, out, tables)
    if why is None and (fs is None or fs.empty(0)):
        why = "the left battler is not readable or is empty"
    if why:
        return _pend(out, every, why + "; nothing pressed")
    stages = [("picker", lambda: _picker(c, out, fs, tables)),
              ("show_targets", lambda: _show(c, out, fs, tables, "show_targets")),
              ("show_field", lambda: _show(c, out, fs, tables, "show_field")),
              ("party_select", lambda: _party(c, out))]
    if getattr(tables, "vanilla", False):
        # pret pokeemerald has no B_SHOW_TARGETS screen: A on a spread or field move confirms it (HandleInputChooseMove)
        stages = [s for s in stages if not s[0].startswith("show_")]
        out.skipped["battle_doubles.show_targets/show_field"] = (
            "not applicable on vanilla: no show-targets screen (A on such a move would use it), never pressed")
    ok = True
    for n, (name, run) in enumerate(stages):
        try:
            ok = run() and ok
        except _Stop as e:
            _pend(out, KEYS[name], f"stopped: {e}; nothing more pressed")
            _pend(out, [k for later, _ in stages[n + 1:] for k in KEYS[later]], f"not reached (stopped at {name})")
            return False
    for name in ("gActionSelectionCursor", "gMoveSelectionCursor"):
        sym = out.symbols[name]
        if sym.size < 4:
            out.add(name, sym.addr, 4, *sym.evidence, WIDEN)
    return ok
