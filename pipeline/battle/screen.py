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
from pipeline.rom.charmap import decode_text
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


def is_prompt(text: str) -> bool:
    """A battle question (known prompt, or any '?' line but the action menu's): never answered by a blind A."""
    t = flat(text)
    return any(pat in t for pat, _ in PROMPT_KINDS) or (t.endswith("?") and not t.startswith("what will"))


@dataclass
class Screen:
    cb2: int
    mode: str | None            # name in profile.mode_signatures that equals cb2, else None
    phase: str | None           # battle only: action_menu | move_menu | prompt | busy
    ctrl: int
    text: str                   # gDisplayedStringBattle, decoded
    vartext: str                # gStringVar4, decoded ("" when the profile has no gStringVar4)
    action_cursor: int
    move_cursor: int
    is_trainer: bool | None
    double: bool | None = None  # BATTLE_TYPE_DOUBLE; None when gBattleTypeFlags is not discovered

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
    ranges = [(gmain.addr, 8), (ctrl_s.addr, 4), (act.addr, 1), (mov.addr, 1), (text_s.addr, TEXT_BYTES)]
    has_var = bool(var and var.evidence)
    has_flags = bool(flags and flags.evidence)
    if has_var:
        ranges.append((var.addr, TEXT_BYTES))
    if has_flags:
        ranges.append((flags.addr, 4))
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
    mode = next((n for n, v in p.mode_signatures.items() if v == cb2), None)
    phase = None
    if mode == "battle":
        sigs = p.battle_signatures
        if ctrl0 == sigs.get("action_menu"):
            phase = "action_menu"
        elif ctrl0 == sigs.get("move_menu"):
            phase = "move_menu"
        elif is_prompt(text):
            # a question is never answered by a blind A: unknown yes/no boxes stop the loop too. The text alone
            # decides: the yes/no controller signature is the idle function between text pages too.
            phase = "prompt"
        else:
            phase = "busy"
    return Screen(cb2=cb2, mode=mode, phase=phase, ctrl=ctrl0, text=text, vartext=vartext,
                  action_cursor=res[2][0], move_cursor=res[3][0], is_trainer=trainer, double=double)
