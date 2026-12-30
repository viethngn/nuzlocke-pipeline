"""Double and partner battle orders: parse `{"orders": [...]}` and check them all before any press (pure).

Everything let through here is entered into the game, where a wrong order cannot be taken back.
"""

from __future__ import annotations

from dataclasses import dataclass

from pipeline.battle.condition_rules import move_block
from pipeline.battle.seats import (BATTLER, MOVE_TARGET, POSITIONS, hits, move_target, reachable, screen_for, seat,
                                   target_battler, target_name, you_battlers)

SINGLES_FORM = "action must be exactly one of {'move': 0-3}, {'switch': 0-5}, {'item': name, 'target': 0-5}"
ORDERS_FORM = ("a double battle takes {'orders': [{'pos': 'left', 'move': 0-3, 'target': "
               "'foe_left'|'foe_right'|'ally'|'self'}, {'pos': 'right', 'switch': 0-5}, "
               "{'pos': ..., 'item': name, 'target': party slot 0-5}]}: one order per Pokémon of yours that acts")
PARTNER_FORM = ("beside a partner you order only your own Pokémon, on the left: {'orders': [{'pos': 'left', 'move': 0-3, "
                "'target': 'foe_left'|'foe_right'|'ally'|'self'}]}, or {'pos': 'left', 'switch': 0-5}, or "
                "{'pos': 'left', 'item': name, 'target': party slot 0-5} as the one order")
TARGETS = ("foe_left", "foe_right", "ally", "self")
# status2 states in which the game gives the battler no action menu this turn
LOCKED = ("recharge", "multiple_turns", "bide_turns", "uproar_turns", "lock_confuse_turns")


# a slot sharing its personality with a field Pokemon (Shedinja beside its Ninjask) is picked and confirmed by
# personality, so the switch could take or confirm the wrong one
SHARED = "shares its personality with a Pokémon on the field: not supported yet"


def fielded(party: list, active) -> set[int]:
    """The party slots of the field Pokemon `active` [(personality, species)]: personality and species, since a
    Shedinja is born with its Ninjask's personality. A battle species no slot of that personality has (Transform,
    a form change) leaves the personality alone."""
    out = set()
    for pv, sp in active:
        same = {i for i, m in enumerate(party) if m is not None and m.personality == pv}
        out |= {i for i in same if party[i].species == sp} or same
    return out


def switch_refusal(party: list, slot: int, active: list) -> str | None:
    """Why party slot `slot` cannot switch in beside the field Pokemon `active` [(personality, species or None)]:
    it is one of them, or it shares a field Pokemon's personality (unknown species: every such slot does)."""
    for pv, sp in active:
        if party[slot].personality != pv:
            continue
        on = fielded(party, [(pv, sp)]) if sp is not None else {
            i for i, m in enumerate(party) if m is not None and m.personality == pv}
        return f"{party[slot].nickname} is already on the field" if on == {slot} else f"{party[slot].nickname} {SHARED}"
    return None


@dataclass(frozen=True)
class Order:
    pos: str
    kind: str                   # "move" | "switch" | "item"
    move: int | None = None
    target: str | None = None
    switch: int | None = None
    item: str | None = None
    item_target: int | None = None


def _slot(v, hi: int) -> bool:
    return isinstance(v, int) and not isinstance(v, bool) and 0 <= v <= hi


def _parse_one(d) -> tuple[Order | None, tuple[str, str] | None]:
    if not isinstance(d, dict) or d.get("pos") not in POSITIONS:
        return None, ("bad_action", f"each order needs 'pos' (one of {', '.join(POSITIONS)}): {d!r}")
    if "run" in d:
        return None, ("illegal_action", "no running from a trainer battle")
    pos, kinds = d["pos"], [k for k in ("move", "switch", "item") if k in d]
    allowed = {"pos", *kinds} | ({"target"} if kinds in (["move"], ["item"]) else set())
    if len(kinds) != 1 or set(d) - allowed:
        return None, ("bad_action", f"order for {pos}: exactly one of 'move', 'switch', 'item' (+ 'target' for a "
                                    f"move or an item): {d!r}")
    kind, t = kinds[0], d.get("target")
    if kind == "move":
        if not _slot(d["move"], 3):
            return None, ("illegal_action", f"order for {pos}: move slot {d['move']!r} is not 0-3")
        if t is not None and t not in TARGETS:
            return None, ("bad_action", f"order for {pos}: target {t!r} is not one of {', '.join(TARGETS)}")
        return Order(pos, "move", move=d["move"], target=t), None
    if kind == "switch":
        return Order(pos, "switch", switch=d["switch"]), None
    if not isinstance(d["item"], str):
        return None, ("bad_action", f"order for {pos}: 'item' is an item name")
    return Order(pos, "item", item=d["item"], item_target=t), None


def parse_orders(action: dict, fmt: str) -> tuple[list[Order] | None, tuple[str, str] | None]:
    if fmt == "single":
        if "orders" in action:
            return None, ("bad_action", "this is a single battle: no 'orders'; " + SINGLES_FORM)
        return None, ("bad_action", SINGLES_FORM)
    if set(action) != {"orders"} or not isinstance(action["orders"], list) or not action["orders"]:
        return None, ("bad_action", PARTNER_FORM if fmt == "partner" else ORDERS_FORM)
    out = []
    for d in action["orders"]:
        o, err = _parse_one(d)
        if err:
            return None, err
        out.append(o)
    return out, None


def acting_battlers(fs) -> list[int]:
    """Our battlers the game will give an action menu this turn."""
    alive = fs.alive()
    return [b for b in you_battlers(fs.format)
            if b in alive and not any((fs.battlers[b].volatile or {}).get(k) for k in LOCKED)]


