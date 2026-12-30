"""What the tracked conditions change (D-063/D-065): legal moves, immunities, end-of-turn HP, warnings,
switch-in hazard damage. Pure functions over a `Conditions` and BattleMon-like objects (no RAM, no calc).

The overlay trick: `overlay(mon, cond, side)` returns a copy of the mon whose `volatile` dict also carries
every tracked volatile as True (magnet_rise, telekinesis, smack_down, ingrain, foresight, ...), so
`mechanics` only has to read `mon.volatile[...]`. Field-wide conditions go into the field dict
(`field_overlay`): gravity, magic_room, wonder_room, ion_deluge, water_sport, mud_sport, fairy_lock.
"""

from __future__ import annotations

import copy

from pipeline.battle.conditions import SIDES, Conditions
from pipeline.battle.mechanics import MINIMIZE_MOVES, _ab, _grounded, _held, _item, _n, norm_move  # noqa: F401

# Moves Gravity forbids (Gen 9), normalised names.
GRAVITY_BANNED = {"bounce", "fly", "highjumpkick", "jumpkick", "magnetrise", "skydrop", "splash",
                  "telekinesis", "flyingpress", "floatyfall", "supercellslam"}
CHOICE_ITEMS = {"choiceband", "choicespecs", "choicescarf"}
FIELD_FLAGS = ("gravity", "magic_room", "wonder_room", "ion_deluge", "water_sport", "mud_sport", "fairy_lock")
# A tracked name -> the plain word shown in a warning.
PRETTY = {"leech_seed": "Leech Seed", "heal_block": "Heal Block", "magnet_rise": "Magnet Rise"}


def pretty(name: str) -> str:
    return PRETTY.get(name) or name.replace("_", " ").title()


# -- overlays ------------------------------------------------------------------------------------

def merged_volatile(mon, cond: Conditions | None, side: str) -> dict:
    vol = dict(mon.volatile or {})
    if cond is not None:
        for n, e in cond.vol[side].items():
            vol.setdefault(n, e.state or True)
        if "defense_curl" not in vol and "defense_curl" in cond.vol[side]:
            vol["defense_curl"] = True
    return vol


def overlay(mon, cond: Conditions | None, side: str):
    """Copy of the mon with the tracked volatiles merged into `.volatile` (RAM values win)."""
    if cond is None:
        return mon
    out = copy.copy(mon)
    out.volatile = merged_volatile(mon, cond, side)
    return out


def field_overlay(f: dict | None, cond: Conditions | None) -> dict:
    d = dict(f or {})
    d["side"] = {s: dict(((f or {}).get("side") or {}).get(s) or {}) for s in SIDES}
    if cond is not None:
        for n in FIELD_FLAGS:
            if n in cond.field:
                d[n] = True
        for s in SIDES:
            for n in ("sea_of_fire", "swamp", "rainbow", "lucky_chant"):
                if n in cond.side[s]:
                    d["side"][s].setdefault(n, True)
    return d


# -- legal moves ---------------------------------------------------------------------------------

def choice_lock(mon, cond: Conditions | None, side: str) -> str | None:
    """The move a Choice item (or Gorilla Tactics) has locked the mon into: the first move used
    since it switched in. None when it has no such item or has not moved yet."""
    if cond is None or not (_item(mon) in CHOICE_ITEMS or _ab(mon) == "gorillatactics"):
        return None
    first = cond.first_move.get(side)
    if first and any(_n(m["name"]) == _n(first) for m in mon.moves):
        return first
    return None


def move_block(side: str, mon, move, cond: Conditions | None, opp_mon=None, field: dict | None = None) -> str | None:
    """Why `mon` cannot use `move` right now (None = it can). `move` is a Move or a BattleMon move dict."""
    if cond is None:
        return None
    mv = norm_move(move)
    name = _n(mv["name"])
    if name == "struggle":          # the game's own pick when every move is ruled out
        return None
    opp = "foe" if side == "you" else "you"
    lock = choice_lock(mon, cond, side)
    if lock and _n(lock) != name:
        return f"Choice lock: only {lock}"
    enc = cond.get(side, "encore")
    # the game ends an Encore whose move has no PP left at the end of that turn, with no page of its own
    if enc and enc.move and _n(enc.move) != name and not any(
            _n(m["name"]) == _n(enc.move) and m.get("pp") == 0 for m in getattr(mon, "moves", None) or []):
        return f"Encore: must use {enc.move}"
    dis = cond.get(side, "disable")
    if dis and dis.move and _n(dis.move) == name:
        return "Disabled"
    last = cond.last_move.get(side)
    if cond.has(side, "torment") and last and _n(last) == name and name != "struggle":
        return f"Torment: can't use {mv['name']} twice in a row"
    if cond.has(side, "taunt") and mv["category"] == "status":
        return "Taunt: status moves blocked"
    if cond.has(opp, "imprison") and opp_mon is not None and any(_n(m["name"]) == name for m in opp_mon.moves):
        return "Imprison: the foe knows this move"
    if cond.has(side, "heal_block") and "healing" in mv["flags"]:
        return "Heal Block: healing moves blocked"
    if cond.has(side, "throat_chop") and "sound" in mv["flags"]:
        return "Throat Chop: sound moves blocked"
    if "gravity" in cond.field and name in GRAVITY_BANNED:
        return "Gravity: can't be used"
    return None


