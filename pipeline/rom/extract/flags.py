"""Extract step `flag_setters`: who sets each story flag -> extracted/flag_setters.json.

{"setters": {"<flag>": [{map, source, at, local_id, script, how: setflag|removeobject, needs}]},
 "clearers": {"<flag>": [{... how: clearflag, needs}]},
 "hide_flag_of": {"<flag>": [{map, local_id, at}]}, "unknown": [...]}

An object row adds `moved_to` [[x, y]] when a script of its map moves it (setobjectxyperm anywhere, setobjectxy in a
map script): `at` is its template tile, `moved_to` where it stands once that script has run.

`clearers`: the scripts that `clearflag` it (a hide flag cleared: its object is shown from then on).

`removeobject <id>` sets the hide flag of object <id> on the script's map (RemoveObjectEventByLocalIdAndMap).
`needs` {items, flags, var}: the checkitem / checkflag every path from the script's entry to the command passes with
"must be set / in the bag" (a check whose branch to the command needs it clear is not listed), and the var and value
of a coord event or a map-script table entry (it runs only while var == value). Trainer flags (`trainerbattle`) are left out. A command whose object comes from a variable other than
the last-talked one in an object's own script names no object: it goes to `unknown`.
"""
from __future__ import annotations

from collections import Counter, defaultdict

from pipeline.rom.extract import scan as S
from pipeline.rom.extract.output import write_json
from pipeline.rom.extract.script import FLOW_STOP, cmds_for, script_ptrs, walk
from pipeline.rom.tables import _addr

VAR_RESULT = 0x800D
VARS_FROM = 0x4000              # a local id at or past this is read from a variable (VarGet)
# sScriptConditionTable (script.c): condition -> the comparison results (0 <, 1 =, 2 >) for which it holds
COND_TRUE = {0: {0}, 1: {1}, 2: {2}, 3: {0, 1}, 4: {1, 2}, 5: {0, 2}}


def _cmp(a: int, b: int) -> int:
    return 0 if a < b else 1 if a == b else 2


def _branch_needs(prev, prev2, cond: int) -> tuple[frozenset, frozenset]:
    """(needs if the branch is taken, needs if it falls through) of a goto_if / call_if after ``prev`` (and
    ``prev2`` before it): a checkflag, or checkitem then compare_var_to_value on VAR_RESULT. Each value of the
    flag / bag check (0 or 1) is kept on the side its comparison sends it to; a side left with only 1 needs it."""
    if prev is not None and prev.name == "checkflag":
        key, res = ("flag", prev.args[0]), {0: 0, 1: 1}
    elif (prev is not None and prev2 is not None and prev.name == "compare_var_to_value" and prev.args[0] == VAR_RESULT
          and prev2.name == "checkitem"):
        key, res = ("item", prev2.args[0]), {v: _cmp(v, prev.args[1]) for v in (0, 1)}
    else:
        return frozenset(), frozenset()
    true = COND_TRUE.get(cond, set())
    taken = {v for v in (0, 1) if res[v] in true}
    fall = {0, 1} - taken
    return (frozenset({key}) if taken == {1} else frozenset()), (frozenset({key}) if fall == {1} else frozenset())


def must_needs(rom, entry: int, wr, std: int | None) -> dict[int, frozenset]:
    """{command address: the (kind, id) checks every path from ``entry`` to it passes with "set / held"}."""
    at = {c.addr: c for c in wr.cmds}
    before = {c.addr + c.length: c for c in wr.cmds}

    def std_entry(i):
        try:
            return rom.u32(std + 4 * i) if std is not None else None
        except Exception:
            return None

    def succ(c):
        n, nxt = c.name, c.addr + c.length
        if n in FLOW_STOP:
            return []
        if n == "goto":
            return [(c.args[0], frozenset())]
        if n == "gotostd":
            return [(std_entry(c.args[0]), frozenset())]
        if n in ("goto_if", "call_if"):
            p = before.get(c.addr)
            taken, fall = _branch_needs(p, p and before.get(p.addr), c.args[0])
            return [(c.args[-1], taken), (nxt, fall if n == "goto_if" else frozenset())]
        if n in ("call", "callstd"):
            return [(c.args[0] if n == "call" else std_entry(c.args[0]), frozenset()), (nxt, frozenset())]
        if n in ("gotostd_if", "callstd_if"):
            return [(std_entry(c.args[1]), frozenset()), (nxt, frozenset())]
        return [(p, frozenset()) for p in script_ptrs(c)] + [(nxt, frozenset())]

    need: dict[int, frozenset] = {entry: frozenset()}
    work = [entry]
    while work:
        a = work.pop()
        c = at.get(a)
        if c is None:
            continue
        for b, add in succ(c):
            if b not in at:
                continue
            v = need[a] | add
            old = need.get(b)
            new = v if old is None else old & v
            if new != old:
                need[b] = new
                work.append(b)
    return need


