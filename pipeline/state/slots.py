"""Slot arguments by nickname (live-run note 102: a Potion meant for party slot 5 went to slot 6, because the battle
tools count slots from 0 and the field tools from 1). Every tool that takes a Pokémon's slot also takes its nickname,
resolved here to the number the tool already uses; a number keeps its meaning, and `describe` names who it is.
Nicknames are unique within a run (the rules engine enforces it), so a name is unambiguous."""

from __future__ import annotations


def _key(m) -> str | None:
    n = getattr(m, "nickname", None)
    return n.strip().casefold() if isinstance(n, str) and n.strip() else None


def resolve_slot(value, mons: list, base: int, arg: str):
    """(number, None): ``value`` as the tool numbers it, or (None, refusal hint). ``mons[i]`` is the Pokémon the tool
    calls number ``i + base`` (None for an empty slot). A string is a nickname, matched after trimming and case-folding;
    anything else is handed back unchanged for the tool's own checks."""
    if not isinstance(value, str):
        return value, None
    want = value.strip().casefold()
    hits = [i for i, m in enumerate(mons) if _key(m) == want]
    if len(hits) == 1:
        return hits[0] + base, None
    names = ", ".join(m.nickname.strip() for m in mons if _key(m)) or "none readable"
    why = "names more than one Pokémon" if hits else "names no Pokémon"
    return None, f"`{arg}` {value!r} {why} here (names: {names}); nothing was pressed"


def describe(value, mons: list, base: int, arg: str, where: str = "party slot") -> str | None:
    """'Harpoon (party slot 6; `target` counts from 0)' for the number a tool resolved to; None when it names nobody."""
    if not isinstance(value, int) or isinstance(value, bool) or not 0 <= value - base < len(mons):
        return None
    m = mons[value - base]
    if _key(m) is None:
        return None
    return f"{m.nickname.strip()} ({where} {value - base + 1}; `{arg}` counts from {base})"
