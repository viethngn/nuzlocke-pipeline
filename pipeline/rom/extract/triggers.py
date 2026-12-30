"""Extract step `triggers`: what each step trigger (coord event) does -> extracted/triggers.json.

{"g.n": [{at, elevation, var, value, script, kind, kinds, item, sets: {flags, vars}, branches: [...]}]}

The game runs a coord event's script when the player steps on (x, y) at its elevation (0: any) while var == value
(var 0: every step, run at once; script 0: a weather change named by var). Each path through the script is a branch
{when, classes, moves_player, disables, sets, clears, setmetatile, specials, natives, message, unknown}:
`when` = the checks the path passes ({"item": i, "held": b}, {"flag": f, "set": b}, {"var": v, "op": o, "value": n},
{"check": <command>, "taken": b} for a branch on anything else); a value the script itself `setvar`s is followed, not
listed, and a side that contradicts what the path already passed (var != n, then var == n) is dropped. A battle with no
script pointer goes on after the command. `warps` [[group, num, warp id, x, y]] and `moves_objects` [local id] are kept
per branch, and `trainers` [trainer id] / `wild` [species] when the path starts a trainer battle (`trainerbattle`) or a
scripted wild one (`setwildbattle`; `dowildbattle` alone: species null), `phone_call` when it rings a scripted call. A
path that ends right after a switch fell through (no case matched; a release or closemessage between) is kept with
`unsure`, but does not decide the trigger's kind or item when another branch exists. Classes of a branch:
  push_back       moves the player (applymovement of object 0xFF whose movement holds a step: a turn in place is not
                  one, STILL_ACTIONS) and does not write its own var off `value`;
  map_change      runs setmetatile;
  unknown_effect  runs a special or a native (its number is kept: what it does is not known here), warps the player,
                  or moves / places an object on a branch that leaves its own var at `value` (a puzzle, not a scene);
  scene           writes its own var off `value` (it will not fire again) or sets a flag, with no push-back;
  ambient         none of the above (weather, sound, a message);
  unknown         the walk could not follow it (unknown opcode, a relative or native jump, too many paths).
`kind` = the trigger's first class in KIND_ORDER; `kinds` = all; `item` = the item every push-back branch runs without
("pushed back unless the bag holds it"), else null; `battle` {trainers: [[trainer ids of one branch]], wild: [species]}
when any branch (an unsure one too) starts a battle, and then `armed_while` [{flag, set}]: the flag checks every map
script of the map that arms it (sets its var to its value) passes, when there are such checks.
"""
from __future__ import annotations

from collections import Counter

from pipeline.rom.extract.flags import COND_TRUE, VAR_RESULT, _cmp
from pipeline.rom.extract.output import write_json
from pipeline.rom.extract.script import decode_at, tb_trainers, cmds_for, script_ptrs, walk
from pipeline.rom.tables import _addr

WARP_CMDS = {"warp", "warpsilent", "warpdoor", "warpteleport", "warpspinenter", "warpmossdeepgym", "warpwhitefade"}

PLAYER = 0xFF                    # OBJ_EVENT_ID_PLAYER
SPECIAL_VARS = 0x8000            # gSpecialVar_*: specials and natives write them
KIND_ORDER = ("push_back", "map_change", "unknown_effect", "unknown", "scene", "ambient")
OP = {0: "<", 1: "==", 2: ">", 3: "<=", 4: ">=", 5: "!="}
NOT = {0: 4, 1: 5, 2: 3, 3: 2, 4: 0, 5: 1}
NO_CASE = "no case matched"
QUIET = ("release", "releaseall", "closemessage")    # between a switch and its `end`: no effect of their own
# expansion 1.9.3 include/constants/event_object_movement.h: movement actions that leave the object on its tile:
# FACE_* 0x00-0x03, DELAY_* 0x10-0x14, WALK_IN_PLACE_* 0x19-0x28, START_ANIM_IN_DIRECTION 0x39, FACE_PLAYER /
# FACE_AWAY_PLAYER 0x3E-0x3F, LOCK / UNLOCK_FACING_DIRECTION 0x40-0x41, JUMP_IN_PLACE_* 0x46-0x4D,
# FACE_ORIGINAL_DIRECTION 0x4E, NURSE_JOY_BOW 0x4F, and the effects 0x50-0x61 (ground effects, animation, visibility,
# emotes, REVEAL_TRAINER, ROCK_SMASH_BREAK, CUT_TREE, priority, affine, reflection). Any other action may step.
STILL_ACTIONS = frozenset({*range(0x00, 0x04), *range(0x10, 0x15), *range(0x19, 0x29), 0x39, *range(0x3E, 0x42),
                           *range(0x46, 0x62)})
