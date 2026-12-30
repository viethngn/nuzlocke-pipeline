"""The numbers against a boss before the battle: each boss foe's best hit against each party member and back."""

from __future__ import annotations

from dataclasses import replace

from pipeline.battle.conditions import SIDES, conditions_from_state
from pipeline.battle.mechanics import SPEED_BOOST_UNREAD
from pipeline.battle.preview import CRIT_KO, ONE_HIT, _id, _incoming, battle_preview, calc_stats, upper_pct
from pipeline.battle.state import BOOST_KEYS, BattleMon, BattleState, _field
from pipeline.rom.tables import CATEGORIES, type_list, type_name

_FASTER = {"you first": "you", "tie": "tie", "foe first": "foe"}
_WORST_FIRST = ("you", "tie", "foe")       # faster: the worst for us is the last
# an unknown foe nature: one run raising each stat that makes a number worse for us (its Attack, Sp. Atk and Speed
# raise its hits and order, its Defense and Sp. Def lower ours); each lowers Attack or Sp. Atk, whose loss another
# run covers
_WORST_NATURES = ("Adamant", "Modest", "Jolly", "Impish", "Careful")
# a foe row's keys kept in foe_best: the unmodelled-ability bound, a growing move's top and `bound` survive as the
# preview shows them
_FOE_KEYS = ("move", "maxPct", "critMaxPct", "ko", "kills_on_rolls", "why", "could_be_up_to", "crit_could_be_up_to",
             "grows_to", "power_assumed", "fallback", "ability_unmodelled", "item_unmodelled",
             "survives_at_1", "may_survive_at_1", "fails", "may_fail", "delayed")
_SURVIVES = {"survives_at_1", "may_survive_at_1"}
# shortcut: the standard abilities that set weather or terrain on entry, by name (the repo has no such map); a hack's
# own entry ability is missed: add it here or to the profile when one shows up. Snow Warning sets hail or snow by
# the game's config: both are run
_ENTRY_FIELD = {"drought": "sun", "drizzle": "rain", "sandstream": "sand", "snowwarning": "hail/snow",
                "orichalcumpulse": "sun", "desolateland": "harsh_sun", "primordialsea": "heavy_rain",
                "deltastream": "strong_winds", "electricsurge": "electric terrain", "hadronengine": "electric terrain",
                "grassysurge": "grassy terrain", "mistysurge": "misty terrain", "psychicsurge": "psychic terrain"}


def _species_ids(tables) -> dict[str, list[int]]:
    _, _, count = tables._t("species")
    ids: dict[str, list[int]] = {}
    for i in range(1, count):
        ids.setdefault(tables.species(i).name.lower(), []).append(i)
    return ids


def _foe(t: dict, sid: int, ability: str, nature: str, tables, ev: int = 0) -> tuple[BattleMon, list[str]]:
    """(the boss foe at full HP: its IVs (31 when unread: the foe's safe side), EVs 0 or `ev` in HP, Speed, its higher
    attack and its higher defense, `nature`, the stages it starts the battle with; its move names the
    tables do not know)."""
    sp = tables.species(sid)
    ivs = t.get("ivs") or {k: 31 for k in ("hp", "atk", "def", "spe", "spa", "spd")}
    st = calc_stats(sp.base, t["level"], ivs, {}, nature)
    if ev:       # picked on the stats before these EVs; a tie goes to the special side, as the game does it
        up = ("hp", "spe", "atk" if st["atk"] > st["spa"] else "spa", "def" if st["def"] > st["spd"] else "spd")
        st = calc_stats(sp.base, t["level"], ivs, dict.fromkeys(up, ev), nature)
    moves, unread = [], []
    for name in t.get("moves") or []:
        mid = tables.move_id(name)
        if mid is None:
            unread.append(name)
            continue
        mv = tables.move(mid)
        moves.append({"id": mid, "name": mv.name, "pp": mv.pp, "type": type_name(tables, mv.type),
                      "category": CATEGORIES.get(mv.category, "Status"), "power": mv.power, "accuracy": mv.accuracy})
    mon = BattleMon(species_id=sid, name=sp.name, level=t["level"], hp=st["hp"], max_hp=st["hp"],
                    status={"name": None, "sleep_turns": 0, "toxic_counter": 0},
                    types=type_list(tables, dict.fromkeys(sp.types)),
                    ability=ability, stats={k: v for k, v in st.items() if k != "hp"},
                    boosts={**dict.fromkeys(BOOST_KEYS, 0), **(t.get("starting_boosts") or {})}, moves=moves,
                    item=t.get("item"), nature=nature, ivs=ivs)
    return mon, unread


