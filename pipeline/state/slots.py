"""Index arguments of the tools (live-run note 102: a Potion meant for party slot 5 went to slot 6, because the battle
tools counted slots from 0 and the field tools from 1). The owner's ruling: every index the player sends or reads counts
from 0, like an array index (party slots, box slots, box numbers, move slots, menu options). The MCP boundary turns the
player's index (or a nickname) into the number each tool uses inside (``base``: 0 for the battle tools, 1 for the field
and PC tools, whose drivers mirror the game's 1-based screens) once, before the rules engine and the executor see it;
`describe` names who it is, by the player's index. Nicknames are unique within a run (the rules engine enforces it)."""

from __future__ import annotations

from pipeline.names import norm_words


def _key(m) -> str | None:
    n = getattr(m, "nickname", None)
    return n.strip().casefold() if isinstance(n, str) and n.strip() else None


def listing(mons: list) -> str:
    """'0 Tidewind, 1 Gull, ...': the readable Pokémon by the player's index (counted from 0)."""
    return ", ".join(f"{i} {m.nickname.strip()}" for i, m in enumerate(mons) if _key(m)) or "none readable"


def is_number(text) -> bool:
    """Text of plain digits 0-9, which int() reads (str.isdigit alone also takes "²" and full-width digits)."""
    return isinstance(text, str) and text.strip().isascii() and text.strip().isdigit()


def as_index(value, mons: list):
    """A digits-only text that is nobody's nickname as the index it writes ("0" -> 0: some clients send numbers as
    text); anything else unchanged."""
    if is_number(value) and value.strip() not in map(_key, mons):
        return int(value)
    return value


def resolve_slot(value, mons: list, base: int, arg: str, where: str = "party slot"):
    """(number, None): the tool's own number for ``value``, or (None, refusal hint). ``value`` is the player's index,
    counted from 0 (``mons[i]`` is index ``i``; None for an empty slot; as text too, see as_index), or a nickname
    (matched after trimming and case-folding, else without its accents); the number is ``i + base``. An index out of range is refused with the
    list, never clamped (an index equal to the party size is the old count-from-1 last slot). Anything else (a bool,
    None) is handed back unchanged for the tool's own checks."""
    value = as_index(value, mons)
    if isinstance(value, int) and not isinstance(value, bool):
        if 0 <= value < len(mons):
            return value + base, None
        return None, (f"`{arg}` {value} is out of range: {where}s count from 0, 0 to {len(mons) - 1} "
                      f"({listing(mons)}); nothing was pressed")
    if not isinstance(value, str):
        return value, None
    want = value.strip().casefold()
    hits = [i for i, m in enumerate(mons) if _key(m) == want] or \
        [i for i, m in enumerate(mons) if _key(m) and norm_words(_key(m)) == norm_words(want) != ""]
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


# The field and PC tools number slots and boxes from 1 inside (their args after the MCP boundary, and their events);
# the log writes them from 0, as the player counts, marked `slots_from: 0`. An event without that key is older and
# counts these keys from 1. Battle tools count from 0 inside and are not listed.
_PC = ("box", "slot", "party_slot")
LOG_FROM_ONE: dict[str, tuple[str, ...]] = {
    "party_order": ("slot_a", "slot_b", "from", "to"),
    "give_item": ("slot",),
    "take_item": ("slot",),
    "use_item": ("slot",),
    "learn_move": ("slot",),                      # the field learn's party slot; the battle learn's events carry none
    "pc_deposit": _PC,
    "bury": _PC,
    "bench": _PC,
    "pc_withdraw": (*_PC, "box_slot"),
    "unbench": (*_PC, "box_slot"),
    "pc_move": (*_PC, "from_box", "from_slot", "to_box"),
    "choose_party": ("slots",),
    "nickname": ("box", "box_slot", "party_slot"),
}


def _less(v):
    return v - 1 if isinstance(v, int) and not isinstance(v, bool) else v


def to_zero(d: dict, keys) -> dict:
    """A copy of ``d`` with ``keys`` lowered by 1 (each int of a list too) and `slots_from: 0`; already marked: as is."""
    out = dict(d)
    if out.get("slots_from") == 0:
        return out
    for k in keys:
        if k in out:
            v = out[k]
            out[k] = [_less(x) for x in v] if isinstance(v, list) else _less(v)
    out["slots_from"] = 0
    return out


def slot0(d: dict, key: str):
    """``d[key]`` counted from 0, whichever way the log wrote it: as is under `slots_from: 0`, else (an older event)
    lowered by 1. ``d`` is an event's data, or a goal's `args` / a decision's `chosen`; only for the keys
    LOG_FROM_ONE names, written by those tools (an old battle event's index already counts from 0)."""
    v = d.get(key)
    if d.get("slots_from") == 0:
        return v
    return [_less(x) for x in v] if isinstance(v, list) else _less(v)