STEP_END = 0xFE                  # MOVEMENT_ACTION_STEP_END
MOVEMENT_MAX = 256
# (local id, ...): commands that move or place an object (the player's own movement is moves_player)
OBJECT_MOVES = {"applymovement", "applymovement_map", "setobjectxy", "setobjectxyperm", "copyobjectxytoperm", "addobject",
                "addobject_map", "removeobject", "removeobject_map", "moverotatingtileobjects"}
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
        ne = {k[2] for k in known if k[0] == "ne" and k[1] == v}       # values this path already knows it is not
        return [(side, c) for side, c in ((True, {"var": v, "op": OP[cond], "value": x}),
                                          (False, {"var": v, "op": OP[NOT[cond]], "value": x}))
                if not (c["op"] == "==" and c["value"] in ne)]
    else:
        name = prev.name if prev is not None else None
        return [(True, {"check": name, "taken": True}), (False, {"check": name, "taken": False})]
    taken = {v for v in (0, 1) if res[v] in true}
    k = known.get(key[:2])
    if k is not None:
        return [(int(k) in taken, None)]
    return [(side, {key[0]: key[1], key[2]: vals == {1}} if len(vals) == 1 else None)
            for side, vals in ((True, taken), (False, {0, 1} - taken)) if vals]


def _no_case(trail) -> bool:
    """The trail ends in a switch: two or more conditional jumps on one compared variable (a release or a closed
    message aside). A single `if` whose fall-through ends is a real branch."""
    t = [x for x in trail if x.name not in QUIET][-4:]
    return (len(t) == 4 and all(x.name == "compare_var_to_value" for x in t[0::2])
            and all(x.name in ("goto_if", "gotostd_if") for x in t[1::2]) and t[0].args[0] == t[2].args[0])


def script_paths(rom, entry: int, cmds: dict, std: int | None, stop: frozenset = frozenset()):
    """(paths, overflow): each path is (conditions, commands on it, why it stopped early or None). With `stop`
    (command addresses) a path ends at the first of them, and its checks on special variables are kept."""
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
            if pc in stop:
                break
            if n in NOT_FOLLOWED:
                why = f"{n} not followed"
                break
            if n in ("end", "endram") or (n in ("return", "returnram") and not stack):
                if n == "end" and _no_case(trail[:-1]):
                    why = NO_CASE      # a switch with no case matched (a release or a closed message aside): maybe never in play
                break
            if n in ("return", "returnram"):
                pc, stack = stack[-1], stack[:-1]
                continue
            # what the path knows: values it set itself
            if n in VAR_WRITES:
                known = {k: v for k, v in known.items() if k[:2] != ("ne", c.args[0])}
            if n == "setvar":
                consts = {**consts, c.args[0]: c.args[1]}
            elif n in VAR_WRITES:
                consts = {k: v for k, v in consts.items() if k != c.args[0]}
            elif n in ("special", "specialvar", "callnative"):
                consts = {k: v for k, v in consts.items() if k < SPECIAL_VARS}
                known = {k: v for k, v in known.items() if k[0] != "ne" or k[1] < SPECIAL_VARS}
            elif n not in ("compare_var_to_value", "goto_if", "call_if"):      # any other command may write it
                consts = {k: v for k, v in consts.items() if k != VAR_RESULT}
                known = {k: v for k, v in known.items() if k[:2] != ("ne", VAR_RESULT)}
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
                pc = ptrs[0] if ptrs else nxt        # a won battle goes on after the command (or at its script)
            else:
                pc = nxt
        # values the script made itself (an answer, a special's result) are no game state: not listed
        paths.append(([w for w in when if stop or w.get("var", 0) < SPECIAL_VARS], trail, why))
    return paths, False


