"""Decision card reducer: the battle card (our mon, the foe out now, the turn's numbers, the reason) and the area card."""
from __future__ import annotations

import re
import unicodedata
from typing import Callable

Species = Callable[[int], tuple[str, str | None]]

# Plain view keys, plus "_keep": reducer memory the page ignores (encounters by area, last party, the pending decision).
# The battle card's "said" is the narration that goes before "reason" in the voice box: {"id": its feed item,
# "action": whether "action" belongs with it (False: it is an earlier turn's)}, or None.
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
                "reason": None, "said": None,
                "_keep": {**keep, "next": None, "party_start": data.get("party") or [],
                          "opponent": data.get("opponent") or [], "active": None, "nicks": {},
                          "gone": [], "out": 0, "about": None, "foe_hp": {},  # slot 0 leads
                          "before": None, "fell": False}}
    if kind == "party_change":
        keep["names"] = {**(keep.get("names") or {}),
                         **{str(p.get("personality")): p.get("nickname") for p in data.get("party") or []}}
        return {**card, "_keep": keep}
    if kind in ("gift", "catch", "nickname") and data.get("personality") and (data.get("nickname") or data.get("name")):
        keep["names"] = {**(keep.get("names") or {}),
                         str(data.get("personality")): data.get("nickname") or data["name"]}
        card = {**card, "_keep": keep}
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
    if kind == "narration" and data.get("text") and data.get("kind") != "note":
        said, ahead = {"id": event.get("id"), "action": False}, keep.get("before")
        keep["used"] = False  # no turn was played since
        if ahead:  # the card already shows the coming turn; the one under it must know the narration too
            keep["before"] = {**ahead, "said": said}
        return {**card, "said": {**said, "action": bool(ahead)}, "_keep": keep}
    decided = kind == "decision" and data.get("kind") in ("battle_turn", "catch")
    if decided or kind in ("turn", "recovery"):  # the last decision's card was only a look ahead
        card, keep["before"] = {**card, **(keep.get("before") or {}), "_keep": keep}, None
    if decided:
        context = data.get("context") or {}
        if data["kind"] == "battle_turn":  # never an older decision's: HP and order have moved on
            keep["party"] = (context.get("state") or {}).get("party") or []
        keep["next"] = {"reason": data.get("reason")}
        return _decided(card, data.get("chosen") or {}, context.get("preview"), keep, species)
    if kind == "recovery":  # an older state was loaded: who is out and who fell is unknown again
        keep["used"] = True  # the turn a narration was about is gone: the next reason replaces it
        return {**card, "_keep": {**keep, "active": None, "out": None, "gone": []}}
    if kind == "ko":
        fell, gone = data.get("target") or {}, keep.get("gone") or []
        up = [(k, o) for k, o in enumerate(keep.get("opponent") or []) if k not in gone]
        same = [k for k, o in up if o.get("personality") and o["personality"] == fell.get("personality")] or \
            [k for k, o in up if o.get("species") == fell.get("species_id") and not o.get("personality")]
        # a trainer's twins can share a personality: one falls at a time
        keep["gone"] = gone + ([keep["out"]] if keep.get("out") in same else same[:1])
        return {**card, "_keep": keep}
    if kind == "turn":
        if data.get("status") != "failed":
            keep["fell"] = data.get("reason") == "choose_switch"
        return _turn(card, data, keep, species)
    return card


def _decided(card: dict, chosen: dict, preview: dict | None, keep: dict, species: Species) -> dict:
    """The card of the turn about to be played; "before" is the card the turn itself starts from."""
    action = chosen.get("action") or chosen
    if not preview or any(k in action for k in (*_SKIP_ACTIONS, "forget")):
        return {**card, "_keep": keep}
    if keep.get("fell"):  # the preview is still the last turn's, and the game has reordered the party: slots name no one
        preview = {**preview, "switch_ins": []}
    into = None
    if "switch" in action:  # who comes in, by name: the slots are not those of the battle's start
        name = next((b.get("name") for b in preview.get("switch_ins") or [] if b.get("slot") == action["switch"]), None)
        fits = [m.get("personality") for m in keep.get("party_start") or []
                if name and (keep.get("names") or {}).get(str(m.get("personality"))) == name]
        into = fits[0] if len(fits) == 1 else None
    shown = _turn(card, {"action": action, "preview": preview, "active": into}, dict(keep), species)
    return {**shown, "_keep": {**keep, "before": {k: v for k, v in card.items() if k != "_keep"}}}


