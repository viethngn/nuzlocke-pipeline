"""travel_to: plan over the ROM world graph (pipeline/world/graph.py) with live gates, then execute one
graph edge at a time with `walk_to` and field moves.

Planning is pure (`Nav`, `GateView`); execution is `TravelMixin.travel_to`, which re-locates the player in
the graph before every leg, so a battle, a dialogue or a map change only ends the call: calling it again
resumes from wherever the player stands. Field moves (Surf, Cut, Rock Smash, Waterfall, Whirlpool) are used from the
bag with the badge (D-085): face the obstacle, `interact`, and answer the yes/no only when the dialogue
text names the move. Dive (down and up) is pressed standing on the dive tile, not facing one. Anything else
is left alone.
"""
from __future__ import annotations

import difflib
import heapq
import json
import operator
import re
from dataclasses import dataclass, field, replace
from itertools import count

from pipeline.emu.client import MAX_HOLD, KeyPress
from pipeline.exec.navigator import (_DIRS, COSTLY_TRIGGERS, DELTA, _cond, double_walls, fires, live_triggers,
                                     hidden_objects, in_window, known_objects, map_var, plan_path, ride_frames, ride_lines, still_objects, trigger_costs,
                                     trigger_runs, trigger_view, trigger_views)
from pipeline.exec.result import GRASS_HINT, goal_result
from pipeline.names import norm_words
from pipeline.rom.extract.encounters import real_tables
from pipeline.rom.field_moves import field_move_badges, field_move_rule, field_moves
from pipeline.run.route import observe_route, plan_route
from pipeline.state.reader import MAP_OFFSET, Obj
from pipeline.world import behaviors as B
from pipeline.world.grid import OBSTACLE_KIND
from pipeline.world.world import warp_landing, warps
from pipeline.world.graph import (GATE_BY_MOVE, DYNAMIC_MAP, REGION_RULES, WARP_ID_NONE, Graph, MapSource, label_states, map_regions,
                                  region_at, regions_of)
from pipeline.world.mapdata import MAP_TYPE_UNDERWATER
from pipeline.world.reach import MACH_BIKE

GATE_MOVE = {"surf": "Surf", "cut": "Cut", "rock_smash": "Rock Smash", "waterfall": "Waterfall",
             "whirlpool": "Whirlpool", "dive": "Dive"}
# gates that need a field-move prompt on the way through
FIELD_GATES = tuple(GATE_MOVE)
FIELD_MOVE_POLLS, FIELD_MOVE_CHUNK = 12, 10      # up to 120 frames for a promptless move's object to go
# what a leg says about the avatar bits (FieldMixin._confirm_surf_bit, _surf_contradiction, walk_to's underwater note):
# copied to the trip's result
SURF_KEYS = ("surf_bit_confirmed", "surf_bit_unconfirmed", "surf_bit_unsaved", "surf_bit_contradiction",
             "underwater_bit_unverified")
CLOSED_ALWAYS = {"strength": "a Strength boulder: routes treat it as a wall at its starting tile, even after you push it. Push or walk past it by hand (look, walk_to); if a pushed boulder blocks the way, leave the map and come back to reset it, then ask_user if still stuck",
                 "acro": "a way only the Acro Bike crosses (a bumpy slope or rails): the tools ride only the Mach Bike",
                 "bike": "a way only a bike crosses, in a world graph extracted before the Mach Bike was ridden (D-207):"
                         " re-extract it (nuz extract)"}
BIKE_UNVERIFIED = ("the Mach Bike's state is not measured on this ROM (profile layouts.PlayerAvatar.mach_bike_bit and "
                   "bike_frame_counter_off; 1.9.3 has 0x02 and +0x0A, unconfirmed here): nothing is ridden until a live "
                   "session reads them (get on by hand, read gPlayerAvatar +0 and +0x0A). Nothing was pressed for the ride")
PROMPT_WORDS = {"Surf": r"\bsurf\b", "Cut": r"\bcut\b", "Rock Smash": r"\brock\s*smash\b",
                "Waterfall": r"\bwaterfall\b", "Whirlpool": r"\bwhirlpool\b", "Dive": r"\bdive\b"}
# a current edge is a step inside the water (each current tile is its own node), free like a step in a region
EDGE_COST = {"warp": 1.0, "connection": 1.0, "script_warp": 1.0, "ledge": 2.0, "slope": 2.0, "current": 0.0,
             None: 0.5}
GATE_COST = 3.0
CROSS_CANDIDATES = 6
# shortcut: the Dive animation's length is not measured; up to 3 x 180 frames for the map to change, raise it if a live dive times out
DIVE_POLLS = 3
RIDE_STOPS = ("bike_state_unverified", "no_ride_line", "no_mach_bike", "bike_refused", "ride_short",
              "ride_line_blocked")
# shortcut: only the graph-cheapest few targets are walked out in steps; raise it if a farther-by-graph Center is ever nearer
ROUTE_CANDIDATES = 4
CENTER_WORDS = r"(?P<center>(?:pokemon|poke) ?cent(?:er|re))"
MART_WORDS = r"(?P<mart>(?:poke ?)?mart)"
PLACE_RE = re.compile(rf"(?:(?P<town>.+?) )?(?:{CENTER_WORDS}|{MART_WORDS})")
BARE_PLACE_RE = re.compile(rf"{CENTER_WORDS}|{MART_WORDS}")
BUILDINGS_LISTED = 10
TRY_DOORS = ". Call again with try_doors=True to walk there and try the door"
STALE_HINT = "the world data was extracted before the current walk rules: re-extract it (nuz extract)"
SIDE_OFF = {"north": (0, -1), "south": (0, 1), "west": (-1, 0), "east": (1, 0)}
WILD_RUN_VERDICTS = ("area_used", "dupe", "not_counted", "exempt")   # the rules' verdicts that are no area's one chance


_norm = norm_words      # field.py and mart.py import it by this name


def match_towns(want: str, towns) -> list[str]:
    """The towns `want` (already `_norm`ed) names: the exact name wins, else every town whose name starts with it
    ("dewford" -> "Dewford Town"). More than one is ambiguous: the caller refuses and lists them, never guesses."""
    towns = sorted({t for t in towns if t})
    return [t for t in towns if _norm(t) == want] or [t for t in towns if want and _norm(t).startswith(want)]


def door_stop_hint(hint: str, who: str, target) -> str:
    """A door_condition_unknown stop passed on by a tool that takes no try_doors (`who`: "buy and sell take"):
    travel_to is the one that can."""
    return (f"{(hint or '').partition(TRY_DOORS)[0]}. {who} no try_doors: walk there first with "
            f"travel_to({json.dumps(target)}, try_doors=True), then call the tool again")


def said_for(text: str, tool: str) -> str:
    """travel_to's own "call travel_to again with the same target" said for the tool that called it."""
    return text.replace("travel_to again with the same target and ", f"{tool} again with ").replace(
        "travel_to again with the same target", f"{tool} again")


def trip_stop(t: dict, tool: str) -> dict:
    """What a tool that walks with travel_to passes on from travel's stop `t`: its ride, door, trigger, arrival and blocked_by, and
    travel's own resume said for `tool`; no resume where travel gives none (calling again would stop the same way)."""
    out = {k: t[k] for k in ("ride", "door", "trigger", "arrival", "wild_not_run", "blocked_by") if t.get(k)}
    if t.get("resume"):
        out["resume"] = said_for(t["resume"], tool)
    return out


def wild_kw(on_wild: str) -> dict:
    """`on_wild` as a keyword for travel_to only when not the default: callers that take no on_wild keep working."""
    return {} if on_wild == "stop" else {"on_wild": on_wild}


def is_ride(edge: dict) -> bool:
    """A ride: a story script that hides the player on its map and shows him on another (graph.script_warps). Older
    graphs mark only rides with a condition (`hide_flag`, `var_gated`: only rides carry them)."""
    return edge["kind"] == "script_warp" and edge["gate"] == "story" and bool(
        edge.get("ride") or edge.get("hide_flag") or edge.get("var_gated"))


_CMP = {"==": operator.eq, "!=": operator.ne, "<": operator.lt, ">": operator.gt, "<=": operator.le, ">=": operator.ge}


def var_holds(c: dict, var) -> bool | None:
    """Whether a {var, op, value} check holds as `var` (map_var) reads it; None when not read."""
    v = var(c["var"])
    return None if v is None else _CMP[c["op"]](v, c["value"])


def when_holds(paths: list, var, flag, holds) -> bool | None:
    """Whether a graph edge's `var_when` holds (graph.py: paths of {var, op, value}, {flag, set}, {item, held} checks;
    the script runs when every check of one path holds). True when every check of some path reads holding; False when
    every path has a check that reads failing; None otherwise. `flag` / `holds` give None when not read."""
    def one(c):
        if "var" in c:
            return var_holds(c, var)
        got = flag(c["flag"]) if "flag" in c else holds(c["item"]) if "item" in c else None
        return None if got is None else bool(got) == (c["set"] if "flag" in c else c["held"])

    def path(p):
        r = [one(c) for c in p]
        return False if False in r else None if None in r else True
    r = [path(p) for p in paths]
    return True if True in r else None if None in r else False


def _when_text(paths: list, item_name) -> str:
    return _first3(list(dict.fromkeys(" and ".join(_cond(c, item_name) for c in p) or "always" for p in paths)), " or ")


def ride_when(edge: dict, s, gates: GateView | None) -> bool | None:
    """A var_gated ride's `var_when` as read now (None: no var_when, or a check not read)."""
    if not edge.get("var_gated") or "var_when" not in edge:
        return None
    read = len(s.flags or b"")
    return when_holds(edge["var_when"], map_var(s), lambda n: s.flag(n) if read > n // 8 else None,
                      gates.holds if gates else lambda i: None)


def gate_label(edge: dict) -> str:
    """What closes an edge, as a word: its gate, or for a warp the swapped layout's condition kind."""
    return "var_gated" if edge.get("var_gated") else "layout_flags" if edge.get("layout_flags") else edge["gate"]


