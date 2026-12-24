"""What the `fish` tool reads on an engine whose text printers are a linked list (1.15.2 on: src/text.c
sFirstTextPrinter, no gTextPrinters array), found in the ROM alone by `nuz tables`:

- ``symbols.sFirstTextPrinter`` + ``layouts.TextPrinter``: the printers alive now. A message printed at the player's text
  speed ("on the hook", "Not even a nibble", "It got away", the party menu's refusals) keeps one until its A.
- ``symbols.gTasks`` + ``layouts.Fishing``: the fishing task and its step. "Oh! A bite!" is printed at speed 0, which
  AddTextPrinter renders at once from its own stack: no printer ever exists for it, at any text speed option.

The chain: the four message strings -> the step functions that load them -> sFishingStateFuncs -> Task_Fishing and
gTasks; the last step's calls -> IsTextPrinterActiveOnWindow -> sFirstTextPrinter.
"""

from __future__ import annotations

import re

from pipeline.rom.charmap import encode_text
from pipeline.rom.discover.core import literal_offsets
from pipeline.rom.extract.gates import _bl_target
from pipeline.rom.layout import LayoutError, load_layout
from pipeline.rom.profile import Symbol
from pipeline.world.rom_image import ROM_BASE

# fishing.c's texts, cut before the "…" and the pause code that end them, by the step that prints each
TEXTS = {"got_bite": "Oh! A bite!", "mon_on_hook": "A POKéMON's on the hook!", "not_even_nibble": "Not even a nibble",
         "got_away": "It got away"}
FN_REACH = 0x100        # a step function's start to its literal pool
TASK_REACH = 0x60       # Task_Fishing's
POOL_NEAR = 0x10        # words of one literal pool
WALK_REACH = 0x20       # IsTextPrinterActiveOnWindow's first instruction to its `printer = printer->nextPrinter`


def printer_list(profile) -> bool:
    """The profile's engine keeps its text printers in a linked list (its layout has the struct)."""
    try:
        return "text_printer" in load_layout(profile).structs
    except LayoutError:
        return False


def _ram(w: int) -> bool:
    return w % 4 == 0 and (0x02000000 <= w < 0x02040000 or 0x03000000 <= w < 0x03008000)


def _loads(data: bytes, text: str) -> list[int]:
    """Addresses of the literals that point to ``text``."""
    pat = encode_text(text).rstrip(b"\xff")
    return [ROM_BASE + o for m in re.finditer(re.escape(pat), data) for o in literal_offsets(data, ROM_BASE + m.start())]


def _state_funcs(rom, data: bytes, steps: dict) -> set[int]:
    """Every address that reads as sFishingStateFuncs: a run of Thumb pointers where each message's literal belongs to
    the function of the step that prints it (the last one that starts before it)."""
    loads, n, found = {s: _loads(data, t) for s, t in TEXTS.items()}, steps["end_no_mon"] + 1, set()
    for lit in loads["got_bite"]:
        for fn in range(lit - FN_REACH, lit, 2):
            for o in literal_offsets(data, fn | 1):
                t = ROM_BASE + o - 4 * steps["got_bite"]
                if not rom.contains(t, 4 * n):
                    continue
                fns = [rom.u32(t + 4 * i) for i in range(n)]
                if all(f & 1 and rom.contains(f) for f in fns) and all(
                        any(max((f for f in fns if f < a), default=0) == fns[steps[s]] and a - fns[steps[s]] < FN_REACH
                            for a in lits) for s, lits in loads.items()):
                    found.add(t)
    return found


def _task(rom, data: bytes, table: int) -> set[tuple[int, int]]:
    """Every (Task_Fishing, gTasks): the function whose pool holds the table and gTasks, itself loaded beside gTasks by
    StartFishing."""
    def near(lit: int) -> set[int]:
        return {w for a in range(lit - POOL_NEAR, lit + POOL_NEAR + 4, 4) if rom.contains(a, 4) and _ram(w := rom.u32(a))}

    return {(fn | 1, w) for o in literal_offsets(data, table) for lit in [ROM_BASE + o]
            for fn in range(lit - TASK_REACH, lit, 2) for r in literal_offsets(data, fn | 1)
            for w in near(lit) & near(ROM_BASE + r)}


def _first_printer(rom, end_step: int, nxt: int) -> set[int]:
    """Every sFirstTextPrinter read by a function the last step calls: `ldr rA, =base; ldr rB, [rA, #off]`, then
    `ldr rB, [rB, #nextPrinter]` in its loop."""
    out = set()
    for a in range(end_step & ~1, (end_step & ~1) + 0x40, 2):
        fn = _bl_target(rom, a)
        if fn is None or not rom.contains(fn, WALK_REACH):
            continue
        h, g = rom.u16(fn), rom.u16(fn + 2)
        ra, rb, lit = (h >> 8) & 7, g & 7, ((fn + 4) & ~3) + (h & 0xFF) * 4
        if h >> 11 == 0x09 and g >> 11 == 0x0D and (g >> 3) & 7 == ra and rom.contains(lit, 4) and any(
                rom.u16(b) == 0x6800 | (nxt // 4) << 6 | rb << 3 | rb for b in range(fn + 4, fn + WALK_REACH, 2)):
            w = rom.u32(lit) + ((g >> 6) & 0x1F) * 4
            if _ram(w):
                out.add(w)
    return out


def record_fishing(profile, rom) -> str | None:
    """Write the four entries into ``profile`` (all or none); why not, when a link of the chain is not unique. Nothing
    to do on an engine with the gTextPrinters array."""
    if not printer_list(profile):
        return None
    S = load_layout(profile).structs
    steps, task, prn = S["fishing"], S["task"], S["text_printer"]
    data = rom.bytes_at(ROM_BASE, len(rom))
    tables = _state_funcs(rom, data, steps)
    if len(tables) != 1:
        return f"{len(tables)} tables read as sFishingStateFuncs (need exactly 1)"
    table, = tables
    tasks = _task(rom, data, table)
    if len(tasks) != 1:
        return f"{len(tasks)} functions read as Task_Fishing for the step table 0x{table:08X} (need exactly 1)"
    (fn, g_tasks), = tasks
    end = rom.u32(table + 4 * steps["end_no_mon"])
    heads = _first_printer(rom, end, prn["next"])
    if len(heads) != 1:
        return f"{len(heads)} addresses read as sFirstTextPrinter from the last fishing step 0x{end:08X} (need exactly 1)"
    head, = heads
    profile.symbols["sFirstTextPrinter"] = Symbol(head, 4, [
        f"a function the last fishing step 0x{end:08X} calls loads it and follows nextPrinter (+0x{prn['next']:X})"])
    profile.symbols["gTasks"] = Symbol(g_tasks, task["size"] * task["count"], [
        f"in the literal pools of Task_Fishing 0x{fn:08X} and of the code that starts it"])
    profile.layouts["TextPrinter"] = {"current_char": prn["current_char"], "next": prn["next"],
                                      "evidence": ["engine layout text_printer"]}
    profile.layouts["Fishing"] = {
        "task_func": fn, "task_size": task["size"], "tasks": task["count"], "active": task["is_active"],
        "step": task["data"], "bite_steps": [steps["wait_for_a"], steps["a_press_no_minigame"]],
        "evidence": [f"sFishingStateFuncs 0x{table:08X}: its steps {[steps[s] for s in TEXTS]} load the texts "
                     f"{list(TEXTS.values())}"]}
    return None
