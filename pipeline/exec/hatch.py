"""An Egg hatching in the field (pokeemerald-expansion 1.9.3: EventScript_EggHatch, egg_hatch.c).

A step on which an Egg at 0 egg cycles is due locks the field with "Oh?" (pret pokeemerald: "Huh?"; a field message waiting for A), then fades
into the hatch scene, a screen of its own (callback2 CB2_EggHatch: mode unknown, neither the field nor a battle). The
scene plays the animation and "<X> hatched from the EGG!" by itself, then asks "Would you like to nickname the newly
hatched X?" with a YES/NO menu (CreateYesNoMenu: ``sMenu``, YES is cursor 0, B answers NO). YES opens the naming
keyboard; NO (or the name confirmed) fades back to the field.

The scene's callback2 is ``mode_signatures["egg_hatch"]``, written by ``nuz discover <rom> --only egg_hatch`` (a test run,
at that question; it presses nothing). Until a ROM has it the tools stop at a hatch and give the hand steps.
"""
from __future__ import annotations

import struct

from pipeline.battle.screen import flat
from pipeline.rom.charmap import decode_text

SIGNATURE = "egg_hatch"
WINDOW_BYTES, WINDOW_COUNT = 12, 32
HATCH_WAIT_FRAMES = 2400     # the animation and fanfare take a few hundred frames; bounded, nothing pressed meanwhile
HAND_STEPS = ("the tools cannot read the hatch scene on this ROM yet (no mode_signatures.egg_hatch: run `nuz discover "
              "<rom> --only egg_hatch` on a test run at the question). By hand: let the scene play (press nothing) until "
              "`look` shows \"Would you like to nickname the newly hatched X?\" with YES/NO and the cursor on YES; then "
              "press_buttons A once (YES) and call nickname(name) on the keyboard. Never press B there: it answers NO")


def due_eggs(party) -> list:
    """Party Eggs at 0 egg cycles (the friendship byte counts an Egg's cycles): the next cycle tick hatches one."""
    return [m for m in party or [] if getattr(m, "is_egg", False) and getattr(m, "friendship", None) == 0]


def hatched(before, after) -> list:
    """Party members that were Eggs in ``before`` and are not in ``after`` (same personality)."""
    eggs = {m.personality for m in before or [] if getattr(m, "is_egg", False) and hasattr(m, "personality")}
    return [m for m in after or [] if getattr(m, "personality", None) in eggs and getattr(m, "is_egg", None) is False]


def looks_like_hatch(text: str, before, now) -> bool:
    """A stop that looks like a hatch: a party Egg just hatched (``before`` -> ``now``), or the message is the hatch's
    "Oh?" (pret pokeemerald: "Huh?") while an Egg is due. Any other message (a trainer's, Birch's own "Oh?" with no
    Egg due) is not one."""
    return bool(hatched(before, now)) or (flat(text or "") in ("oh?", "huh?") and bool(due_eggs(before) or due_eggs(now)))


def scene(client, profile) -> dict | None:
    """None when this ROM's hatch scene is not discovered (or the symbols are missing); else {"on": the scene's
    callback2 runs, "prompt": its YES/NO nickname question is open, "cursor", "text"}. The question needs all of: the
    scene, gStringVar4 asking to nickname, and a two-option sMenu whose window exists and is 4 tiles high."""
    sig = (getattr(profile, "mode_signatures", None) or {}).get(SIGNATURE)
    syms = getattr(profile, "symbols", None) or {}
    if sig is None or any(n not in syms for n in ("gMain", "sMenu", "gWindows", "gStringVar4")):
        return None
    cb2 = struct.unpack_from("<I", client.read(syms["gMain"].addr, 8), 4)[0]
    if cb2 != sig:
        return {"on": False, "prompt": False, "cursor": 0, "text": ""}
    m = client.read(syms["sMenu"].addr, 12)
    cursor, lo, hi, wid = m[2], m[3], m[4], m[5]
    text = decode_text(client.read(syms["gStringVar4"].addr, 0x100))
    win = client.read(syms["gWindows"].addr + wid * WINDOW_BYTES, 5) if wid < WINDOW_COUNT else b"\xff" * 5
    prompt = hi - lo == 1 and win[0] != 0xFF and win[4] == 4 and "nickname" in flat(text)
    return {"on": True, "prompt": prompt, "cursor": cursor, "text": text}