def _turn(card: dict, data: dict, keep: dict, species: Species) -> dict:
    action = data.get("action") or {}
    # the preview is from before the turn: it is about the two who were out when the last one ended
    was, sent = keep.get("active"), _last_named(data, keep, species)
    if any(k in action for k in _SKIP_ACTIONS) or (
            data.get("status") == "failed" and ("switch" in action or not data.get("hits"))):  # refused: nothing played
        keep = {**keep, "active": data.get("active") or was, "out": keep.get("out") if sent is None else sent}
        after = data.get("preview_after") or {}
        if "advance" in action and not card.get("ours") and not card.get("action") and (
                after.get("hp") or after.get("seats")):  # the opening: show who came out, as a turn with no move
            start = {"hp": after.get("hp"), "seats": after.get("seats"), "mine": {} if after.get("seats") else []}
            card = _turn(card, {**data, "action": {}, "status": None, "hits": [], "preview": start},
                         {**keep, "next": None}, species)
        return {**card, "_keep": keep}
    nxt, keep["next"] = keep.get("next") or {}, None
    party = keep.get("party") or []
    preview = data.get("preview") or {}
    mine, picks = preview.get("mine") or [], []
    names, doubles = keep.get("names") or {}, isinstance(mine, dict)
    bench = preview.get("switch_ins") or [{"slot": n, "name": m.get("nick"), "hp": m.get("hp")}
                                          for n, m in enumerate(party)]
    if doubles:  # shortcut: doubles (mine/theirs by seat) show only the orders, no rows
        for o in action.get("orders") or []:
            seat = mine.get(o.get("pos")) or []
            if isinstance(o.get("move"), int) and o["move"] < len(seat):
                picks.append(seat[o["move"]].get("move"))
            elif "switch" in o:
                into = names.get(str((data.get("actives") or {}).get(o.get("pos"))))
                into = into if any(b.get("name") == into for b in bench) else \
                    next((b.get("name") for b in bench if b.get("slot") == o["switch"]), None)
                picks.append(f"switch to {into}" if into else "switch")
        mine = []
    rows = [{"move": r.get("move"), "min": None if r.get("status") else r.get("minPct"),
             "max": None if r.get("status") else r.get("maxPct"), "ko": _ko_label(r.get("ko")),
             "chosen": i == action.get("move")}
            for i, r in enumerate(mine)]
    theirs = preview.get("theirs") if isinstance(preview.get("theirs"), list) else []
    maxes = [r["maxPct"] for r in theirs if r.get("maxPct") is not None]
    hp = preview.get("hp") or {}
    pid = data.get("active") or was if doubles else was or data.get("active")
    nicks = keep["nicks"] = dict(keep.get("nicks") or {})
    ours_nick, target, foes = None, None, []
    for h in data.get("hits") or []:  # last hit wins: who is out after the turn
        mine_name, theirs_name = (h.get("attacker"), h.get("target")) if h.get("side") == "you" else \
            (h.get("target"), h.get("attacker")) if h.get("side") == "foe" else (None, None)
        if mine_name and theirs_name:
            if not _says(theirs_name, mine_name):  # else the foe's move on itself ("Wild Tauros" on "Tauros")
                ours_nick = mine_name
            foes.append((theirs_name, h.get("target_pos") if h["side"] == "you" else h.get("attacker_pos"),
                         *((h.get("hp_before"), "?" if h.get("hp_after") is None else h["hp_after"])
                           if h["side"] == "you" else (None, None))))
    named = names.get(str(pid))
    # the hit may name the partner (doubles) or the one who came in during the turn
    if doubles or data.get("active") not in (None, pid) or (named and any(
            _says(ours_nick, n) for n in names.values() if n)):
        ours_nick = named
    text = None
    if "switch" in action:
        i = action["switch"]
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
        pid = p.get("personality")
        keep["active"] = data.get("active") or pid
        if ours_nick:
            nicks[str(pid)] = ours_nick
        name, icon = species(p.get("species"))
        ours = {"nickname": nicks.get(str(pid)) or names.get(str(pid)) or name, "species": name, "icon": icon,
                "level": p.get("level"), "hp": p.get("hp"), "max_hp": p.get("max_hp")}
    if ours:
        a, b = _hp(entry.get("hp") if "switch" in action else hp.get("you"))
        ours = {**ours, "hp": a, "max_hp": b} if b or "switch" in action else ours
    seats = (preview.get("seats") or []) if doubles else []
    if ours and doubles and "switch" not in action:
        fits = [s for s in seats if s.get("seat") == "you" and s.get("name") == ours["nickname"]]
        seat = next((s for s in fits if (data.get("actives") or {}).get(s.get("pos")) == pid),
                    fits[0] if len(fits) == 1 else None)
        # not in a seat before the turn: it came in during it
        seat = seat or next((m for m in bench if m.get("name") == ours["nickname"]), {})
        a, b = _hp(seat.get("hp"))
        ours = {**ours, "level": seat.get("level") or ours["level"], "hp": a, "max_hp": b}
    if "forget" in action:  # an answer after the turn: the foe is still the turn's
        foe = card.get("foe")
    elif doubles:
        foe = _foe_seat(card.get("foe"), foes, seats, keep.get("opponent") or [], species)
    else:
        foe = _foe_out(foes, hp, keep, species, "switch" in action)
    if sent is not None:
        keep["out"] = sent
    said = card.get("said")
    if said:  # it stays through the turn it was said before, then until a turn with a decision of its own
        said = None if nxt and keep.get("used") else {**said, "action": True}
    keep["used"] = True
    return {"mode": "battle", "ours": ours, "foe": foe, "rows": rows, "action": text,
            "foe_max": max(maxes) if maxes else None, "reason": nxt.get("reason"),
            "said": said, "_keep": keep}