def _no_pp_left(mon) -> bool:
    from pipeline.battle.actor import _no_pp_left as no_pp   # actor -> doubles: import here
    return no_pp(type("St", (), {"player": mon})())


def _check_move(o: Order, b: int, fs, screens: set[str], tables) -> str | tuple[str, str] | None:
    mon = fs.battlers[b]
    if o.move >= len(mon.moves):
        return f"move slot {o.move} is empty"
    m = mon.moves[o.move]
    struggle = _no_pp_left(mon)
    if m["pp"] <= 0 and not struggle:
        return f"{m['name']} has 0 PP"
    if not struggle:
        why = move_block("you", mon, m, fs.pair(b, b ^ 1).conditions)
        if why:
            return f"{m['name']}: {why}"
    # all moves at 0 PP: the game uses Struggle, no target screen, its own target
    bits = MOVE_TARGET["random"] if struggle else move_target(tables.move(m["id"]), mon, fs.field)
    name = "Struggle" if struggle else m["name"]
    if bits is None:
        return (f"{name}: which battlers it targets depends on what is not read (Psychic Terrain and whether "
                f"{mon.nickname or mon.name} is grounded, or a Terapagos form): the target screen cannot be known")
    alive = fs.alive()
    scr = screen_for(bits, b, alive)
    if scr and scr not in screens:
        return "not_discovered", f"{name} opens the {scr} screen, not discovered for this ROM yet"
    if o.target is not None:
        t = target_battler(o.target, b)
        if fs.empty(t):
            return f"target {o.target} is an empty position"
    if scr == "picker":
        can = sorted(target_name(x, b) for x in reachable(bits, b, alive))
        if o.target is None:
            return f"{name} opens the target picker: give 'target' (one of {', '.join(can)})"
        if t not in reachable(bits, b, alive):
            return f"{name} cannot target {o.target} (it can: {', '.join(can)})"
    elif o.target is not None:
        h = hits(bits, b, alive)
        if h != [t]:
            now = ", ".join(target_name(x, b) for x in h) or "nothing"
            return f"{name} opens no target picker and hits {now}: leave 'target' out"
    return None


def _check_slot(slot, party, dead: set[int], partner_slots: set[int], what: str) -> str | tuple[str, str] | None:
    if not _slot(slot, 5):
        return f"{what} party slot {slot!r} is not 0-5"
    if slot >= len(party) or party[slot] is None:
        return f"{what} party slot {slot} is empty"
    p = party[slot]
    if slot in partner_slots:
        return f"{what} party slot {slot} holds your partner's Pokémon"
    if p.is_egg:
        return f"{what} party slot {slot} is an Egg"
    if slot in dead:
        return "rule_blocked", f"{p.nickname} is dead by the rules"
    if p.hp <= 0:
        return f"{p.nickname} has fainted"
    return None


def check_orders(orders: list[Order], fs, party, *, screens: set[str], dead: set[int], partner_slots: set[int],
                 tables) -> list[dict]:
    """Every refusal {pos, reason, hint}; [] when the whole turn may be entered.

    `party`: live gPlayerParty (Mon | None per slot). `dead`: party slots dead by the rules.
    `screens`: the target screens discovered for this ROM."""
    out: list[dict] = []

    def refuse(pos: str, why) -> None:
        reason, hint = why if isinstance(why, tuple) else ("illegal_action", why)
        out.append({"pos": pos, "reason": reason, "hint": hint})

    acting = acting_battlers(fs)
    on_field = [(fs.battlers[b].personality, fs.battlers[b].species_id) for b in (0, 2) if not fs.empty(b)]
    seen: set[str] = set()
    switched: set[int] = set()
    for o in orders:
        b = BATTLER[o.pos]
        if o.pos in seen:
            refuse(o.pos, ("bad_action", f"two orders for {o.pos}"))
            continue
        seen.add(o.pos)
        if seat(b, fs.format) == "foe":
            refuse(o.pos, ("bad_action", f"{o.pos} is the foe's position"))
            continue
        if seat(b, fs.format) == "partner":
            refuse(o.pos, ("bad_action", f"{o.pos} is your partner's position: the partner is never ordered"))
            continue
        if fs.empty(b):
            refuse(o.pos, ("bad_action", f"{o.pos} is an empty position"))
            continue
        if b not in acting:
            refuse(o.pos, ("bad_action", f"{o.pos} gets no action menu this turn (recharge, a locked move or "
                                         "Bide): leave it out"))
            continue
        mon = fs.battlers[b]
        slot = fs.party_slots[b]
        pv = [s for s, p in enumerate(party) if p is not None and p.personality == mon.personality]
        # unread or shared (Ninjask and Shedinja) slot: dead if any candidate is, never taken as alive
        dead_here = slot in dead if slot is not None and len(pv) == 1 else any(s in dead for s in pv)
        if dead_here and o.kind != "switch":
            refuse(o.pos, ("rule_blocked", f"{mon.nickname} is dead by the rules: its only order is a switch"))
            continue
        why = None
        if o.kind == "move":
            why = _check_move(o, b, fs, screens, tables)
        elif o.kind == "switch":
            why = _check_slot(o.switch, party, dead, partner_slots, "switch:")
            if why is None:
                why = switch_refusal(party, o.switch, on_field)
            if why is None and o.switch in switched:
                why = f"party slot {o.switch} is already ordered to switch in"
            if why is None:
                switched.add(o.switch)
        elif o.item_target is not None:
            why = _check_slot(o.item_target, party, dead, partner_slots, "item target:")
        if why:
            refuse(o.pos, why)
    for b in acting:
        if POSITIONS[b] not in seen:
            refuse(POSITIONS[b], ("bad_action", f"no order for {POSITIONS[b]}: one order per Pokémon of yours "
                                                "that acts this turn"))
    return out
