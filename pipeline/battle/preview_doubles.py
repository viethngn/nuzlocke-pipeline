"""Double and partner battle preview: the single-battle `battle_preview` run per pair of battlers, laid out by
position (left, right, foe_left, foe_right). Numbers only, never a recommendation."""

from __future__ import annotations

from pipeline.battle.conditions import conditions_from_state
from pipeline.battle.mechanics import effective_speed, rules_for
from pipeline.battle.preview import battle_preview, mechanics_field, switch_ins
from pipeline.battle.seats import (MOVE_TARGET, POSITIONS, hits, reachable, screen_for, seat, target_name,
                                   you_battlers)
from pipeline.battle.state import BattleState

_SPREAD = MOVE_TARGET["both"] | MOVE_TARGET["foes_and_ally"]
NOTES = ["per-battler conditions in a double battle are read from RAM only (the battle-text tracker is side-level)",
         "order is by effective speed only: move priority is not included"]


def _name(m) -> str:
    return getattr(m, "nickname", "") or m.name


def _together(theirs: dict, foe_names: dict, label: str, hp: int, max_hp: int) -> str | None:
    """`theirs` = {foe_pos: rows vs one Pokemon}: a warning when the two foes' best hits together reach its HP."""
    best = {}
    for pos, rows in theirs.items():
        dmg = [r for r in rows if "blocked" not in r and "maxPct" in r]
        if dmg:
            best[pos] = max(dmg, key=lambda r: r["maxPct"])
    if len(best) < 2 or sum(r["maxPct"] for r in best.values()) * max_hp / 100 < hp - 0.5:
        return None
    a, b = (f"{foe_names[p]} ({r['move']})" for p, r in best.items())
    return f"the foe's {a} and {b} together can KO {label} at {hp}/{max_hp} HP"


