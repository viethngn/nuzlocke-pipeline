"""Extract step `triggers`: what each step trigger (coord event) does -> extracted/triggers.json.

{"g.n": [{at, elevation, var, value, script, kind, kinds, item, sets: {flags, vars}, branches: [...]}]}

The game runs a coord event's script when the player steps on (x, y) at its elevation (0: any) while var == value
(var 0: every step, run at once; script 0: a weather change named by var). Each path through the script is a branch
{when, classes, moves_player, disables, sets, clears, setmetatile, specials, natives, message, unknown}:
`when` = the checks the path passes ({"item": i, "held": b}, {"flag": f, "set": b}, {"var": v, "op": o, "value": n},
{"check": <command>, "taken": b} for a branch on anything else); a value the script itself `setvar`s is followed, not
listed. Classes of a branch:
  push_back       moves the player (applymovement of object 0xFF) and does not write its own var off `value`;
  map_change      runs setmetatile;
  unknown_effect  runs a special or a native (its number is kept: what it does is not known here);
  scene           writes its own var off `value` (it will not fire again) or sets a flag, with no push-back;
  ambient         none of the above (weather, sound, a message);
  unknown         the walk could not follow it (unknown opcode, a relative or native jump, too many paths).
`kind` = the trigger's first class in KIND_ORDER; `kinds` = all; `item` = the item every push-back branch runs without
("pushed back unless the bag holds it"), else null.
"""
from __future__ import annotations

from collections import Counter

from pipeline.rom.extract.flags import COND_TRUE, VAR_RESULT, _cmp
from pipeline.rom.extract.output import write_json
from pipeline.rom.extract.script import decode_at, load_cmds, script_ptrs
from pipeline.rom.tables import _addr

PLAYER = 0xFF                    # OBJ_EVENT_ID_PLAYER
SPECIAL_VARS = 0x8000            # gSpecialVar_*: specials and natives write them
KIND_ORDER = ("push_back", "map_change", "unknown_effect", "unknown", "scene", "ambient")
OP = {0: "<", 1: "==", 2: ">", 3: "<=", 4: ">=", 5: "!="}
NOT = {0: 4, 1: 5, 2: 3, 3: 2, 4: 0, 5: 1}
NOT_FOLLOWED = {"vgoto", "vcall", "vgoto_if", "vcall_if", "gotonative"}
VAR_WRITES = {"setvar", "addvar", "subvar", "copyvar", "setorcopyvar", "specialvar"}
PATH_LIMIT = 1024                # paths per script before the rest is written as unknown
STEP_LIMIT = 4000                # commands per path (a loop the const tracking can not end)


def _branch(prev, prev2, cond: int, consts: dict, known: dict):
    """[(taken?, condition or None)] for the feasible sides of a goto_if / call_if after `prev` (and `prev2`)."""
    true = COND_TRUE.get(cond, set())
    if prev is not None and prev.name == "checkflag":
        key, res = ("flag", prev.args[0], "set"), {0: 0, 1: 1}
    elif (prev is not None and prev2 is not None and prev.name == "compare_var_to_value" and prev.args[0] == VAR_RESULT
          and prev2.name == "checkitem"):
        key, res = ("item", prev2.args[0], "held"), {v: _cmp(v, prev.args[1]) for v in (0, 1)}
    elif prev is not None and prev.name == "compare_var_to_value":
        v, x = prev.args
        if v in consts:
            return [(_cmp(consts[v], x) in true, None)]
        return [(True, {"var": v, "op": OP[cond], "value": x}), (False, {"var": v, "op": OP[NOT[cond]], "value": x})]
    else:
        name = prev.name if prev is not None else None
        return [(True, {"check": name, "taken": True}), (False, {"check": name, "taken": False})]
    taken = {v for v in (0, 1) if res[v] in true}
    k = known.get(key[:2])
    if k is not None:
        return [(int(k) in taken, None)]
    return [(side, {key[0]: key[1], key[2]: vals == {1}} if len(vals) == 1 else None)
            for side, vals in ((True, taken), (False, {0, 1} - taken)) if vals]


