"""A battle's memory as it was at one frame: what a page read inside a `EmuClient.watch` is judged by."""

from __future__ import annotations

from pipeline.battle.screen import PRINTER_SIZE, script_ranges, text_wait_printer
from pipeline.battle.state import TEXT_BYTES, TURN_COUNTER
from pipeline.rom.profile import Profile, require
from pipeline.state.pokemon import PARTY_MON_SIZE
from pipeline.state.reader import BATTLE_FLAG

# frames between two reads while a battle runs: with instant text the shortest page measured live on Heart & Soul stays
# 4 frames ("It's not very effective..."), a used/fainted/failed page 7 or more
WATCH_STEP = 2
WATCHED = (("gMain", 8), ("gBattlerControllerFuncs", 16), ("gActionSelectionCursor", 4), ("gMoveSelectionCursor", 4),
           ("gStringVar4", TEXT_BYTES), ("gBattleTypeFlags", 4), ("gMultiUsePlayerCursor", 1), (BATTLE_FLAG, 1),
           ("gPlayerPartyCount", 1), ("gPlayerParty", 6 * PARTY_MON_SIZE), (TURN_COUNTER, 1), ("gBattleWeather", 4))


def watch_ranges(p: Profile) -> list[tuple[int, int]]:
    """The text buffer first, then what `_screen`, `_fscreen` and the hit snaps read."""
    out = [(require(p, "gDisplayedStringBattle").addr, TEXT_BYTES),
           (require(p, "gBattleMons").addr, 4 * int(p.layouts["BattlePokemon.stride"]))]
    out += [(p.symbols[n].addr, size) for n, size in WATCHED if p.symbols.get(n) is not None]
    if (printer := text_wait_printer(p)) is not None:
        out.append((printer, PRINTER_SIZE))
    return out + (script_ranges(p) or [])


class FrameClient:
    """`live` with the reads inside `ranges` answered from `raws`, one watched frame (None: all live), and the ROM's from
    `rom`: every live read lets a frame pass. A press or an advance makes it live again."""

    def __init__(self, live, rom, ranges: list[tuple[int, int]] = (), raws: list[bytes] | None = None):
        self.live, self.rom, self.ranges, self.raws = live, rom, ranges, raws

    def _cut(self, addr: int, n: int) -> bytes | None:
        if self.rom is not None and self.rom.contains(addr, n):
            return self.rom.bytes_at(addr, n)
        return next((raw[addr - a:addr - a + n] for (a, size), raw in zip(self.ranges, self.raws or ())
                     if a <= addr and addr + n <= a + size), None)

    def read_many(self, ranges: list[tuple[int, int]]) -> list[bytes]:
        got = [self._cut(a, n) for a, n in ranges]
        rest = iter(self.live.read_many([r for r, raw in zip(ranges, got) if raw is None]) if None in got else ())
        return [next(rest) if raw is None else raw for raw in got]

    def read(self, addr: int, n: int) -> bytes:
        return self.read_many([(addr, n)])[0]

    def press(self, seq):
        self.raws = None
        return self.live.press(seq)

    def advance(self, frames: int):
        self.raws = None
        return self.live.advance(frames)

    def __getattr__(self, name: str):
        return getattr(self.live, name)