def flag_setters(rom, profile, maps) -> tuple[dict, Counter]:
    """(the flag_setters.json data, Counter of (unknown opcode, its address) that stopped a walk)."""
    from pipeline.world.graph import VAR_LAST_TALKED, event_scripts   # graph imports this package

    cmds = cmds_for(profile)
    std = _addr(profile.rom_tables["std_scripts"]["addr"]) if "std_scripts" in profile.rom_tables else None
    hide: dict[tuple[str, int], int] = {}
    hide_of: dict[str, list] = defaultdict(list)
    for m in maps:
        mk, e = f"{m.group}.{m.num}", m.events_ptr
        if not (e and rom.contains(e, 8)):
            continue
        no, po = rom.u8(e), rom.u32(e + S.EV_OBJ_PTR)
        for i in range(no if rom.contains(po, no * S.OBJ_SIZE) else 0):
            a = po + i * S.OBJ_SIZE
            lid, flag = rom.u8(a + S.OBJ_LOCAL), rom.u16(a + S.OBJ_FLAG)
            if flag:
                hide[(mk, lid)] = flag
                hide_of[str(flag)].append({"map": mk, "local_id": lid,
                                           "at": [S._s16(rom.u16(a + S.OBJ_X)), S._s16(rom.u16(a + S.OBJ_Y))]})
    setters: dict[str, list] = defaultdict(list)
    clearers: dict[str, list] = defaultdict(list)
    unknown: list[dict] = []
    seen: dict = {}
    rows: dict = {}
    bad: Counter = Counter()
    moved: dict[tuple[str, int], set] = defaultdict(set)     # (map, local id) -> tiles a script moves the object to
    for e in event_scripts(rom, profile, maps):
        sc = e["script"]
        try:
            wr = walk(rom, sc, cmds, std) if rom.contains(sc) else None
        except Exception:
            continue
        if wr is None:
            continue
        for pc, op in wr.unknown:
            bad[(op, pc)] += 1
        need = None
        base = {"map": e["map"], "source": e["source"], "at": e["at"], "local_id": e["local_id"],
                "script": f"0x{sc:08X}"}
        for c in wr.cmds:
            # setobjectxyperm moves the template for good; setobjectxy in a map script places it on every load
            if (c.name == "setobjectxyperm" or (c.name == "setobjectxy" and e["source"] == "map_script")) \
                    and len(c.args) == 3:
                who, x, y = c.args
                if who == VAR_LAST_TALKED and e["source"] == "object":
                    who = e["local_id"]
                if max(who, x, y) < VARS_FROM:
                    moved[(e["map"], who)].add((x, y))
                continue
            if c.name in ("setflag", "clearflag") and c.args:
                flag, how = c.args[0], c.name
            elif c.name in ("removeobject", "removeobject_map") and c.args:
                mk = e["map"] if c.name == "removeobject" else f"{c.args[1]}.{c.args[2]}"
                who = c.args[0]
                if who == VAR_LAST_TALKED and e["source"] == "object" and mk == e["map"]:
                    who = e["local_id"]
                if who >= VARS_FROM:
                    unknown.append({**base, "how": c.name, "object": f"var 0x{who:04X}", "on_map": mk})
                    continue
                flag, how = hide.get((mk, who)), "removeobject"
                if flag is None:        # an object without a hide flag: nothing stays set
                    continue
            else:
                continue
            if need is None:
                need = must_needs(rom, sc, wr, std)
            n = need.get(c.addr, frozenset())
            key = (flag, e["map"], e["source"], tuple(e["at"] or ()), e["local_id"], sc, how)
            if key in seen:         # the same setter at two places of one script: needs only what both need
                n &= seen[key]
                row = rows[key]
            else:
                row = rows[key] = {**base, "how": how}
                (clearers if how == "clearflag" else setters)[str(flag)].append(row)
            seen[key] = n
            row["needs"] = {"items": sorted(i for k, i in n if k == "item"),
                            "flags": sorted(i for k, i in n if k == "flag"),
                            "var": [e["var"], e["value"]] if e["var"] else None}
    for group in (setters, clearers, hide_of):
        for r in (r for rs in group.values() for r in rs if r.get("source", "object") == "object"):
            if (to := moved.get((r["map"], r["local_id"]))):
                r["moved_to"] = sorted([x, y] for x, y in to)
    data = {"setters": dict(sorted(setters.items(), key=lambda kv: int(kv[0]))),
            "clearers": dict(sorted(clearers.items(), key=lambda kv: int(kv[0]))),
            "hide_flag_of": dict(sorted(hide_of.items(), key=lambda kv: int(kv[0]))), "unknown": unknown}
    return data, bad


def step_flag_setters(ctx) -> None:
    data, bad = flag_setters(ctx.rom, ctx.profile, ctx.data["maps"])
    ctx.data["flag_setters"] = data         # the fly step reads it
    write_json(ctx.rom_id, "flag_setters", data)
    hidden = data["hide_flag_of"]
    ctx.report.table("flag_setters", {
        "flags with a setter": len(data["setters"]), "flags with a clearer": len(data["clearers"]),
        "hide flags": len(hidden), "hide flags with no setter found": sum(1 for f in hidden if f not in data["setters"]),
        "evidence": ["object, coord, bg and map scripts walked (std scripts followed); setflag <f>, and removeobject /"
                     " removeobject_map of an object whose template has hide flag <f>; the last-talked variable is "
                     "the calling object in its own script; needs = checkflag / checkitem whose branch to the "
                     "command needs it set (sScriptConditionTable). A flag set inside a special or native is not "
                     "seen: its flag shows no setter"]})
    for u in data["unknown"]:
        ctx.report.undecoded("flag setter", int(u["script"], 16),
                             f"map {u['map']}: {u['how']} of {u['object']} on map {u['on_map']}: the object (and "
                             "its hide flag) is not known")
    for (op, pc), n in sorted(bad.items()):
        ctx.report.undecoded("script opcode", pc, f"flag setters: opcode {op:#04x} unknown to the command table "
                             f"stops {n} walk(s): a flag set past it is not seen")