# volatiles that choose the side's action for it, first match wins: (tracked name, shown cause)
FORCING = (("recharging", "recharging"), ("semi_invulnerable", "two-turn move"), ("bide", "Bide"),
           ("thrashing", "rampage"), ("uproar", "Uproar"), ("encore", "Encore"))
RESTRICTING = ("disable", "taunt", "torment", "heal_block", "throat_chop")


def _left(e) -> int | str | None:
    """Turns left of a tracked entry: an int, "≈n" when approximate, None when unknown."""
    if e.turns is not None:
        return f"≈{e.turns}" if e.approx else e.turns
    return f"≈{e.lasts}" if e.lasts else None


def move_lock(mon, cond: Conditions | None, side: str = "you", opp_mon=None) -> dict | None:
    """What limits `side`'s move choice now; None when nothing does.
    Locked into one move: {"by": cause, "forced": move (None: unknown), "turns"?: left}; recharging:
    {"by": "recharging", "skips_turn": True}. Otherwise the moves it cannot pick:
    {"blocked": {move: why}, "turns"?: {volatile: left}}."""
    if cond is None:
        return None
    for name, by in FORCING:
        e = cond.get(side, name)
        if e is None:
            continue
        out = {"by": by, "skips_turn": True} if name == "recharging" else \
            {"by": by, "forced": e.move or cond.last_move.get(side) or ("Bide" if name == "bide" else None)}
        if (f := out.get("forced")) and mon is not None:     # the text tracker keeps names lower-cased
            out["forced"] = next((m["name"] for m in mon.moves if _n(m["name"]) == _n(f)), f)
        if (t := _left(e)) is not None:
            out["turns"] = t
        return out
    if mon is None:
        return None
    if ch := choice_lock(mon, cond, side):
        return {"by": "Choice lock", "forced": ch}
    blocked = {m["name"]: why for m in mon.moves if (why := move_block(side, mon, m, cond, opp_mon))}
    if not blocked:
        return None
    out = {"blocked": blocked}
    if turns := {n: t for n in RESTRICTING if (e := cond.get(side, n)) and (t := _left(e)) is not None}:
        out["turns"] = turns
    return out


# -- ground immunity and accuracy side effects ---------------------------------------------------

def ground_changes(mon, f: dict | None) -> tuple[bool, list[str]]:
    """(immune to Ground thanks to a tracked condition, reasons any Flying/Levitate immunity is gone)."""
    vol = mon.volatile or {}
    gone = [r for r, on in (("Smack Down", vol.get("smack_down")), ("Gravity", (f or {}).get("gravity")),
                            ("Ingrain", vol.get("ingrain")), ("Iron Ball", _held(mon, mon, f) == "ironball")) if on]
    return bool(vol.get("magnet_rise") or vol.get("telekinesis")) and not gone, gone


# -- end of turn ---------------------------------------------------------------------------------

