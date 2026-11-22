"""The numbers against a boss before the battle: each boss foe's best hit against each party member and back."""

from __future__ import annotations

from pipeline.battle.preview import _incoming, battle_preview, calc_stats, upper_pct
from pipeline.battle.state import BOOST_KEYS, BattleMon, BattleState
from pipeline.rom.tables import CATEGORIES, TYPE_NAMES

_FASTER = {"you first": "you", "tie": "tie", "foe first": "foe"}
_WORST_FIRST = ("you", "tie", "foe")       # faster: the worst for us is the last
# an unknown foe nature: one run raising each stat that makes a number worse for us (its Attack, Sp. Atk and Speed
# raise its hits and order, its Defense and Sp. Def lower ours); each lowers Attack or Sp. Atk, whose loss another
# run covers
_WORST_NATURES = ("Adamant", "Modest", "Jolly", "Impish", "Careful")
# a foe row's keys kept in foe_best: the unmodelled-ability bound and `bound` survive as the preview shows them
_FOE_KEYS = ("move", "maxPct", "critMaxPct", "ko", "bound", "could_be_up_to", "crit_could_be_up_to",
             "ability_unmodelled")


def _species_ids(tables) -> dict[str, list[int]]:
    _, _, count = tables._t("species")
    ids: dict[str, list[int]] = {}
    for i in range(1, count):
        ids.setdefault(tables.species(i).name.lower(), []).append(i)
    return ids


def _foe(t: dict, sid: int, ability: str, nature: str, tables) -> tuple[BattleMon, list[str]]:
    """(the boss foe at full HP: its IVs (31 when unread: the foe's safe side), EVs 0, `nature`, no stages;
    its move names the tables do not know)."""
    sp = tables.species(sid)
    ivs = t.get("ivs") or {k: 31 for k in ("hp", "atk", "def", "spe", "spa", "spd")}
    st = calc_stats(sp.base, t["level"], ivs, {}, nature)
    moves, unread = [], []
    for name in t.get("moves") or []:
        mid = tables.move_id(name)
        if mid is None:
            unread.append(name)
            continue
        mv = tables.move(mid)
        moves.append({"id": mid, "name": mv.name, "pp": mv.pp, "type": TYPE_NAMES.get(mv.type, "???"),
                      "category": CATEGORIES.get(mv.category, "Status"), "power": mv.power, "accuracy": mv.accuracy})
    mon = BattleMon(species_id=sid, name=sp.name, level=t["level"], hp=st["hp"], max_hp=st["hp"],
                    status={"name": None, "sleep_turns": 0, "toxic_counter": 0},
                    types=[TYPE_NAMES[x] for x in dict.fromkeys(sp.types) if x in TYPE_NAMES and x != 10],
                    ability=ability, stats={k: v for k, v in st.items() if k != "hp"},
                    boosts={k: 0 for k in BOOST_KEYS}, moves=moves, item=t.get("item"), nature=nature, ivs=ivs)
    return mon, unread


def _vs(previews: list[dict], name: str, unread: list[str], moves_known: bool) -> dict:
    """One member's numbers, the worst over the foe's possible abilities and natures (one preview each): the foe's
    highest hit, our lowest."""
    foe_rows = [r for p in previews for r in p["theirs"] if "blocked" not in r and not r.get("status")]
    known = [r for r in foe_rows if "maxPct" in r and "error" not in r]
    # unknown is never safe: a move with no numbers is named, never taken as 0
    unknown = list(dict.fromkeys([r["move"] for r in foe_rows if r not in known] + unread))
    foe_best: dict = {"move": None}
    if known:
        top = max(known, key=lambda r: (upper_pct(r, "maxPct"), upper_pct(r, "critMaxPct")))
        foe_best = {k: top[k] for k in _FOE_KEYS if k in top}
        foe_best["goes_first"] = max(r["goes_first"] for r in known if r["move"] == top["move"])
    if unknown or not moves_known:
        foe_best["unknown"] = unknown or "the foe's moves are not known"
    mine: dict[str, dict] = {}      # our move -> its lowest row over the foe's abilities
    for p in previews:
        for r in p["mine"]:
            if "maxPct" in r and "error" not in r and not r.keys() & {"blocked", "fails", "status"} \
                    and (r["move"] not in mine or r["maxPct"] < mine[r["move"]]["maxPct"]):
                mine[r["move"]] = r
    my_best = {"move": None}
    if mine:
        r = max(mine.values(), key=lambda r: r["maxPct"])
        my_best = {"move": r["move"], "maxPct": r["maxPct"], "ko": r.get("ko")}
    faster = max((_FASTER[p["speed"]] for p in previews), key=_WORST_FIRST.index)
    return {"name": name, "foe_best": foe_best, "my_best": my_best, "faster": faster}


def boss_matchup(boss: dict, party: list, tables, calc, rules: dict) -> list[dict]:
    """Per boss foe {foe, level, item, ability or ability_one_of, vs}: for each party member in `party`, the foe's
    best hit on it and its best hit on the foe, and who is faster. The caller passes only the living members (dead
    by the rules: the run ledger); eggs are skipped. `boss` is boss_info's dict. Each foe is built from the ROM
    tables (base stats, its IVs, EVs 0, its level, moves and item) and battle_preview runs on a fresh state: no
    weather, no conditions, turn 1, as a single battle (in a double battle spread moves do less: the numbers do not
    show it). A foe without a set ability runs once per possible ability, and without a known nature once per
    _WORST_NATURES; every number is the worst for us over them. Numbers only: it ranks no one."""
    names = None
    mons = [(m.nickname or tables.species(m.species).name, _incoming(m, tables), m) for m in party
            if not m.is_egg]
    out = []
    for t in boss.get("team") or []:
        row = {"foe": t["species"], "level": t["level"], "item": t.get("item"),
               **({"ability": t["ability"]} if "ability" in t else
                  {k: t[k] for k in ("ability_one_of", "may_include_hidden") if k in t}),
               "nature": t.get("nature") or "unknown: worst case shown"}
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
        foes = [_foe(t, sid, a, n, tables) for a in abilities for n in natures]
        row["vs"] = [_vs([battle_preview(BattleState(True, me, f), tables, calc, rules=rules, player_evs=m.evs)
                          for f, _ in foes], name, foes[0][1], t.get("moves") is not None)
                     for name, me, m in mons]
    return out
