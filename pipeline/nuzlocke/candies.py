"""Rare and Exp. Candies under a level cap: which items they are, the exp each gives, the most exp that stays under
the cap. One place for the rules engine's use_item check and grind."""
from __future__ import annotations

from pipeline.state.storage import exp_for_level


def candies(items, table: list[int] | None) -> tuple[dict | None, list]:
    """(Rare Candy's item record, [(Exp. Candy record, exp)] smallest first) from the extracted item records: an Exp.
    Candy has Rare Candy's field function and hold_param >= 1, its row of ``table`` (the ROM's exp table,
    profile.mechanics exp_candy). exp is None when the table is unknown or has no such row. A ROM without them -> []."""
    items = list(items)
    rare = next((v for v in items if (v.get("effect") or {}).get("level_up") and not v.get("hold_param")), None)
    if rare is None:
        return None, []
    exp = [(v, table[v["hold_param"] - 1] if table and v["hold_param"] <= len(table) else None) for v in items
           if v.get("field_use_func") == rare.get("field_use_func") and (v.get("hold_param") or 0) >= 1]
    return rare, sorted(exp, key=lambda e: (e[1] is None, e[1] or 0, e[0]["hold_param"]))


def exp_ceiling(cap: int | None, rate: str) -> int:
    """The most exp a Pokémon of growth ``rate`` can have and stay at or under ``cap`` (no cap: level 100's)."""
    return exp_for_level(cap + 1, rate) - 1 if cap is not None and cap < 100 else exp_for_level(100, rate)