def _vs(previews: list[dict], name: str, unread: list[str], moves_known: bool, abilities: list[str] | None = None) -> dict:
    """One member's numbers, the worst over the foe's possible abilities, natures and entry fields (one preview
    each): the foe's highest hit, our lowest, each row whole from the run worst for us (never a number from one run
    next to a text from another). ``abilities``: the foe's ability per preview; when the top hit comes from one
    ability's runs and every other ability's are lower, foe_best names it (`by_ability`)."""
    foe_rows = [r for p in previews for r in p["theirs"] if "blocked" not in r and not r.get("status")]
    known = [r for r in foe_rows if "maxPct" in r and "error" not in r]
    # unknown is never safe: a move with no numbers is named, never taken as 0
    unknown = list(dict.fromkeys([r["move"] for r in foe_rows if r not in known] + unread))
    hits = [r for r in known if not r.get("bound")]     # a bound (Counter, Bide) is not a hit: it would hide the real one
    # nor does a row that fails in its run hide one that lands, in this run or another; when all fail, `fails` says so
    hits = [r for r in hits if "fails" not in r] or hits
    foe_best: dict = {"move": None}
    if hits:
        # on a tie, a row no 1-HP survival holds (Mold Breaker past our Sturdy) is the worse for us
        # a growing move (Rollout) ranks by its top step, its first hit kept next to it
        top = max(hits, key=lambda r: (max(upper_pct(r, "maxPct"), r.get("grows_to", 0)), upper_pct(r, "critMaxPct"),
                                       not r.keys() & _SURVIVES))
        foe_best = {k: top[k] for k in _FOE_KEYS if k in top}
        same = [r for r in hits if r["move"] == top["move"]]
        foe_best["goes_first"] = max(r["goes_first"] for r in same)
        if grown := [r["grows_to"] for r in same if "grows_to" in r]:
            foe_best["grows_to"] = max(grown)
        if abilities and len(set(abilities)) > 1:
            hit_ids, by = {id(r) for r in hits}, {}
            for p, a in zip(previews, abilities):
                for r in p["theirs"]:
                    if id(r) in hit_ids:
                        by[a] = max(by.get(a, -1), max(upper_pct(r, "maxPct"), r.get("grows_to", 0)))
            a = next(a for p, a in zip(previews, abilities) if any(r is top for r in p["theirs"]))
            if all(v < by[a] for b, v in by.items() if b != a):
                foe_best["by_ability"] = a
    bounds: dict[str, dict] = {}
    for r in known:
        if r.get("bound") and r["maxPct"] > bounds.get(r["move"], {"maxPct": -1})["maxPct"]:
            bounds[r["move"]] = {"move": r["move"], "up_to": r["maxPct"], "why": r.get("why")}
    if bounds:
        foe_best["bounds"] = list(bounds.values())
    if unknown or not moves_known:
        foe_best["unknown"] = unknown or "the foe's moves are not known"
    rows: dict[str, list[dict]] = {}      # our move -> its rows over the runs
    failing = {r["move"] for p in previews for r in p["mine"] if "fails" in r}     # in one run is the worst for us
    for p in previews:
        for r in p["mine"]:
            if "maxPct" in r and "error" not in r and not r.get("bound") \
                    and r["move"] not in failing and not r.keys() & {"blocked", "status"}:
                rows.setdefault(r["move"], []).append(r)
    mine = {m: min(rs, key=_ours_key) for m, rs in rows.items()}     # the run worst for us
    my_best = {"move": None}
    if mine:
        r = max(mine.values(), key=lambda r: r["maxPct"])
        my_best = {"move": r["move"], "maxPct": r["maxPct"], "ko": r.get("ko")}
        if not r.keys() & _SURVIVES and (held := next((x for x in rows[r["move"]] if x.keys() & _SURVIVES), None)):
            # another run's 1-HP survival (Sturdy) holds against this hit too: never a sure KO next to it
            why = held.get("survives_at_1") or held["may_survive_at_1"]
            my_best["may_survive_at_1"] = why
            if my_best["ko"]:
                my_best["ko"] += f", unless {why} leaves it at 1 HP"
    faster = max((_FASTER[p["speed"]] for p in previews), key=_WORST_FIRST.index)
    out = {"name": name, "foe_best": foe_best, "my_best": my_best, "faster": faster}
    if all("speed_uncertain" in p for p in previews if _FASTER[p["speed"]] == faster):
        out["faster_uncertain"] = SPEED_BOOST_UNREAD
    if warns := _warnings(previews):
        out["warnings"] = warns
    return out


