"""Decision card reducer: the battle card (our mon, the foe out now, the turn's numbers, the reason) and the area card."""
from __future__ import annotations

from typing import Callable

Species = Callable[[int], tuple[str, str | None]]

# Plain view keys, plus "_keep": reducer memory the page ignores (encounters by area, last party, the pending decision).
_SKIP_ACTIONS = ("advance", "answer", "evolution")  # dialogue turns: nothing decided, card unchanged


def update(card: dict, event: dict, species: Species) -> dict:
    keep = dict(card.get("_keep") or {"encounters": {}, "party": [], "next": None})
    kind, data = event.get("type"), event.get("data") or {}
    if kind == "battle_start":
        foe = None
        if data.get("kind") == "wild" and data.get("opponent"):  # a trainer's list is its whole team: never shown
            o = data["opponent"][0]
            foe = _mon(species, o.get("species"), level=o.get("level"), hp_pct=None)
        return {"mode": "battle", "ours": None, "foe": foe, "rows": [], "action": None, "foe_max": None,
                "reason": None, "_keep": {**keep, "next": None}}
    if kind == "battle_end":
        return _area_card(keep.get("area"), keep)
    if kind == "map_enter":
        keep["area"] = event.get("town") or data.get("name")
        return card if card.get("mode") == "battle" else _area_card(keep["area"], keep)
    if kind in ("encounter", "encounter_end", "catch"):
        keep["encounters"] = _encounters(keep["encounters"], event, species)
        if kind == "encounter":
            keep["area"] = event.get("town") or data.get("area_name") or keep.get("area")
        if card.get("mode") == "battle":
            return {**card, "_keep": keep}
        return _area_card(keep.get("area"), keep)
    if card.get("mode") != "battle":
        return card
    if kind == "decision" and data.get("kind") == "battle_turn":
        state = (data.get("context") or {}).get("state") or {}
        keep["party"] = state.get("party") or keep["party"]
        keep["next"] = {"reason": data.get("reason"), "enemy": state.get("enemy") or []}
        return {**card, "_keep": keep}
    if kind == "turn":
        return _turn(card, data, keep, species)
    return card


def _turn(card: dict, data: dict, keep: dict, species: Species) -> dict:
    action = data.get("action") or {}
    if any(k in action for k in _SKIP_ACTIONS):
        return card
    nxt, keep["next"] = keep.get("next") or {}, None
    party = keep.get("party") or []
    preview = data.get("preview") or {}
    mine, picks = preview.get("mine") or [], []
    if not isinstance(mine, list):  # shortcut: doubles (mine/theirs by seat) show only the ordered moves, no rows
        for o in action.get("orders") or []:
            seat = mine.get(o.get("pos")) or []
            if isinstance(o.get("move"), int) and o["move"] < len(seat):
                picks.append(seat[o["move"]].get("move"))
        mine = []
    rows = [{"move": r.get("move"), "min": None if r.get("status") else r.get("minPct"),
             "max": None if r.get("status") else r.get("maxPct"), "ko": r.get("ko"), "chosen": i == action.get("move")}
            for i, r in enumerate(mine)]
    theirs = preview.get("theirs") if isinstance(preview.get("theirs"), list) else []
    maxes = [r["maxPct"] for r in theirs if r.get("maxPct") is not None]
    ours_nick = (card.get("ours") or {}).get("nickname")
    text = None
    if "switch" in action:
        i = action["switch"]
        target = party[i].get("nick") if isinstance(i, int) and 0 <= i < len(party) else None
        text, ours_nick = (f"switch to {target}", target) if target else ("switch", ours_nick)
    elif "run" in action:
        text = "ran"
    elif "ball" in action:
        text = f"threw {action['ball']}"
    elif "item" in action:
        text = f"used {action['item']}"
    elif "orders" in action:
        text = " / ".join(m for m in picks if m) or None
    elif "forget" in action:
        text = f"forgot {action['forget']}" if action["forget"] else "kept its moves"
    if "switch" not in action:  # who is out after the turn: the last hit names our mon
        for h in data.get("hits") or []:
            ours_nick = h.get("attacker") if h.get("side") == "you" else h.get("target") if h.get("side") == "foe" \
                else ours_nick
    enemy = nxt.get("enemy") or []
    foe = card.get("foe")
    if enemy:
        e = enemy[0]
        a, b = _hp(e.get("hp"))
        foe = _mon(species, e.get("species"), level=e.get("lv"),
                   hp_pct=round(100 * a / b) if b else None)
    return {"mode": "battle", "ours": _ours(species, ours_nick, party), "foe": foe, "rows": rows, "action": text,
            "foe_max": max(maxes) if maxes else None, "reason": nxt.get("reason"), "_keep": keep}


def _ours(species: Species, nick: str | None, party: list) -> dict | None:
    p = next((m for m in party if m.get("nick") == nick), None) or (party[0] if party and not nick else None)
    if not p:
        return {"nickname": nick, "species": None, "icon": None, "level": None, "hp": None, "max_hp": None} \
            if nick else None
    hp, max_hp = _hp(p.get("hp"))
    return {"nickname": p.get("nick"), **_mon(species, p.get("species"), level=p.get("lv")), "hp": hp,
            "max_hp": max_hp}


def _encounters(encs: dict, event: dict, species: Species) -> dict:
    encs, data = dict(encs), event["data"]
    if event["type"] == "encounter":
        name, icon = species(data.get("species"))
        encs[data.get("area_id")] = {"id": event.get("id"), "area": event.get("town") or data.get("area_name"), "species": name,
                                     "icon": icon, "outcome": "open", "nickname": None}
        return encs
    for aid, e in encs.items():
        if e["id"] == data.get("encounter"):
            if event["type"] == "catch":
                encs[aid] = {**e, "outcome": "caught", "nickname": data.get("nickname")}
            elif e["outcome"] != "caught":
                encs[aid] = {**e, "outcome": data.get("outcome")}
    return encs


def _area_card(area: str | None, keep: dict) -> dict:
    enc = next((e for e in keep["encounters"].values() if e["area"] == area), None)
    shown = {k: enc[k] for k in ("species", "icon", "outcome", "nickname")} if enc else None
    return {"mode": "area", "area": area, "encounter": shown, "_keep": {**keep, "area": area}}


def _mon(species: Species, sid, **extra) -> dict:
    name, icon = species(sid) if sid is not None else (None, None)
    return {"species": name, "icon": icon, **extra}


def _hp(text) -> tuple[int | None, int | None]:
    try:
        a, b = str(text).split("/")
        return int(a), int(b)
    except (ValueError, AttributeError):
        return None, None