def doubles_preview(fs, tables, calc, *, screens: set[str], bench: list | None = None,
                    evs: dict[int, dict] | None = None, partner_slots: set[int] = frozenset(),
                    rules: dict | None = None) -> dict:
    """`fs`: a FieldState. `screens`: the target screens discovered for this ROM (picker, show_targets,
    show_field); a move that opens another one is marked `refused`. `bench` = [(slot, Mon)] of the party
    (partner slots dropped here). `evs` = {battler id: EVs} of our battlers."""
    rules = rules or rules_for(getattr(tables, "profile", None))
    evs = evs or {}
    alive = fs.alive()
    ours = [b for b in (0, 2) if b in alive]
    foes = [b for b in (1, 3) if b in alive]
    bits = {b: [tables.move(m["id"]).target for m in fs.battlers[b].moves] for b in alive}

    def multi(b: int, i: int) -> bool:   # a spread move that hits two or more now: spread damage in the game
        return bool(bits[b][i] & _SPREAD) and len(hits(bits[b][i], b, alive)) >= 2

    cache: dict = {}

    def pair(u: int, t: int) -> dict:
        """battle_preview with battler u as "you" and t as "foe". A target on our side gets our side's screens."""
        if (u, t) not in cache:
            f = fs.field or {}
            if not t & 1:
                side = f.get("side") or {}
                f = {**f, "side": {**side, "foe": side.get("you") or {}}}
            st = BattleState(fs.is_trainer, fs.battlers[u], fs.battlers[t], f)

            def run(gt):
                return battle_preview(st, tables, calc, rules=rules, player_evs=evs.get(u), game_type=gt)
            p = run("Doubles")
            single = {k: [i for i in range(len(bits[b])) if bits[b][i] & _SPREAD and not multi(b, i)]
                      for k, b in (("mine", u), ("theirs", t))}
            if any(single.values()):   # the calc's 0.75 needs two targets in the game: one target is full damage
                s = run("Singles")
                for k, idx in single.items():
                    for i in idx:
                        p[k][i] = s[k][i]
            cache[(u, t)] = p
        return cache[(u, t)]

    mine = {}
    for u in (b for b in you_battlers(fs.format) if b in alive):
        rows = []
        for i, m in enumerate(fs.battlers[u].moves):
            scr = screen_for(bits[u][i], u, alive)
            targets = reachable(bits[u][i], u, alive) if scr == "picker" else hits(bits[u][i], u, alive)
            row = {"move": m["name"], "pp": m["pp"], "screen": scr, "needs_target": scr == "picker",
                   "spread": multi(u, i), "vs": {target_name(t, u): pair(u, t)["mine"][i] for t in sorted(targets)}}
            if scr and scr not in screens:
                row["refused"] = f"not_discovered: the {scr} screen is not discovered for this ROM yet"
            rows.append(row)
        mine[POSITIONS[u]] = rows

    theirs = {POSITIONS[f]: [{"move": m["name"], "pp": m["pp"],
                              "vs": {POSITIONS[o]: pair(o, f)["theirs"][i] for o in ours}}
                             for i, m in enumerate(fs.battlers[f].moves)] for f in foes}

    mf = mechanics_field(fs.field)
    speeds = [(b, effective_speed(fs.battlers[b], "foe" if b & 1 else "you", mf, rules)) for b in alive]
    speeds.sort(key=lambda x: x[1], reverse=not mf.get("trick_room"))
    order = [{"pos": POSITIONS[b], "name": _name(fs.battlers[b]), "speed": round(s)} for b, s in speeds]

    foe_names = {POSITIONS[f]: _name(fs.battlers[f]) for f in foes}
    warns = list(dict.fromkeys(w for o in ours for f in foes for w in pair(o, f)["warnings"]))
    for o in ours:
        m = fs.battlers[o]
        label = "your" if seat(o, fs.format) == "you" else "the partner's"
        w = _together({p: [r["vs"][POSITIONS[o]] for r in rs] for p, rs in theirs.items()}, foe_names,
                      f"{label} {_name(m)}", m.hp, m.max_hp)
        if w:
            warns.append(w)

    out = {"format": fs.format, "seats": fs.rows(), "mine": mine, "theirs": theirs, "order": order,
           "warnings": warns, "notes": list(NOTES)}
    mt = (getattr(getattr(tables, "profile", None), "mechanics", None) or {}).get("move_targets") or {}
    if mt.get("kind") != "expansion":
        out["notes"].append("MOVE_TARGET bits are not checked on this ROM (`--only battle_facts`): screens and "
                            "targets assume expansion 1.9.3")
    if fs.format == "partner":
        p = fs.battlers[2]
        out["partner"] = {"pos": "right", "name": _name(p) if p else None, "not_ours": True,
                          "moves": [{"move": m["name"], "pp": m["pp"],
                                     "vs": {POSITIONS[f]: pair(2, f)["mine"][i] for f in foes}}
                                    for i, m in enumerate(p.moves)] if 2 in alive else []}
    if bench is not None:
        out["switch_ins"] = _switch_ins(fs, tables, calc, [(s, m) for s, m in bench if s not in partner_slots],
                                        rules, foes, foe_names)
    return out


def _switch_ins(fs, tables, calc, bench, rules, foes, foe_names) -> list[dict]:
    """Per benched Pokemon: each foe's known moves against it as it comes in, one-hit warnings per foe and the two
    foes together. shortcut: rows are at single-battle damage (spread moves overstated, the safe side); per-target
    spread counts if switch-in numbers need to be exact."""
    per_foe = {}
    for f in foes:
        st = BattleState(fs.is_trainer, fs.battlers[f], fs.battlers[f], fs.field)   # "you" is replaced per mon
        per_foe[POSITIONS[f]] = switch_ins(st, tables, calc, bench, rules, conditions_from_state(st))
    out = []
    for k, (slot, m) in enumerate(bench):
        rows = {p: r[k] for p, r in per_foe.items()}
        err = next((r for r in rows.values() if "error" in r), None)
        if err:
            out.append(err)
            continue
        name = m.nickname or next(iter(rows.values()), {}).get("name") or str(slot)
        row = {"slot": slot, "name": name, "hp": f"{m.hp}/{m.max_hp}",
               "theirs": {p: r["theirs"] for p, r in rows.items()}}
        parts = [f"{p}: {r['warning']}" for p, r in rows.items() if r.get("warning")]
        both = _together(row["theirs"], foe_names, name, m.hp, m.max_hp)
        if both:
            parts.append(both)
        if parts:
            row["warning"] = "; ".join(parts)
        out.append(row)
    return out