def _runs(me: BattleMon, foe: BattleMon) -> list[tuple[BattleMon, dict]]:
    """(our member, field) per run against `foe`: Intimidate's -1; no field, and the foe's entry weather/terrain."""
    if _id(foe.ability) == "intimidate":
        me = replace(me, boosts={**me.boosts, "atk": -1})
    out = [(me, _field())]
    for v in (_ENTRY_FIELD.get(_id(foe.ability)) or "").split("/"):
        if v:
            kind = "terrain" if v.endswith(" terrain") else "weather"
            out.append((me, {**_field(), kind: v.removesuffix(" terrain"), "known": True}))
    return out


def _ours_key(r: dict) -> tuple:
    """Our row's order, the lowest the worst for us: a lower top, then one a 1-HP survival holds."""
    return r["maxPct"], not r.keys() & _SURVIVES


def _warnings(previews: list[dict]) -> list[str]:
    """Every run's preview warnings, once each, and per foe setup move its best hit after one use (the highest over
    the runs)."""
    # a plain one-hit KO is foe_best's own numbers
    out = list(dict.fromkeys(w for p in previews for w in p.get("warnings") or [] if ONE_HIT not in w and not w.startswith(CRIT_KO)))
    after: dict[str, dict] = {}
    for p in previews:
        for r in p["theirs"]:
            if (b := (r.get("if_used") or {}).get("best")) and \
                    upper_pct(b, "maxPct") > upper_pct(after.get(r["move"], {}), "maxPct", -1):
                after[r["move"]] = b
    # a KO with a critical hit says nothing more next to the same KO without one
    out = [w for w in out if not (w.endswith(" with a critical hit") and w.removesuffix(" with a critical hit") in out)]
    for m, b in after.items():
        num = f"{b['move']} up to {upper_pct(b, 'maxPct')}%"
        i = next((i for i, w in enumerate(out) if w.startswith(f"after {m} ")), None)   # the preview's line for it
        if i is None:
            out.append(f"after {m}: {num}")
        else:
            out[i] += f" ({num.removeprefix(b['move'] + ' ') if f' {b["move"]} ' in out[i] else num})"
    return out


def _fresh(st: BattleState) -> BattleState:
    """`st` at a battle's start: no one has moved yet, so a chain (Rollout) starts at its first hit."""
    st.conditions = conditions_from_state(st)
    st.conditions.streak, st.conditions.streak_why = {s: ("", 0) for s in SIDES}, {s: None for s in SIDES}
    return st