def _frac(mon, d: int) -> int:
    return max(1, mon.max_hp // d)


def _types(mon) -> list:
    return list(mon.types or [])


def end_of_turn(side: str, mon, opp, cond: Conditions | None, f: dict | None, rules: dict | None = None) -> dict:
    """Predicted HP after the end-of-turn effects (Gen 9 order), before this turn's attacks.
    -> {"lines": [{"effect", "hp", "hp_after"}], "hp_after": int}. `mon`/`opp` carry merged volatiles."""
    f = f or {}
    cond = cond or Conditions()
    hp, lines = mon.hp, []
    vol, ab, item = mon.volatile or {}, _ab(mon), _item(mon)
    opp_side = "foe" if side == "you" else "you"
    magic = ab == "magicguard"
    blocked_heal = cond.has(side, "heal_block")
    types = _types(mon)
    weather = _n(f.get("weather") or "").replace("_", "")     # FieldTracker says harsh_sun / heavy_rain
    st = mon.status or {}
    sname = st.get("name")
    burn = (rules or {}).get("burn_divisor", 16)      # burn and frostbite: B_BURN_DAMAGE (mechanics.CONFIG_RULES)

    def hit(delta: int, why: str) -> None:
        nonlocal hp
        hp = max(0, min(mon.max_hp, hp + delta))
        lines.append({"effect": why, "hp": delta, "hp_after": hp})

    def damage(d: int, why: str) -> None:
        if not magic and hp > 0:
            hit(-_frac(mon, d), f"{why} (-1/{d})")

    def heal(d: int, why: str, mult: float = 1.0) -> None:
        if blocked_heal or hp <= 0 or hp >= mon.max_hp:
            return
        amt = int(_frac(mon, d) * mult)
        hit(amt, f"{why} (+1/{d})")

    # weather
    if weather == "sand" and not (set(types) & {"Rock", "Ground", "Steel"}) \
            and ab not in ("overcoat", "sandforce", "sandrush", "sandveil") and item != "safetygoggles":
        damage(16, "Sandstorm")
    elif weather == "hail" and "Ice" not in types and ab not in ("overcoat", "snowcloak", "icebody") \
            and item != "safetygoggles":
        damage(16, "Hail")
    if ab == "raindish" and weather in ("rain", "heavyrain"):
        heal(16, "Rain Dish")
    if ab == "dryskin" and weather in ("rain", "heavyrain"):
        heal(8, "Dry Skin")
    if ab in ("dryskin", "solarpower") and weather in ("sun", "harshsun"):
        damage(8, ab == "dryskin" and "Dry Skin" or "Solar Power")
    if ab == "icebody" and weather in ("hail", "snow"):
        heal(16, "Ice Body")
    # terrain, roots, ring, item
    terrain = _n(f.get("terrain") or "")
    if "grassy" in terrain and _grounded(mon, f):
        heal(16, "Grassy Terrain")
    if cond.has(side, "ingrain"):
        heal(16, "Ingrain", 1.3 if item == "bigroot" else 1.0)
    if cond.has(side, "aqua_ring"):
        heal(16, "Aqua Ring", 1.3 if item == "bigroot" else 1.0)
    if item == "leftovers":
        heal(16, "Leftovers")
    elif item == "blacksludge":
        if "Poison" in types:
            heal(16, "Black Sludge")
        else:
            damage(8, "Black Sludge")
    # leech seed: the seeded mon is drained, the opponent heals what was drained
    if cond.has(side, "leech_seed"):
        damage(8, "Leech Seed")
    if cond.has(opp_side, "leech_seed") and getattr(opp, "hp", 0) > 0 and _ab(opp) != "magicguard":
        drained = min(opp.hp, _frac(opp, 8))
        if _ab(opp) == "liquidooze":
            if not magic:
                hit(-drained, "Liquid Ooze on Leech Seed drain")
        elif not blocked_heal and hp < mon.max_hp and hp > 0:
            hit(int(drained * (1.3 if item == "bigroot" else 1.0)), "Leech Seed drain from the foe")
    # status
    if sname == "psn":
        if ab == "poisonheal":
            heal(8, "Poison Heal")
        else:
            damage(8, "Poison")
    elif sname == "tox":
        if ab == "poisonheal":
            heal(8, "Poison Heal")
        elif not magic and hp > 0:
            n = min(int(st.get("toxic_counter", 0)) + 1, 15)
            hit(-max(1, mon.max_hp * n // 16), f"Bad poison ({n}/16)")
    elif sname == "brn":
        damage(burn * 2 if ab == "heatproof" else burn, "Burn")
    elif sname == "frb":
        damage(burn, "Frostbite")
    if cond.has(side, "nightmare") and sname == "slp":
        damage(4, "Nightmare")
    if cond.has(side, "curse") or vol.get("cursed"):
        damage(4, "Curse")
    if cond.has(side, "bound"):
        damage(6 if _item(opp) == "bindingband" else 8, "Bound")
    if cond.has(side, "salt_cure"):
        damage(4 if set(types) & {"Water", "Steel"} else 8, "Salt Cure")
    if cond.side[side].get("sea_of_fire") and "Fire" not in types:
        damage(8, "Sea of Fire")
    return {"lines": lines, "hp_after": hp}


# -- warnings ------------------------------------------------------------------------------------

def warnings(cond: Conditions | None, labels: dict, eot: dict | None = None) -> list[str]:
    """Countdown and fainting warnings. `labels` = {"you": "your X", "foe": "the foe's Y"}."""
    out: list[str] = []
    if cond is None:
        return out
    for s in SIDES:
        who = labels.get(s, s)
        for name, e in cond.vol[s].items():
            if name == "perish":
                if e.count <= 1:
                    out.append(f"{who}: Perish count {e.count}, faints at the end of this turn")
            elif name == "encore":       # the game skips the move menu: FIGHT uses the locked move
                left = f", {_left(e)} turn(s) left" if e.turns is not None else ""
                out.append(f"{who}: Encore{left}: must use {e.move or 'its last move'}; FIGHT uses it with no move menu")
            elif name == "drowsy":
                if e.turns == 1:
                    out.append(f"{who}: drowsy, falls asleep at the end of this turn")
            elif e.turns == 1 and not e.approx and e.source == "text":
                out.append(f"{who}: {pretty(name)} ends after this turn")
        for name, e in cond.side[s].items():
            if e.turns == 1 and not e.approx and name not in ("spikes", "toxic_spikes", "future_sight"):
                out.append(f"{who}: {pretty(name)} ends after this turn")
        if eot and s in eot and eot[s]["lines"] and eot[s]["hp_after"] <= 0:
            out.append(f"{who}: faints to end-of-turn damage")
    for name, e in cond.field.items():
        if e.turns == 1 and not e.approx:
            out.append(f"{pretty(name.replace('_turns', ' (weather)'))} ends after this turn")
    return out


# -- switching in --------------------------------------------------------------------------------

def hazard_entry(mon, hazards: dict, chart: dict, *, terrain: str | None = None, gravity: bool = False,
                 magic_room: bool = False) -> dict:
    """What entering costs a Pokemon, from the hazards on its side. `mon` needs types, hp, max_hp, item,
    ability, status. `hazards` = {"stealth_rock": 1, "spikes": 2, ...}; `chart` = {Atk: {Def: mult}}.
    -> {"damage": int, "pct": float, "lines": [...], "status": None|"psn"|"tox", "speed": 0|-1, "absorbs": bool}"""
    out = {"damage": 0, "pct": 0.0, "lines": [], "status": None, "speed": 0, "absorbs": False}
    fld = {"gravity": gravity, "magic_room": magic_room}
    if not hazards or _held(mon, mon, fld) == "heavydutyboots":
        return out
    types = [t for t in mon.types if t]
    magic = _ab(mon) == "magicguard"
    grounded = _grounded(mon, fld)
    total = 0

    def mult(atk: str) -> float:
        m = 1.0
        for t in types:
            m *= chart.get(atk, {}).get(t, 1.0)
        return m

    for name, label, atk in (("stealth_rock", "Stealth Rock", "Rock"), ("steelsurge", "Steelsurge", "Steel")):
        if name in hazards and not magic:
            d = max(1, int(mon.max_hp * mult(atk) / 8))
            total += d
            out["lines"].append(f"{label}: -{d} ({mult(atk):g}x of 1/8)")
    if "spikes" in hazards and grounded and not magic:
        n = min(3, hazards["spikes"])
        d = max(1, mon.max_hp // {1: 8, 2: 6, 3: 4}[n])
        total += d
        out["lines"].append(f"Spikes x{n}: -{d}")
    if "toxic_spikes" in hazards and grounded:
        if "Poison" in types:
            out["absorbs"] = True
            out["lines"].append("Toxic Spikes: absorbed by the Poison type (removed)")
        elif "Steel" in types or (mon.status or {}).get("name") or _ab(mon) in ("immunity", "poisonheal"):
            out["lines"].append("Toxic Spikes: no effect")
        elif "misty" in _n(terrain or ""):
            out["lines"].append("Toxic Spikes: blocked by Misty Terrain")
        else:
            out["status"] = "tox" if hazards["toxic_spikes"] >= 2 else "psn"
            out["lines"].append(f"Toxic Spikes x{hazards['toxic_spikes']}: "
                                f"{'badly poisoned' if out['status'] == 'tox' else 'poisoned'}")
    if "sticky_web" in hazards and grounded:
        out["speed"] = -1
        out["lines"].append("Sticky Web: Speed -1")
    out["damage"] = min(total, mon.hp) if hasattr(mon, "hp") else total
    out["pct"] = round(100 * total / mon.max_hp, 1) if mon.max_hp else 0.0
    return out
