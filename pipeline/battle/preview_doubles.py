"""Double and partner battle preview: the single-battle `battle_preview` run per pair of battlers, laid out by
position (left, right, foe_left, foe_right). Numbers only, never a recommendation.

Damage rule (pokeemerald-expansion 1.9.3, src/battle_util.c): the spread x0.75 is GetTargetDamageModifier, applied
when GetMoveTargetCount >= 2 for MOVE_TARGET_BOTH / FOES_AND_ALLY; that count is taken per hit, as the move runs,
from gAbsentBattlerFlags (a battler that fainted earlier in the turn is absent by then, HandleFaintedMonActions; an
immune target is not absent and counts). So a spread move whose other targets faint first hits at full damage:
rows against our side are full damage (the spread number is an extra `spreadPct`), our rows against the foes are
the spread number when two or more are hit now (`fullPct` extra). GetScreensModifier: Reflect / Light Screen /
Aurora Veil are 0.667 whenever BATTLE_TYPE_DOUBLE (any alive count), not crits; the calc in Doubles mode uses the
same 2732/4096, so every run here is in Doubles mode with the move's target pinned by `_Pinned`. The x0.75 is
B_MULTIPLE_TARGETS_DMG Gen 4+; before (rules["spread_mult"]) two targets take x0.5, three or more x1.0 (1.15.2
battle_util.c:7406-7411): those rows are the full run scaled (`_spread_row`)."""

from __future__ import annotations

from dataclasses import replace

from pipeline.battle.mechanics import (BADGES_UNREAD, SPEED_BOOST_UNREAD, _ab, _item, effective_speed, move_priority, rules_for,
                                       speed_rules, switch_trap)
from pipeline.battle.preview import (SWITCH_OUT, _field_summary, _kills, _ohko, _scale, ability_rows, battle_preview, bound_ko, facts,
                                     field_source, item_notes, mechanics_field, switch_ins, switch_trap_line, switch_warning, trap_field,
                                     upper_pct)
from pipeline.battle.mechanics import target_of
from pipeline.battle.preview_conditions import DOUBLED_KEYS, SPREAD_SLACK_HP, WIDE_SPREAD_SLACK_HP, other_chain, slack_pct
from pipeline.battle.seats import (MOVE_TARGET_KINDS, PARTNER_SLOTS, POSITIONS, hits, move_target, reachable,
                                   screen_for, seat, spread, target_name, you_battlers)

# shortcut: a battler underground or in the air (Dig, Fly) is read from side-level battle text, which a double battle
# does not use (fs.pair: RAM only), so rows against it keep their hit chance and its landing is not warned; read
# STATUS3 per battler to show them
NOTES = ["per-battler conditions in a double battle are read from RAM only (the battle-text tracker is side-level)",
         "order is by effective speed; `priority` lists a battler's moves outside priority 0 (Prankster, Gale Wings, "
         "Triage, Grassy Glide included): a higher priority goes before every lower one whatever the speed, and "
         "`warnings` name a foe priority move that goes first and flinches or can KO"]
TIE_NOTE = "battlers marked tie have the same speed: the game orders them at random"


class _Pinned:
    """The calc in Doubles mode with every move's target pinned: "normal" (no spread x0.75, whatever the calc's
    own move data says) or "allAdjacentFoes" (x0.75). Which applies is decided from the ROM's target bits."""
    def __init__(self, calc, target: str):
        self._calc, self._target = calc, target

    def calc(self, a, d, m, field=None):
        m = {**m, "overrides": {**(m.get("overrides") or {}), "target": self._target}}
        return self._calc.calc(a, d, m, {**(field or {}), "gameType": "Doubles"})

    def __getattr__(self, k):
        return getattr(self._calc, k)


CALC_SPREAD = 0.75      # the calc's own spread modifier ("allAdjacentFoes")
_SPREAD_KEYS = ("minPct", "maxPct", "critMaxPct", "could_be_up_to", "crit_could_be_up_to", "grows_to")


