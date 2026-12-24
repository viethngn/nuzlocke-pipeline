"""Decision card reducer: the battle card (our mon, the foe out now, the turn's numbers, the reason) and the area card."""
from __future__ import annotations

import re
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
        # the trainer's opponent list stays in "_keep" (stripped before sending): only the mon now out is shown
        return {"mode": "battle", "ours": None, "foe": foe, "rows": [], "action": None, "foe_max": None,
                "reason": None, "_keep": {**keep, "next": None, "party_start": data.get("party") or [],
                                          "opponent": data.get("opponent") or [], "active": None, "nicks": {}}}
    if kind == "party_change":
        keep["names"] = {**(keep.get("names") or {}),
                         **{str(p.get("personality")): p.get("nickname") for p in data.get("party") or []}}
        return {**card, "_keep": keep}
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
        keep["party"] = state.get("party") or []  # never an older decision's: HP and order have moved on
        keep["next"] = {"reason": data.get("reason")}
        return {**card, "_keep": keep}
    if kind == "turn":
        return _turn(card, data, keep, species)
    return card


def _turn(card: dict, data: dict, keep: dict, species: Species) -> dict:
    action = data.get("action") or {}
    if any(k in action for k in _SKIP_ACTIONS) or ("switch" in action and data.get("status") == "failed"):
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
             "max": None if r.get("status") else r.get("maxPct"), "ko": _ko_label(r.get("ko")),
             "chosen": i == action.get("move")}
            for i, r in enumerate(mine)]
    theirs = preview.get("theirs") if isinstance(preview.get("theirs"), list) else []
    maxes = [r["maxPct"] for r in theirs if r.get("maxPct") is not None]
    hp = preview.get("hp") or {}
    pid = data.get("active") or keep.get("active")
    nicks = keep["nicks"] = dict(keep.get("nicks") or {})
    ours_nick, foe_name, foe_pos, target = None, None, None, None
    for h in data.get("hits") or []:  # last hit wins: who is out after the turn
        mine_name, theirs_name = (h.get("attacker"), h.get("target")) if h.get("side") == "you" else \
            (h.get("target"), h.get("attacker")) if h.get("side") == "foe" else (None, None)
        if mine_name and theirs_name and mine_name != theirs_name:  # skip self-targeted moves
            ours_nick, foe_name = mine_name, theirs_name
            foe_pos = h.get("target_pos") if h["side"] == "you" else h.get("attacker_pos")
    names, doubles = keep.get("names") or {}, isinstance(preview.get("mine"), dict)
    if doubles:  # the last hit may be the partner's
        ours_nick = names.get(str(pid))
    text = None
    if "switch" in action:
        i = action["switch"]
        bench = preview.get("switch_ins") or [{"slot": n, "name": m.get("nick"), "hp": m.get("hp")}
                                              for n, m in enumerate(party)]
        # by name when known: after a faint the game reorders the party and the preview's slots are the old ones
        out = [data.get("active"), *(data.get("actives") or {}).values()]  # in doubles either seat may be the new one
        fits = [(q, b) for q in out for b in bench if q and b.get("name") and b["name"] == names.get(str(q))]
        pid, entry = next((f for f in fits if f[1].get("slot") == i), fits[0] if fits else (None, {}))
        if not fits and not doubles:
            pid = data.get("active")
        if not fits and not names.get(str(pid)):
            entry = next((b for b in bench if b.get("slot") == i), {})
        target = entry.get("name") or names.get(str(pid)) or (ours_nick if pid else None)
        ours_nick = target
        rows, maxes = [], []  # the preview's numbers are those of the mon that left
        text = f"switch to {target}" if target else "switch"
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
    starts = keep.get("party_start") or []
    p = next((m for m in starts if m.get("personality") == pid), None) or (starts[0] if starts and not pid else None)
    ours = card.get("ours")
    if "switch" in action and (not pid or not p):
        p = ours = None  # who came in is not known (or it fainted at once): never the mon that left
    if p:
        keep["active"] = pid = p.get("personality")
        if ours_nick:
            nicks[str(pid)] = ours_nick
        name, icon = species(p.get("species"))
        ours = {"nickname": nicks.get(str(pid)) or name, "species": name, "icon": icon, "level": p.get("level"),
                "hp": p.get("hp"), "max_hp": p.get("max_hp")}
    if ours:
        a, b = _hp(entry.get("hp") if "switch" in action else hp.get("you"))
        ours = {**ours, "hp": a, "max_hp": b} if b or "switch" in action else ours
    seats = (preview.get("seats") or []) if doubles else []
    if ours and doubles and "switch" not in action:
        fits = [s for s in seats if s.get("seat") == "you" and s.get("name") == ours["nickname"]]
        seat = next((s for s in fits if (data.get("actives") or {}).get(s.get("pos")) == pid),
                    fits[0] if len(fits) == 1 else {})
        a, b = _hp(seat.get("hp"))
        ours = {**ours, "level": seat.get("level") or ours["level"], "hp": a, "max_hp": b}
    foe = card.get("foe")
    if foe_name:
        bare = foe_name.removeprefix("Foe ").removeprefix("Wild ")
        o = next((o for o in keep.get("opponent") or [] if species(o.get("species"))[0] == bare), None)
        if o:
            foe = _mon(species, o.get("species"), level=o.get("level"), hp_pct=None)
    if foe and doubles:
        theirs_out = [s for s in seats if s.get("seat") == "foe"]
        live = [s for s in theirs_out if not s.get("empty")]
        fits = [s for s in live if s.get("species") == foe["species"]]
        if not fits and any(s.get("species") == foe["species"] for s in theirs_out):  # it fainted: show who still stands
            fits = live[:1]
            o = next((o for o in keep.get("opponent") or [] if fits and species(o.get("species"))[0] == fits[0].get("species")), None)
            foe = _mon(species, o.get("species")) if o else None
        seat = next((s for s in fits if s.get("pos") == foe_pos), fits[0] if fits else {})
        a, b = _hp(seat.get("hp"))
        foe = foe and {**foe, "level": seat.get("level") or foe.get("level"), "hp_pct": round(100 * a / b) if b else None}
    elif foe:
        a, b = _hp(hp.get("foe"))
        foe = {**foe, "hp_pct": round(100 * a / b)} if b else foe
    return {"mode": "battle", "ours": ours, "foe": foe, "rows": rows, "action": text,
            "foe_max": max(maxes) if maxes else None, "reason": nxt.get("reason"), "_keep": keep}


def _ko_label(text: str | None) -> str | None:
    """The damage calculator's KO sentence as "OHKO" to "4HKO", with "?" unless it is guaranteed."""
    text = re.sub(r"^no OHKO:[^;]*(;\s*|$)", "", text or "")
    m = re.search(r"\b(O|\d+)HKO", text)
    if not m or (m[1] != "O" and int(m[1]) > 4):
        return None
    sure = re.fullmatch(r"(guaranteed )?(O|\d+)HKO( after (?!.* at \d)[^;()]+)?", text)
    return m[0] if sure else f"{m[0]}?"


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
