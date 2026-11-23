"""What is on screen right now: one bridge round trip, classified from the profile only.

Shared by the battle actor and discovery. `read_screen` never presses anything. The overworld
check (`stable_overworld`) lives here so `battle_turn`, `catch` and the discovery RUN step all end a
battle the same way: callback2 == the overworld signature for 30 consecutive frames (R9, D-056).
"""

from __future__ import annotations

import struct
from dataclasses import dataclass

from pipeline.battle.state import BATTLE_TYPE_TRAINER, TEXT_BYTES
from pipeline.emu.client import EmuClient
from pipeline.rom.charmap import (_EXT_ARGS, EXT_CTRL, NEWLINE, ONE_ARG_SINGLES, PLACEHOLDER, PROMPT_CLEAR, PROMPT_SCROLL,
                                  TERMINATOR, decode_text)
from pipeline.rom.profile import Profile, require

BATTLE_TYPE_DOUBLE = 1 << 0

STABLE_FRAMES = 30
STABLE_STEP = 5


def stable_overworld(c: EmuClient, cb2: int, sig: int) -> bool:
    """gMain.callback2 == the overworld signature for STABLE_FRAMES consecutive frames
    (sampled every STABLE_STEP). `cb2` is the address of gMain.callback2."""
    for _ in range(STABLE_FRAMES // STABLE_STEP):
        if struct.unpack("<I", c.read(cb2, 4))[0] != sig:
            return False
        c.advance(STABLE_STEP)
    return struct.unpack("<I", c.read(cb2, 4))[0] == sig


def flat(text: str) -> str:
    """Lowercase, one line, single spaces: how every text rule matches."""
    return " ".join(text.lower().split())


# Battle prompt texts (vanilla/expansion battle strings), matched on flat text. They are the only prompt test: the
# yes_no controller signature idles on text pages too.
PROMPT_KINDS = (("delete a move", "learn_move"), ("make room for", "learn_move"),
                ("stop learning", "stop_learning"), ("use next pok", "use_next"),
                ("change pok", "shift"), ("give a nickname", "nickname"),
                ("nickname to the", "nickname"))


def prompt_kind(text: str) -> str:
    t = flat(text)
    for pat, kind in PROMPT_KINDS:
        if pat in t:
            return kind
    return "yes_no"


# The battle message window's (B_WIN_MSG) text printer: `active` at +0x1B, `state` at +0x1C. States RENDER_STATE_WAIT /
# CLEAR / SCROLL_START (1, 2, 3) wait for A/B: a PAUSE_UNTIL_PRESS or \p page. A yes/no box is drawn only after its
# question has finished printing, so a printer that waits for a press is never at one. Read only where the profile's
# `mechanics.battle_text_wait` proves it on this ROM (kind verified, `printer` address, evidence):
# `nuz discover --only battle_text_wait`.
PRINTER_SIZE, PRINTER_WINDOW, PRINTER_ACTIVE, PRINTER_STATE, PRINTER_WAITS = 0x24, 4, 0x1B, 0x1C, (1, 2, 3)
TEXT_WAIT = "battle_text_wait"


def text_wait_printer(p: Profile) -> int | None:
    """The message printer's address when `mechanics.battle_text_wait` is verified on this ROM, else None."""
    m = p.mechanics.get(TEXT_WAIT)
    if not (isinstance(m, dict) and m.get("kind") == "verified" and m.get("evidence") and m.get("printer")):
        return None
    return int(m["printer"], 16)


PAUSE_UNTIL_PRESS = 0x09      # EXT_CTRL_CODE_PAUSE_UNTIL_PRESS


def waits_for_press(raw: bytes) -> bool:
    """The string's last page waits for A: a \\l, \\p or PAUSE_UNTIL_PRESS after its last printed character. Only
    these codes put a text printer in a wait state (pokeemerald RenderText); a yes/no question ends at its terminator
    and its box is drawn after it, so a question page that waits for A is a text page, before and after that A (the
    buffer keeps the line, with the printer idle, while the next scene loads: a two-trainer double's defeat line)."""
    wait, i, n = False, 0, len(raw)
    while i < n:
        b = raw[i]
        i += 1
        if b == TERMINATOR:
            break
        if b in (PROMPT_SCROLL, PROMPT_CLEAR):
            wait = True
        elif b == EXT_CTRL:
            if i >= n:
                break
            wait = wait or raw[i] == PAUSE_UNTIL_PRESS
            i += 1 + _EXT_ARGS.get(raw[i], 0)
        elif b == PLACEHOLDER or b in ONE_ARG_SINGLES:
            i += 1
        elif b != NEWLINE:
            wait = False            # a printed character after the wait: a later page
    return wait


def is_prompt(text: str, printer: str | None = None, waits: bool = False) -> bool:
    """A battle question (known prompt, or any '?' line but the action menu's): never answered by a blind A.
    `printer` (`printer_state`; None when unreadable) makes an unknown '?' line a prompt only when the printer is idle:
    a yes/no box is drawn after its question has printed, so a line still printing or waiting for A (a trainer's
    "I'm in shock--I lost?") is not one. `waits` (waits_for_press of the raw text): the line's page waits for A, so
    it is a text page whatever the printer reads."""
    t = flat(text)
    return any(pat in t for pat, _ in PROMPT_KINDS) or (t.endswith("?") and not t.startswith("what will")
                                                        and printer in (None, "idle") and not waits)


def printer_state(raw: bytes) -> str:
    """The message printer's bytes -> "printing" (active, drawing), "paging" (active, waiting for a press) or "idle"."""
    if not raw[PRINTER_ACTIVE]:
        return "idle"
    return "paging" if raw[PRINTER_STATE] in PRINTER_WAITS else "printing"


def printer_paging(raw: bytes) -> bool:
    """The message printer's bytes -> it is active and waiting for a press."""
    return printer_state(raw) == "paging"


@dataclass
class Screen:
    cb2: int
    mode: str | None            # name in profile.mode_signatures that equals cb2, else None
    phase: str | None           # battle only: action_menu | move_menu | prompt | printing | busy
    ctrl: int
    text: str                   # gDisplayedStringBattle, decoded
    vartext: str                # gStringVar4, decoded ("" when the profile has no gStringVar4)
    action_cursor: int
    move_cursor: int
    is_trainer: bool | None
    double: bool | None = None  # BATTLE_TYPE_DOUBLE; None when gBattleTypeFlags is not discovered
    printer: str | None = None  # printer_state of the message printer; None unless battle_text_wait is verified

    @property
    def paging(self) -> bool | None:
        """The message printer waits for A; None when unread."""
        return None if self.printer is None else self.printer == "paging"

    @property
    def all_text(self) -> str:
        return (self.text + "\n" + self.vartext).strip()


def read_screen(c: EmuClient, p: Profile) -> Screen:
    gmain = require(p, "gMain")
    ctrl_s = require(p, "gBattlerControllerFuncs")
    act = require(p, "gActionSelectionCursor")
    mov = require(p, "gMoveSelectionCursor")
    text_s = require(p, "gDisplayedStringBattle")
    var = p.symbols.get("gStringVar4")
    flags = p.symbols.get("gBattleTypeFlags")
    printer = text_wait_printer(p)
    ranges = [(gmain.addr, 8), (ctrl_s.addr, 4), (act.addr, 1), (mov.addr, 1), (text_s.addr, TEXT_BYTES)]
    has_var = bool(var and var.evidence)
    has_flags = bool(flags and flags.evidence)
    if has_var:
        ranges.append((var.addr, TEXT_BYTES))
    if has_flags:
        ranges.append((flags.addr, 4))
    if printer is not None:
        ranges.append((printer, PRINTER_SIZE))
    res = c.read_many(ranges)
    cb2 = struct.unpack_from("<I", res[0], 4)[0]
    ctrl0 = struct.unpack("<I", res[1])[0]
    text = decode_text(res[4])
    i = 5
    vartext = ""
    if has_var:
        vartext = decode_text(res[i])
        i += 1
    trainer = double = None
    if has_flags:
        bits = struct.unpack("<I", res[i])[0]
        trainer, double = bool(bits & BATTLE_TYPE_TRAINER), bool(bits & BATTLE_TYPE_DOUBLE)
        i += 1
    pstate = printer_state(res[i]) if printer is not None else None
    mode = next((n for n, v in p.mode_signatures.items() if v == cb2), None)
    phase = None
    if mode == "battle":
        sigs = p.battle_signatures
        if ctrl0 == sigs.get("action_menu"):
            phase = "action_menu"
        elif ctrl0 == sigs.get("move_menu"):
            phase = "move_menu"
        elif any(pat in flat(text) for pat, _ in PROMPT_KINDS):
            phase = "prompt"                # a known question is a prompt whatever the printer does
        elif pstate == "printing":
            phase = "printing"              # neither a question nor a page to press yet: wait for it
        elif is_prompt(text, pstate, waits_for_press(res[4])):
            # a question is never answered by a blind A: unknown yes/no boxes stop the loop too. The text decides,
            # with the message printer's state for an unknown '?' line: the yes/no controller signature is the idle
            # function between text pages too.
            phase = "prompt"
        else:
            phase = "busy"
    return Screen(cb2=cb2, mode=mode, phase=phase, ctrl=ctrl0, text=text, vartext=vartext,
                  action_cursor=res[2][0], move_cursor=res[3][0], is_trainer=trainer, double=double,
                  printer=pstate)