def _spread_row(full: dict, k: float, target, wide: bool = False) -> dict:
    """A full-damage row at a spread modifier the calc lacks (`k`, rules["spread_mult"]): each number scaled and
    rounded up, the upper ones plus SPREAD_SLACK_HP (preview_conditions), the KO judged again on them; the roll counts
    and expected damage dropped (they were the full hit's). `wide` (other_chain): `could_be_up_to` and
    `crit_could_be_up_to` at WIDE_SPREAD_SLACK_HP, which _kills judges by."""
    s = {key: v for key, v in full.items() if key not in ("kills_on_rolls", "expected_pct", "next_hit")}
    up = slack_pct(SPREAD_SLACK_HP, target.max_hp) if k < 1 else 0.0     # the rounding the scale misses (upper only)

    def scaled(key, v, add=up):
        return _scale(v * k + (0 if key == "minPct" else add), 1, True)
    for key in _SPREAD_KEYS:
        if s.get(key) is not None:
            s[key] = scaled(key, s[key])
    if wide and k < 1:
        far = slack_pct(WIDE_SPREAD_SLACK_HP, target.max_hp)
        for key, bound in (("maxPct", "could_be_up_to"), ("critMaxPct", "crit_could_be_up_to")):
            if full.get(key) is not None:
                s[bound] = max(s.get(bound, 0), scaled(key, full.get(bound, full[key]), far))
    if "x2_if_you_move_first" in s:     # the spread row doubled: its bounds and slack with it
        s["x2_if_you_move_first"] = {key: _scale(s[key], 2, True) for key in DOUBLED_KEYS if key in s}
    if "maxPct" in s:
        s["ko"] = _ohko(s, target)
        bound_ko(s, target)
    s["spread_mult"] = k
    return s


# a singles row's order against one target misleads with four battlers: doubles has its own `order`
_SINGLES_ORDER = ("goes_first", "goes_first_range", "goes_first_unknown", "goes_first_why",
                  "goes_first_unless")


def _name(m) -> str:
    return getattr(m, "nickname", "") or m.name


def _stopped(r: dict) -> bool:
    """A move Damp stops (damp_stops): 0 damage whoever it aims at, no spread numbers."""
    return "fails" in r and r.get("maxPct") == 0


def _unknown(rows) -> bool:
    """Unread moves, a per-foe error, or a damaging row with no number (switch_warning's rule)."""
    return not isinstance(rows, list) or not rows or any(
        "blocked" not in r and not r.get("status") and ("error" in r or "maxPct" not in r) for r in rows)


def _together(theirs: dict, foe_names: dict, label: str, hp: int, max_hp: int) -> str | None:
    """`theirs` = {foe_pos: rows vs one Pokemon}: a warning when the two foes' best hits together reach its HP,
    or when either foe's damage is unknown (never read as safe)."""
    if len(theirs) < 2:
        return None
    names = " and ".join(foe_names[p] for p in theirs)
    unknown = [foe_names[p] for p, rs in theirs.items() if _unknown(rs)]

    def best(key):
        out = {}
        for p, rs in theirs.items():
            dmg = [r for r in rs if "blocked" not in r and "maxPct" in r and not _stopped(r)]
            out[p] = max(dmg, key=lambda r: upper_pct(r, key, r["maxPct"])) if dmg else None
        floor = (hp - 1) * 100 / max_hp       # a `survives_at_1` hit leaves 1 HP: the other hit must do the rest
        total = sum(min(upper_pct(r, key, r["maxPct"]), floor) if "survives_at_1" in r else
                    upper_pct(r, key, r["maxPct"]) for r in out.values() if r)
        return out, total * max_hp / 100 >= hp - 0.5     # within half an HP is a KO, as switch_warning

    # a KO by the known numbers (a row with an error counts) wins over unknown; unread moves give nothing to add
    for key, lead in (("maxPct", "the foe's"), ("critMaxPct", "with critical hits, the foe's")):
        rows, ko = best(key) if all(isinstance(rs, list) and rs for rs in theirs.values()) else ({}, False)
        if ko:
            a, b = (f"{foe_names[p]} ({r['move'] if r else 'damage unknown' if _unknown(theirs[p]) else 'no damage'})"
                    for p, r in rows.items())
            return f"{lead} {a} and {b} together can KO {label} at {hp}/{max_hp} HP"
    if unknown:
        return (f"what the foe's {names} can do together to {label} is unknown ({', '.join(unknown)}: damage "
                f"unknown or moves unread): not known to be safe")
    return None