def script_paths(rom, entry: int, cmds: dict, std: int | None):
    """(paths, overflow): each path is (conditions, commands on it, why it stopped early or None)."""
    def std_entry(i):
        try:
            return rom.u32(std + 4 * i) if std is not None else None
        except Exception:
            return None

    paths: list = []
    todo = [(entry, (), (), {}, {}, [], frozenset())]
    while todo:
        if len(paths) >= PATH_LIMIT:
            return paths, True
        pc, stack, when, consts, known, trail, seen = todo.pop()
        why = None
        while True:
            if (pc, stack) in seen or len(trail) > STEP_LIMIT:
                why = "loop"
                break
            seen = seen | {(pc, stack)}
            c = decode_at(rom, pc, cmds) if pc is not None and rom.contains(pc) else None
            if c is None:
                why = (f"unknown opcode 0x{rom.u8(pc):02X} at 0x{pc:08X}" if pc is not None and rom.contains(pc)
                       else f"a jump off the ROM (0x{pc or 0:08X})")
                break
            trail = trail + [c]
            n, nxt = c.name, c.addr + c.length
            if n in NOT_FOLLOWED:
                why = f"{n} not followed"
                break
            if n in ("end", "endram") or (n in ("return", "returnram") and not stack):
                break
            if n in ("return", "returnram"):
                pc, stack = stack[-1], stack[:-1]
                continue
            # what the path knows: values it set itself
            if n == "setvar":
                consts = {**consts, c.args[0]: c.args[1]}
            elif n in VAR_WRITES:
                consts = {k: v for k, v in consts.items() if k != c.args[0]}
            elif n in ("special", "specialvar", "callnative"):
                consts = {k: v for k, v in consts.items() if k < SPECIAL_VARS}
            elif n not in ("compare_var_to_value", "goto_if", "call_if") and VAR_RESULT in consts:
                consts = {k: v for k, v in consts.items() if k != VAR_RESULT}
            if n in ("setflag", "clearflag"):
                known = {**known, ("flag", c.args[0]): n == "setflag"}
            elif n in ("additem", "removeitem"):
                known = {k: v for k, v in known.items() if k[0] != "item"}
            if n == "goto":
                pc = c.args[0]
            elif n == "call":
                pc, stack = c.args[0], stack + (nxt,)
            elif n == "gotostd":
                pc = std_entry(c.args[0])
            elif n == "callstd":
                pc, stack = std_entry(c.args[0]), stack + (nxt,)
            elif n in ("goto_if", "call_if", "gotostd_if", "callstd_if"):
                p, p2 = (trail[-2] if len(trail) > 1 else None), (trail[-3] if len(trail) > 2 else None)
                target = c.args[-1] if n in ("goto_if", "call_if") else std_entry(c.args[1])
                sides = _branch(p, p2, c.args[0], consts, known)
                for taken, cond in sides[1:]:
                    todo.append(_side(taken, cond, n, target, nxt, stack, when, consts, known, trail, seen))
                pc, stack, when, consts, known = _side(*sides[0], n, target, nxt, stack, when, consts, known, trail,
                                                       seen)[:5]
            elif n == "trainerbattle":
                ptrs = script_ptrs(c)
                if not ptrs:
                    break
                pc = ptrs[0]
            else:
                pc = nxt
        # values the script made itself (an answer, a special's result) are no game state: not listed
        paths.append(([w for w in when if w.get("var", 0) < SPECIAL_VARS], trail, why))
    return paths, False


def _side(taken, cond, n, target, nxt, stack, when, consts, known, trail, seen):
    """The state after one side of a branch; the path then knows the condition it passed."""
    if cond:
        when = when + (cond,)
        if "var" in cond:
            if cond["op"] == "==":
                consts = {**consts, cond["var"]: cond["value"]}
        elif "flag" in cond:
            known = {**known, ("flag", cond["flag"]): cond["set"]}
        elif "item" in cond:
            known = {**known, ("item", cond["item"]): cond["held"]}
    if not taken:
        return nxt, stack, when, consts, known, trail, seen
    if n.startswith("call"):
        return target, stack + (nxt,), when, consts, known, trail, seen
    return target, stack, when, consts, known, trail, seen


def branch_facts(trail, var: int, value: int, why) -> dict:
    """The facts and classes of one path of a trigger whose var is `var` and fire value `value`."""
    own = None
    f = {"moves_player": False, "disables": False, "sets": {"flags": [], "vars": []}, "clears": {"flags": []},
         "setmetatile": 0, "specials": [], "natives": [], "message": False, "unknown": why if why != "loop" else None}
    for c in trail:
        n = c.name
        if n in ("applymovement", "applymovement_map") and c.args[0] == PLAYER:
            f["moves_player"] = True
        elif n in VAR_WRITES - {"specialvar"} and var and c.args[0] == var:
            own = c.args[1] if n == "setvar" else "changed"
        if n == "setvar" and c.args[0] < SPECIAL_VARS:
            f["sets"]["vars"].append([c.args[0], c.args[1]])
        elif n == "setflag":
            f["sets"]["flags"].append(c.args[0])
        elif n == "clearflag":
            f["clears"]["flags"].append(c.args[0])
        elif n == "setmetatile":
            f["setmetatile"] += 1
        elif n in ("special", "specialvar"):
            f["specials"].append(c.args[-1])
        elif n in ("callnative", "gotonative"):
            f["natives"].append(f"0x{c.args[0]:08X}")
        elif n == "message":
            f["message"] = True
    f["disables"] = own is not None and own != value
    cls = []
    if f["moves_player"] and not f["disables"]:
        cls.append("push_back")
    if f["setmetatile"]:
        cls.append("map_change")
    if f["specials"] or f["natives"]:
        cls.append("unknown_effect")
    if f["unknown"]:
        cls.append("unknown")
    if (f["disables"] or f["sets"]["flags"]) and "push_back" not in cls:
        cls.append("scene")
    f["classes"] = cls or ["ambient"]
    return f