def _side(taken, cond, n, target, nxt, stack, when, consts, known, trail, seen):
    """The state after one side of a branch; the path then knows the condition it passed."""
    if cond:
        when = when + (cond,)
        if "var" in cond:
            if cond["op"] == "==":
                consts = {**consts, cond["var"]: cond["value"]}
            elif cond["op"] == "!=":
                known = {**known, ("ne", cond["var"], cond["value"]): True}
        elif "flag" in cond:
            known = {**known, ("flag", cond["flag"]): cond["set"]}
        elif "item" in cond:
            known = {**known, ("item", cond["item"]): cond["held"]}
    if not taken:
        return nxt, stack, when, consts, known, trail, seen
    if n.startswith("call"):
        return target, stack + (nxt,), when, consts, known, trail, seen
    return target, stack, when, consts, known, trail, seen


def _steps(rom, movement: int) -> bool:
    """Whether a movement script may move the object off its tile: any action not in STILL_ACTIONS (unknown included),
    or one that can not be read."""
    try:
        for i in range(MOVEMENT_MAX):
            b = rom.u8(movement + i)
            if b == STEP_END:
                return False
            if b not in STILL_ACTIONS:
                return True
    except Exception:  # noqa: BLE001 - off the ROM: not known to stay
        pass
    return True