def _ally_ko(r: dict, user: str, move: str, label: str, m) -> str | None:
    """A move that hits our own battler without being aimed (a spread move): a KO warning (its bound counts)."""
    for key, lead in (("maxPct", ""), ("critMaxPct", "with a critical hit, ")):
        if _kills(r, key, m.hp, m.max_hp):
            return f"{lead}{user}'s {move} hits {label} too and can KO it at {m.hp}/{m.max_hp} HP"
    return None


def doubles_preview(fs, tables, calc, *, screens: set[str], bench: list | None = None,
                    evs: dict[int, dict] | None = None, partner_slots: set[int] | None = None,
                    rules: dict | None = None) -> dict:
    """`fs`: a FieldState. `screens`: the target screens discovered for this ROM (picker, show_targets,
    show_field); a move that opens another one is marked `refused`. `bench` = [(slot, Mon)] of the party
    (partner slots dropped here; in `partner` they default to PARTNER_SLOTS). `evs` = {battler id: EVs} of our
    battlers."""
    rules = rules or rules_for(getattr(tables, "profile", None))
    evs = evs or {}
    if partner_slots is None:
        partner_slots = set(PARTNER_SLOTS) if fs.format == "partner" else set()
    alive = fs.alive()
    ours = [b for b in (0, 2) if b in alive]
    foes = [b for b in (1, 3) if b in alive]
    # the game's target type (seats.move_target); where it is unknown, the move data's own, and our row is refused
    game = {b: [move_target(tables.move(m["id"]), fs.battlers[b], fs.field) for m in fs.battlers[b].moves]
            for b in alive}
    bits = {b: [target_of(tables.move(m["id"])) if t is None else t for m, t in zip(fs.battlers[b].moves, game[b])]
            for b in alive}

    def multi(b: int, i: int) -> bool:   # a spread move that hits two or more now (the ROM's target bits)
        return spread(bits[b][i]) and len(hits(bits[b][i], b, alive)) >= 2

    two, more = rules.get("spread_mult", (CALC_SPREAD, CALC_SPREAD))

    def factor(b: int, i: int) -> float:   # the spread modifier now: 1.0 unless a spread move hits two or more
        return (two if len(hits(bits[b][i], b, alive)) == 2 else more) if multi(b, i) else 1.0

    cache: dict = {}

    def pair(u: int, t: int) -> dict:
        """battle_preview with battler u as "you" and t as "foe", at full and (when needed) spread damage. A
        target on our side gets our side's screens."""
        if (u, t) not in cache:
            st = fs.pair(u, t)

            def run(target):
                return battle_preview(st, tables, _Pinned(calc, target), rules=rules, player_evs=evs.get(u),
                                      game_type="Doubles")
            need = any(factor(b, i) == CALC_SPREAD for b in (u, t) for i in range(len(bits[b])))
            cache[(u, t)] = {"full": run("normal"), "spread": run("allAdjacentFoes") if need else None}
        return cache[(u, t)]

    def row(u: int, t: int, i: int, k: str) -> dict:
        """Move i of u ("mine") or of t ("theirs") in pair(u, t). Against our side: full damage, `spreadPct`
        extra; against a foe: spread damage when two or more are hit now, `fullPct` extra."""
        a, d = (u, t) if k == "mine" else (t, u)
        p = pair(u, t)
        r = dict(p["full"][k][i])
        if (sk := factor(a, i)) != 1.0 and not _stopped(r):
            wide = other_chain(fs.battlers[a], fs.battlers[d], tables.move(fs.battlers[a].moves[i]["id"]).effect_name)
            s = dict(p["spread"][k][i]) if sk == CALC_SPREAD else _spread_row(r, sk, fs.battlers[d], wide)
            if d & 1:
                r, s = s, r
                if "maxPct" in s:
                    r["fullPct"] = [s["minPct"], s["maxPct"]]
                    if x2 := s.get("x2_if_you_move_first"):
                        r["fullPct_x2_if_you_move_first"] = [x2["minPct"], x2["maxPct"]]
                if "countered" in s:     # the other foe may faint first: the Counter holder takes the full hit
                    r["countered"] = s["countered"]
            elif "maxPct" in s:
                r["spreadPct"] = [s["minPct"], s["maxPct"]]
        if k == "mine" and not d & 1 and (x2 := r.pop("x2_if_you_move_first", None)):
            # our hit on our own hidden ally is damage to our Pokemon: never less, so doubled unless it surely
            # surfaced first (then the row has no x2)
            r.update(x2, hidden_x2="x2: the ally may still be hidden when this hits")
            r.pop("kills_on_rolls", None)       # the rolls are the plain hit's
        if k == "mine" and not d & 1 and r.get("ability_unmodelled"):
            # our hit on our own ally is damage to our Pokemon: bounded as a foe's row is (never less)
            ability_rows(r, {"ability_unmodelled": r["ability_unmodelled"]}, None, True)
            r.pop("kills_on_rolls", None)       # the raised numbers are no longer the rolls
        if seat(u, fs.format) == "partner":      # we cannot switch its Pokemon
            r.pop("if_you_switch", None)
        return {k2: v for k2, v in r.items() if k2 not in _SINGLES_ORDER}

    def label(b: int) -> str:
        whose = "your" if seat(b, fs.format) == "you" else "the partner's"
        return f"{whose} {_name(fs.battlers[b])}"

    warns: list[str] = []
    mine = {}
    for u in (b for b in you_battlers(fs.format) if b in alive):
        rows = []
        for i, m in enumerate(fs.battlers[u].moves):
            scr = screen_for(bits[u][i], u, alive)
            targets = reachable(bits[u][i], u, alive) if scr == "picker" else hits(bits[u][i], u, alive)
            r = {"move": m["name"], "pp": m["pp"], "screen": scr, "needs_target": scr == "picker",
                 "spread": multi(u, i), "vs": {target_name(t, u): row(u, t, i, "mine") for t in sorted(targets)}}
            if game[u][i] is None:
                r["refused"] = ("which battlers it targets is unknown (Psychic Terrain and grounding, or a Terapagos "
                                "form, are not read): battle_turn refuses it")
            elif scr and scr not in screens:
                r["refused"] = f"not_discovered: the {scr} screen is not discovered for this ROM yet"
            if scr != "picker" and "ally" in r["vs"]:
                w = _ally_ko(r["vs"]["ally"], label(u), m["name"], label(u ^ 2), fs.battlers[u ^ 2])
                if w:
                    warns.append(w)
            rows.append(r)
        mine[POSITIONS[u]] = rows
        if not rows:
            warns.append(f"{label(u)}'s moves read none (unread): battle_turn refuses its order until they read (re-read on the next call)")

    theirs = {POSITIONS[f]: [{"move": m["name"], "pp": m["pp"],
                              "vs": {POSITIONS[o]: row(o, f, i, "theirs") for o in ours}}
                             for i, m in enumerate(fs.battlers[f].moves)] for f in foes}
    for f in foes:      # a foe that can pick no move: the pair preview's Struggle row, past its own moves
        vs = {POSITIONS[o]: {k: v for k, v in r.items() if k not in _SINGLES_ORDER}
              for o in ours for r in pair(o, f)["full"]["theirs"] if r.get("struggle")}
        if vs:
            theirs[POSITIONS[f]].append({"move": "Struggle", "pp": None, "struggle": True, "vs": vs})

    mf = mechanics_field(fs.field)
    srules, speed_unread = speed_rules(rules, fs.badges, mf)

    def by_speed(r: dict) -> list:
        return sorted(((b, effective_speed(fs.battlers[b], "foe" if b & 1 else "you", mf, r)) for b in alive),
                      key=lambda x: x[1], reverse=not mf.get("trick_room"))

    def places(sp: list) -> list:
        return [(b, sum(x == s for _, x in sp)) for b, s in sp]
    speeds = by_speed(srules)
    order = [{"pos": POSITIONS[b], "name": _name(fs.battlers[b]), "speed": round(s)} for b, s in speeds]
    for o, (b, s) in zip(order, speeds):
        if sum(x == s for _, x in speeds) > 1:   # as `speed: "tie"` in singles: the game picks at random
            o["tie"] = True
        pr = [f"{m['name']} {p:+d}" for m in fs.battlers[b].moves
              if (p := move_priority(fs.battlers[b], tables.move(m["id"]), rules, mf))]
        if pr:
            o["priority"] = pr

    foe_names = {POSITIONS[f]: _name(fs.battlers[f]) for f in foes}
    warns[:0] = dict.fromkeys(w for o in ours for f in foes for w in pair(o, f)["full"]["warnings"]
                              if seat(o, fs.format) != "partner" or SWITCH_OUT not in w)
    for o in ours:
        m = fs.battlers[o]
        vs = {p: [r["vs"][POSITIONS[o]] for r in rs] for p, rs in theirs.items()}
        for p, rs in vs.items():
            w = switch_warning(rs, label(o), m.hp, m.max_hp)
            if w:
                warns.append(f"{p}: {w}")
        w = _together(vs, foe_names, label(o), m.hp, m.max_hp)
        if w:
            warns.append(w)

    out = {"format": fs.format, "seats": fs.rows(), "mine": mine, "theirs": theirs, "order": order,
           "field": _field_summary(fs.field), "field_known": field_source(fs.field) != "none",
           "warnings": warns, "notes": list(NOTES), "facts": {POSITIONS[b]: facts(fs.battlers[b]) for b in alive}}
    if inotes := {POSITIONS[b]: n for b in alive
                  if (n := item_notes({**out["facts"][POSITIONS[b]], "ability": _ab(fs.battlers[b])}, tables))}:
        out["item_notes"] = inotes
    if any(o.get("tie") for o in order):
        out["notes"].append(TIE_NOTE)
    if any(BADGES_UNREAD in (p["full"].get("notes") or []) for p in cache.values()):
        out["notes"].append(BADGES_UNREAD)
    if speed_unread and places(speeds) != places(by_speed(
            {**srules, "speed_boost": None if srules["speed_boost"] else rules["badge_boost"]["mod"]})):
        out["notes"].append(SPEED_BOOST_UNREAD)
    mt = (getattr(getattr(tables, "profile", None), "mechanics", None) or {}).get("move_targets") or {}
    if mt.get("kind") not in MOVE_TARGET_KINDS:
        out["notes"].append("MOVE_TARGET bits are not checked on this ROM (`--only battle_facts`): screens and "
                            "targets assume expansion 1.9.3")
    if fs.format == "partner":
        p = fs.battlers[2]
        moves = []
        if 2 in alive:
            for i, m in enumerate(p.moves):
                vs = {POSITIONS[f]: row(2, f, i, "mine") for f in foes}
                if 0 in alive and 0 in hits(bits[2][i], 2, alive) and screen_for(bits[2][i], 2, alive) != "picker":
                    vs["left"] = row(2, 0, i, "mine")
                    w = _ally_ko(vs["left"], label(2), m["name"], label(0), fs.battlers[0])
                    if w:
                        warns.append(w)
                moves.append({"move": m["name"], "pp": m["pp"], "vs": vs})
        out["partner"] = {"pos": "right", "name": _name(p) if p else None, "not_ours": True, "moves": moves}
    if bench:
        for o in ours:
            if seat(o, fs.format) == "partner":
                continue
            if trap := seat_trap(fs, o, rules):
                for k, why in trap.items():
                    out.setdefault(k, {})[POSITIONS[o]] = why
                warns.append(switch_trap_line(label(o), trap, fs.battlers[o], tables, rules))
    if bench is not None:
        out["switch_ins"] = _switch_ins(fs, tables, calc, [(s, m) for s, m in bench if s not in partner_slots],
                                        rules, foes, foe_names)
    return out


