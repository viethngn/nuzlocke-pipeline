"""Discovery of the SaveBlock1 flags array and money (``--only flags``).

Flags: the array is a bit set indexed by flag number. The known state of the save (flags that are
set and flags that are clear, from ``roms/<id>/flag_signature.json``) is a signature; the offset
in SaveBlock1 where every set bit is 1 and every clear bit is 0 is the array. Money: a u32 in
SaveBlock1 XOR'd with the u32 SaveBlock2 ``encryptionKey``; the offset whose decrypted value
equals the amount on the trainer card is money. When the signature matches several offsets and the ROM's item-ball
flags are known (extracted script_events), the player picks up one item ball: the offset where one of those flags
turned from 0 to 1 across the pickup is the array.
"""

from __future__ import annotations

import struct

from pipeline.emu.client import EmuClient
from pipeline.rom.discover.core import Ask, Found

SB1_SCAN = 0x3000     # bytes of SaveBlock1 searched (vanilla SaveBlock1 is 0x3D68, flags < 0x1500)
FLAGS_BYTES = 300     # vanilla FLAGS_COUNT; the symbol size, read whole by read_state


def _bit(b: bytes, off: int, n: int) -> bool:
    return bool(b[off + n // 8] >> (n % 8) & 1)


def find_flag_array(blob: bytes, set_flags: list[int], clear_flags: list[int]) -> list[int]:
    """Byte offsets where every ``set_flags`` bit is 1 and every ``clear_flags`` bit is 0."""
    span = max([*set_flags, *clear_flags], default=0) // 8 + 1
    return [o for o in range(0, len(blob) - span + 1)
            if all(_bit(blob, o, n) for n in set_flags)
            and not any(_bit(blob, o, n) for n in clear_flags)]


def find_money(blob: bytes, key: int, value: int) -> list[int]:
    """Aligned offsets whose u32 XOR ``key`` equals ``value``."""
    want = (value ^ key) & 0xFFFFFFFF
    return [o for o in range(0, len(blob) - 3, 4) if struct.unpack_from("<I", blob, o)[0] == want]


def _cands(offs: list[int]) -> str:
    return f"{len(offs)} candidate(s): " + ", ".join(f"+0x{o:X}" for o in offs[:8])


def _sb1(c: EmuClient, out: Found) -> bytes:
    """SaveBlock1's first SB1_SCAN bytes, through its pointer now (the game moves SaveBlock1)."""
    return c.read(struct.unpack("<I", c.read(out.symbols["gSaveBlock1Ptr"].addr, 4))[0], SB1_SCAN)


def flipped_on(before: bytes, after: bytes, offs: list[int], flags: list[int]) -> dict[int, list[int]]:
    """Offset -> the ``flags`` whose bit was 0 in ``before`` and is 1 in ``after`` there (offsets with none left out)."""
    out = {}
    for o in offs:
        on = [n for n in flags if o + n // 8 < len(before) and not _bit(before, o, n) and _bit(after, o, n)]
        if on:
            out[o] = on
    return out


def step_flags(c: EmuClient, ask: Ask, out: Found, signature: dict | None,
               item_flags: list[int] | None = None) -> bool:
    """Record ``sb1.flags`` (needs ``signature``; ``item_flags``, the item balls' flags, break a tie by a pickup) and
    ``sb1.money`` (asks for the trainer-card amount); ``mechanics.badge_flags`` holds the badge flag numbers for the
    reader."""
    if "gSaveBlock1Ptr" not in out.symbols:
        return False
    if not signature or not signature.get("set"):
        out.pending["sb1.flags"] = "needs roms/<id>/flag_signature.json (set/clear flag numbers)"
        return False
    blob = _sb1(c, out)
    sets, clears = list(signature["set"]), list(signature.get("clear", []))
    offs = find_flag_array(blob, sets, clears)
    pickup = ""
    if len(offs) > 1 and item_flags and ask(
            f"The flag signature matches {len(offs)} places in memory. Pick up one item ball lying on the ground "
            "(a Poké Ball item you have not picked up yet), then press Enter (or type skip)").strip().lower() != "skip":
        on = flipped_on(blob, _sb1(c, out), offs, item_flags)
        pickup = (f"of {len(offs)} signature matches, an item pickup turned item-ball flag(s) on at "
                  + (", ".join(f"+0x{o:X} ({fl})" for o, fl in on.items()) or "none"))
        if len(on) == 1:
            offs = list(on)
    if len(offs) == 1:
        out.pending.pop("sb1.flags", None)
        how = pickup or f"the only match in the first 0x{SB1_SCAN:X} bytes"
        out.add("sb1.flags", offs[0], max([FLAGS_BYTES] + [n // 8 + 1 for n in signature.get("badge_flags") or []]),
                f"bit signature at SaveBlock1+0x{offs[0]:X}: {len(sets)} set flag(s) {sets} are 1, "
                f"{len(clears)} clear flag(s) {clears} are 0; {how}",
                signature.get("note", ""))
        if signature.get("badge_flags"):
            out.mechanics["badge_flags"] = list(signature["badge_flags"])
    else:
        out.pending["sb1.flags"] = "bit signature matched " + _cands(offs) + (f"; {pickup}" if pickup else "")

    _money(c, ask, out)
    return "sb1.flags" in out.symbols


def _money(c: EmuClient, ask: Ask, out: Found) -> None:
    key_sym, sb2_ptr = out.symbols.get("sb2.encryptionKey"), out.symbols.get("gSaveBlock2Ptr")
    if key_sym is None or sb2_ptr is None:
        out.pending["sb1.money"] = "needs sb2.encryptionKey and gSaveBlock2Ptr (run saveblock2)"
        return
    ans = ask("Open START > trainer card and type the MONEY shown (digits only), then Enter "
              "(blank to skip)").strip().replace(",", "")
    if not ans.isdigit():
        out.pending["sb1.money"] = "no money amount given"
        return
    value = int(ans)
    blob = _sb1(c, out)     # the money as it is now, when it was typed: the player may have played since the flags read
    sb2 = struct.unpack("<I", c.read(sb2_ptr.addr, 4))[0]
    key = struct.unpack("<I", c.read(sb2 + key_sym.addr, 4))[0]
    offs = find_money(blob, key, value)
    if len(offs) == 1:
        out.pending.pop("sb1.money", None)
        out.add("sb1.money", offs[0], 4,
                f"u32 at SaveBlock1+0x{offs[0]:X} XOR SaveBlock2 encryptionKey 0x{key:08X} = "
                f"{value}, the trainer card amount; the only match")
    else:
        out.pending["sb1.money"] = f"u32 ^ key == {value}: " + _cands(offs)
