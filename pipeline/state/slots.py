"""Index arguments of the tools (live-run note 102: a Potion meant for party slot 5 went to slot 6, because the battle
tools counted slots from 0 and the field tools from 1). The owner's ruling: every index the player sends or reads counts
from 0, like an array index (party slots, box slots, box numbers, move slots, menu options). The MCP boundary turns the
player's index (or a nickname) into the number each tool uses inside (``base``: 0 for the battle tools, 1 for the field
and PC tools, whose drivers mirror the game's 1-based screens) once, before the rules engine and the executor see it;
`describe` names who it is, by the player's index. Nicknames are unique within a run (the rules engine enforces it)."""

from __future__ import annotations


def _key(m) -> str | None:
    n = getattr(m, "nickname", None)
    return n.strip().casefold() if isinstance(n, str) and n.strip() else None


def listing(mons: list) -> str:
    """'0 Tidewind, 1 Gull, ...': the readable Pokémon by the player's index (counted from 0)."""
    return ", ".join(f"{i} {m.nickname.strip()}" for i, m in enumerate(mons) if _key(m)) or "none readable"


def resolve_slot(value, mons: list, base: int, arg: str, where: str = "party slot"):
    """(number, None): the tool's own number for ``value``, or (None, refusal hint). ``value`` is the player's index,
    counted from 0 (``mons[i]`` is index ``i``; None for an empty slot), or a nickname (matched after trimming and
    case-folding); the number is ``i + base``. An index out of range is refused with the list, never clamped (an index
    equal to the party size is the old count-from-1 last slot). Anything else (a bool, None) is handed back unchanged
    for the tool's own checks."""
    if isinstance(value, int) and not isinstance(value, bool):
        if 0 <= value < len(mons):
            return value + base, None
        return None, (f"`{arg}` {value} is out of range: {where}s count from 0, 0 to {len(mons) - 1} "
                      f"({listing(mons)}); nothing was pressed")
    if not isinstance(value, str):
        return value, None
    want = value.strip().casefold()
    hits = [i for i, m in enumerate(mons) if _key(m) == want]
    if len(hits) == 1:
        return hits[0] + base, None
    why = "names more than one Pokémon" if hits else "names no Pokémon"
    return None, f"`{arg}` {value!r} {why} here ({where}s, counted from 0: {listing(mons)}); nothing was pressed"


def describe(value, mons: list, base: int, where: str = "party slot") -> str | None:
    """'Harpoon (party slot 5)' for the tool's number ``value`` (index ``value - base``, counted from 0); None when it
    names nobody."""
    if not isinstance(value, int) or isinstance(value, bool) or not 0 <= value - base < len(mons):
        return None
    m = mons[value - base]
    if _key(m) is None:
        return None
    return f"{m.nickname.strip()} ({where} {value - base})"