def _words(name) -> list[str]:
    plain = "".join(c for c in unicodedata.normalize("NFKD", str(name or "")) if not unicodedata.combining(c))
    return re.findall(r"[^\W_]+|[♀♂]", plain.casefold())


def _says(text, name) -> bool:
    """`text` ends in `name`: whatever this ROM puts before it ("Foe ", "The opposing "), in any case."""
    want = _words(name)
    return bool(want) and _words(text)[-len(want):] == want


def _last_named(data: dict, keep: dict, species: Species) -> int | None:
    """The opponent the turn's text names last, in whatever words: who is out after it ("... sent out Flareon!")."""
    text = " " + " ".join(_words("\n".join([*(data.get("lines") or []), data.get("text") or ""]))) + " "
    ours = [_words(n) for n in (keep.get("names") or {}).values()]
    at = {}
    for k, o in enumerate(keep.get("opponent") or []):
        name = _words(species(o.get("species"))[0])
        if name and name not in ours and k not in (keep.get("gone") or []):
            at.setdefault(text.rfind(f" {' '.join(name)} "), k)
    last = max(at, default=-1)
    return at[last] if last >= 0 else None


def _foe_out(foes: list[tuple], hp: dict, keep: dict, species: Species, switch: bool) -> dict | None:
    """Singles: the foe the preview is about, or None when that is not certain. The preview never names it, so it
    is the one struck at the preview's HP, else the one out after the last turn, else the one the hits name, else the
    only one left; never one that fell, nor one that was seen with another max HP."""
    opponent = keep.get("opponent") or []
    seen = keep["foe_hp"] = dict(keep.get("foe_hp") or {})
    now, top = _hp(hp.get("foe"))
    up = [k for k in range(len(opponent)) if k not in (keep.get("gone") or [])]
    fits = [k for k in up if not top or seen.get(k, top) == top]
    out, said = keep.get("out"), []
    for text, _, before, after in foes:  # two of one species: the one that fits, then the one already out
        k = next((k for k in sorted(up, key=lambda k: (k not in fits, k != out))
                  if _says(text, species(opponent[k].get("species"))[0])), None)
        if k is not None:
            said.append((k, before, after))
    likely = [k for k, before, _ in said if before is not None and before == now]  # struck at the preview's HP
    likely += [out, *(k for k, *_ in said)]
    k = next((k for k in likely if k in fits), fits[0] if len(fits) == 1 else None)
    keep["out"] = said[-1][0] if said else k
    if k is None:
        return None
    about, left = keep.get("about"), None
    if switch and about and about[1] == hp:  # both HP unchanged: after our faint the preview is still the last turn's
        left = about[2] if about[0] == k else "?"  # the same foe, as our last hit left it
        if left == "?":
            top = None
        elif left is not None:
            now = left
    keep["about"] = (k, hp, next((after for j, _, after in reversed(said) if j == k and after is not None), left))
    if top:
        seen[k] = top
    return _mon(species, opponent[k].get("species"), level=opponent[k].get("level"),
                hp_pct=round(100 * now / top) if top else None)


def _foe_seat(foe: dict | None, foes: list[tuple], seats: list[dict], opponent: list[dict],
              species: Species) -> dict | None:
    """Doubles: a foe standing in the preview's seats: the last one hit or hitting, else the one shown, else the first."""
    live = [s for s in seats if s.get("seat") == "foe" and not s.get("empty")]
    seat = next((s for text, pos, *_ in reversed(foes) for s in live
                 if pos in (None, s.get("pos")) and any(_says(text, s.get(k)) for k in ("name", "species"))), None)
    seat = seat or next((s for s in live if foe and _words(s.get("species")) == _words(foe["species"])),
                        live[0] if live else None)
    if not seat:
        return None
    same = [o for o in opponent if _words(species(o.get("species"))[0]) == _words(seat.get("species"))]
    o = next((o for o in same if o.get("level") == seat.get("level")), same[0] if same else None)
    now, top = _hp(seat.get("hp"))
    return {**(_mon(species, o.get("species")) if o else {"species": seat.get("species"), "icon": None}),
            "level": seat.get("level"), "hp_pct": round(100 * now / top) if top else None}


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
        if data.get("verdict") == "area_used" and data.get("area_id") in encs:  # the mon that used the area stays
            return encs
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