def ride_doubt(edge: dict, s, gates: GateView | None = None) -> str | None:
    """Why a ride may not be offered now, in words; None when nothing known stands in its way. The flags and items
    its script checks (`checks`) count when not known set / held: what each check decides is not read."""
    why = []
    n = edge.get("hide_flag")
    read = len(s.flags or b"")
    if n and read > n // 8 and s.flag(n):
        why.append(f"it is not offered now: the one who offers it is not there (story flag {n}, which hides them, "
                   "reads set)")
    elif n and not (read > n // 8 and not s.flag(n)):
        why.append(f"the one who offers it is hidden while story flag {n} is set, and that flag is not known clear")
    when = ride_when(edge, s, gates)
    if when is False:
        why.append("it is not offered now: its variable condition does not hold now (its script runs only "
                   + _when_text(edge["var_when"], lambda i: (gates.item_names if gates else {}).get(i, f"item {i}"))
                   + ", which reads otherwise)")
    elif edge.get("var_gated") and when is None:
        why.append("its script runs only while a game variable holds a value, which can not be read")
    ck = edge.get("checks") or {}
    if flags := [f for f in ck.get("flags", ()) if not (read > f // 8 and s.flag(f))]:
        why.append(f"its script checks story flag{'s' if len(flags) > 1 else ''} {', '.join(map(str, flags))} first, "
                   "not known set now (what the check decides is not read)")
    if items := [i for i in ck.get("items", ()) if not (gates and gates.holds(i))]:
        names = ", ".join(gates.item_names.get(i, f"item {i}") if gates else f"item {i}" for i in items)
        why.append(f"its script checks for {names} first, not known in the bag (what the check decides is not read)")
    return "this ride may not be offered yet: " + "; ".join(why) if why else None


def _leg_note(grass: dict, n, r: dict) -> None:
    """Add a walk's grass note (an unused area's encounter the way crossed) to the trip's, naming its leg: every
    leg's note is kept, not only the last."""
    if note := (r.get("grass") or {}).get("note"):
        line = f"leg {n}: {note}"
        if line not in (grass.get("note") or ""):
            grass["note"] = "; ".join(x for x in (grass.get("note"), line) if x)


# -- live gates ---------------------------------------------------------------------------------

@dataclass
class GateView:
    """What the player can do right now. `badges`: owned badge numbers or None (unknown). `hm`: move name ->
    True/False when the HM is known to be in the bag / not, None when the TM/HM pocket can not be read.
    A field move needs `hm_badges[move]` and, by `rule` (field_move_rule): "hm_in_bag" the HM in the bag,
    "party_knows" a party member that knows it (`party_knows`: move -> True/False, None when the party is unread),
    None (no single rule read) both, "hm_can_learn" the HM and a party member that knows or can learn it (`party_can`)."""
    badges: set[int] | None = None
    hm: dict[str, bool | None] = field(default_factory=dict)
    flag: object = lambda n: False
    setters: dict = field(default_factory=dict)      # extracted/flag_setters.json ({} when not extracted)
    key_items: set[int] | None = None                # item ids held in the readable pockets; None when none can be read
    item_names: dict[int, str] = field(default_factory=dict)
    unread: set[int] = field(default_factory=set)    # item ids whose own pocket can not be read: not known held
    rides: bool | str = False                        # plan over rides offered now (travel_to walks to one and stops
                                                     # there); "any": the absent ones too, only to name one
    var: object = lambda n: None                     # game variable n or None when unread (map_var: no temporary one)
    hm_badges: dict[str, int] = field(default_factory=lambda: field_move_badges(None))
    rule: str | None = "hm_in_bag"
    rules: dict[str, str | None] = field(default_factory=dict)     # per move when the scripts differ (field_moves)
    badge_only: set[str] = field(default_factory=set)              # moves whose obstacle scripts check the badge alone
    party_knows: dict[str, bool | None] = field(default_factory=dict)
    party_can: dict[str, bool | None] = field(default_factory=dict)
    trainer_beaten: object = lambda tid: None        # GameState.trainer_beaten: None when not readable
    trainer_name: object = lambda tid: f"trainer {tid}"  # id -> "Cooltrainer Mary (trainer 89) at (4,94) of map 8.1"
    live_warps: tuple | None = None                  # (map key, {(x, y)}): the player's map's warps a step takes now
    slides: object = None                            # Slides: the legs a plan may take inside maps with ice (None: as floor)

    def holds(self, i: int) -> bool | None:
        """Item `i` is in the bag; None when its pocket (or the bag) can not be read."""
        return None if self.key_items is None or i in self.unread else i in self.key_items

    def ride_absent(self, edge: dict) -> bool:
        """The ride is not offered now: its hide flag reads set (the one who offers it is not on the map), or its
        script's condition (`var_when`) reads failing on every path. Unread is never absent (a doubt instead)."""
        n = edge.get("hide_flag")
        return bool(n and self.flag(n)) or bool(edge.get("var_gated")) and "var_when" in edge \
            and when_holds(edge["var_when"], self.var, self.flag, self.holds) is False

    def _item(self, i: int) -> str:
        return self.item_names.get(i, f"item {i}")

    def check(self, edge: dict) -> tuple[bool, str | None]:
        """(open, why closed). A gate edge with `also` (a cluster mixing gates) is open only when every gate is."""
        for g in edge.get("also", ()):
            ok, why = self.check({**edge, "gate": g, "also": ()})
            if not ok:
                return ok, why
        if edge["kind"] == "script_warp":
            if edge["gate"] != "prompt_door":
                if self.rides and is_ride(edge):
                    if self.rides == "any" or not self.ride_absent(edge):
                        return True, None
                    return False, "a ride that is not offered now (its giver reads hidden or its variable condition " \
                                  "reads otherwise)"
                return False, "a story script moves you there; it can not be walked"
            for n in edge.get("needs", ()):
                ok = self._need(n)
                if ok is False:
                    return False, (f"the door at {tuple(edge['at'])} of map {edge['map']} opens only {self.need_text(n)}"
                                   + (": the bag is unread" if "item" in n and self.holds(n["item"]) is None else ""))
                if ok is None and n.get("picks"):      # read after the question: it picks the room, not the lock
                    return False, (f"which room the door at {tuple(edge['at'])} of map {edge['map']} leads to is picked "
                                   + ("by a game variable" if "var" in n else f"by its {n.get('check')} check")
                                   + " (not readable)")
            return True, None       # a lock that can not be read (an unread game variable) is named before the trip (unknown_doors)
        if edge["kind"] == "warp" and self.live_warps and edge["map"] == self.live_warps[0] \
                and tuple(edge["at"]) not in self.live_warps[1] \
                and all(self._need(c) for c in edge.get("layout_flags") or ()):    # else its own check says why
            return False, (f"the warp at {tuple(edge['at'])} of map {edge['map']} takes no step on the live grid now "
                           "(no door there yet: a script places it later)")
        if edge["kind"] == "warp" and edge.get("var_gated"):
            ok = when_holds(edge["var_when"], self.var, self.flag, self.holds) if "var_when" in edge else None
            if ok:
                return True, None
            return False, (f"the warp at {tuple(edge['at'])} of map {edge['map']} is a door only in a layout a map "
                           + ("script swaps in " + _when_text(edge["var_when"], self._item) + ", which reads otherwise now"
                              if ok is False else
                              "script swaps in while a game variable holds a value, which can not be read"))
        if edge["kind"] == "warp" and (lf := edge.get("layout_flags")):
            if all(self._need(c) for c in lf):
                return True, None
            if any("flag" not in c for c in lf):     # a door a script places once a trainer is beaten (retiled_tiles)
                return False, (f"the warp at {tuple(edge['at'])} of map {edge['map']} is a door only after a script "
                               "places it, " + " and ".join(self.need_text(c) for c in lf)
                               + (" (the trainer flags can not be read now)" if any(self._need(c) is None for c in lf)
                                  else ""))
            return False, (f"the warp at {tuple(edge['at'])} of map {edge['map']} is a door only in a layout a map "
                           "script swaps in while " + " and ".join(f"flag {c['flag']} is {'set' if c['set'] else 'clear'}"
                                                               for c in lf))
        g = edge["kind"] == "gate" and edge["gate"]
        if not g:
            return True, None
        if g == "mach":
            mach = next((i for i, n in self.item_names.items() if n == MACH_BIKE), None)
            have = None if mach is None else self.holds(mach)
            return (True, None) if have else (False, "cracked floors or a muddy slope up: only the Mach Bike at full "
                                              "speed crosses, " + ("and this ROM's item table has no Mach Bike" if mach
                                                                   is None else "and the bag is unread" if have is None
                                                                   else "which needs the Mach Bike in the bag (not there)"))
        if g == "retiled":
            if all(self._need(n) for n in edge["needs"]):
                return True, None
            return False, (f"the way past {tuple(edge['at'])} of map {edge['map']} is open only in the layout its script sets "
                           "on entry " + " and ".join(self.need_text(n) for n in edge["needs"]))
        if g == "strength" and (ob := edge.get("obstacle")):
            k = edge.get("pushes")
            says = (f": the one at {tuple(ob)}, pushed {f'{k} times' if k > 1 else 'once'} from {tuple(edge['at'])}, opens the way" if k
                    else f": the one at {tuple(ob)} stands in the way, and how to push it out of it is not known")
            return False, CLOSED_ALWAYS[g].replace(":", says + " (as the map loads):", 1)
        if g in CLOSED_ALWAYS:
            return False, CLOSED_ALWAYS[g]
        if g.startswith("flag_clear:"):
            n = int(g.split(":")[1])
            return (True, None) if self.flag(n) else (False, self._flag_why(n, edge))
        if g.startswith("item_ball:"):
            return (True, None) if self.flag(int(g.split(":")[1])) else (
                False, f"an item ball at {tuple(edge['at'])} of map {edge['map']} is in the way: pick it up with interact")
        if g.startswith("item:"):
            i = int(g.split(":")[1])
            if self.holds(i) is None:
                return False, (f"a step trigger past {tuple(edge['at'])} of map {edge['map']} needs "
                               f"{self.item_names.get(i, f'item {i}')}: the bag is unread")
            return (True, None) if i in self.key_items else (
                False, f"a step trigger past {tuple(edge['at'])} of map {edge['map']} turns you back unless you carry "
                       f"{self.item_names.get(i, f'item {i}')}")
        if g in ("ledge", "slope", "current") or (g == "waterfall" and edge.get("down")):
            return True, None       # a waterfall carries a surfer down by itself
        move = GATE_MOVE.get(g)
        if move is None:
            return False, f"unknown gate {g}"
        need = self.hm_badges.get(move)
        if need is None:
            return False, f"{move}: its badge is not in the profile's field-move table, not guessing"
        if self.badges is None:
            return False, f"{move}: badges unknown (profile has no badge flags), not guessing"
        if need not in self.badges:
            return False, f"{move} needs badge {need} (you have {len(self.badges)})"
        if move in self.badge_only:
            return True, None
        rule = self.rules.get(move, self.rule) if self.rule != "hm_can_learn" else self.rule
        if rule != "party_knows":
            have = self.hm.get(move)
            if have is None:
                return False, f"{move}: the TM/HM pocket is unverified or not discovered, so the HM is unknown (not guessing)"
            if not have:
                return False, f"{move} needs its HM in the bag (not there)"
        if rule == "hm_can_learn":
            can = self.party_can.get(move)
            if can is None:
                return False, (f"{move}: the party or extracted/learnsets.json is unread, so whether a member can learn "
                               "it is unknown (not guessing)")
            if not can:
                return False, f"{move} needs a party member that can learn it (none in the party can)"
        elif rule != "hm_in_bag":
            knows = self.party_knows.get(move)
            if knows is None:
                return False, f"{move}: the party is unread, so whether a member knows it is unknown (not guessing)"
            if not knows:
                return False, f"{move} needs a party member that knows it (none does)"
        return True, None

    def unknown_doors(self, edges) -> list[dict]:
        """[{map, at, needs}] for the prompt doors among `edges` whose lock can not be read (a game variable, another
        check): planned open, they may still refuse at the door."""
        out = []
        for e in edges:
            locks = [self.need_text(n) for n in e.get("needs", ()) if e.get("gate") == "prompt_door"
                     and not n.get("picks") and self._need(n) is None]
            if locks:
                out.append({"map": e["map"], "at": list(e["at"]), "needs": locks})
        return out

    def _need(self, n: dict) -> bool | None:
        """Whether a prompt door's check holds now; None when it can not be read (an unread game variable, another check)."""
        if "flag" in n:
            return bool(self.flag(n["flag"])) == n["set"]
        if "trainer" in n:
            b = self.trainer_beaten(n["trainer"])
            return None if b is None else bool(b) == n["beaten"]
        if "item" in n:
            have = self.holds(n["item"])
            return False if have is None else have == n["held"]
        if "var" in n:
            return var_holds(n, self.var)
        if "any" in n:      # alternatives (retiled_tiles): open once every check of one holds
            alts = [[self._need(x) for x in alt] for alt in n["any"]]
            if any(all(v is True for v in a) for a in alts):
                return True
            return False if all(False in a for a in alts) else None
        return None

    def need_text(self, n: dict) -> str:
        """A prompt door's check in words."""
        if "flag" in n:
            return f"while flag {n['flag']} is {'set' if n['set'] else 'clear'}"
        if "trainer" in n:
            who = self.trainer_name(n["trainer"])
            return f"once {who} is beaten" if n["beaten"] else f"while {who} is unbeaten"
        if "any" in n:
            return " or ".join(" and ".join(self.need_text(x) for x in alt) for alt in n["any"])
        if "item" in n:
            name = self.item_names.get(n["item"], f"item {n['item']}")
            return f"with {name} in the bag" if n["held"] else f"without {name} in the bag"
        if "var" in n:
            v = self.var(n["var"])
            return f"while game variable 0x{n['var']:04X} {n['op']} {n['value']} " + (
                "(not readable: tried at the door)" if v is None else f"(it reads {v})")
        return f"when its {n.get('check')} check is {'true' if n.get('taken') else 'false'} (not readable: tried at the door)"

    def _flag_why(self, n: int, edge: dict) -> str:
        """Why a flag_clear:<n> gate is closed: the object(s) it hides and what sets it (flag_setters.json)."""
        if not self.setters:
            return f"story flag {n} not set yet (an NPC or object still blocks the way)"
        objs = self.setters.get("hide_flag_of", {}).get(str(n), [])
        objs = [o for o in objs if o["map"] == edge.get("map")] or objs
        if objs:
            one = len(objs) == 1
            who = (f"the object{'' if one else 's'} at " + _first3(
                [f"{o['map']} ({o['at'][0]},{o['at'][1]}) (local id {o['local_id']}){_moved_text(o)}" for o in objs])
                + f" block{'s' if one else ''} this way until flag {n} is set")
        else:
            who = f"story flag {n} not set yet (an NPC or object still blocks the way)"
        rows = self.setters.get("setters", {}).get(str(n), [])
        if not rows:
            maps = {o["map"] for o in self.setters.get("hide_flag_of", {}).get(str(n), [])}
            seen = sorted({u["map"] for u in self.setters.get("unknown", []) if u.get("on_map") in maps})
            if seen:
                return (f"{who}; a script of {_first3(seen)} removes an object it names by a variable (maybe this one): "
                        "a setter was seen but could not be read fully")
            return f"{who}; no setter found in the scripts read (code, a special or a command the reader cannot follow may set it)"
        ways = list(dict.fromkeys(_setter_text(r, self._item, edge) for r in rows))
        return f"{who}; flag {n} is set by " + _first3(ways, " or ")


def _first3(parts: list[str], sep: str = ", ") -> str:
    return sep.join(parts[:3]) + (f" and {len(parts) - 3} more" if len(parts) > 3 else "")


def _moved_text(r: dict) -> str:
    """Where a script of its map moves an object row (`moved_to`), after its template tile `at`; "" when none does."""
    to = r.get("moved_to")
    return (", which a script of its map moves to " + " or ".join(f"({x},{y})" for x, y in to)
            + " (it stands there once that script has run, usually before you can reach it)") if to else ""


def _setter_text(r: dict, item=lambda i: f"item {i}", edge: dict | None = None) -> str:
    """One setter of flag_setters.json in words: where, and what its script checks first (`item`: id -> name). An object
    next to the gate tile of `edge` (the tile the gate is crossed from) is talked to from there."""
    xy = f"({r['at'][0]},{r['at'][1]})" if r.get("at") else ""
    src = r["source"]
    if src == "object":
        s = f"talking to object {r['local_id']} at {r['map']} {xy}{_moved_text(r)}"
        if edge and r.get("at") and r["map"] == edge.get("map"):
            spots = {tuple(t) for t in [r["at"], *r.get("moved_to", [])]}
            d = next((d for d, (dx, dy) in DELTA.items()
                      if (edge["at"][0] + dx, edge["at"][1] + dy) in spots), None)
            if d:
                s += f" from the gate tile ({edge['at'][0]},{edge['at'][1]}), facing {d}"
    elif src == "coord":
        s = f"stepping on {xy} of {r['map']}"
    elif src == "bg":
        s = f"checking {xy} of {r['map']}"
    else:
        s = f"a map script of {r['map']}"
    need = r.get("needs") or {}
    if need.get("var"):
        s += f" while var 0x{need['var'][0]:04X} is {need['var'][1]}"
    extra = [f"{item(i)} in the bag" for i in need.get("items", [])] + [f"flag {f} set" for f in need.get("flags", [])]
    return s + (f" (with {', '.join(extra)})" if extra else "")


# -- the graph ----------------------------------------------------------------------------------

class Nav:
    """World graph plus the lookups travel needs: obstacle scripts (to rebuild a map's regions exactly as the
    graph did), map names and areas (to resolve a target)."""

    def __init__(self, graph: Graph, obstacles: dict[int, str] | None = None, ignore: set[int] | None = None,
                 map_names: dict[str, str] | None = None, areas: dict[str, dict] | None = None,
                 places: list[dict] | None = None, flag_setters: dict | None = None):
        self.graph = graph
        self.flag_setters = flag_setters or {}
        self.triggers: dict[str, dict[tuple[int, int], list[dict]]] = {}     # triggers.json by map, then tile
        self.gates: dict = {}       # rotating_gates.json ({} when absent: no gate room known)
        self.stale = False          # set by load: the stored graph's region rules are older than the code's
        self.places = places or []
        self.obstacles = obstacles or {}
        self.ignore = ignore or set()
        self.map_names = map_names or {}
        self.towns: dict[str, str] = {}     # map -> its town (section name), when the names were derived
        self.inner: dict[str, str] = {}     # inner map -> its building's name (place_names root)
        self.areas = areas or {}
        self.nodes = {n["id"]: n for n in graph.nodes}
        self.out: dict[str, list[dict]] = {}
        for e in graph.edges:
            self.out.setdefault(e["from"], []).append(e)
        for r in graph.notes.get("ways a map script opens on load", ()):
            for frm, to, at in r["ways"]:
                self.out.setdefault(frm, []).append({"from": frm, "to": to, "kind": "gate", "gate": "retiled", "at": at,
                                                     "map": r["map"], "needs": r["needs"], "tiles": r["tiles"]})
        self.by_map: dict[str, list[str]] = {}
        for n in graph.nodes:
            self.by_map.setdefault(n["map"], []).append(n["id"])
        # outdoor maps (towns, cities, routes) are the ones joined by map connections; interiors only by warps
        self.outdoor = {e[k].split(":")[0] for e in graph.edges if e["kind"] == "connection" for k in ("from", "to")}

    @classmethod
    def load(cls, extracted_dir) -> "Nav":
        from pathlib import Path

        d = Path(extracted_dir)
        g = Graph.from_json(json.loads((d / "world_graph.json").read_text()))
        obstacles = {int(s["script"], 16): s["gate"] for s in g.notes.get("obstacle scripts", [])}

        def load(name, default):
            try:
                return json.loads((d / f"{name}.json").read_text())
            except (OSError, ValueError):
                return default

        ignore = {int(e["script"], 16) for e in load("script_events", [])
                  if e.get("type") == "item_ball" and e.get("script")}
        from pipeline.world.place_names import load as load_names

        named = load_names(d)       # an indoor map's derived name ("Rustboro City: Gym"), else its section name
        areas = real_tables(load("areas", {})).get("areas") or []
        places = (load("places", {}) or {}).get("places", [])
        nav = cls(g, obstacles, ignore, {k: v["name"] for k, v in named.items()}, {a["id"]: a for a in areas}, places,
                  load("flag_setters", {}))
        nav.towns = {k: v["town"] for k, v in named.items()}
        nav.inner = {k: v["root"] for k, v in named.items() if v.get("root")}
        for k, recs in (load("triggers", {}) or {}).items():
            for r in recs:
                nav.triggers.setdefault(k, {}).setdefault(tuple(r["at"]), []).append(r)
        nav.gates = load("rotating_gates", {}) or {}
        nav.stale = g.notes.get("region_rules", 0) < REGION_RULES
        return nav

    # -- planning
    def search(self, start: str, goals: set[str], is_open, slides=None, at=None, loose: int = 0) -> tuple[float, list[dict]] | None:
        """Cheapest edge list from `start` to any goal node over the edges `is_open` lets through. With `slides` (Slides)
        a map with ice is searched by (node, tile stood on): `at`, then where each leg lands; `loose`: Slides.passes."""
        tie = count()
        s0 = (start, at)
        best = {s0: 0.0}
        parent: dict[tuple, tuple[tuple, dict]] = {}
        heap = [(0.0, next(tie), s0)]
        while heap:
            c, _, st = heapq.heappop(heap)
            if c > best.get(st, float("inf")):
                continue
            u, pos = st
            if u in goals and (slides is None or slides.ends(pos, u, loose)):
                path = []
                while st in parent:
                    st, e = parent[st]
                    path.append(e)
                return c, path[::-1]
            for e in self.out.get(u, ()):
                if not is_open(e):
                    continue
                ok, to = slides.passes(pos, e, loose) if slides else (True, None)
                if not ok:
                    continue
                if e["kind"] != "gate":
                    w = EDGE_COST[e["kind"]]
                elif e["gate"] in (None, "ledge", "slope", "current"):
                    w = EDGE_COST[e["gate"]]
                else:
                    w = GATE_COST
                nc = c + w
                nxt = (e["to"], to)
                if nc < best.get(nxt, float("inf")):
                    best[nxt] = nc
                    parent[nxt] = (st, e)
                    heapq.heappush(heap, (nc, next(tie), nxt))
        return None

    def check(self, edge: dict, gates: GateView) -> tuple[bool, str | None]:
        """gates.check, plus: a non-Surf gate from land onto water would be walked into the sea (reach.py adds Surf).
        Emerging (a dive from the underwater floor) lands surfing."""
        if edge["kind"] == "gate" and edge["gate"] not in (None, "surf", "dive") \
                and (self.nodes[edge["from"]]["kind"], self.nodes[edge["to"]]["kind"]) == ("land", "water"):
            return False, "leads onto water: needs Surf after the obstacle, not supported yet"
        return gates.check(edge)

    def plan(self, start: str, goals: set[str], gates: GateView, after: dict | None = None) -> dict:
        """{legs, cost} or {no_path: True, closed: [...], reason}. `closed` names the gates that stand between
        the player and the goal (the cheapest route that would exist with every gate open), and the legs no slide on ice
        gets to the end of (Slides.why). The way starts on the player's tile, or where the edge `after` lands."""
        sl = gates.slides
        at = None if sl is None else sl.arrive(after) if after else sl.here

        def cheapest(is_open, *loose):
            """The cheapest way over plain floor; one that meets ice is searched again with the slides."""
            r = self.search(start, goals, is_open)
            if r is None or sl is None or not sl.icy(at, r[1]):
                return r
            return next((f for n in loose if (f := self.search(start, goals, is_open, sl, at, n)) is not None), None)

        r = cheapest(lambda e: self.check(e, gates)[0], 0)
        if r is not None:
            return {"cost": r[0], "edges": r[1]}
        # a leg an object stops may open as a gate does, so it goes before one the ice itself never allows
        free = cheapest(lambda e: e["gate"] != "strength" or e.get("pushes"), 1, 2) or cheapest(lambda e: True, 1, 2)
        closed = []
        if free is None:
            if (c := sl and sl.off_floor(at, start, gates)) is None:
                return {"no_path": True, "closed": [],
                        "reason": "no route in the world graph, even with every gate open"}
            closed.append(c)
        for e in free[1] if free else ():
            ok, why = self.check(e, gates)
            walked, to = sl.leg(at, e) if sl else (True, None)
            if not ok:
                jams = e["gate"] == "strength" and not e.get("pushes")
                closed.append({"gate": gate_label(e), "map": e["map"], "at": e.get("obstacle", e["at"]) if jams else e["at"],
                               "why": why})
            elif not walked:
                closed.append(sl.why(at, e, gates))
            start, at = e["to"], to
        if free and sl and not sl.ends(at, start):
            closed.append(sl.why(at, sl.last(start), gates))
        return {"no_path": True, "closed": closed,
                "reason": "closed by: " + "; ".join(f"{c['gate']} at {c['map']} {tuple(c['at'])} ({c['why']})"
                                                    for c in closed)}

    # -- targets
    def resolve(self, target) -> dict:
        """{maps: set of "g.n", tile: (x, y) | None, label} or {error, did_you_mean}."""
        if isinstance(target, str):
            t = target.strip()
            m = re.fullmatch(r"(\d+)\.(\d+)", t)
            if m:
                target = [int(m.group(1)), int(m.group(2))]
            else:
                return self._resolve_name(t)
        if isinstance(target, (list, tuple)) and len(target) in (2, 4) and all(isinstance(v, int) for v in target):
            key = f"{target[0]}.{target[1]}"
            if key not in self.by_map:
                return {"error": f"no map {key} in the world graph"}
            tile = (target[2], target[3]) if len(target) == 4 else None
            nm = self.map_names.get(key)
            return {"maps": {key}, "tile": tile, "label": f"{key}" + (f" ({nm})" if nm else "")
                    + (f" tile {tile}" if tile else "")}
        return {"error": "target must be a name, an area id, \"g.n\", [group, num] or [group, num, x, y]"}

    def _resolve_place(self, want: str) -> dict | None:
        """"pokemon center" / "mart" (nearest of all) or "<town> pokemon center" / "<town> mart"; None when
        `want` is not a place phrase."""
        m = BARE_PLACE_RE.fullmatch(want) or PLACE_RE.fullmatch(want)
        if not m:
            return None
        kind = "pokemon_center" if m.group("center") else "mart"
        town = (m.groupdict().get("town") or "").strip()
        # a stall's street map is no place to arrive at: travel to a mart means a building (buy walks to a stall)
        of_kind = [p for p in self.places if p["kind"] == kind and p["map"] in self.by_map and not p.get("outdoor")]
        word = "Pokémon Center" if kind == "pokemon_center" else "Mart"
        if not of_kind:
            return {"error": f"no {word} in the world graph (extracted/places.json is missing or has none)"}
        if town:
            hits = match_towns(town, (p["town"] for p in of_kind))
            if len(hits) > 1:
                return {"error": f"{town!r} matches several towns: pass one of `candidates`", "candidates": hits}
            of_kind = [p for p in of_kind if hits and p["town"] == hits[0]]
            if not of_kind:
                towns = sorted({p["town"] for p in self.places if p["kind"] == kind and not p.get("outdoor")})
                return {"error": f"no {word} in {town!r}", "did_you_mean": difflib.get_close_matches(
                    town, [_norm(t) for t in towns], n=5, cutoff=0.5), "towns": towns}
        maps = {p["map"] for p in of_kind}
        return {"maps": maps, "tile": None, "label": f"{(of_kind[0]['town'] + ' ') if town else 'nearest '}{word}",
                "places": of_kind}

    def _resolve_name(self, name: str) -> dict:
        want = _norm(name)
        placed = self._resolve_place(want)
        if placed is not None and "error" not in placed:
            return placed
        cands: dict[str, set[str]] = {}
        shown: dict[str, str] = {}
        for a in self.areas.values():
            maps = {m for m in a.get("maps", []) if m in self.by_map}
            if maps:
                cands.setdefault(_norm(a["id"]), set()).update(maps)
                cands.setdefault(_norm(a["name"]), set()).update(maps)
                shown.setdefault(_norm(a["name"]), a["name"])
        for key, nm in self.map_names.items():
            if nm and key in self.by_map:
                cands.setdefault(_norm(nm), set()).add(key)
                shown.setdefault(_norm(nm), nm)
        if want in cands:
            # a town or route name means its outdoor map, not the houses that share its name (a cave keeps all floors)
            return {"maps": (cands[want] & self.outdoor) or cands[want], "tile": None, "label": name}
        # forgiving: every word given is in one name ("Rustboro Gym" -> "Rustboro City: Gym")
        words = set(want.split())
        hits = {k: frozenset(v) for k, v in cands.items() if words and words <= set(k.split())}
        # else the last word may be cut ("Devon Corp" -> "Rustboro City: Devon Corporation"); a number never is
        *whole, last = want.split() or [""]
        by_start = not hits and bool(last) and not last.isdigit()
        if by_start:
            hits = {k: frozenset(v) for k, v in cands.items() if set(whole) <= set(k.split())
                    and any(w.startswith(last) for w in k.split())}
        # a building and its own inner rooms are one target: the building
        outer = {k: v for k, v in hits.items() if not v <= self.inner.keys()}
        if len(outer) == 1 and all(self.inner[m] == shown.get(k) for k in outer for v in hits.values()
                                   if v <= self.inner.keys() for m in v):
            hits = outer
        if len(set(hits.values())) == 1:
            k, maps = next(iter(hits.items()))
            return {"maps": (set(maps) & self.outdoor) or set(maps), "tile": None, "label": shown.get(k, name)}
        if hits:
            key = "did_you_mean" if by_start else "candidates"
            return {"error": f"{name!r} matches several places: pass one of `{key}`",
                    key: sorted({shown.get(k, k) for k in hits})[:10]}
        if placed is not None:
            return placed
        out = {"error": f"unknown place {name!r}",
               "did_you_mean": difflib.get_close_matches(want, list(cands), n=5, cutoff=0.5)}
        # a query word found in one town's name only ("rustboro", not "city") names that town: list its buildings
        towns = {t for t in self.towns.values() if t}
        named = {t for w in words if len(hit := [t for t in towns if w in _norm(t).split()]) == 1 for t in hit}
        if len(named) == 1:
            t = named.pop()
            names = sorted(nm for k, nm in self.map_names.items() if self.towns.get(k) == t
                           and nm != t and k in self.by_map and k not in self.inner)
            out["buildings"] = names[:BUILDINGS_LISTED]
            if len(names) > BUILDINGS_LISTED:
                out["buildings_not_listed"] = len(names) - BUILDINGS_LISTED
        return out


# -- executor side ------------------------------------------------------------------------------

def _region_at(label, here: tuple[int, int], elev: int | None = None) -> int | None:
    """The region of `here` (on a bridge tile, the one of the player's elevation `elev`), or of the nearest labelled
    tile within 2 (a warp tile or a doormat the flood fill left out)."""
    if here in label:
        return region_at(label, here, elev)
    for r in (1, 2):
        for dx in range(-r, r + 1):
            for dy in range(-r, r + 1):
                if (here[0] + dx, here[1] + dy) in label:
                    return label[(here[0] + dx, here[1] + dy)]
    return None


def _label(leg: dict) -> dict:
    return {k: leg[k] for k in ("kind", "gate", "map", "at", "from", "to")}


def _template_objs(s, world) -> list[Obj]:
    """A map ahead's objects from its ROM templates, at their template tiles (a wanderer too): absent when the hide
    flag is set in the live flags, present when it is clear or unreadable."""
    return [Obj(t.local_id, t.x, t.y, t.elevation, t.graphics_id, False)
            for t in world.map.objects if not (t.flag_id and s.flag(t.flag_id))]


class Slides:
    """Which legs of a plan walk_to can walk inside the maps that hold ice: its own planner (plan_path: a press slides him
    on), from the tile the leg before lands on. The stored graph's regions take ice as plain floor. A place is (map key,
    tile, elevation, on the room in memory), None on a map without ice or where the landing tile is not known (a story
    script, a field move onto water, a ride): the legs from there are judged once he stands there.
    shortcut: the way over a retiled gate or a Mach Bike dash on ice is not judged; add it if a ROM has one."""

    UNJUDGED = ("surf", "waterfall", "whirlpool", "dive", "current", "mach", "retiled")

    def __init__(self, ex, s, world):
        self.ex, self.s, self.world = ex, s, world
        self.goal: tuple | None = None      # (map key, tile) the trip ends on; None: anywhere on the target map
        self.key = f"{s.map_group}.{s.map_num}"
        self.here = (self.key, (s.x, s.y), s.elevation, True) if _has_ice(world) else None
        self.rooms: dict = {}
        self.legs: dict = {}

    def icy(self, at, edges) -> bool:
        """A way from `at` over `edges` stands on a map with ice."""
        return at is not None or any(self.ex._ice_map(e["to"].split(":")[0]) for e in edges)

    def room(self, key: str, live: bool) -> tuple:
        """(World, objects): the room in memory, or the ROM's layout with the objects the flags show now."""
        if (key, live) not in self.rooms:
            w = self.world if live else self.ex._map_world(key)
            self.rooms[key, live] = w, (self.ex._known_objects(w, self.s) if live else _template_objs(self.s, w))
        return self.rooms[key, live]

    def walk(self, at, tile, swim: bool, objs=None):
        """The place walk_to(tile) from `at` ends on, or None. A way over a warp that takes him is no way."""
        key, start, elev, live = at
        w, known = self.room(key, live)
        crossed: list = []
        if plan_path(w, start, elev, tile, known if objs is None else objs, swim=swim, crossed=crossed) is None:
            return None
        taken = {(x.x, x.y) for x in warps(w) if B.arrow_warp_dir(w.behavior(x.x, x.y)) is None}
        if any(c[:2] in taken for c in crossed[:-1]):
            return None
        el = w.tile(*tile)[2]
        return key, tile, el if el != 15 else crossed[-1][2] if crossed else elev, live

    def arrive(self, e: dict):
        """The place a warp or connection edge lands on."""
        if not self.ex._ice_map(e["to"].split(":")[0]):
            return None
        got = self.ex._arrival(self.room(e["map"], e["map"] == self.key)[0], e, tuple(e["at"]))
        if not isinstance(got, tuple):
            return None
        key, w, tile = got
        el = w.tile(*tile)[2]
        return key, tile, 0 if el == 15 else el, False

    def leg(self, at, e: dict) -> tuple[bool, tuple | None]:
        """(a walk crosses edge `e` from `at`, the place after it)."""
        k = (at, e["from"], e["to"], e["kind"], e["gate"], tuple(e["at"]))
        if k not in self.legs:
            end = None if at is None or e["gate"] in self.UNJUDGED or is_ride(e) else self._end(at, e)
            ok = end is not None or at is None or e["gate"] in self.UNJUDGED or is_ride(e)
            self.legs[k] = ok, self.arrive(e) if e["kind"] in ("warp", "connection") else \
                end if e["kind"] == "gate" else None
        return self.legs[k]

    def _end(self, at, e):
        """Where the walks of _do_edge over `e` end: at its tile, then past the gate; None when one of them has no way."""
        swim = self.ex._nav().nodes[e["from"]]["kind"] == "water"
        if e["gate"] == "prompt_door":
            return next((p for t in self.ex._door_fronts(e) if (p := self.walk(at, t, swim))), None)
        objs = self._open(at, e)
        if e["gate"] != "ledge":
            at = self.walk(at, tuple(e["at"]), swim, objs)
        if e["kind"] != "gate" or at is None:
            return at
        return next((p for t in self.ex._far_side(e) if (p := self.walk(at, t, swim, objs))), None)

    def _open(self, at, e) -> list:
        """The room's objects without the gate's own: gone once it is open."""
        w, known = self.room(at[0], at[3])
        flags = {int(g.split(":")[1]) for g in (str(e["gate"]), *e.get("also", ())) if g.startswith(("flag_clear:", "item_ball:"))}
        own = {o.local_id for o in w.map.objects if o.flag_id in flags or [o.x, o.y] == e.get("obstacle")}
        return [o for o in known if o.local_id not in own]

    def _stuck(self, at, e) -> tuple[tuple, tuple]:
        """(place, tile) of the walk of _end that has no way: to the edge's tile, or on from there past the gate."""
        tile = tuple(e["at"])
        if e["gate"] == "prompt_door":
            return at, next(iter(self.ex._door_fronts(e)), tile)
        if e["kind"] == "gate" and (far := self.ex._far_side(e)):
            on = at if e["gate"] == "ledge" else self.walk(at, tile, self.ex._nav().nodes[e["from"]]["kind"] == "water",
                                                           self._open(at, e))
            if on is not None:
                return on, far[0]
        return at, tile

    def last(self, node: str) -> dict:
        """The walk to the goal tile, as an edge."""
        return {"from": node, "to": node, "kind": "tile", "gate": None, "map": self.goal[0], "at": list(self.goal[1])}

    def passes(self, at, e, loose: int = 0) -> tuple[bool, tuple | None]:
        """leg, also through one that has no way: 1, when objects are why (_objects); 2, any."""
        ok, to = self.leg(at, e)
        return ok or loose == 2 or (loose == 1 and any(self._objects(at, e))), to

    def ends(self, at, node: str, loose: int = 0) -> bool:
        """The goal tile, if one is named, is walked to from `at`."""
        return self.goal is None or at is None or self.passes(at, self.last(node), loose)[0]

    def _objects(self, at, e) -> tuple[list, list]:
        """(the never-moving objects in the way of the walk that has no way (_stuck), the ones a flag hides now that a slide
        there needs to stop against): template objects, both empty when no object is why."""
        k = ("objects", at, e["to"], e["kind"], e["gate"], tuple(e["at"]))
        if k not in self.legs:
            (w, _), known = self.room(at[0], at[3]), self._open(at, e)
            at, tile = self._stuck(at, e)
            by_id = {o.local_id: o for o in w.map.objects}
            swim, crossed = self.ex._nav().nodes[e["from"]]["kind"] == "water", []
            still = still_objects(w, known)
            if plan_path(w, at[1], at[2], tile, [], swim=swim, crossed=crossed) is not None:
                on = {c[:2] for c in crossed}
                self.legs[k] = [by_id[i] for t, i in still.items() if t in on], []
            else:
                gone = hidden_objects(w, self.s)
                way = lambda more: self.walk(at, tile, swim, [*known, *more])     # noqa: E731
                need = [o for o in gone if way([x for x in gone if x is not o]) is None] if gone and way(gone) else []
                self.legs[k] = [], [by_id[o.local_id] for o in need or gone] if gone and way(gone) else []
        return self.legs[k]

    def why(self, at, e, gates) -> dict:
        """The `closed` entry of a leg with no way: the object in it (gate as the graph names it), else the ice."""
        k = ("why", at, e["to"], e["kind"], e["gate"], tuple(e["at"]))
        if k not in self.legs:
            self.legs[k] = self._why(at, e, gates)
        return self.legs[k]

    def _why(self, at, e, gates) -> dict:
        from pipeline.exec.executor import _why_unreachable

        block, need = self._objects(at, e)
        known = self._open(at, e)
        nav, ((key, start, elev, live), tile) = self.ex._nav(), self._stuck(at, e)
        w = self.room(key, live)[0]
        way = f"on the way from {start} to {tile}"
        if block:
            o = block[0]
            here = next((list(t) for t, i in still_objects(w, known).items() if i == o.local_id), [o.x, o.y])
            if nav.obstacles.get(o.script) == "strength":
                gate, why = "strength", CLOSED_ALWAYS["strength"]
            elif nav.obstacles.get(o.script):
                gate, why = nav.obstacles[o.script], f"{OBSTACLE_KIND[nav.obstacles[o.script]]} (object local id {o.local_id})"
            elif o.flag_id:
                gate, why = f"flag_clear:{o.flag_id}", gates._flag_why(o.flag_id, {"map": key, "at": here})
            else:
                gate, why = "object", f"object local id {o.local_id}, which never moves, stands there"
            far = "" if not live or in_window(start, *here) else ("; that is its place in the ROM, too far off to be seen now: "
                                                                  "walk nearer to check")
            return {"gate": gate, "map": key, "at": here, "why": f"{why}; it stands {way}{far}"}
        if need:
            pushed = {o.graphics_id: m for m in {f.split(":")[0] for f, es in nav.out.items() if any(
                          x["kind"] == "warp" and x["to"].split(":")[0] == key for x in es)}
                      for o in self.ex._map_world(m).map.objects if nav.obstacles.get(o.script) == "strength"}
            boulder = next((pushed[o.graphics_id] for o in need if o.graphics_id in pushed), None)
            why = ("no slide stops there without " + ", ".join(
                f"object local id {o.local_id} at ({o.x},{o.y}) (hidden now: story flag {o.flag_id} is set)" for o in need)
                + (f", which looks like the Strength boulders of map {boulder}, whose warps lead here" if boulder else ""))
            return {"gate": "ice", "map": key, "at": list(tile), "why": f"{why}; {way}"}
        swim, over = nav.nodes[e["from"]]["kind"] == "water", []
        if plan_path(w, start, elev, tile, known, swim=swim, crossed=over) is not None:     # walk() took it for no way
            on = next(c[:2] for c in over if c[:2] in {(x.x, x.y) for x in warps(w)} and B.arrow_warp_dir(w.behavior(*c[:2])) is None)
            return {"gate": "warp", "map": key, "at": list(on),
                    "why": f"every way there goes over the warp at {on}, which takes you off it; {way}"}
        level = w.tile(*tile)[2]
        if e["kind"] == "gate" and elev and level not in (0, 15, elev):
            return {"gate": "elevation", "map": key, "at": list(tile),
                    "why": f"past the gate {tile} lies at elevation {level}, you come at {elev}, and no way found joins them; {way}"}
        why = _why_unreachable(w, tile, swim,
                               e["kind"] != "tile" or tile in {(x.x, x.y) for x in warps(w)},
                               start=start, start_elev=elev, objects=known)
        up = plan_path(w, start, elev, tile, [], swim=swim, climb=True)
        return {"gate": "bike" if up is not None else "ice", "map": key, "at": list(tile), "why": f"{why}; {way}"}

    def off_floor(self, at, node: str, gates) -> dict | None:
        """The `closed` entry of a goal tile on the player's own map that no edge of the graph leads to, when an object or
        a tile only a bike crosses is why; None: walls (or not judged)."""
        if at is None or self.goal is None or self.goal[0] != at[0] or self.ends(at, node):
            return None
        c = self.why(at, self.last(node), gates)
        return c if c["gate"] == "bike" or any(self._objects(at, self.last(node))) else None


def _has_ice(world) -> bool:
    return any(world.map.behavior(m) == B.MB_ICE for m in {v & 0x3FF for v in world.grid})


class TravelMixin:
    """Expects Executor's client, profile, rom, world_cache, walk_to, interact, choose, _state and _item_table (ItemsMixin)."""

    _travel_nav: Nav | None = None
    _region_cache: dict | None = None
    _ice_maps: dict | None = None
    _map_infos: list | None = None
    _layout_table: int | None = None

    # -- environment (tests replace these)
    def _nav(self) -> Nav:
        if self._travel_nav is None:
            from pipeline import paths

            self._travel_nav = Nav.load(paths.rom_dir(self.profile.rom_id) / "extracted")
        return self._travel_nav

    def _events(self) -> list[dict]:
        """extracted/script_events.json, loaded once ([] when missing)."""
        if getattr(self, "_script_events", None) is None:
            from pipeline import paths
            try:
                ev = json.loads((paths.rom_dir(self.profile.rom_id) / "extracted" / "script_events.json").read_text())
            except (OSError, ValueError):
                ev = []
            self._script_events = ev if isinstance(ev, list) else ev.get("events", [])
        return self._script_events

    def _obstacle_scripts(self) -> dict[int, str]:
        try:
            return self._nav().obstacles
        except Exception:  # noqa: BLE001 - no world data: no obstacle known
            return {}

    def _what_is_on(self, key: str, t, w, flag=None) -> tuple[str, int, bool | None] | None:
        """(words, elevation, is an item: None when `flag` says it is taken) for an item ball or hidden item (script
        events) or an object (ROM template) on tile `t` of map `key` (World `w`), else None."""
        ev = next((e for e in self._events() if e.get("map") == key and (e.get("x"), e.get("y")) == tuple(t)
                   and e.get("type") in ("item_ball", "hidden_item")), None)
        o = next((o for o in w.map.objects if (o.x, o.y) == tuple(t)), None)
        elev = o.elevation if o else w.tile(*t)[2]
        if ev:
            name = ev.get("item_name") or "item (which one is not known)"
            words = f"the {name} item ball" if ev["type"] == "item_ball" else f"the hidden {name}"
            if flag and ev.get("flag") is not None and flag(ev["flag"]):
                return f"{words} once here is already taken", elev, None
            return words, elev, True
        if o is None:
            return None
        gate = self._obstacle_scripts().get(o.script)
        move = {g: m for m, g in GATE_BY_MOVE.items()}.get(gate)
        return (f"a {OBSTACLE_KIND[gate]} ({move}, object local id {o.local_id})" if gate in OBSTACLE_KIND
                else f"object local id {o.local_id}"), elev, False

    def _pickup_hint(self, key: str, tile, at=None, flag=None) -> tuple[str, tuple | None] | None:
        """(words, (tile to stand on, facing) or None) for what stands on `tile` (or an item next to it): the
        orthogonal tiles one stands on at its level (water only for a thing on water), the player's region first.
        `at`: (x, y, elevation) of a player on this map (then no tile in a pocket shut to him is named); `flag`: the
        state's flag test (a taken item is not there).
        None when nothing is there or no ROM map data."""
        try:
            (label, node_id), w = self._regions(key), self._map_world(key)
        except Exception:  # noqa: BLE001 - no ROM map data: the refusal says only what it said before
            return None
        what, t = self._what_is_on(key, tile, w, flag), tuple(tile)
        if what is not None and what[2] is None:
            return what[0], None
        if what is None:
            near = [(n, got) for dx, dy in DELTA.values() if w.on_map(*(n := (t[0] + dx, t[1] + dy)))
                    and (got := self._what_is_on(key, n, w, flag)) and got[2]]
            if not near:
                return None
            t, what = near[0]
        words, elev, _ = what
        mine = _region_at(label, at[:2], at[2]) if at else None
        faces = sorted(((t[0] - dx, t[1] - dy), d) for d, (dx, dy) in DELTA.items()
                       if (t[0] - dx, t[1] - dy) in label
                       and (not B.is_water(w.behavior(t[0] - dx, t[1] - dy)) or B.is_water(w.behavior(*t)))
                       and (elev in (0, 15) or w.tile(t[0] - dx, t[1] - dy)[2] in (0, 15, elev)))
        if at:
            faces.sort(key=lambda f: (mine not in regions_of(label, f[0]), abs(f[0][0] - at[0]) + abs(f[0][1] - at[1])))
        # a plain tile before one with a one-way edge (MB_IMPASSABLE_*), when both are there
        faces.sort(key=lambda f: any(w.behavior(*f[0]) in b for b in B._BLOCKED.values()))
        where = f"{words} is on {t}" if t == tuple(tile) else f"next to it, {words} is on {t}"
        if not faces:
            return f"{where}; no tile next to it to stand on at its level", None
        if at:      # not into a pocket walls close in, with no warp in it, no edge of the graph into it and the player outside
            from pipeline.exec.executor import _floor_around
            ways = {at[:2], *((p.x, p.y) for p in warps(w))}
            faces = [f for f in faces if ways & _floor_around(w, f[0])
                     or any(e["to"] in map(node_id, regions_of(label, f[0])) and e["from"] != e["to"]
                            for es in self._nav().out.values() for e in es)]
            if not faces:
                return f"{where}; walls close in every tile next to it, and no known way leads there", None
        more = "".join(f" (or {n}, interact('{d}'))" for n, d in faces[1:])
        return f"{where}: stand on {faces[0][0]} and interact('{faces[0][1]}'){more}", faces[0]

    def _graph_stale(self) -> bool:
        """The stored world graph was built with older region rules: its node ids do not match the live regions."""
        return getattr(self._nav(), "stale", False)

    def _source_for(self, key: str) -> MapSource:
        """MapSource of map `key` from the ROM: the grid the world graph was built from, so region numbers match
        the graph's node ids (the live grid differs once a script sets metatiles), from the layout the graph built it
        from (notes "layouts"). walk_to still steps on the live grid."""
        from pipeline.rom.extract.maps import list_maps
        from pipeline.world.graph import layout_table, map_source
        from pipeline.world.mapdata import map_format

        if self._map_infos is None:
            self._map_infos = list_maps(self.rom, self.profile)
        info = next(m for m in self._map_infos if f"{m.group}.{m.num}" == key)
        lid = self._nav().graph.notes.get("layouts", {}).get(key)
        fmt = map_format(self.profile)
        if lid is None:
            return map_source(self.rom, info, fmt=fmt)
        if self._layout_table is None:
            self._layout_table = layout_table(self.rom, [map_source(self.rom, m, fmt=fmt) for m in self._map_infos])
        return map_source(self.rom, info, lid, self._layout_table, fmt)

    def _map_world(self, key: str):
        """World of map `key` from the ROM grid: for planning walks on a map the player is not on."""
        from pipeline.world.graph import _make_world

        w = _make_world(self._source_for(key))
        w.map_group, w.map_num = map(int, key.split("."))      # its own map: its step triggers are looked up by it
        return w

    def _ice_map(self, key: str) -> bool:
        """The ROM's layout of map `key` holds ice, looked at once."""
        if self._ice_maps is None:
            self._ice_maps = {}
        if key not in self._ice_maps:
            try:
                self._ice_maps[key] = _has_ice(self._map_world(key))
            except Exception:  # noqa: BLE001 - no ROM map data: planned as floor, as the graph has it
                self._ice_maps[key] = False
        return self._ice_maps[key]

    def _known_objects(self, world, s) -> list[Obj]:
        """known_objects, where one too far away to be loaded counts as loaded (a sure wall) unless it may stand elsewhere:
        a script of its map moves it (graph notes, or no notes), or it is a trainer not known to be unbeaten, who may have
        walked up to the player and stays there until the map reloads. plan_path passes those when no other way is left."""
        known = known_objects(world, s)
        if all(o.loaded for o in known):
            return known
        try:
            moved = {*self._nav().graph.notes["objects moved by scripts"].get(f"{s.map_group}.{s.map_num}", ()),
                     *(t.local_id for t in world.map.objects if t.trainer_type and t.trainer_range
                       and ((tid := self._trainer_id(t.script)) is None or s.trainer_beaten(tid) is not False))}
        except Exception:  # noqa: BLE001 - no world graph: any of them may have moved
            return known
        return [o if o.loaded or o.local_id in moved else replace(o, loaded=True) for o in known]

    def _regions(self, key: str):
        """(label {(x, y): region idx}, node id fn) of a map, from the ROM grid, cached."""
        if self._region_cache is None:
            self._region_cache = {}
        if key not in self._region_cache:
            nav = self._nav()
            self._region_cache[key] = map_regions(self._source_for(key), nav.obstacles, nav.ignore,
                                                  nav.graph.notes.get("objects moved by scripts"),
                                                  nav.graph.notes.get("step trigger gates"))
        return self._region_cache[key]

    def _gate_view(self, state) -> GateView:
        """Badges and HM items right now. A pocket that can not be read makes the HM unknown (None)."""
        badges = set(state.badges) if state.badges is not None else None
        hm: dict[str, bool | None] = {}
        knows: dict[str, bool | None] = {}
        can: dict[str, bool | None] = {}
        hm_badges = field_move_badges(self.profile)
        items = self._item_table()
        try:
            from pipeline.state.bag import pocket_flags, read_bag

            bag = read_bag(self.client, self.profile, items)
            pocket = bag.get("TM/HM")
            unverified = pocket_flags(self.profile).get("TM/HM", False)
            flags = pocket_flags(self.profile)
            read = {n: rows for n, rows in bag.items() if isinstance(rows, list) and not flags.get(n, False)}
            keys = {r["id"] for rows in read.values() for r in rows} if read else None
            unread = {it["id"] for it in items.values() if "id" in it and it.get("pocket") not in read}
        except Exception:  # noqa: BLE001 - no bag reader: every HM stays unknown
            pocket, unverified, keys, unread = None, True, None, set()
        known = isinstance(pocket, list) and not unverified
        have = {r["id"] for r in pocket} if known else set()
        rule = field_move_rule(self.profile)
        ls = getattr(self, "_fly_learnsets", dict)() if rule == "hm_can_learn" and state.party else {}   # FlyMixin's
        for it in items.values():
            mv = it.get("tm_move_name")
            if mv in hm_badges and str(it.get("name", "")).lower().startswith("hm"):
                hm[mv] = (it["id"] in have) if known else None
                knows[mv] = any(not m.is_egg and it.get("tm_move") in m.moves for m in state.party) if state.party else None
                if knows[mv] is not None:       # knows it, or its species' learnset has the move as a TM/HM (D-320)
                    can[mv] = knows[mv] or (any(not m.is_egg and it.get("tm_move") in (ls.get(str(m.species)) or {})
                                                .get("tm", ()) for m in state.party) if ls else None)
        read = len(state.flags or b"")      # an unread flag is None (falsy, as before; a var_when check needs it read)
        try:        # the player's map as it is now: a warp event no step takes yet (a door a script places later) is shut
            world = self.world_cache.get(self.client, self.profile, self.rom, state)
            live = (f"{state.map_group}.{state.map_num}", {(w.x, w.y) for w in warps(world)})
            slides = Slides(self, state, world)
        except Exception:  # noqa: BLE001 - no live grid: the graph's warps as stored
            live = slides = None
        return GateView(badges, hm, lambda n: state.flag(n) if read > n // 8 else None, self._nav().flag_setters, keys,
                        {it["id"]: it["name"] for it in items.values() if "id" in it and it.get("name")}, unread,
                        var=map_var(state), hm_badges=hm_badges, rule=rule,
                        rules=field_moves(self.profile).get("rules") or {}, party_knows=knows,
                        badge_only={r["move"] for r in self._nav().graph.notes.get("obstacle scripts", ())
                                    if r["check"] is None},
                        party_can=can,
                        trainer_beaten=state.trainer_beaten, trainer_name=self._trainer_where, live_warps=live,
                        slides=slides)

    def _trainer_where(self, tid: int) -> str:
        """Trainer `tid` in words: class and name (trainers.json), its id, and the tile of the object whose
        trainerbattle names it, on the maps trainers.json places it."""
        who = f"{self._trainer_info(tid)['trainer']} (trainer {tid})"
        for key in (getattr(self, "_trainers", None) or {}).get(tid, {}).get("maps", []):
            try:
                o = next((o for o in self._source_for(key).md.objects if self._trainer_id(o.script) == tid), None)
            except Exception:  # noqa: BLE001 - map not readable: the name alone
                o = None
            if o is not None:
                return f"{who} at ({o.x},{o.y}) of map {key}"
        return who

    # -- step triggers
    def _step_triggers(self, s) -> tuple[dict, dict]:
        """(this map's triggers.json records by tile, the {tile: elevations} plan_path costs), without the triggers whose
        variable reads off (live_triggers). The bag is read only when a push-back here needs an item. ({}, {}) without
        extracted world data: the walk is as before."""
        key = f"{s.map_group}.{s.map_num}"
        try:
            recs = live_triggers(getattr(self._nav(), "triggers", {}).get(key, {}), map_var(s, key))
        except Exception:  # noqa: BLE001 - no world graph or triggers.json: no triggers known
            return {}, {}
        keys = None
        if any(r["item"] is not None for rs in recs.values() for r in rs):
            try:
                keys = self._gate_view(s).key_items
            except Exception:  # noqa: BLE001 - an unread bag: every item push-back costs
                pass
        return recs, trigger_costs(recs, keys)

    def _room_changers(self, s, world, swim: bool = False) -> str:
        """What to add to a refusal: the step triggers that put tiles in this room when stepped on now (a bridge that
        appears), each script by the nearest of its tiles a walk reaches; "" when there is none.
        shortcut: which tiles they put is not looked at, so no way is planned over them; model them as `retiled` ways
        whose step comes first when a trip needs several rooms like this."""
        key, here = f"{s.map_group}.{s.map_num}", (s.x, s.y)
        var = map_var(s, key)
        try:
            recs = getattr(self._nav(), "triggers", {}).get(key, {})
        except Exception:  # noqa: BLE001 - no world graph or triggers.json: no triggers known
            return ""
        live = [r for rs in recs.values() for r in rs
                if any(b.get("setmetatile") for b in r["branches"]) and trigger_runs(r, var)]
        near: dict[str, dict] = {}
        for r in sorted(live, key=lambda r: abs(r["at"][0] - s.x) + abs(r["at"][1] - s.y)):
            at = tuple(r["at"])
            if r["script"] not in near and at != here and plan_path(
                    world, here, s.elevation, at, self._known_objects(world, s), swim=swim) is not None:
                near[r["script"]] = r
        return "".join(f"; {trigger_view(r, self._item_name)['what']} (true now): that may open the way, and "
                       f"walk_to({r['at'][0]}, {r['at'][1]}) gets there" for r in list(near.values())[:3])

    def _item_name(self, i: int) -> str:
        try:
            return self._item_table().get(i, {}).get("name") or f"item {i}"
        except Exception:  # noqa: BLE001 - no item table: the id
            return f"item {i}"

    def _trigger_on(self, recs: dict, tiles, elevation: int, moving: bool = False) -> dict | None:
        """trigger_view of the step trigger on the first of `tiles` (in order) with one that fires at `elevation` (and
        moves the player on some branch when `moving`): a costed kind first; the other records firing on that tile are
        named in its `what`. None without one."""
        def fit(r):
            return not moving or any(b.get("moves_player") for b in r["branches"])

        for t in tiles:
            rs = [r for r in recs.get(tuple(t), ()) if fires(r, elevation)]
            if any(fit(r) for r in rs):
                rs.sort(key=lambda r: (not fit(r), r["kind"] not in COSTLY_TRIGGERS))
                v, *others = trigger_views(rs, self._item_name)
                for o in others:
                    v["what"] += "; also " + o["what"]
                return v
        return None

    def _triggers_crossed(self, recs: dict, crossed) -> list[dict]:
        """trigger_views of the costed step trigger (COSTLY_TRIGGERS kinds) a planned way enters at its elevation
        ((x, y, elevation) per tile), every record on a tile."""
        out: dict = {}
        for x, y, el in crossed:
            rs = out.setdefault((x, y), [])
            rs += [r for r in recs.get((x, y), ()) if fires(r, el) and r["kind"] in COSTLY_TRIGGERS and r not in rs]
        return [v for rs in out.values() for v in trigger_views(rs, self._item_name)]

    # -- locating
    def _locate(self, state, world) -> str | None:
        """The stored node of the player's tile; off every ROM region, the nearest labelled tile's node only when the
        live grid joins the player to it (a live region that joins two nodes, a sealed pocket or an unread room is not
        placed)."""
        label, node_id = self._regions(f"{state.map_group}.{state.map_num}")
        i = _region_at(label, (state.x, state.y), state.elevation)
        if i is None or (state.x, state.y) in label:
            return None if i is None else node_id(i)
        live = self._live_nodes(state, world)
        return node_id(i) if live == {node_id(i)} else None      # an unread room (None) places nothing

    def _live_label(self, s, world) -> dict | None:
        """The player's map's regions on the LIVE grid (the grid walk_to steps on), labelled as the graph labels the
        ROM grid; None when the live grid can't be read."""
        nav = self._nav()
        try:
            gw = world.grid_width
            grid = [world.grid[(y + MAP_OFFSET) * gw + x + MAP_OFFSET] for y in range(world.height) for x in range(world.width)]
            live, _ = map_regions(MapSource(f"{s.map_group}.{s.map_num}", world.map, grid), nav.obstacles, nav.ignore,
                                  nav.graph.notes.get("objects moved by scripts"), nav.graph.notes.get("step trigger gates"))
        except Exception:  # noqa: BLE001 - no live grid to read: the live view adds nothing
            return None
        return live

    def _live_nodes(self, s, world) -> set[str] | None:
        """The stored graph's nodes of this map that share tiles with the player's region on the LIVE grid (a script may
        have opened or closed tiles since the ROM layout the graph was built from). None when the live grid can't be read."""
        key = f"{s.map_group}.{s.map_num}"
        if (live := self._live_label(s, world)) is None:
            return None
        mine = _region_at(live, (s.x, s.y), s.elevation)
        label, node_id = self._regions(key)
        return {node_id(region_at(label, t, e)) for t, e, i in label_states(live) if i == mine and t in label} \
            if mine is not None else set()

    def _flagged_blockers(self, blocked_by, gates) -> list[dict]:
        """[{gate, at, why}] for each bumped object whose template a story flag hides (gate flag_clear:<n>): what is in
        the way and what removes it (flag_setters' wording); a flag that already reads set says the object stays until
        the map is loaded again."""
        s = self._state()
        key = f"{s.map_group}.{s.map_num}"
        try:
            temps = {o.local_id: o for o in self.world_cache.get(self.client, self.profile, self.rom, s).map.objects}
        except Exception:  # noqa: BLE001 - no room read: nothing to name
            return []
        out = []
        for b in blocked_by:
            t = None if b.get("follower") else temps.get(b["local_id"])
            if t is None or not t.flag_id:
                continue
            edge = {"map": key, "at": b["at"]}
            why = (gates._flag_why(t.flag_id, edge) if not s.flag(t.flag_id) else
                   f"object local id {t.local_id} is hidden by story flag {t.flag_id}, which reads set: it stays until "
                   "the map is loaded again (leave and come back)")
            out.append({"gate": f"flag_clear:{t.flag_id}", "at": b["at"], "why": why})
        return out

    def _closed_cells(self, nav, s, world) -> frozenset:
        """Blocked edges into the tiles of this map's objects a story flag still shows (flag reads clear) when the stored
        graph gates a way on that flag (flag_clear:<n>): such an object (one a script moves too) may stand there."""
        key = f"{s.map_group}.{s.map_num}"
        shut = {int(e["gate"].split(":")[1]) for n in nav.by_map.get(key, ()) for e in nav.out.get(n, ())
                if str(e["gate"]).startswith("flag_clear:") and not s.flag(int(e["gate"].split(":")[1]))}
        tiles = {(o.x, o.y) for o in world.map.objects if getattr(o, "flag_id", 0) in shut} if shut else set()
        return frozenset(((x - dx, y - dy), d) for x, y in tiles for d, (dx, dy) in DELTA.items())

    def _live_exit(self, nav, s, world, goal_nodes, gates, gates_known=False) -> tuple[dict | None, list, dict | None]:
        """(the warp edge of this map the live grid reaches whose far side has an open plan to the goal, the cheapest
        by steps there plus that plan's cost, one that comes back into the player's own live region last; the open warps' tiles the live grid does not reach (at most 4, nearest
        first); the far side's failed plan of the nearest reached warp whose way a gate closes, else None, and None
        without a look when `gates_known` (the caller's own plan already names its closed gates)). Presses nothing."""
        key = f"{s.map_group}.{s.map_num}"
        ways: dict = {}
        for n in nav.by_map.get(key, ()):
            for e in nav.out.get(n, ()):
                if e["kind"] == "warp" and tuple(e["at"]) not in ways:
                    ways[tuple(e["at"])] = (e, nav.plan(e["to"], goal_nodes, gates, after=e))
        best, tried, shut = None, [], None
        joined = self._live_nodes(s, world) or ()
        shut_cells = self._closed_cells(nav, s, world)     # the stored graph's closed story gates stay closed here
        for at, (e, plan) in sorted(ways.items(), key=lambda w: abs(w[0][0] - s.x) + abs(w[0][1] - s.y)):
            if plan.get("no_path") and (gates_known or shut is not None or not plan["closed"]):
                continue
            path = plan_path(world, (s.x, s.y), s.elevation, at, self._known_objects(world, s), swim=nav.nodes[e["from"]]["kind"] == "water",
                             blocked_edges=shut_cells)
            if path is None:
                if not plan.get("no_path"):
                    tried.append(list(at))
            elif plan.get("no_path"):
                shut = plan
            else:
                rank = (any(x["to"] in joined for x in (e, *plan["edges"])), len(path) + plan["cost"])
                if best is None or rank < best[0]:
                    best = (rank, e)
        return (best[1] if best else None), tried[:4], shut

    def _still_blockers(self, nav, s, world, tiles, here) -> list[dict]:
        """The objects that never move (walls for the planner) standing on the live way to the first of `tiles` the live
        grid reaches only without them: [{local_id, name, kind, at, talk_from, facing, beaten (trainers)}], [] when none. Presses nothing."""
        from pipeline.exec.executor import _path_runs
        if not tiles:
            return []
        known = self._known_objects(world, s)
        still = still_objects(world, known)
        moving = [o for o in known if (o.x, o.y) not in still]
        swim = here is not None and nav.nodes[here]["kind"] == "water"
        for at in tiles:
            path = plan_path(world, (s.x, s.y), s.elevation, tuple(at), moving, swim=swim,
                             blocked_edges=self._closed_cells(nav, s, world))
            if path is None:
                continue
            rows = {r["id"]: r for r in self.room_objects(s)} if hasattr(self, "room_objects") else {}  # Executor's
            out, frm = [], (s.x, s.y)
            for t, d in ((t, d) for run, d in zip(_path_runs(world, (s.x, s.y), path), path) for t in run):
                stand, frm = frm, t
                if (lid := still.get(t)) is not None:
                    row = rows.get(lid, {})
                    if row.get("kind") == "whirlpool":      # its closed gate says what it needs
                        continue
                    out.append({"local_id": lid, "name": row.get("trainer") or f"object local id {lid}"
                                + (f" ({row['kind']})" if row.get("kind") else ""), "kind": row.get("kind"),
                                "at": list(t), "talk_from": list(stand), "facing": d,
                                **({"beaten": row["beaten"]} if "beaten" in row else {})})
            if out:
                return out
        return []

    # -- the tool
    def _run_wild(self, r: dict) -> dict | str:
        """on_wild="run": run from the wild battle the walk `r` met when the rules judge it no area's one chance
        (WILD_RUN_VERDICTS), never a shiny (or an unread one) or a double. The `wild_runs` entry, else why not."""
        verdict = (self._part("travel_to", {}, r) or {}).get("verdict")    # the recorder judges the encounter now
        st = self._state()
        foe = (getattr(st, "enemy_party", None) or [None])[0]
        if verdict not in WILD_RUN_VERDICTS:
            return f"not run: the rules judged this battle {verdict or 'unjudged (no wild encounter read)'}"
        if foe is None or getattr(foe, "shiny", None) is not False:
            return "not run: the foe may be shiny (shiny clause: always catchable)"
        if getattr(st, "battle_format", None) != "single":
            return "not run: not a single battle"
        act = {"run": True}     # run pages the intro text itself (D-281)
        out = self.battle_turn(act)
        self._part("battle_turn", {"action": act}, out)
        if (out["status"], out["reason"]) != ("done", "ran"):
            return (f"running failed: battle_turn({act}) gave {out['status']}/{out['reason']}"
                    + (f" ({out['hint']})" if out.get("hint") else ""))
        key = f"{st.map_group}.{st.map_num}"
        return {"species": (self._species().get(str(foe.species)) or {}).get("name") or foe.species,
                "level": foe.level, "area": self._nav().map_names.get(key) or key, "verdict": verdict}

    def travel_to(self, target, avoid_grass: bool = True, max_legs: int = 50, fight_trainers: bool = False,
                  confirm: bool = False, detour_limit: float | None = 1.5, try_doors: bool = False,
                  on_wild: str = "stop") -> dict:
        goal = {"type": "travel_to", "target": target, "avoid_grass": avoid_grass}
        legs: list[dict] = []
        wild_runs: list[dict] = []
        total = {"steps": 0}
        grass = {"avoided": bool(avoid_grass), "needed_legs": []}
        trainers: dict = {}
        surf: dict = {}

        def seen(r, n):
            if (r.get("grass") or {}).get("needed") and n not in grass["needed_legs"]:
                grass["needed_legs"].append(n)
            if "trainers" in r:
                trainers["avoided"] = trainers.get("avoided", True) and r["trainers"]["avoided"]
                trainers.setdefault("on_path", []).extend(r["trainers"]["on_path"])
                if "detour_steps" in r["trainers"]:
                    trainers["detour_steps"] = trainers.get("detour_steps", 0) + r["trainers"]["detour_steps"]
                    trainers.setdefault("short_way", []).extend(r["trainers"]["short_way"])
            _leg_note(grass, n, r)

        s = self._state()
        observe_route(s)

        def res(status, reason, st=None, hint=None, **extra):
            st = st or s
            observe_route(st)
            # one grass block for the whole trip, and the grass hint names the legs that needed it
            grass["avoided"] = bool(avoid_grass) and not grass["needed_legs"]
            if avoid_grass and grass["needed_legs"]:
                grass["needed"] = True
                if hint is None or hint == GRASS_HINT:
                    maps, names = {lg.get("leg"): lg["map"] for lg in legs}, self._nav().map_names
                    where = ", ".join(f"leg {n} (map " + ", ".join(x for x in (maps.get(n), names.get(maps.get(n))) if x)
                                      + ")" for n in grass["needed_legs"])
                    hint = f"no way around the tall grass on {where}: walked through it (a wild battle may start)"
            if hint is None and grass.get("note"):      # an unused area's encounter the trip crossed: never silent
                hint = grass["note"]
            out = goal_result(status, goal, reason, total["steps"], st, hint)
            out["legs"] = legs
            out["grass"] = grass
            if trainers:
                out["trainers"] = trainers
            if status == "done":
                key = f"{st.map_group}.{st.map_num}"
                out["map_name"] = self._nav().map_names.get(key)
                if getattr(self._nav(), "towns", {}).get(key):      # an indoor map's own name, and its town
                    out["town"] = self._nav().towns[key]
            if wild_runs:
                out["wild_runs"] = wild_runs
            out.update(surf, **extra)
            return out

        if on_wild not in ("stop", "run"):
            return res("failed", "bad_on_wild", hint='on_wild is "stop" or "run"; nothing was pressed')
        if s.mode != "overworld":
            return res(*self._not_walkable(s))
        if self._graph_stale():
            return res("failed", "world_graph_stale", hint=STALE_HINT)
        nav = self._nav()
        tgt = nav.resolve(target)
        if "error" in tgt:
            seen = [f"`{k}`" for k in ("candidates", "buildings", "did_you_mean") if tgt.get(k)]
            more = f" (see {', '.join(seen)})" if seen else ""
            return res("failed", "bad_target", hint=f"{tgt['error']}{more}; nothing was pressed", **tgt)
        world = self.world_cache.get(self.client, self.profile, self.rom, s)
        goal_nodes: set[str] = set()
        for m in tgt["maps"]:
            goal_nodes |= set(nav.by_map.get(m, ()))
        tile = tgt["tile"]
        if tile is not None:
            (key,) = tgt["maps"]
            label, node_id = self._regions(key)
            rom = label
            if f"{s.map_group}.{s.map_num}" == key and (live := self._live_label(s, world)) is not None:
                label = live        # the player's own map: the live grid, as a script left it, says what is walkable
            if tile not in label:
                here = (s.x, s.y, s.elevation) if f"{s.map_group}.{s.map_num}" == key else None
                pick = self._pickup_hint(key, tile, here, s.flag if s.flags else None)
                near = min(label, key=lambda t: (abs(t[0] - tile[0]) + abs(t[1] - tile[1]), t[1], t[0]), default=None)
                err = f"tile {tile} on map {key} is not walkable" + (
                    f": {pick[0]}" if pick else
                    f" (a waterfall, an obstacle or a wall); the nearest tile one can stand or surf on is {near}"
                    if near else "")
                if pick and pick[1]:
                    near = pick[1][0]
                return res("failed", "bad_target", hint=f"{err}; nothing was pressed: name a tile one can stand on",
                           error=err, **({"nearest": list(near)} if near else {}),
                           **({"face": pick[1][1]} if pick and pick[1] else {}))
            if tile in rom:     # a bridge tile: either level is a goal
                goal_nodes = {node_id(i) for i in regions_of(rom, tile)}
            else:               # a tile a script opened: the stored nodes its live region shares tiles with
                mine = regions_of(label, tile)
                goal_nodes = {node_id(region_at(rom, t, e)) for t, e, i in label_states(label) if i in mine and t in rom}
        gates = self._gate_view(s)

        def reached(st) -> bool:
            return f"{st.map_group}.{st.map_num}" in tgt["maps"]

        again = "call travel_to again with the same target" + (" and try_doors=True" if try_doors else "")

        def wild(r) -> dict | None:
            """None when on_wild="run" ran from the open battle (the trip goes on), else what the stop adds."""
            if on_wild != "run" or self._state().mode != "battle":
                return {}
            got = self._run_wild(r)
            if isinstance(got, str):
                return {"wild_not_run": got}
            wild_runs.append(got)
            return None

        def stop(r, **extra) -> dict | None:
            """A walk's stop as the trip's result, with how to continue; None for a map change (plan on from there)."""
            trig = {"trigger": r["trigger"]} if r.get("trigger") else {}
            if r["reason"] == "battle":
                if (w := wild(r)) is None:      # ran from it: plan on from here
                    return None
                extra = {**extra, **w}
            if r["reason"] in ("prompt_door", "door_locked", "no_door_front", "door_ahead"):     # calling again would ask again
                return res(r["status"], r["reason"], self._state(), r.get("hint"), **extra,
                           **({"door": r["door"]} if r.get("door") else {}),
                           **({"resume": f"choose(0) (YES), then {again}"}
                              if r["reason"] == "prompt_door" else {}))
            if r["status"] == "interrupted" and r["reason"] in ("map_changed", "carried"):   # plan on from there
                return None
            if r["reason"] in RIDE_STOPS or r.get("reload"):      # calling again would stop the same way
                return res(r["status"], r["reason"], self._state(), r.get("hint"), **extra)
            if r.get("repeated_stop"):  # a scripted stop: calling again would stop here again
                return res(r["status"], r["reason"], self._state(), r.get("hint"), repeated_stop=True, **trig, **extra)
            # calling again would replan through the same misfiring warp, forget the bumps and bump again,
            # or step on the same step trigger again
            if r["reason"] in ("wrong_warp", "blocked", "step_trigger", "warp_ahead"):
                hint, closed = r.get("hint"), self._flagged_blockers(r.get("blocked_by") or (), gates)
                if closed:
                    hint = f"{hint}; " + "; ".join(c["why"] for c in closed)
                return res(r["status"], r["reason"], self._state(), hint, **trig, **extra,
                           **({"closed": closed} if closed else {}),
                           **{k: r[k] for k in ("from_tile", "blocked", "moved", "blocked_by") if k in r})
            if r["reason"] == "trainer_ahead" and (r.get("trigger") or {}).get("battle"):
                x, y = r["trigger"]["at"]      # its own way through: only that tile, never every sight on the trip
                return res(r["status"], r["reason"], self._state(), r.get("hint"), **trig, **extra,
                           resume=f"walk_to({x}, {y}) steps onto the trigger tile, then {again} to continue; or "
                                  f"{again} and fight_trainers=True")
            return res(r["status"], r["reason"], self._state(), r.get("hint"), **trig, **extra,
                       **({"arrival": r["arrival"]} if r.get("arrival") else {}),
                       resume=again
                              + (" and fight_trainers=True (or detour_limit=None to walk around)" if r.get("detour")
                                 else " and fight_trainers=True" if r["reason"] == "trainer_ahead" else "")
                              + (" and confirm=True" if r["reason"] == "encounter_at_risk" else "")
                              + " to continue from here", **{k: True for k in ("double", "two_trainers", "detour") if r.get(k)})

        starts: dict[tuple[str, tuple[int, int]], int] = {}  # (node, tile) at each leg start -> legs before it
        for _ in range(max_legs + 1):
            observe_route(s)
            gates = self._gate_view(s)      # flags, bag and the variables as this map's scripts left them
            if tile is not None and gates.slides:
                gates.slides.goal = (*tgt["maps"], tile)
            here = self._locate(s, world)
            live = None
            if here is None:
                live = self._live_nodes(s, world)
                if live is not None and len(live) == 1:      # the ROM layout walls this tile off; the live room joins it to one node
                    (here,) = live
            # on the target's map the live grid decides whether the player's region holds the tile (a script may
            # have opened or closed tiles since the ROM layout the stored graph was built from)
            same = None
            if tile is not None and reached(s) and (live_label := self._live_label(s, world)) is not None:
                same = _region_at(live_label, (s.x, s.y), s.elevation) in regions_of(live_label, tile)
                if not same and here in goal_nodes and (s.x, s.y) in live_label:     # off the label: walk_to decides
                    return res("failed", "no_path", hint=f"on the live grid of map {s.map_group}.{s.map_num} the "
                               f"player's region does not reach {tile} (a script closed the way the ROM layout leaves "
                               "open); nothing " + ("more " if legs else "") + "was pressed")
                if same and here is not None and here not in goal_nodes:   # the stored graph's way (a door, a gate) goes first
                    p = nav.plan(here, goal_nodes, gates)
                    same = bool(p.get("no_path")) and not p["closed"]
            direct = same or here in goal_nodes
            if tile is not None and here is not None and reached(s) and gates.slides and gates.slides.here:
                # on ice the slides say it, not the regions: one no slide gets to is planned as any trip, out and back in
                direct = gates.slides.ends(gates.slides.here, here)
            if direct or (tile is None and reached(s)):
                if tile is not None and (s.x, s.y) != tile:
                    swim = here is not None and nav.nodes[here]["kind"] == "water"
                    r = self.walk_to(*tile, avoid_grass=avoid_grass, swim=swim,
                                     fight_trainers=fight_trainers, confirm=confirm, detour_limit=detour_limit)
                    legs.append({"kind": "walk", "map": f"{s.map_group}.{s.map_num}", "at": list(tile),
                                 "leg": len(legs) + 1, "result": f"{r['status']}/{r['reason']}"})
                    seen(r, len(legs))
                    total["steps"] += r.get("steps", 0)
                    if r["status"] != "done":
                        if out := stop(r):      # as every leg's stop: with how to continue
                            return out
                        s = self._state()       # the walk changed map: plan again from there
                        world = self.world_cache.get(self.client, self.profile, self.rom, s)
                        continue
                    s = self._state()
                return res("done", "reached", s, "already there" if not legs else None)
            plan = nav.plan(here, goal_nodes, gates) if here is not None else None
            if plan is not None and (ridden := self._ride_plan(nav, here, goal_nodes, gates, plan, s)):
                if (gone := ridden.get("absent")) is not None:      # no walk toward a ride not offered now
                    ride, _ = self._ride(nav, gone, s, gates)
                    return res("failed", "no_path", self._state(),
                               f"the way to the target goes on by a ride to map {ride['to']}"
                               + (f" ({ride['to_name']})" if ride.get("to_name") else "")
                               + " that is not offered now: "
                               + ride["condition"].split(": ", 1)[1].removeprefix("it is not offered now: ")
                               + ". The way is closed until the ride is offered; nothing was pressed",
                               ride=ride, closed=[])
                plan = ridden
            if plan is None or plan.get("no_path"):
                # the room in memory may differ from the ROM layout the graph was built from: leave it by the live grid
                edge, tried, shut = self._live_exit(nav, s, world, goal_nodes, gates,
                                                    gates_known=bool((plan or {}).get("closed")))
                if edge is None:
                    live = self._live_nodes(s, world) if live is None else live
                    key = f"{s.map_group}.{s.map_num}"
                    more = {"tried_warps": tried, **({"live_nodes": sorted(live)} if live is not None else
                                                     {"live_unread": True})}
                    seen_live = (f"; on the live grid the player's region shares tiles with {len(live)} regions of the "
                                 f"stored graph ({', '.join(sorted(live)) or 'none'})" if live is not None else
                                 "; the room in memory could not be read")
                    no_warp = (f". No warp of map {key} that leads on to the target is reachable on the live grid"
                               + (f" (tried {', '.join(str(tuple(t)) for t in tried)})" if tried else ""))
                    if shut is not None:     # a warp the live grid reaches leads on, but a gate closes the way past it
                        no_warp = f". Past a warp the live grid reaches, the way to the target is {shut['reason']}"
                        more["closed"] = shut["closed"]
                    if plan is None:
                        return res("failed", "not_on_graph", hint="the player's tile belongs to no walkable region of "
                                   "the stored graph" + seen_live + no_warp, **more)
                    if not any(nav.nodes[e["to"]]["map"] != key for n in nav.by_map.get(key, ()) for e in nav.out.get(n, ())):
                        # e.g. the moving truck: its exits are warps whose destination a script sets
                        tiles = ", ".join(str((w.x, w.y)) for w in world.map.warps[:4])
                        return res("failed", "no_path", closed=plan["closed"], no_exit=True,
                                   hint=f"map {key} has no exit in the world graph (scripted or dynamic exits): call "
                                        "get_state(detail=True) for its exits and walk_to one"
                                        + (f", e.g. its warp tiles {tiles}" if tiles else "")
                                        + (f". Also {plan['reason']}" if plan["closed"] else ""), **more)
                    why = plan["reason"] if shut is None else "the player's region has no open way in the stored graph"
                    if shut is None and not plan["closed"] and (closed := self._warp_closed(nav, here, tried, gates)):
                        why, plan["closed"] = "closed by: " + "; ".join(
                            f"{c['gate']} at {c['map']} {tuple(c['at'])} ({c['why']})" for c in closed), closed
                    if by := self._still_blockers(nav, s, world, tried, here):
                        more["blocked_by"] = by
                        why += "; " + "; ".join(
                            f"the way is blocked by {b['name']} at {tuple(b['at'])}"
                            + ("" if b.get("beaten") is None and b["kind"] != "trainer" else
                               " (trainer, beaten)" if b.get("beaten") else
                               " (trainer, not beaten: talking starts a battle)" if b.get("beaten") is False else
                               " (trainer, beaten unknown: talking may start a battle)")
                            + f": talk to them (interact facing {b['facing']} from {tuple(b['talk_from'])}) "
                            "or they may move after a story event"
                            for b in by)
                    why += self._room_changers(s, world, nav.nodes[here]["kind"] == "water")
                    return res("failed", "no_path", hint=why + seen_live + no_warp, **({"closed": plan["closed"]} | more))
            else:
                # the door's own consent: `confirm` is only the encounter's. Every plan is checked: a live-grid leg
                # or a replan can bring in a door the first plan did not hold
                if not try_doors and (doors := gates.unknown_doors(plan["edges"])):
                    return res("interrupted", "door_condition_unknown", self._state(), doors=doors,
                               hint=("nothing was pressed" if not legs else "nothing was pressed at a door")
                               + ": the way goes through " + "; ".join(
                                   f"the door at {tuple(d['at'])} of map {d['map']}, which opens only "
                                   + " and ".join(d["needs"]) for d in doors)
                               + TRY_DOORS)
                edge = plan["edges"][0]
                for e in plan["edges"][1:]:        # one tile per current node: ride the whole run in one walk
                    if edge["gate"] != "current" or e["gate"] != "current" or e["map"] != edge["map"]:
                        break
                    edge = e
                if is_ride(edge):       # travel_to never rides (D-199): walk to its start, stop, name it
                    ride, stand = self._ride(nav, edge, s, gates)
                    if stand is not None and (s.x, s.y) != stand:
                        r = self.walk_to(*stand, avoid_grass=avoid_grass, swim=nav.nodes[here]["kind"] == "water",
                                         fight_trainers=fight_trainers, confirm=confirm, detour_limit=detour_limit)
                        legs.append({"kind": "walk", "map": edge["map"], "at": list(stand), "leg": len(legs) + 1,
                                     "result": f"{r['status']}/{r['reason']}"})
                        seen(r, len(legs))
                        total["steps"] += r.get("steps", 0)
                        if r["status"] != "done":
                            if out := stop(r, ride=ride):
                                return out
                            s = self._state()       # the walk changed map: plan again from there
                            world = self.world_cache.get(self.client, self.profile, self.rom, s)
                            continue
                    name = f" ({ride['to_name']})" if ride.get("to_name") else ""
                    start = (f"at {tuple(ride['at'])} of map {ride['map']}: face {ride['face']} and interact"
                             if stand is not None else f"on map {ride['map']}, started by a map script (where is not "
                             "read: look around with get_state(detail=True) or ask_user); take it")
                    return res("interrupted" if stand is not None else "failed", "ride", self._state(),
                               f"the way to the target goes on by a ride to map {ride['to']}{name}: a story script, "
                               f"and travel_to never rides. It starts {start}, then advance_dialog, and choose (YES is 0) at a question, as "
                               "the game asks; once you land, call travel_to again with the same target"
                               + (f". Note: {ride['condition']}" if ride.get("condition") else ""), ride=ride)
            if (here, (s.x, s.y)) in starts:
                return res("failed", "loop", loop=legs[starts[here, (s.x, s.y)]:],
                           hint=f"back on ({s.x},{s.y}) of map {s.map_group}.{s.map_num} where an earlier leg began: "
                                "the last legs went round in a loop (see `loop`); walk_to another way or ask_user")
            starts[here, (s.x, s.y)] = len(legs)
            if len(legs) >= max_legs:
                return res("interrupted", "leg_budget", hint="call travel_to again to continue")
            leg = dict(_label(edge) | {"leg": len(legs) + 1})
            if plan is None or plan.get("no_path"):
                leg["kind"] = "live_grid"
            if edge["gate"] == "prompt_door" and edge.get("needs"):
                leg["needs"] = [gates.need_text(n) for n in edge["needs"]]
            legs.append(leg)
            plan_route(s, tuple(edge["at"]))
            r = self._do_edge(nav, edge, s, world, avoid_grass, grass, leg, fight_trainers, confirm, detour_limit)
            seen(r, leg["leg"])
            total["steps"] += r.get("steps", 0)
            leg["result"] = f"{r['status']}/{r['reason']}"
            for k in SURF_KEYS:
                if k in r:
                    leg[k] = surf[k] = r[k]
            if r.get("triggers_on_path"):
                leg["triggers_on_path"] = r["triggers_on_path"]
            if r["reason"] == "rode":       # off the bike only when the next leg walks (D-207); the last leg stays on
                nxt = plan["edges"][1:2] if plan and not plan.get("no_path") else []
                leg["bike"] = "riding"
                if nxt and nxt[0]["gate"] != "mach":
                    r = self._use_bike(False)
                    leg["bike"] = "got off" if r["status"] == "done" else f"{r['status']}/{r['reason']}"
            if r["status"] != "done" and (out := stop(r)):
                return out
            s = self._state()
            if s.mode == "battle":
                if (w := wild(r)) is not None:
                    return res("interrupted", "battle", s, **w)
                s = self._state()
            if s.mode != "overworld":
                why = self._stop_reason(s)
                hint, repeated = self._stop_hint(s, why, edge["at"])
                return res("interrupted", why, s, hint, **({"repeated_stop": True} if repeated else {}))
            world = self.world_cache.get(self.client, self.profile, self.rom, s)
        return res("interrupted", "leg_budget", hint="call travel_to again to continue")

    def _warp_closed(self, nav, here, tried, gates) -> list[dict]:
        """[{gate, map, at, why}] of what closes the `tried` warps (their far side leads on, the live grid does not reach
        them): the warp's own gate (a swapped layout's condition) and Surf for one whose way in is on water."""
        out = []
        for e in (e for n in nav.by_map.get(nav.nodes[here]["map"], ()) for e in nav.out.get(n, ())
                  if e["kind"] == "warp" and list(e["at"]) in tried):
            ok, why = nav.check(e, gates)
            if not ok:
                out.append({"gate": gate_label(e), "map": e["map"], "at": e["at"],
                            "why": why})
            if nav.nodes[e["from"]]["kind"] == "water" and nav.nodes[here]["kind"] != "water":
                ok, why = gates.check({"kind": "gate", "gate": "surf", "map": e["map"], "at": e["at"]})
                if not ok:
                    out.append({"gate": "surf", "map": e["map"], "at": e["at"], "why": why})
        return out

    def _ride_plan(self, nav, here, goals, gates, plan, s) -> dict | None:
        """The plan over rides offered now when the way needs one: no other way, or a cheaper one over rides whose offer
        is not in doubt. {"absent": edge} when no way is left but over a ride not offered now. None otherwise."""
        p = nav.plan(here, goals, replace(gates, rides=True))
        rides = [e for e in p.get("edges", ()) if is_ride(e)]
        if rides and (plan.get("no_path") or p["cost"] < plan["cost"] and not any(ride_doubt(e, s, gates) for e in rides)):
            return p
        if plan.get("no_path") and p.get("no_path"):
            q = nav.plan(here, goals, replace(gates, rides="any"))
            if (gone := next((e for e in q.get("edges", ()) if is_ride(e) and gates.ride_absent(e)), None)) is not None:
                return {"absent": gone}
        return None

    def _ride(self, nav, edge, s, gates=None) -> tuple[dict, tuple[int, int] | None]:
        """({map, at, to, to_name, via?, stand?, face?, condition?}, the tile to stand on, next to the ride's start, nearest
        the player; None when it has no tile)."""
        key, at = edge["map"], tuple(edge["at"])
        to = nav.nodes[edge["to"]]["map"]
        ride = {"map": key, "at": list(at), "to": to, "to_name": nav.map_names.get(to)}
        if edge.get("via"):
            ride["via"] = edge["via"]
        stand = None
        if at != (0, 0):      # shortcut: (0, 0) is how the graph stores a map script's ride (no tile); a real one is lost
            label, node_id = self._regions(key)
            near = [(at[0] + dx, at[1] + dy) for dx, dy in DELTA.values()]
            near = [t for t in near if edge["from"] in map(node_id, regions_of(label, t))]
            if near:
                stand = min(near, key=lambda t: abs(t[0] - s.x) + abs(t[1] - s.y))
                ride.update(stand=list(stand), face=next(d for d, v in DELTA.items()
                                                         if v == (at[0] - stand[0], at[1] - stand[1])))
        if why := ride_doubt(edge, s, gates):
            ride["condition"] = why
        return ride, stand

    def _routes(self, keys, s, limit: int = ROUTE_CANDIDATES) -> list[dict]:
        """[{map, steps, trainers_on_path, two_trainers?}] for the `limit` maps of `keys` with the cheapest world-graph plans: each
        leg walked tile by tile as walk_to would (around unbeaten trainers' sight; maps ahead from the ROM, their
        trainers and obstacles from the object templates, _template_objs). Off every ROM region, or with no plan from the
        player's own, the plans start from each stored node the live grid joins his region to; [] when there is none."""
        from pipeline.exec.executor import _path_tiles

        nav = self._nav()
        if nav.stale:
            return []
        world = self.world_cache.get(self.client, self.profile, self.rom, s)
        here = self._locate(s, world)
        gates = self._gate_view(s)
        here_key = f"{s.map_group}.{s.map_num}"

        def first_leg_open(edges) -> bool:     # travel_to refuses a plan whose first leg the live grid can not walk
            e = edges[0] if edges else None
            if e is None or e["map"] != here_key:
                return True
            tiles = [tuple(e["at"])]
            if e["gate"] == "prompt_door":
                tiles = self._door_fronts(e)
            elif e["gate"] == "retiled":        # walked straight across (_do_edge)
                tiles = self._far_side(e)
            return any(t == (s.x, s.y) or plan_path(world, (s.x, s.y), s.elevation, t, self._known_objects(world, s),
                                                    swim=nav.nodes[e["from"]]["kind"] == "water") is not None
                       for t in tiles)
        # the walk to each plan's first edge is counted in steps on the live grid, so any node of the live region can start it
        def plans_from(starts):
            return sorted(min(((p["cost"], k, p["edges"]) for p in ps), key=lambda t: t[0]) for k in keys
                          if (ps := [p for h in starts for p in [nav.plan(h, set(nav.by_map.get(k, ())), gates)]
                                     if not p.get("no_path") and first_leg_open(p["edges"])]))
        plans = (plans_from([here]) if here is not None else []) or plans_from(sorted(self._live_nodes(s, world) or ()))
        out = []
        for _, k, edges in plans[:limit]:
            key, w, pos, elev, objs = f"{s.map_group}.{s.map_num}", world, (s.x, s.y), s.elevation, self._known_objects(world, s)
            steps, seen, two = 0, {}, False
            for e in edges:
                at = tuple(e["at"])
                if e["map"] != key:            # shortcut: arrival tile unknown (a warp without a dest): start on the edge
                    key, w, pos, elev = e["map"], self._map_world(e["map"]), at, 0
                    objs = _template_objs(s, w)
                watchers = self._watchers(s, w, objs)
                walls = double_walls(watchers, False)     # the way walk_to plans without fight_trainers
                ends = [at]
                if e["gate"] == "retiled":      # as _do_edge: straight across, not to `at` first
                    ends = self._far_side(e)
                    if w is not world:          # the ROM's layout ahead, as its script leaves it
                        for x, y, v in e["tiles"]:
                            w.grid[(y + MAP_OFFSET) * w.grid_width + x + MAP_OFFSET] = v
                for end in ends:
                    path = plan_path(w, pos, elev, end, objs, swim=nav.nodes[e["from"]]["kind"] == "water",
                                     sight=set().union(*(t["tiles"] for t in watchers)), walls=walls,
                                     triggers=trigger_costs(getattr(nav, "triggers", {}).get(key, {}), gates.key_items,
                                                            map_var(s, key)))
                    if path is not None:
                        at = end
                        break
                if path is None:
                    steps += abs(at[0] - pos[0]) + abs(at[1] - pos[1])
                else:
                    steps += len(path)
                    tiles = _path_tiles(w, pos, path)
                    two = two or bool(walls & tiles)
                    for t in watchers:
                        # a moving trainer sees all four ways (a still one is a wall): a way over its tile crosses its sight
                        if t["tiles"] & tiles:
                            seen.setdefault((key, tuple(t["at"])),
                                            {**{n: v for n, v in t.items() if n != "tiles"}, "map": key})
                pos = tuple(e.get("land", at))      # a whirlpool carries him over it
                nxt = self._arrival(w, e, at)
                if nxt is not None:
                    key, w, pos = nxt
                    elev, objs = 0, _template_objs(s, w)
                    steps += e["kind"] == "connection"      # the step off the map edge
            out.append({"map": k, "steps": steps, "trainers_on_path": list(seen.values()),
                        **({"two_trainers": True} if two else {})})     # a tile two trainers see: walk_to stops without fight_trainers
        return out

    def _door_fronts(self, edge) -> list[tuple[int, int]]:
        """The tiles in front of a prompt door: it is walked to, never onto (_prompt_door)."""
        label, node_id = self._regions(edge["map"])
        return [t for dx, dy in DELTA.values() if edge["from"] in map(node_id, regions_of(
                label, (t := (edge["at"][0] - dx, edge["at"][1] - dy))))]

    def _arrival(self, world, edge, at):
        """(map key, World, tile) where a warp or connection edge lands; None for a step inside the map or unknown."""
        if edge["kind"] == "warp":
            return self._leaves_to(world, at)
        if edge["kind"] == "connection":
            off = self._offmap_tile(world, edge, at)
            return self._leaves_to(world, off) if off is not None else None
        return None

    def _leaves_to(self, world, tile):
        """(map key, World, tile) a step onto `tile` lands on when it leaves `world`'s map: the destination warp of a
        warp event there, or the connected map's tile past the edge. "unknown" for a hole with no warp event (a
        script's setholewarp sets its map, which this data does not give); None for a step that stays on the map, a
        warp whose destination a script sets, or a map that cannot be read."""
        def load(key):
            try:
                return self._map_world(key)
            except Exception:  # noqa: BLE001 - no ROM or no such map: nothing to check the arrival against
                return None

        x, y = tile
        wp = next((w for w in warps(world) if (w.x, w.y) == (x, y)), None)
        if wp is not None:
            if wp.warp_id == WARP_ID_NONE or (wp.dest_group, wp.dest_num) == (DYNAMIC_MAP, DYNAMIC_MAP):
                return None
            key = f"{wp.dest_group}.{wp.dest_num}"
            dst = load(key)
            if dst is None or wp.warp_id >= len(dst.map.warps):
                return None
            d = dst.map.warps[wp.warp_id]
            return key, dst, (d.x, d.y)
        if world.on_map(x, y):
            return "unknown" if world.behavior(x, y) == B.MB_CRACKED_FLOOR_HOLE else None
        side = "north" if y < 0 else "south" if y >= world.height else "west" if x < 0 else "east"
        for c in world.map.connections:
            if c.direction != side or (dst := load(key := f"{c.group}.{c.num}")) is None:
                continue
            at = {"north": (x - c.offset, dst.height - 1), "south": (x - c.offset, 0),
                  "west": (dst.width - 1, y - c.offset), "east": (0, y - c.offset)}[side]
            if dst.on_map(*at):
                return key, dst, at
        return None

    # -- one edge
    def _walk(self, x, y, s, world, avoid_grass, grass, leg, swim=False, fight=False, confirm=True, detour=1.5) -> dict:
        r = self.walk_to(x, y, avoid_grass=avoid_grass, swim=swim, fight_trainers=fight, confirm=confirm,
                         detour_limit=detour)
        # an edge may walk several times and return only its last walk: each walk's own grass counts here
        if (r.get("grass") or {}).get("needed") and leg["leg"] not in grass["needed_legs"]:
            grass["needed_legs"].append(leg["leg"])
        _leg_note(grass, leg["leg"], r)
        return r

    def _do_edge(self, nav: Nav, edge: dict, s, world, avoid_grass, grass, leg, fight=False, confirm=True,
                 detour=1.5) -> dict:
        key = edge["map"]
        at = tuple(edge["at"])
        frm = nav.nodes[edge["from"]]
        swim = frm["kind"] == "water"
        steps = 0
        r: dict = {}

        def done(r=None, reason="leg_done"):
            return r if r is not None else {"status": "done", "reason": reason, "steps": steps}

        if edge["gate"] == "mach":
            return self._ride_mach(nav, edge, s, world, avoid_grass, grass, leg, fight, confirm, detour)
        if edge["gate"] == "current":          # `at` is on the current itself: walk straight for the calm side
            return self._cross(nav, edge, s, world, avoid_grass, grass, leg, steps, fight, confirm, detour)
        if edge["gate"] == "prompt_door":
            return self._prompt_door(edge, s, world, avoid_grass, grass, leg, fight, confirm, detour)

        # a ledge is crossed by _cross's own walk: any hop of the ledge, round an object on the way to the first one `at`;
        # so is a retiled way, open floor by now
        if ((s.x, s.y) != at and edge["gate"] not in ("ledge", "retiled")) or edge["kind"] == "warp":
            r = self._walk(at[0], at[1], s, world, avoid_grass, grass, leg, swim, fight, confirm, detour)
            steps += r.get("steps", 0)
            if r["status"] != "done":
                # the walk planned on toward the warp tile from the room the warp took it to (its map unchanged)
                if edge["kind"] == "warp" and r["reason"] in ("blocked", "stuck", "unreachable") \
                        and (now := self._state()).mode == "overworld" \
                        and self._warped_within(edge, now, self.world_cache.get(self.client, self.profile, self.rom, now)):
                    return {"status": "done", "reason": "warped", "steps": steps}
                return r
            s = self._state()
            if f"{s.map_group}.{s.map_num}" != key:
                return r                         # a warp (or a connection) already moved us
            world = self.world_cache.get(self.client, self.profile, self.rom, s)
        kind, gate = edge["kind"], edge["gate"]
        if kind == "warp":
            if self._warped_within(edge, s, world):
                return {"status": "done", "reason": "warped", "steps": steps}
            return self._nudge_warp(edge, s, world, key, steps, fight, confirm)
        if kind == "connection":
            off = self._offmap_tile(world, edge, at)
            if off is None:
                return {"status": "failed", "reason": "no_connection_side", "steps": steps}
            r = self.walk_to(off[0], off[1], avoid_grass=avoid_grass, swim=swim, fight_trainers=fight, confirm=confirm,
                             detour_limit=detour)
            r["steps"] = r.get("steps", 0) + steps
            return r
        if gate == "ledge":
            return self._cross(nav, edge, s, world, avoid_grass, grass, leg, steps, fight, confirm, detour)
        if gate == "dive":      # TrySetDiveWarp on the tile itself, not facing an obstacle: A dives, B emerges
            return self._dive(edge, s, steps, {k: r[k] for k in SURF_KEYS if k in r})
        if gate in FIELD_GATES:
            d = self._obstacle_dir(nav, edge, s, world, at)
            if d is None or gate == "whirlpool" and d == "present-gone":       # no script clears a pool
                return {"status": "failed", "reason": "no_obstacle_found", "steps": steps,
                        "hint": f"nothing to use {gate} on next to {at}"}
            if gate == "waterfall" and d != "up":
                # only a surfer facing north is offered Waterfall; any other way onto it, it carries him down
                return self._cross(nav, edge, s, world, avoid_grass, grass, leg, steps, fight, confirm, detour)
            if gate == "rock_smash" and d != "present-gone" and not self._no_table(s, "rock_smash"):
                # a smashed rock may start this map's rock_smash encounter (RockSmashWildEncounter)
                why = self._encounter_why(s, confirm, "rock_smash")
                if why and why.startswith("encounter_at_risk"):
                    return {"status": "interrupted", "reason": "encounter_at_risk", "steps": steps,
                            "hint": why.partition(":")[2].strip()}
            if d != "present-gone":
                r = self._field_move(GATE_MOVE[gate], d)
                r["steps"] = r.get("steps", 0) + steps
                steps = r["steps"]
                if r["status"] != "done":
                    return r
            s = self._state()
            if gate == "surf":
                return {"status": "done", "reason": "surfed", "steps": steps,   # the move put us on the water
                        **self._confirm_surf_bit(s)}
            if gate == "waterfall":
                return {"status": "done", "reason": "waterfall", "steps": steps}
            if gate == "whirlpool":
                if (f"{s.map_group}.{s.map_num}", s.x, s.y) == (key, *edge["land"]):
                    return {"status": "done", "reason": "whirlpool", "steps": steps}
                return {"status": "interrupted", "reason": "overshot", "steps": steps,
                        "hint": f"the whirlpool faced {d} from {at} left you at {(s.x, s.y)}, not at "
                                f"{tuple(edge['land'])} past it: look before moving"}
            world = self.world_cache.get(self.client, self.profile, self.rom, s)
        return self._cross(nav, edge, s, world, avoid_grass, grass, leg, steps, fight, confirm, detour)

    def _prompt_door(self, edge, s, world, avoid_grass, grass, leg, fight=False, confirm=True, detour=1.5) -> dict:
        """Walk to the tile in front of a prompt door, the last step toward it (so the player faces it: a direction tap
        toward a warp tile is never pressed), and press A on it. Its yes/no is not answered here: the trip stops with
        prompt_door for the player to answer, as every walk stops at a prompt."""
        at = tuple(edge["at"])
        label, node_id = self._regions(edge["map"])
        where = f"the door at {at} of map {edge['map']}"
        opens = f" (it opens {' and '.join(leg['needs'])})" if leg.get("needs") else ""

        def mine(t):
            return edge["from"] in map(node_id, regions_of(label, t))

        fronts = sorted(((d, (at[0] - dx, at[1] - dy)) for d, (dx, dy) in DELTA.items() if mine((at[0] - dx, at[1] - dy))),
                        key=lambda df: abs(df[1][0] - s.x) + abs(df[1][1] - s.y))
        if not fronts:
            return {"status": "failed", "reason": "no_door_front", "steps": 0,
                    "hint": f"no walkable tile in front of {where}"}
        # the fronts come from the ROM layout: a script may have walled one off in the room in memory
        live = [f for f in fronts if (s.x, s.y) == f[1] or plan_path(world, (s.x, s.y), s.elevation, f[1], self._known_objects(world, s)) is not None]
        if not live:
            return {"status": "failed", "reason": "no_door_front", "steps": 0,
                    "hint": f"no tile in front of {where} ({', '.join(str(f) for _, f in fronts)}) is reachable on the live grid"}
        fronts = live
        d, front = fronts[0]
        back = (front[0] - DELTA[d][0], front[1] - DELTA[d][1])
        steps = 0
        # never by a warp tile behind the front: stepping on it leaves the map
        way = [back, front] if mine(back) and back not in {(w.x, w.y) for w in warps(world)} and not ((s.x, s.y) == front and s.facing == d) else [front]
        r = None
        for t in way:
            if (s.x, s.y) == t:
                continue
            r = self._walk(t[0], t[1], s, world, avoid_grass, grass, leg, False, fight, confirm, detour)
            steps += r.get("steps", 0)
            s = self._state()
            if r["status"] != "done" or f"{s.map_group}.{s.map_num}" != edge["map"]:
                r["steps"] = steps
                return r
        if r is not None and (f"{s.map_group}.{s.map_num}" != edge["map"] or (s.x, s.y) != front):
            r["steps"] = steps
            return r                 # the walk ended elsewhere (a warp on the way): A is pressed only on the front tile
        r = self.interact(d)
        steps += r.get("steps", 0)
        text = " ".join(x for x in dict.fromkeys((r.get("hint"), self._state().text)) if x)
        door = {"at": list(at), "map": edge["map"], "face": d}
        if r["reason"] == "door_ahead":
            return {"status": "failed", "reason": "door_ahead", "steps": steps, "door": door,
                    "hint": f"you stand on {front}, the tile in front of {where}, facing {s.facing}: interact refused to "
                            f"turn {d} toward it: {at} is a warp tile a step takes, so a press would step through it, not ask. "
                            f"walk_to{at} to go through"}
        if r["reason"] == "choice_prompt":
            return {"status": "interrupted", "reason": "prompt_door", "steps": steps, "door": door,
                    "hint": f"{where} asks: {text!r}. This yes/no is the door's own question, and the graph has its "
                            f"warp leading to map {edge['to'].split(':')[0]}: choose(0) (YES) to go there (choose(1), "
                            "NO, to stay), then call travel_to again with the same target"}   # said_for renames this
        if r["status"] != "done":
            r["steps"] = steps
            return r
        return {"status": "failed", "reason": "door_locked", "steps": steps, "door": door,
                "hint": f"{where} did not ask to go through" + (f": {text}" if text else "") + opens}

    def _warped_within(self, edge, s, world) -> bool:
        """A warp into its own map (rooms of one map) took the player: the map key stays, he stands at its far side."""
        if edge["kind"] != "warp" or f"{s.map_group}.{s.map_num}" != edge["map"]:
            return False
        wp = next((w for w in warps(world) if [w.x, w.y] == list(edge["at"])), None)
        if wp is None or f"{wp.dest_group}.{wp.dest_num}" != edge["map"]:
            return False
        return warp_landing(world, wp) == (s.x, s.y) or (
            edge["to"] != edge["from"] and self._locate(s, world) == edge["to"])

    def _nudge_warp(self, edge, s, world, key, steps, fight=False, confirm=True) -> dict:
        """Walking onto the warp tile did not change the map (standing on it already): step off and on."""
        if f"{s.map_group}.{s.map_num}" != key:
            return {"status": "done", "reason": "warped", "steps": steps}
        at = tuple(edge["at"])
        taken = {(w.x, w.y) for w in warps(world)}      # a two-wide door: its other tile warps too
        for d, (dx, dy) in DELTA.items():
            nx, ny = at[0] + dx, at[1] + dy
            if world.on_map(nx, ny) and (nx, ny) not in taken and plan_path(world, at, s.elevation, (nx, ny), known_objects(world, s)):
                r = self.walk_to(nx, ny, fight_trainers=fight, confirm=confirm)
                steps += r.get("steps", 0)
                if r["status"] != "done":
                    return r
                r = self.walk_to(*at, fight_trainers=fight, confirm=confirm)
                r["steps"] = r.get("steps", 0) + steps
                if r["status"] == "done" and f"{self._state().map_group}.{self._state().map_num}" == key:
                    return {"status": "failed", "reason": "warp_did_not_fire", "steps": r["steps"]}
                return r
        return {"status": "failed", "reason": "warp_did_not_fire", "steps": steps}

    def _offmap_tile(self, world, edge, at):
        to_map = edge["to"].split(":")[0]
        w, h = world.width, world.height
        for c in world.map.connections:
            if f"{c.group}.{c.num}" != to_map or c.direction not in SIDE_OFF:
                continue
            if (c.direction == "north" and at[1] == 0) or (c.direction == "south" and at[1] == h - 1) \
                    or (c.direction == "west" and at[0] == 0) or (c.direction == "east" and at[0] == w - 1):
                dx, dy = SIDE_OFF[c.direction]
                return (at[0] + dx, at[1] + dy)
        return None

    def _obstacle_dir(self, nav, edge, s, world, at) -> str | None:
        """Direction from `at` to the obstacle (object or waterfall or water tile); "present-gone" when the
        obstacle object is no longer there (already cleared), whether or not the following Pokémon stands there."""
        gate = edge["gate"]
        key = edge["map"]
        ob = edge.get("obstacle")        # the object's own cell; `at` is the tile it is faced from (an old graph: none)
        if ob is not None:
            d = next((d for d, (dx, dy) in DELTA.items() if (at[0] + dx, at[1] + dy) == tuple(ob)), None)
            if d is None:
                return None
            return d if any((o.x, o.y) == tuple(ob) and not o.is_follower for o in s.objects) else "present-gone"
        label, node_id = self._regions(key)
        to_id = edge["to"]
        for d, (dx, dy) in DELTA.items():
            t = (at[0] + dx, at[1] + dy)
            if gate == "surf":
                if to_id in map(node_id, regions_of(label, t)):
                    return d
            elif gate == "waterfall":
                if world.in_bounds(*t) and B.MB_WATERFALL == world.behavior(*t):
                    return d
            else:
                for o in world.map.objects:
                    if (o.x, o.y) == t and nav.obstacles.get(o.script) == gate:
                        live = any((ob.x, ob.y) == t and not ob.is_follower for ob in s.objects)
                        return d if live else "present-gone"
        return None

    def _field_move(self, move: str, direction: str, button: str = "A") -> dict:
        """Face the obstacle, press ``button`` and answer the move's prompt: A on a yes/no only when its text names the
        move. With no prompt (the move ran at once), done when the move took effect."""
        s0 = self._state()
        ahead = (s0.x + DELTA[direction][0], s0.y + DELTA[direction][1]) if direction else None
        r = self.interact(direction, button=button)
        if r["reason"] == "choice_prompt":
            st = self._state()
            text = " ".join(x for x in (r.get("hint"), st.text) if x)
            # only the open prompt's own message counts: an earlier message (an NPC's lines) may name the move
            if st.text and re.search(PROMPT_WORDS[move], st.text, re.I):
                a = self.choose(0)
                a["steps"] = a.get("steps", 0) + r.get("steps", 0)
                if a["status"] == "done":
                    return {"status": "done", "reason": "field_move", "steps": a["steps"], "hint": a.get("hint")}
                return a
            return {"status": "interrupted", "reason": "unexpected_prompt", "steps": r.get("steps", 0),
                    "hint": text or None}
        if move in ("Waterfall", "Whirlpool") and r["reason"] == "moved":   # no prompt: it carried him while A was waited out
            return {"status": "done", "reason": "field_move", "steps": r.get("steps", 0), "hint": r.get("hint")}
        if r["status"] != "done":
            return r
        # no prompt: a ROM may run the move at once (H&S data/scripts/field_move_scripts_hns.inc:11, :77, :393). It ran
        # when the faced object is gone, or Waterfall or Whirlpool moved the player
        for _ in range(FIELD_MOVE_POLLS if direction else 0):     # Dive (on its tile) still asks on every ROM
            st = self._state()
            if st.mode == "battle":
                return {"status": "interrupted", "reason": "battle", "steps": r.get("steps", 0),
                        "hint": f"{move} ran with no prompt and a wild battle started"}
            if (st.x, st.y) != (s0.x, s0.y) if move in ("Waterfall", "Whirlpool") else \
                    not any((o.x, o.y) == ahead and not o.is_follower for o in st.objects):
                return {"status": "done", "reason": "field_move", "steps": r.get("steps", 0),
                        "hint": f"{move} ran with no prompt"}
            self.client.advance(FIELD_MOVE_CHUNK)
        text = r.get("hint") or ""
        return {"status": "failed", "reason": "field_move_refused", "steps": r.get("steps", 0),
                "hint": f"no {move} prompt appeared: {text}" if text else f"no {move} prompt appeared"}

    def _dive(self, edge, s, steps, note) -> dict:
        """Standing on the dive tile: A (B underwater: 1.9.3 field_control_avatar.c ProcessPlayerFieldInput runs
        TrySetupDiveEmergeScript on B, TrySetupDiveDownScript on A), yes only to a prompt that names Dive, then wait for
        the map change; done when the map is the edge's target."""
        pm, to = (s.map_group, s.map_num), edge["to"].split(":")[0]
        under = self.world_cache.get(self.client, self.profile, self.rom, s).map.map_type == MAP_TYPE_UNDERWATER
        r = self._field_move("Dive", None, "B" if under else "A")
        steps += r.get("steps", 0)
        if r["status"] != "done":
            return {**r, "steps": steps, **note}
        for _ in range(DIVE_POLLS):
            s = self._poll_map_change(pm)
            if (s.map_group, s.map_num) != pm:
                break
        if f"{s.map_group}.{s.map_num}" != to:
            return {"status": "failed", "reason": "dive_no_warp", "steps": steps, **note,
                    "hint": f"Dive was answered yes at {tuple(edge['at'])} of map {edge['map']}, but the map is "
                            f"{s.map_group}.{s.map_num}, not {to}"}
        return {"status": "done", "reason": "dove", "steps": steps, **note}

    def _ride_mach(self, nav, edge, s, world, avoid_grass, grass, leg, fight=False, confirm=True, detour=1.5) -> dict:
        """A `mach` gate (cracked floors, a muddy slope up): walk to the start of a straight dash (ride_lines), get on
        the Mach Bike, then hold the one direction in a single press until the bike stops at the wall past the far side
        (navigator.RIDE_RUN_UP gives the full speed the tiles need; a stop on a cracked floor drops you)."""
        if self._bike_state() is None:
            return {"status": "failed", "reason": "bike_state_unverified", "steps": 0, "hint": BIKE_UNVERIFIED}
        label, node_id = self._regions(edge["map"])
        frm = {t for t, _e, li in label_states(label) if node_id(li) == edge["from"]}
        to = {t for t, _e, li in label_states(label) if node_id(li) == edge["to"]}
        lines = sorted(self._ride_lines(s, world, frm, to), key=lambda ln: (abs(ln["start"][0] - s.x)
                                                                             + abs(ln["start"][1] - s.y)))
        last = {"status": "failed", "reason": "no_ride_line", "steps": 0,
                "hint": f"no straight Mach Bike run crosses the gate at {tuple(edge['at'])} of map {edge['map']}: it "
                        "needs two steps of plain floor before the first cracked floor or slope (a slope only going "
                        "up), and a wall past the far side that stops the bike on floor (a map side with no "
                        "connection counts; a door or warp never does), with no object, trainer's sight, step trigger "
                        "or warp on the way. Nothing was ridden. This climb is the user's (D-208): call ask_user, the "
                        "user rides it by hand, then call travel_to again to carry on"}
        steps = 0
        for ln in lines[:CROSS_CANDIDATES]:
            r = self._walk(*ln["start"], s, world, avoid_grass, grass, leg, False, fight, confirm, detour)
            steps += r.get("steps", 0)
            if r["status"] == "failed" and r["reason"] == "unreachable":
                last = {**r, "steps": steps}
                continue
            if r["status"] != "done":
                return {**r, "steps": steps}
            s = self._state()
            if f"{s.map_group}.{s.map_num}" != edge["map"]:     # travel plans on from the map the walk ended on
                return {"status": "interrupted", "reason": "map_changed", "steps": steps,
                        "hint": f"the walk to the ride's start {ln['start']} on map {edge['map']} entered map "
                                f"{s.map_group}.{s.map_num} at {(s.x, s.y)}: nothing was ridden"}
            world = self.world_cache.get(self.client, self.profile, self.rom, s)
            ln = next((x for x in self._ride_lines(s, world, {(s.x, s.y)}, to) if x["dir"] == ln["dir"]), None)
            if ln is None:
                return {"status": "failed", "reason": "ride_line_blocked", "steps": steps,
                        "hint": f"at {(s.x, s.y)} the straight run over the gate is no longer clear (an object, a "
                                "trainer's sight or the room changed): nothing was ridden; look before calling again"}
            for p in ln["tiles"]:       # encounters on the dash are judged as on foot
                if world.encounter_kind(*p) == "land":
                    why = self._encounter_why(s, confirm, "land")
                    if why and why.startswith("encounter_at_risk"):
                        return {"status": "interrupted", "reason": "encounter_at_risk", "steps": steps,
                                "hint": why.partition(":")[2].strip()}
                    break
            return self._dash(ln, s, steps)
        return last

    def _ride_lines(self, s, world, starts, ends) -> list[dict]:
        """ride_lines on the live grid, clear of the live objects, the trainers' sight, the step triggers and warps."""
        avoid = {(w.x, w.y) for w in warps(world)} | {(o.x, o.y) for o in s.objects if not o.is_follower}
        avoid |= set(self._step_triggers(s)[0])
        for w in self._watchers(s, world):
            avoid |= w["tiles"]
        return ride_lines(world, starts, ends, frozenset(avoid))

    def _dash(self, ln, s, steps) -> dict:
        """On the line's start: get on, hold its direction long enough to cross at worst-case speed (twice
        ride_frames: held against the wall past the end the bike stays put), read where it stopped."""
        bs = self._bike_state()
        if not bs["mach"]:
            r = self._use_bike(True)
            if r["status"] != "done":
                return {**r, "steps": steps}
        pm = (s.map_group, s.map_num)
        left, seq = 2 * ride_frames(len(ln["tiles"])), []
        while left > 0:
            seq.append(KeyPress(keys=(ln["dir"].capitalize(),), hold=min(left, MAX_HOLD), release=0))
            left -= MAX_HOLD
        self.client.press(seq)
        st = self._state()
        if self._locked(st):
            st = self._await_battle(st)
        steps += abs(st.x - s.x) + abs(st.y - s.y)
        if st.mode == "battle":
            return {"status": "interrupted", "reason": "battle", "steps": steps}
        if (st.map_group, st.map_num) != pm:
            return {"status": "failed", "reason": "fell", "steps": steps,
                    "hint": f"the dash {ln['dir']} from {ln['start']} over {ln['gates']} ended on map "
                            f"{st.map_group}.{st.map_num} at {(st.x, st.y)}: the bike was too slow on a cracked floor"}
        if (st.x, st.y) != ln["end"]:
            return {"status": "failed", "reason": "ride_short", "steps": steps,
                    "hint": f"the dash {ln['dir']} from {ln['start']} stopped at {(st.x, st.y)}, not at {ln['end']} past "
                            f"the gate tiles {ln['gates']}: look before moving (a cracked floor under you drops you)"}
        return {"status": "done", "reason": "rode", "steps": steps, "bike": self._bike_state()}

    def _far_side(self, edge) -> list[tuple[int, int]]:
        """The tiles of a gate edge's `to` node nearest its `at`, nearest first: where _cross walks."""
        label, node_id = self._regions(edge["map"])
        at = edge["at"]
        return sorted({t for t, _e, li in label_states(label) if node_id(li) == edge["to"]},
                      key=lambda t: (abs(t[0] - at[0]) + abs(t[1] - at[1]), t[1], t[0]))[:CROSS_CANDIDATES]

    def _cross(self, nav, edge, s, world, avoid_grass, grass, leg, steps, fight=False, confirm=True, detour=1.5) -> dict:
        """Walk onto the far side of a gate edge: the nearest tiles of the `to` node, nearest first."""
        key = edge["map"]
        to_id = edge["to"]
        if to_id.split(":")[0] != key:
            return {"status": "done", "reason": "leg_done", "steps": steps}
        swim = nav.nodes[edge["from"]]["kind"] == "water"     # the player stands on the from side: surfing there
        last = {"status": "failed", "reason": "unreachable", "steps": steps}
        for t in self._far_side(edge):
            r = self._walk(t[0], t[1], s, world, avoid_grass, grass, leg, swim, fight, confirm, detour)
            r["steps"] = r.get("steps", 0) + steps
            if r["status"] == "failed" and r["reason"] in ("unreachable", "occupied"):     # occupied: an object stands there
                last = r
                continue
            return r
        if edge["gate"] == "retiled" and any(
                (world.tile(x, y)[1], world.behavior(x, y)) != (v >> 10 & 3, world.map.behavior(v & 0x3FF))
                for x, y, v in edge["tiles"]):
            last["reload"] = True       # the script runs only when the map is loaded: its flag was set after that
            last["hint"] = (f"the way past {tuple(edge['at'])} of map {key} is still shut in the room as loaded: its script "
                            "opens it when the map is loaded again. Leave the map and come back first")
        return last