def branch_facts(trail, var: int, value: int, why, rom=None) -> dict:
    """The facts and classes of one path of a trigger whose var is `var` and fire value `value`. With `rom`, a player
    movement counts only when its script may step (a turn in place is not a push)."""
    own = None
    f = {"moves_player": False, "disables": False, "sets": {"flags": [], "vars": []}, "clears": {"flags": []},
         "setmetatile": 0, "specials": [], "natives": [], "message": False, "warps": [], "moves_objects": [],
         "unknown": why if why not in ("loop", NO_CASE) else None}
    if why == NO_CASE:
        f["unsure"] = "ends right after a switch where no case matched (maybe never in play)"
    trainers, wild = [], []
    for c in trail:
        n = c.name
        if n == "trainerbattle":
            trainers += tb_trainers(c)
        elif n == "setwildbattle":
            wild.append(c.args[0])
        elif n == "dowildbattle" and not wild:
            wild.append(None)
        if n in ("applymovement", "applymovement_map") and c.args[0] == PLAYER:
            f["moves_player"] = f["moves_player"] or rom is None or _steps(rom, c.args[1])
        elif n in WARP_CMDS:
            f["warps"].append(c.args[:5])
        elif n in OBJECT_MOVES:
            if not (n in ("applymovement", "applymovement_map") and rom is not None and not _steps(rom, c.args[1])):
                # moverotatingtileobjects' argument is a puzzle number, not a local id: the objects are not named
                f["moves_objects"].append(c.args[0] if c.args and n != "moverotatingtileobjects" else None)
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
        elif n == "pokenavcall":
            f["phone_call"] = True
    f["disables"] = own is not None and own != value
    if trainers:
        f["trainers"] = sorted(set(trainers))
    if wild:
        f["wild"] = sorted(set(wild), key=lambda v: (v is None, v))
    cls = []
    if f["moves_player"] and not f["disables"]:
        cls.append("push_back")
    if f["setmetatile"]:
        cls.append("map_change")
    # a warp, or an object moved or placed by a trigger that stays live (a puzzle, not a one-time scene)
    if f["specials"] or f["natives"] or f["warps"] or (f["moves_objects"] and not f["disables"]):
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

    cmds = cmds_for(profile)
    std = _addr(profile.rom_tables["std_scripts"]["addr"]) if "std_scripts" in profile.rom_tables else None
    out: dict[str, list] = {}
    bad: Counter = Counter()
    events = list(event_scripts(rom, profile, maps))
    map_scripts: dict[str, list[int]] = {}
    setters: dict[tuple[int, int], set[int]] = {}       # (var, value) -> the scripts that setvar it
    for e in events:
        if e["source"] == "map_script" and e["script"] and rom.contains(e["script"]):
            map_scripts.setdefault(e["map"], []).append(e["script"])
    for sc in {e["script"] for e in events if e["script"] and rom.contains(e["script"])}:
        try:
            for c in walk(rom, sc, cmds, std).cmds:
                if c.name == "setvar":
                    setters.setdefault(tuple(c.args[:2]), set()).add(sc)
        except Exception:  # noqa: BLE001 - an unreadable script: its setvars are not known (no armed_while relies on it)
            setters.setdefault(("unread",), set()).add(sc)
    for e in events:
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
                b = {"when": when, **branch_facts(trail, var, value, why, rom)}
                if b["unknown"]:
                    bad[b["unknown"].split(" at ")[0].split(" (")[0]] += 1
                k = repr(b)
                if k not in keys:
                    keys.add(k)
                    branches.append(b)
        sure = [b for b in branches if "unsure" not in b] or branches     # an unsure branch alone decides nothing
        kinds = {k for b in sure for k in b["classes"]}
        pushes = [b for b in sure if "push_back" in b["classes"]]
        items = [{w["item"] for w in b["when"] if "item" in w and not w["held"]} for b in pushes]
        common = set.intersection(*items) if items else set()
        battle = {k: v for k, v in (("trainers", sorted({tuple(b["trainers"]) for b in branches if b.get("trainers")})),
                                    ("wild", sorted({w for b in branches for w in b.get("wild", ())},
                                                    key=lambda v: (v is None, v)))) if v}
        out.setdefault(e["map"], []).append({
            "at": e["at"], "elevation": e["elevation"], "var": var, "value": value, "script": f"0x{sc:08X}",
            "kind": next(k for k in KIND_ORDER if k in kinds), "kinds": [k for k in KIND_ORDER if k in kinds],
            "item": min(common) if common else None,
            "sets": {"flags": sorted({f for b in branches for f in b["sets"]["flags"]}),
                     "vars": sorted({tuple(v) for b in branches for v in b["sets"]["vars"]})},
            **({"battle": battle} if battle else {}),
            **({"armed_while": arm} if battle and var and (arm := _armed_while(rom, map_scripts.get(e["map"], ()), var,
                                                                               value, cmds, std, setters)) else {}),
            "branches": branches})
    for recs in out.values():
        for r in recs:
            r["sets"]["vars"] = [list(v) for v in r["sets"]["vars"]]
            if "trainers" in r.get("battle", {}):
                r["battle"]["trainers"] = [list(t) for t in r["battle"]["trainers"]]
    return out, bad


# TEMP_VARS_START..TEMP_VARS_END (expansion 1.9.3 include/constants/vars.h): ClearTempFieldEventData zeroes them on
# every map load, so only this map's own map scripts can have set one when the player steps on the trigger
TEMP_VARS = range(0x4000, 0x4010)


def _armed_while(rom, scripts, var: int, value: int, cmds, std, setters: dict | None = None) -> list[dict] | None:
    """The flag checks every path of the map's own scripts that arms a trigger (`setvar var, value`) passes, as
    [{flag, set}]; None when no map script arms it, the paths share no flag check (a variable, or nothing, decides), or
    the var is no temporary one and another script may set it to that value too (`setters`: (var, value) -> scripts;
    then it may be armed whatever the flag reads)."""
    if var not in TEMP_VARS and (setters is None or setters.get((var, value), set()) - set(scripts)
                                 or setters.get(("unread",))):
        return None
    arming = [when for sc in scripts for when, trail, _why in script_paths(rom, sc, cmds, std)[0]
              if any(c.name == "setvar" and c.args[:2] == [var, value] for c in trail)]
    if not arming:
        return None
    common = [c for c in arming[0] if "flag" in c and all(c in w for w in arming[1:])]
    return common or None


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