def seat_trap(fs, b: int, rules: dict) -> dict:
    """mechanics.switch_trap for our battler `b` against every living foe; {} with no foe left."""
    foes = sorted(fs.alive() & {1, 3})
    if not foes:
        return {}
    st = fs.pair(b, foes[0])
    fld = {**trap_field(st, st.conditions), "neutralizing_gas": any(_ab(fs.battlers[x]) == "neutralizinggas" for x in fs.alive())}
    return switch_trap(fs.battlers[b], [fs.battlers[f] for f in foes], rules, fld)


def _switch_ins(fs, tables, calc, bench, rules, foes, foe_names) -> list[dict]:
    """Per benched Pokemon: each foe's known moves against it as it comes in (full damage, doubles screens), one-hit
    warnings per foe and the two foes together. A foe whose rows failed keeps its error under its key."""
    per_foe = {}
    for f in foes:
        st = fs.pair(f ^ 1, f)   # "you" (our side) is replaced per mon
        # which of ours leaves is open (beside a partner, the left one): a Damp that may leave is not counted on, but of
        # two one stays (the one without an Ability Shield, if any: a Mold Breaker foe passes it)
        damp = [b for b in (0, 2) if b in fs.alive() and _ab(fs.battlers[b]) == "damp"]
        stay = {2} if fs.format == "partner" else {0, 2} - set(damp)
        st.bystanders = [fs.battlers[b] for b in sorted(fs.alive() & (stay | {f ^ 2}))]
        if len(damp) == 2 and fs.format != "partner":
            st.bystanders.append(replace(min((fs.battlers[b] for b in damp), key=lambda m: _item(m) == "abilityshield"),
                                         nickname="whichever of yours stays"))
        per_foe[POSITIONS[f]] = switch_ins(st, tables, _Pinned(calc, "normal"), bench, rules, st.conditions)
    out = []
    for k, (slot, m) in enumerate(bench):
        rows = {p: r[k] for p, r in per_foe.items()}
        name = m.nickname or next((r["name"] for r in rows.values() if "name" in r), None) or str(slot)
        theirs = {p: ({"error": r["error"]} if "error" in r else
                      [{k2: v for k2, v in x.items() if k2 not in _SINGLES_ORDER} for x in r["theirs"]])
                  for p, r in rows.items()}
        # our side's hazards are the same against either foe: entry and the HP after it from any row that has them
        entry = next((r["entry"] for r in rows.values() if "entry" in r), None)
        hp = m.hp - (entry["damage"] if entry else 0)
        row = {"slot": slot, "name": name, "hp": f"{hp}/{m.max_hp}", "theirs": theirs}
        if f := next((r["facts"] for r in rows.values() if "facts" in r), None):
            row["facts"] = f
        if entry:
            row["entry"] = entry
        if hp <= 0:
            row["warning"] = next(r["warning"] for r in rows.values() if "entry" in r)
            out.append(row)
            continue
        parts = []
        for p, r in rows.items():
            if "error" in r:
                parts.append(f"{p}: damage against {name} could not be computed ({r['error']}): "
                             "not known to be safe")
            elif r.get("warning"):
                parts.append(f"{p}: {r['warning']}")
        both = _together(theirs, foe_names, name, hp, m.max_hp)
        if both:
            parts.append(both)
        if parts:
            row["warning"] = "; ".join(parts)
        out.append(row)
    return out