def boss_matchup(boss: dict, party: list, tables, calc, rules: dict,
                 trainer_ev: tuple[int, str] | None = None, badges: list | None = None) -> list[dict]:
    """Per boss foe {foe, level, item, ability or ability_one_of, vs}: for each party member in `party`, the foe's
    best hit on it and its best hit on the foe, and who is faster. The caller passes only the living members (dead
    by the rules: the run ledger); eggs are skipped. `boss` is boss_info's dict. Each foe is built from the ROM
    tables (base stats, its IVs, its level, moves and item; EVs 0, or `trainer_ev`: Rules.trainer_ev's (EV, why), said in `evs`); our members are taken at their current HP and
    status (heal first for full-HP numbers). battle_preview runs on a fresh state: no conditions, turn 1, as a
    single battle (in a double battle spread moves do less: the numbers do not show it), with no weather or terrain
    except one the foe's ability sets on entry (_ENTRY_FIELD: then both with and without it). A foe's Intimidate
    puts our member at Attack -1 (an ability of ours that blocks it is not modelled: ours is never raised). A foe
    without a set ability runs once per possible ability, and without a known nature once per _WORST_NATURES; every
    number is the worst for us over them. `badges`: the badge numbers owned, for the Gen 3 badge boosts (None: unread).
    A foe's own `starting_boosts` count (said on its row). Numbers only: it ranks no one."""
    names = None
    mons = [(m.nickname or tables.species(m.species).name, _incoming(m, tables), m) for m in party
            if not m.is_egg]
    out = []
    for t in boss.get("team") or []:
        row = {"foe": t["species"], "level": t["level"], "item": t.get("item"),
               **({"ability": t["ability"]} if "ability" in t else
                  {k: t[k] for k in ("ability_one_of", "may_include_hidden") if k in t}),
               "nature": t.get("nature") or "unknown: worst case shown",
               **({"starting_boosts": t["starting_boosts"]} if t.get("starting_boosts") else {}),
               **({"evs": f"{trainer_ev[0]} in HP, Speed, its higher attack and higher defense ({trainer_ev[1]})"}
                  if trainer_ev else {})}
        out.append(row)
        sid = t.get("species_id")
        if sid is None:
            names = names if names is not None else _species_ids(tables)
            ids = names.get(t["species"].lower(), [])
            if len(ids) != 1:      # forms share a name: the wrong one would show the wrong types and stats
                row["error"] = f"species {t['species']!r} is {'ambiguous (several forms)' if ids else 'not found'}"
                continue
            sid = ids[0]
        abilities = [t["ability"]] if "ability" in t else (t.get("ability_one_of") or [""])
        natures = [t["nature"]] if t.get("nature") else _WORST_NATURES
        foes = [_foe(t, sid, a, n, tables, trainer_ev[0] if trainer_ev else 0) for a in abilities for n in natures]
        if entry := [f"{v} may be up (foe's {a})" for a in abilities if (v := _ENTRY_FIELD.get(_id(a)))]:
            row["field"] = "; ".join(entry)
        over = ([f"abilities {', '.join(abilities)}"] if len(abilities) > 1 else
                ["ability (unknown, not modelled)"] if abilities == [""] else []) + ([] if t.get("nature") else ["nature"])
        if over:     # why a number can be well above the in-battle one: a worst case over what is unknown before it
            row["worst_case_over"] = "; ".join(over)
        row["vs"] = []
        for name, me, m in mons:
            runs = [(f, mr, fd) for f, _ in foes for mr, fd in _runs(me, f)]
            row["vs"].append(_vs([battle_preview(_fresh(BattleState(True, mr, f, fd, badges=badges)), tables, calc, rules=rules,
                                                 player_evs=m.evs) for f, mr, fd in runs], name, foes[0][1], t.get("moves") is not None,
                                 [f.ability for f, _, _ in runs]))
    return out
