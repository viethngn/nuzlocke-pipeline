"""Gen 3 (English) text codec.

Sources (pret/pokeemerald, master):
  * charmap.txt -- character table (letters, digits, punctuation, accents).
  * src/text.c (text printer / GetStringWidth switch on EXT_CTRL_CODE_*) --
    argument byte counts for 0xFC extended control codes, 0xFD placeholders,
    0xF7 (CHAR_DYNAMIC), 0xF8/0xF9 (keypad icon / extra symbol).
  * 0xFA/0xFB (CHAR_PROMPT_SCROLL / CHAR_PROMPT_CLEAR) are line/page breaks.
"""

from __future__ import annotations

TERMINATOR = 0xFF
NEWLINE = 0xFE
PROMPT_SCROLL = 0xFA
PROMPT_CLEAR = 0xFB
EXT_CTRL = 0xFC
PLACEHOLDER = 0xFD
ONE_ARG_SINGLES = (0xF7, 0xF8, 0xF9)  # dynamic / keypad icon / extra symbol

REPLACEMENT = "�"

_EN: dict[int, str] = {0x00: " "}
_EN.update({0xA1 + i: str(i) for i in range(10)})
_EN.update({0xBB + i: chr(ord("A") + i) for i in range(26)})
_EN.update({0xD5 + i: chr(ord("a") + i) for i in range(26)})
_EN.update(
    {
        0xAB: "!", 0xAC: "?", 0xAD: ".", 0xAE: "-", 0xAF: "·",
        0xB0: "…", 0xB1: "“", 0xB2: "”", 0xB3: "‘",
        0xB4: "'", 0xB5: "♂", 0xB6: "♀", 0xB7: "¥",
        0xB8: ",", 0xB9: "×", 0xBA: "/", 0xF0: ":",
        0x2D: "&", 0x2E: "+", 0x35: "=", 0x36: ";", 0x5B: "%",
        0x5C: "(", 0x5D: ")", 0x85: "<", 0x86: ">", 0xEF: "▶",
        0x51: "¿", 0x52: "¡",
        # expansion 1.15's NBSP: the spaces of a name put into battle text (vanilla and 1.9.3 have no 0x39); after 0x00,
        # so " " still encodes as 0x00, the byte ROM strings hold
        0x39: " ",
        0x79: "↑", 0x7A: "↓", 0x7B: "←", 0x7C: "→",      # signs: "→ ROUTE 121"
        # ligature glyphs (charmap PK = 53, PKMN = 53 54, POKEBLOCK = 55..59); never encoded
        0x53: "PK", 0x54: "MN", 0x55: "Po", 0x56: "ké", 0x57: "Bl", 0x58: "oc", 0x59: "k",
        0x01: "À", 0x02: "Á", 0x03: "Â", 0x04: "Ç",
        0x05: "È", 0x06: "É", 0x07: "Ê", 0x08: "Ë",
        0x09: "Ì", 0x0B: "Î", 0x0C: "Ï", 0x0D: "Ò",
        0x0E: "Ó", 0x0F: "Ô", 0x10: "Œ", 0x11: "Ù",
        0x12: "Ú", 0x13: "Û", 0x14: "Ñ", 0x15: "ß",
        0x16: "à", 0x17: "á", 0x19: "ç", 0x1A: "è",
        0x1B: "é", 0x1C: "ê", 0x1D: "ë", 0x1E: "ì",
        0x20: "î", 0x21: "ï", 0x22: "ò", 0x23: "ó",
        0x24: "ô", 0x25: "œ", 0x26: "ù", 0x27: "ú",
        0x28: "û", 0x29: "ñ", 0x2A: "º", 0x2B: "ª",
        0x5A: "Í", 0x68: "â", 0x6F: "í",
        0xF1: "Ä", 0xF2: "Ö", 0xF3: "Ü",
        0xF4: "ä", 0xF5: "ö", 0xF6: "ü",
    }
)
_CHARSETS = {"en": _EN}

# Argument byte counts after 0xFC <code>; codes not listed take none.
_EXT_ARGS: dict[int, int] = {
    0x01: 1, 0x02: 1, 0x03: 1, 0x04: 3, 0x05: 1, 0x06: 1, 0x08: 1,
    0x0B: 2, 0x0C: 1, 0x0D: 1, 0x0E: 1, 0x10: 2, 0x11: 1, 0x12: 1,
    0x13: 1, 0x14: 1,
    # 0x19 SPEAKER (none), 0x1A ACCENT, 0x1B BACKGROUND, 0x1C TEXT_COLORS: expansion 1.15.2 (exp1152 src/string_util.c:703
    # GetExtCtrlCodeLength, whose lengths count the code byte; include/constants/characters.h:235-238)
    0x1A: 1, 0x1B: 1, 0x1C: 3,
}


def decode_text(data: bytes, charset: str = "en") -> str:
    table = _CHARSETS[charset]
    out: list[str] = []
    i, n = 0, len(data)
    while i < n:
        b = data[i]
        i += 1
        if b == TERMINATOR:
            break
        if b in (NEWLINE, PROMPT_SCROLL, PROMPT_CLEAR):
            out.append("\n")
        elif b == EXT_CTRL:
            if i >= n:
                break
            i += 1 + _EXT_ARGS.get(data[i], 0)
        elif b == PLACEHOLDER or b in ONE_ARG_SINGLES:
            i += 1
        else:
            out.append(table.get(b, REPLACEMENT))
    return "".join(out)


def encode_text(s: str, charset: str = "en") -> bytes:
    rev = {ch: b for b, ch in reversed(list(_CHARSETS[charset].items()))}
    rev["’"] = 0xB4
    out = bytearray()
    for ch in s:
        if ch == "\n":
            out.append(NEWLINE)
        elif ch in rev:
            out.append(rev[ch])
        else:
            raise ValueError(f"cannot encode {ch!r} in Gen 3 charset")
    out.append(TERMINATOR)
    return bytes(out)