def coord_triggers(rom, profile, maps) -> tuple[dict, Counter]:
    """(the triggers.json data, Counter of the reasons walks stopped: unknown opcodes and jumps not followed)."""
    from pipeline.world.graph import event_scripts   # graph imports this package

    cmds = load_cmds()
    std = _addr(profile.rom_tables["std_scripts"]["addr"]) if "std_scripts" in profile.rom_tables else None
    out: dict[str, list] = {}
    bad: Counter = Counter()
    for e in event_scripts(rom, profile, maps):
        if e["source"] != "coord":
            continue
        sc, var, value = e["script"], e["var"], e["value"]
        if sc == 0:         # no script: a weather coord event (var = the weather)
            branches = [{"when": [], **branch_facts([], 0, 0, None), "weather": var}]
        else:
            paths, overflow = script_paths(rom, sc, cmds, std) if rom.contains(sc) else ([([], [], "script off the ROM")],
                                                                                         False)
            if overflow:
                paths.append(([], [], f"more than {PATH_LIMIT} paths"))
            branches, keys = [], set()
            for when, trail, why in paths:
                b = {"when": when, **branch_facts(trail, var, value, why)}
                if b["unknown"]:
                    bad[b["unknown"].split(" at ")[0].split(" (")[0]] += 1
                k = repr(b)
                if k not in keys:
                    keys.add(k)
                    branches.append(b)
        kinds = {k for b in branches for k in b["classes"]}
        pushes = [b for b in branches if "push_back" in b["classes"]]
        items = [{w["item"] for w in b["when"] if "item" in w and not w["held"]} for b in pushes]
        common = set.intersection(*items) if items else set()
        out.setdefault(e["map"], []).append({
            "at": e["at"], "elevation": e["elevation"], "var": var, "value": value, "script": f"0x{sc:08X}",
            "kind": next(k for k in KIND_ORDER if k in kinds), "kinds": [k for k in KIND_ORDER if k in kinds],
            "item": min(common) if common else None,
            "sets": {"flags": sorted({f for b in branches for f in b["sets"]["flags"]}),
                     "vars": sorted({tuple(v) for b in branches for v in b["sets"]["vars"]})},
            "branches": branches})
    for recs in out.values():
        for r in recs:
            r["sets"]["vars"] = [list(v) for v in r["sets"]["vars"]]
    return out, bad


def trigger_gates(data: dict) -> dict[str, list]:
    """{map: [[x, y, elevation, item]]}: the push-back triggers that turn the player back unless he carries an item (the
    only triggers the world graph gates)."""
    return {mk: [[*r["at"], r["elevation"], r["item"]] for r in recs if r["item"] is not None]
            for mk, recs in data.items() if any(r["item"] is not None for r in recs)}


def step_triggers(ctx) -> None:
    data, bad = coord_triggers(ctx.rom, ctx.profile, ctx.data["maps"])
    write_json(ctx.rom_id, "triggers", data)
    kinds = Counter(r["kind"] for recs in data.values() for r in recs)
    ctx.report.table("triggers", {
        "coord events": sum(kinds.values()), **{f"kind {k}": kinds[k] for k in KIND_ORDER},
        "item-gated push-backs": sum(len(v) for v in trigger_gates(data).values()),
        "evidence": ["coord events read x@0 y@2 elevation@4 var@6 value@8 script@12; each path of the script walked "
                     "(std scripts and calls followed, values the script setvars itself followed); push_back = "
                     "applymovement of object 0xFF on a path that leaves the trigger's var at its value; specials "
                     "and natives are kept by number, their effect is not guessed"]})
    for why, n in sorted(bad.items()):
        ctx.report.undecoded("step trigger", 0, f"{why}: {n} trigger path(s) not followed to the end (class unknown)")
