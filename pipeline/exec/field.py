"""find_encounter and heal_at_center: two small goals on top of walk_to / travel_to / interact.

find_encounter paces between two neighbouring encounter tiles (by the ROM's tile table, else the hand lists: tall
grass, cave and indoor encounter behaviours for `land`; surfable water for `water`) until a wild battle starts. It never uses a repel or a
rod. heal_at_center travels to the nearest Pokémon Center, stands across the counter from the nurse, talks
to her and answers the yes/no only when its text is the heal question. Neither presses A on anything else.
"""
from __future__ import annotations

import dataclasses
from collections import deque
import json
import re

from pipeline.exec.dialogue import INTERACT_REFUSALS
from pipeline.exec.navigator import _DIRS, OPP, map_var, plan_path, still_objects
from pipeline.exec.result import goal_result
from pipeline.exec.travel import PLACE_RE, STALE_HINT, _norm, door_stop_hint, match_towns, said_for, trip_stop, \
    wild_kw
from pipeline.rom import profile as profile_io
from pipeline.rom.discover.field_menus import FLAG_ON_FOOT, FLAGS_NOT_WALKING
from pipeline.rom.extract.encounters import real_tables
from pipeline.exec.status import StatusMixin, status_name, status_word
from pipeline.state.reader import REPEL_IS_LURE, REPEL_STEPS_VAR
from pipeline.world import behaviors as B
from pipeline.world.graph import label_states, region_at, regions_of
from pipeline.world.mapdata import MAP_TYPE_UNDERWATER
from pipeline.world.world import warps as world_warps

ROD_METHODS = ("rod", "old_rod", "good_rod", "super_rod", "fishing", "fish")
ROD_KEYS = ("old_rod", "good_rod", "super_rod")     # encounters.json's fishing tables
SURFING_FLAG = 1 << 3                       # PLAYER_AVATAR_FLAG_SURFING (gPlayerAvatar.flags)
# a surfer passes under these: the tile alone does not say whether he is on water
UNDER_BRIDGE = B.BRIDGE_OVER_WATER | {B.MB_REFLECTION_UNDER_BRIDGE}
HEALED_TEXT = re.compile(r"\brestored\b|\bhealed\b|\bfull health\b|\bfighting fit\b", re.I)    # said once it is done
HEAL_PROMPT = re.compile(r"\brest(?:ing)?\b|\brestore\b|\bheal\b|\bthe usual\b", re.I)   # the last: a regular's
TILE_CANDIDATES = 12
PACE_STEPS = 20
HELD_WAIT = 300                              # frames waited once (nothing pressed) for a wanderer on a front tile to leave
CENTERS_LISTED = 6                           # the Centers heal_at_center lists for the player to pick from
CENTERS_STOPS = ("choose_center", "trainer_ahead", "no_path")   # the stops that list `centers`; every other result has `center` only
STEPS_NOTE = ("steps are walked on the map graph: it does not know scripted blocks (a road closed by the story, "
              "weather that needs an item)")
HEAL_EFFECTS = {"heal_hp", "heal_percent", "heal_full"}     # items.json effects that restore HP
# profile mechanics.field_poison kind -> what walking does to a poisoned Pokémon (pipeline.rom.extract.items.find_field_poison)
FIELD_POISON = {"none": "poison does not hurt it outside battle here",
                "steps": "walking costs it 1 HP every 4 steps here (it can faint)"}


def water_under(world, x: int, y: int) -> bool | None:
    """Whether (x, y) is surfable water: the ROM's tile table, else the hand list; None where that
    does not tell surfing from walking: under a bridge, off the grid, a plain tile at the water's elevation (a surfer
    passes over it, graph._Regions._float)."""
    if not world.in_bounds(x, y) or (mb := world.behavior(x, y)) in UNDER_BRIDGE:
        return None
    # the ROM's table is by the ROM's id: the low byte of a behaviour behavior_map moved past 0xFF
    wet = (mb & 0xFF) in world.tile_attrs["surfable"] if world.tile_attrs is not None else B.is_water(mb)
    return True if wet else None if world.tile(x, y)[2] == 1 else False


def party_hp(state) -> list[dict]:
    return [{"species": m.species, "nickname": getattr(m, "nickname", ""), "hp": m.hp, "max_hp": m.max_hp,
             "status": status_word(m)}
            for m in (getattr(state, "party", None) or []) if hasattr(m, "hp")]


class FieldMixin(StatusMixin):
    """Expects Executor's client, profile, rom, world_cache, walk_to, travel_to, interact, choose, _state."""

    # -- environment (tests replace these)
    def _is_surfing(self, state) -> bool | None:
        """True/False from gPlayerAvatar.flags; None when the profile has no such symbol (not discovered)."""
        sym = self.profile.symbols.get("gPlayerAvatar")
        if sym is None:
            return None
        lay = self.profile.layouts.get("PlayerAvatar") or {}
        return bool(self.client.read(sym.addr + lay.get("flags_off", 0), 1)[0] & lay.get("surf_bit", SURFING_FLAG))

    def _on_foot(self) -> bool:
        """gPlayerAvatar.flags reads on foot and no bike, surfing or underwater bit (0x21 measured walking by `nuz
        discover`, the evidence every profile with the symbol has); False when the profile has no such symbol."""
        sym = self.profile.symbols.get("gPlayerAvatar")
        if sym is None:
            return False
        lay = self.profile.layouts.get("PlayerAvatar") or {}
        flags = self.client.read(sym.addr + lay.get("flags_off", 0), 1)[0]
        return flags & (FLAG_ON_FOOT | FLAGS_NOT_WALKING) == FLAG_ON_FOOT

    def _is_underwater(self, state, world) -> tuple[bool, bool]:
        """(underwater, by the map type): gPlayerAvatar.flags' underwater bit when the profile names it
        (layouts.PlayerAvatar.underwater_bit, measured); else the map header's type, the bit unverified."""
        sym = self.profile.symbols.get("gPlayerAvatar")
        lay = self.profile.layouts.get("PlayerAvatar") or {}
        if sym is not None and lay.get("underwater_bit") is not None:
            return bool(self.client.read(sym.addr + lay.get("flags_off", 0), 1)[0] & lay["underwater_bit"]), False
        return world.map.map_type == MAP_TYPE_UNDERWATER, True

    def _bike_state(self) -> dict | None:
        """{mach, frame_counter}: gPlayerAvatar.flags & layouts.PlayerAvatar.mach_bike_bit, and the byte at
        bike_frame_counter_off (bike.c bikeFrameCounter: 0, 1, 2 = normal, fast, full speed). None while either is not
        measured on this ROM (1.9.3's 0x02 and +0x0A are a prior, never read as a fact: D-207)."""
        sym = self.profile.symbols.get("gPlayerAvatar")
        lay = self.profile.layouts.get("PlayerAvatar") or {}
        if sym is None or lay.get("mach_bike_bit") is None or lay.get("bike_frame_counter_off") is None:
            return None
        flags = self.client.read(sym.addr + lay.get("flags_off", 0), 1)[0]
        return {"mach": bool(flags & lay["mach_bike_bit"]),
                "frame_counter": self.client.read(sym.addr + lay["bike_frame_counter_off"], 1)[0]}

    def _on_water(self) -> bool | None:
        """For a walk-started wild battle's method: True surfing or underwater (seaweed battles use the water table,
        as walk_to judges them), else the surf bit as read (None: unread)."""
        surfing = self._is_surfing(None)
        if surfing:
            return True
        s = self._state()
        return True if self._is_underwater(s, self.world_cache.get(self.client, self.profile, self.rom, s))[0] \
            else surfing

    def _surf_bit_confirmed(self) -> bool:
        """False while the surfing bit is only the expansion prior (layouts.PlayerAvatar.surf_bit_confirmed)."""
        prof = getattr(self, "profile", None)
        lay = (prof.layouts.get("PlayerAvatar") if prof is not None else None) or {}
        return bool(lay.get("surf_bit_confirmed", True))

    def _confirm_surf_bit(self, s) -> dict:
        """After the tool's own done Surf: the bit read set on a water tile confirms layouts.PlayerAvatar.surf_bit and
        saves the profile (once per ROM). A failed save is said, never raised."""
        lay = self.profile.layouts.get("PlayerAvatar") or {}
        if lay.get("surf_bit_confirmed") is not False:      # confirmed already (or a profile without the flag)
            return self._surf_contradiction(s)
        surfing = self._is_surfing(s)
        if surfing is None:
            return {}
        if not surfing:
            return {"surf_bit_unconfirmed": "read clear while surfing"}
        world = self.world_cache.get(self.client, self.profile, self.rom, s)
        if not water_under(world, s.x, s.y):
            return {"surf_bit_unconfirmed": f"read set, but ({s.x},{s.y}) is not plainly water by the map data"}
        evidence = (
            f"read set right after the tool's own Surf at {s.map_group}.{s.map_num} ({s.x},{s.y}), frame {s.frame} "
            f"(bit 0x{lay.get('surf_bit', SURFING_FLAG):02X} of flags; tile behaviour 0x{world.behavior(s.x, s.y):02X})")
        lay["surf_bit_confirmed"] = True
        self.profile.layouts.setdefault("PlayerAvatar.evidence", {})["surf_bit"] = evidence
        try:
            # the file may be newer than the session's profile (an extraction since the server started): set only these keys
            on_disk = (profile_io.rom_dir(self.profile.rom_id) / "profile.json").exists()
            disk = profile_io.load_profile(self.profile.rom_id) if on_disk else self.profile    # no file: the session's
            disk.layouts.setdefault("PlayerAvatar", {})["surf_bit_confirmed"] = True
            disk.layouts.setdefault("PlayerAvatar.evidence", {})["surf_bit"] = evidence
            profile_io.save_profile(disk)
        except Exception as e:  # noqa: BLE001 - the walk goes on; the bit stays confirmed for this session only
            return {"surf_bit_confirmed": True,
                    "surf_bit_unsaved": f"the confirmation could not be saved to the profile ({type(e).__name__}: {e})"}
        return {"surf_bit_confirmed": True}

    def _surf_contradiction(self, s) -> dict:
        """A confirmed surf bit that disagrees with the tile under the player: said, never trusted or un-confirmed. An
        unconfirmed bit that reads set on land is said too (the walk would plan as a surfer). Underwater the surf bit
        is clear over seaweed (a water tile): nothing is said there."""
        lay = (getattr(self.profile, "layouts", None) or {}).get("PlayerAvatar") or {}
        confirmed = lay.get("surf_bit_confirmed")
        if confirmed not in (True, False) or getattr(s, "mode", None) != "overworld":
            return {}
        surfing = self._is_surfing(s)
        if surfing is None or (confirmed is False and not surfing):
            return {}
        world = self.world_cache.get(self.client, self.profile, self.rom, s)
        water = water_under(world, s.x, s.y)
        if water is None or water == surfing or self._is_underwater(s, world)[0]:
            return {}
        if confirmed is False:
            return {"surf_bit_unconfirmed": f"the unconfirmed surf bit reads set on land at ({s.x},{s.y}): likely the "
                                            "wrong bit, so the walk may have planned as a surfer"}
        return {"surf_bit_contradiction": f"the confirmed surf bit reads {'set' if surfing else 'clear'} while you "
                                          f"stand on ({s.x},{s.y}), {'land' if surfing else 'water'} by the map data: "
                                          "one of them is wrong, so land or water here is uncertain (ask_user)"}

    # -- find_encounter
    def find_encounter(self, method: str = "land", max_steps: int = 200, purpose: str | None = None,
                       max_casts: int = 20) -> dict:
        goal = {"type": "find_encounter", "method": method, "max_steps": max_steps}
        if purpose:
            goal["purpose"] = purpose
        s = self._state()
        steps = 0
        basis: dict = {}

        def res(status, reason, st=None, hint=None, **extra):
            out = goal_result(status, goal, reason, steps, st or s, hint)
            out.update(basis, **extra)
            return out

        m = (method or "land").lower()
        basis.update(self._time_basis(s, m))
        if m in ROD_METHODS:
            return self._find_rod(m, max_casts, goal, res)
        if m not in ("land", "water"):
            return res("failed", "bad_method", hint="method is land or water")
        if s.mode != "overworld":
            return res(*self._not_walkable(s))   # what the screen is and which call fits it
        swim = m == "water"
        if swim:
            surfing = self._is_surfing(s)
            if surfing is None:
                return res("failed", "not_discovered",
                           hint="water needs the surfing flag: discover gPlayerAvatar (flags, bit 3) first")
            if not surfing:
                if not self._surf_bit_confirmed():
                    return res("failed", "not_discovered", method="water",
                               hint="the surfing bit of gPlayerAvatar.flags is still the expansion prior "
                                    "(surf_bit_confirmed: false) and reads not surfing: it is confirmed only by "
                                    "seeing it set while surfing")
                return res("failed", "not_surfing", hint="water encounters need you to be surfing")
        if self._no_table(s, m):        # pacing would only spend the step budget
            return res("failed", "no_encounter_tiles", hint=f"this map has no {m} encounter table in the area data: no "
                       f"wild battle starts here that way" + self._encounter_elsewhere(s, m))
        if repel := self._repel(s, m):
            basis["repel"] = repel
            if repel.get("can_pass") == []:
                return res("failed", "repel_blocks", hint=f"a repel is active for {repel['steps_left']} more steps and no wild "
                           f"Pokémon in this map's {m} table can pass it: it blocks those below Lv. {repel['lead_level']}, your "
                           f"lead's level, and the highest here is Lv. {repel['highest']}. Nothing was pressed. The steps count "
                           "down as you walk; the level that counts is that of the Pokémon in front")
        world = self.world_cache.get(self.client, self.profile, self.rom, s)
        if world.tile_attrs is None:
            basis["tiles_basis"] = "hand list"
        pair = self._pace_pair(world, s, m, swim)
        if not isinstance(pair, list):
            what = f"{m} encounter tiles"
            near = self._encounter_elsewhere(s, m)
            if pair is None:
                return res("failed", "no_encounter_tiles", hint=f"no {what} on this map (by the "
                           + ("ROM's tile table)" if world.tile_attrs is not None else "hand list of tile behaviours)") + near)
            if len(pair) == 3:
                return res("failed", "no_free_tile_to_pace",
                           hint=f"this map has {what} and {pair[0]} can be reached, but no tile next to it is free to "
                                "pace onto (a wall, a warp or a trainer's sight on every side)" + (near or "; try another area"))
            return res("failed", "no_reachable_encounter_tiles",
                       hint=f"this map has {what}, but the nearest, {pair[0]}, can not be reached on foot from here"
                            + (f" (the way is closed by {pair[1]}: travel_to a tile past it first (travel uses field "
                               "moves such as Rock Smash), then grind/find_encounter)" if pair[1] else "")
                            + (near or "; try another area"))
        legs = 0
        while True:
            if steps >= max_steps:
                return res("interrupted", "step_budget", self._state(), legs=legs)
            cur = self._state()
            tx, ty = pair[0] if (cur.x, cur.y) != pair[0] else pair[1]
            r = self.walk_to(tx, ty, avoid_grass=False, max_steps=min(PACE_STEPS, max_steps - steps), swim=swim, confirm=True)
            steps += r.get("steps", 0)
            legs += 1
            st = self._state()
            if st.mode == "battle" or (r["status"] == "interrupted" and r["reason"] == "battle"):
                return res("done", "battle", st, hint="a wild battle started", legs=legs, method=m,
                           **({"surf_bit_note": "gPlayerAvatar's surf bit is the expansion prior, not yet confirmed"}
                              if swim and not self._surf_bit_confirmed() else {}))
            if r["status"] == "interrupted" and r["reason"] == "step_budget":
                continue
            if r["status"] != "done":
                return res(r["status"], r["reason"], st, r.get("hint"), legs=legs)

    def _time_basis(self, s, method: str) -> dict:
        """{"time_of_day": {now, note, by_time {time: species}}} when this map's `method` table is timed (1.15.2 on):
        the clock is unread, so every time's species is said (lookups._time_tables). A rod method (`rod`: each rod the
        map has) gives `by_rod` {old_rod|good_rod|super_rod: {time: species}} instead. {} when nothing is timed."""
        from pipeline.nuzlocke.lookups import TIME_UNREAD, Extracted, _time_tables
        rom_id = getattr(self.profile, "rom_id", None)
        if rom_id is None:
            return {}
        ex = Extracted(profile_io.rom_dir(rom_id) / "extracted")
        here = ((ex._load("encounters") or {}).get(f"{s.map_group}.{s.map_num}") or {}).get("methods") or {}
        rods = [r for r in ROD_KEYS if r in here] if method not in ROD_KEYS else [method]
        tables = {k: _time_tables((here.get(k) or {}).get("slots") or [], ex.time_of_day)
                  for k in (rods if method in ROD_METHODS else [method])}
        by = {k: {t: sorted({x["species_name"] for x in ts}) for t, ts in bt.items()} for k, bt in tables.items() if bt}
        if not by:
            return {}
        return {"time_of_day": {"now": None, "note": TIME_UNREAD,
                                **({"by_rod": by} if method in ROD_METHODS else {"by_time": by[method]})}}

    def _repel(self, s, method: str) -> dict | None:
        """{steps_left, lead_level, highest, can_pass, blocked} while a repel is active: the game drops a wild Pokémon
        below the first party member's level (IsWildLevelAllowedByRepel). `can_pass` / `blocked` by this map's table at
        any time of day; without them, with a `note`, when the table or the lead can not be read. None: no repel, or its
        counter unread."""
        steps = map_var(s)(REPEL_STEPS_VAR)
        if not steps or steps & REPEL_IS_LURE:
            return None
        # a fainted lead counts or not by the engine's I_REPEL_INCLUDE_FAINTED, unread: the lower level is never too strict
        up = [m for m in s.party if not getattr(m, "is_egg", False)]
        cut = next((i for i, m in enumerate(up) if getattr(m, "hp", 0)), len(up) - 1)
        levels = [getattr(m, "level", None) for m in up[:cut + 1]]
        from pipeline.nuzlocke.lookups import Extracted
        rom_id = getattr(self.profile, "rom_id", None)
        enc = Extracted(profile_io.rom_dir(rom_id) / "extracted")._load("encounters") if rom_id else None
        slots = ((((enc or {}).get(f"{s.map_group}.{s.map_num}") or {}).get("methods") or {}).get(method) or {}).get("slots")
        if not slots or not levels or None in levels:
            return {"steps_left": steps, "note": "a repel is active; which wild Pokémon here can pass it could not be read"}
        lead = min(levels)

        def said(rows):
            return sorted({f"{x['species_name']} Lv{x['min']}" + (f"-{x['max']}" if x["max"] > x["min"] else "") for x in rows})
        return {"steps_left": steps, "lead_level": lead, "highest": max(x["max"] for x in slots),
                "can_pass": said(x for x in slots if x["max"] >= lead), "blocked": said(x for x in slots if x["max"] < lead)}

    def _no_table(self, s, method: str) -> bool:
        """True when the extracted encounters (the data the areas are built from; the areas when it can not be read)
        give this map no `method` table; False when they give one or neither can be read (the tiles decide)."""
        here = f"{s.map_group}.{s.map_num}"
        try:
            enc = real_tables(json.loads((profile_io.rom_dir(self.profile.rom_id) / "extracted" / "encounters.json")
                                         .read_text()))
        except Exception:  # noqa: BLE001 - unreadable: the areas decide
            enc = None
        if isinstance(enc, dict) and enc:
            return method not in ((enc.get(here) or {}).get("methods") or {})
        try:
            areas = getattr(self._nav(), "areas", None)
        except Exception:  # noqa: BLE001 - no area data: unknown, not "none"
            return False
        return bool(areas) and not any(method in ((a.get("by_map") or {}).get(here) or {}) for a in areas.values())

    def _encounter_elsewhere(self, s, method: str) -> str:
        """"; the nearest map with <method> encounters is ..." from the extracted areas (by_map) and the world graph
        (_routes, nothing walked), plus whether its area is still unused when encounter_check can tell; "" when no
        other map with them can be reached."""
        here = f"{s.map_group}.{s.map_num}"
        try:
            nav = self._nav()
            area_of = {k: a for a in (getattr(nav, "areas", None) or {}).values()
                       for k, tabs in (a.get("by_map") or {}).items() if method in tabs and k != here}
            routes = self._routes(set(area_of), s) if area_of and hasattr(self, "_routes") else []
        except Exception:  # noqa: BLE001 - a missing extract or graph leaves today's hint
            return ""
        if not routes:
            return ""
        best = min(routes, key=lambda r: r["steps"])
        k, area = best["map"], area_of[best["map"]]
        name = area.get("name") or k
        target = name if k in (nav.resolve(name).get("maps") or ()) else k    # the area name may mean another map
        g, n = map(int, k.split("."))
        failed = False
        try:
            check = getattr(self, "encounter_check", None)
            # confirm=True: only "unused" (or None for used / not counted yet), not this party's at-risk warning
            unused = check(dataclasses.replace(s, map_group=g, map_num=n), True) if check else None
        except Exception:  # noqa: BLE001 - an unreadable check: said as not known
            unused, failed = None, True
        return (f"; the nearest map with {method} encounters is {name} (map {k}, about {best['steps']} steps): "
                f'travel_to("{target}") there, then call find_encounter again; '
                + (f"{name}'s encounter is still unused" if unused else
                   f"{name}'s encounter is already used or does not count yet: a battle there spends no encounter"
                   if check and unused is None and not failed else
                   f"whether {name}'s encounter is used is not known here"))

    def _find_rod(self, m: str, max_casts: int, goal: dict, res) -> dict:
        """Loop `fish` until a battle, a stop that is not a plain no-bite, or max_casts casts."""
        casts, last = 0, None
        while casts < max_casts:
            r = self.fish(m)
            casts += 1
            last = r
            if r["status"] == "done" and r["reason"] == "no_bite":
                continue
            r = dict(r)
            r["goal"], r["casts"] = goal, casts
            return r
        out = res("interrupted", "max_casts", self._state(), f"{casts} casts without a battle", casts=casts,
                  method=(last or {}).get("method", m))
        return out

    def _foot_regions(self, s):
        """(region label per tile, labels reachable on foot from the player, label by node id, edges by node id, the
        on-foot test of an edge) from the world graph, or None when this
        map has no graph regions. On foot: free steps, ledges, currents, flag_clear / item_ball gates whose flag is set or
        unread, and item gates (a step trigger that turns back a player without the item) whose item is in the bag (an
        unread bag or pocket keeps the gate closed, as travel's does); no field move (walk_to can not use one)."""
        if not hasattr(self, "_regions") or getattr(self, "_graph_stale", bool)():
            return None
        key = f"{s.map_group}.{s.map_num}"
        label, node_id = self._regions(key)
        start = region_at(label, (s.x, s.y), s.elevation)
        if start is None:
            return None
        out = getattr(self._nav(), "out", {})

        keys = []           # [the bag's GateView], read at the first item gate

        def walkable(e):
            g = e["gate"] or ""
            if e["kind"] != "gate" or g in ("", "ledge", "slope", "current"):
                return e["kind"] == "gate"
            if g.startswith("item:"):
                if not keys:
                    keys.append(self._gate_view(s) if hasattr(self, "_gate_view") else None)
                return keys[0] is not None and bool(keys[0].holds(int(g.split(":")[1])))
            if g == "retiled":
                return hasattr(self, "_gate_view") and self._gate_view(s).check(e)[0]
            return g.startswith(("flag_clear:", "item_ball:")) and (not s.flags or s.flag(int(g.split(":")[1])))

        ids = {node_id(i): i for _t, _e, i in label_states(label)}
        seen, todo = {start}, [start]
        while todo:
            for e in out.get(node_id(todo.pop()), ()):
                j = ids.get(e["to"])
                if j is not None and j not in seen and walkable(e):
                    seen.add(j)
                    todo.append(j)
        return label, seen, ids, out, walkable

    def _unread_note(self, s, gate) -> str:
        """" (the bag could not be read)" for an item gate whose item's pocket can not be read, else ""."""
        if not str(gate).startswith("item:") or not hasattr(self, "_gate_view"):
            return ""
        return " (the bag could not be read)" if self._gate_view(s).holds(int(gate.split(":")[1])) is None else ""

    def _pace_pair(self, world, s, kind, swim):
        """Two tiles to pace between: the nearest reachable encounter tile and a neighbour of it that is
        one step away (an encounter tile if possible, else any walkable one). None when the map has no encounter
        tile; (nearest tile, the closed gate in the way or None) when it has some but none is reachable on foot;
        (the nearest reachable one, None, "no_free_neighbour") when one is reachable but no tile next to it is free."""
        here = (s.x, s.y)
        cands = sorted(((x, y) for y in range(world.height) for x in range(world.width)
                        if world.encounter_kind(x, y) == kind),
                       key=lambda t: (abs(t[0] - here[0]) + abs(t[1] - here[1]), t[1], t[0]))
        if not cands:
            return None
        nearest = cands[0]
        foot = self._foot_regions(s)
        if foot is not None:
            label, seen, ids, out, walkable = foot
            cands = [t for t in cands if regions_of(label, t) & seen]
            if not cands:          # name the closed gates on the way to the nearest tile's region (static view)
                start = region_at(label, (s.x, s.y), s.elevation)
                back, cost, todo = {start: None}, {start: 0}, deque([start])
                node = {i: n for n, i in ids.items()}
                while todo:                # 0-1 BFS over this map's gate edges: the fewest closed gates on the way
                    i = todo.popleft()
                    for e in out.get(node[i], ()):
                        j, c = ids.get(e["to"]), cost[i] + (not walkable(e))
                        if e["kind"] == "gate" and j is not None and c < cost.get(j, c + 1):
                            back[j], cost[j] = (i, e), c
                            todo.append(j) if c > cost[i] else todo.appendleft(j)
                # a bridge tile's level reached through the fewest closed gates
                gates, i = [], min(regions_of(label, nearest), key=lambda j: (cost.get(j, float("inf")), j),
                                    default=None)
                while back.get(i):
                    i, e = back[i]
                    if not walkable(e):
                        gates.append(f"{e['gate']} at {tuple(e['at'])}" + self._unread_note(s, e["gate"]))
                return (nearest, ", then ".join(reversed(gates)) or None)
        # out of unbeaten trainers' sight and off step triggers the walk costs (a push-back would end every leg) first:
        # such a tile comes only when no other pair is found
        watchers = self._watchers(s, world) if hasattr(self, "_watchers") else []
        sight = set().union(*(w["tiles"] for w in watchers))
        # a battle step trigger is never a pacing tile: stepping on it starts that battle, not a wild one
        battle = {t for w in watchers if w.get("trigger") for t in w["tiles"]}
        cands = [t for t in cands if t not in battle]
        costly = self._step_triggers(s)[1] if hasattr(self, "_step_triggers") else {}
        sight |= {t for t, els in costly.items() if els & {0, s.elevation}}
        cands = [t for t in cands if t not in sight] + [t for t in cands if t in sight]
        warps = {(w.x, w.y) for w in world_warps(world)}      # a goal warp is not costed: never pace onto one
        # first the tiles reached without stepping into a live object's tile: one that may move is only a cost to the
        # planner, and one standing in a fence gap turns every leg back (a bump); past them only when nothing else is left
        into_npcs = frozenset(((t[0] - dx, t[1] - dy), d) for o in s.objects if not o.is_follower
                              for t in [(o.x, o.y)] for d, (dx, dy, _) in _DIRS.items())
        boxed, seen_tiles = None, set()
        for avoid in (into_npcs, frozenset()):      # the second pass also when the first found no pacing partner
            tried = 0
            for a in cands:
                if tried >= TILE_CANDIDATES:
                    break
                if a in seen_tiles:
                    continue
                # an unreachable tile is not one of the TILE_CANDIDATES tried: the nearest ones may all be walled off
                # live (an object the graph lets move stands in a fence gap) while the map's other grass is a short walk
                if a != here and plan_path(world, here, s.elevation, a, s.objects, avoid_grass=False, swim=swim,
                                           blocked_edges=avoid) is None:
                    continue
                seen_tiles.add(a)
                tried += 1
                boxed = boxed or a
                best = None
                for dx, dy, _ in _DIRS.values():
                    b = (a[0] + dx, a[1] + dy)
                    if not world.on_map(*b) or b in warps or b in battle or (b in sight and a not in sight):
                        continue
                    p = plan_path(world, a, s.elevation, b, s.objects, avoid_grass=False, swim=swim)
                    if p is None or len(p) != 1:
                        continue
                    if world.encounter_kind(*b) == kind:
                        return [a, b]
                    best = best or [a, b]
                if best:
                    return best
        return (boxed, None, "no_free_neighbour") if boxed else (nearest, None)

    # -- heal_at_center
    def heal_at_center(self, fight_trainers: bool = False, confirm: bool = False,
                       detour_limit: float | None = 1.5, town: str | None = None, on_wild: str = "stop") -> dict:
        goal = {"type": "heal_at_center", **({"town": town} if town else {})}
        s = self._state()
        before = party_hp(s)
        steps = 0
        center: dict = {}
        listing: list = []
        items = self._heal_items_line(s)
        wild_runs: list = []        # travel_to's runs from wild battles (on_wild="run")

        def res(status, reason, st=None, hint=None, note=None, **extra):
            st = st or s
            if status == "done":
                out = goal_result(status, goal, reason, steps, st, hint)
                out["party_hp"] = {"before": before, "after": party_hp(st)}
            else:                               # no heal happened: only the HP as it is now
                hurt = ", ".join(f"{m['nickname'] or m['species']} {m['hp']}/{m['max_hp']}"
                                 for m in party_hp(st) if m["hp"] < m["max_hp"])
                note = note or "no heal happened" + (f", the party is still hurt: {hurt}" if hurt else "")
                out = goal_result(status, goal, reason, steps, st, "; ".join(x for x in (hint, note, items) if x))
                out["party_hp"] = {"now": party_hp(st)}
                out["healed"] = False
            if center:
                out["center"] = center
            if wild_runs:
                out["wild_runs"] = wild_runs
            if listing and reason in CENTERS_STOPS:     # only a pick the player must make carries the list
                out["centers"] = listing
                out["steps_note"] = STEPS_NOTE
            out.update(extra)
            return out

        def stopped(t, trip=False, **extra):
            """A walk's stop passed on with how to continue (and its trainer / detour flags). A `trip` (travel_to's
            stop) keeps travel's own resume, none where travel gives none, and its ride / door / trigger / arrival."""
            if t["reason"] == "door_condition_unknown":
                hint = door_stop_hint(t.get("hint"), "heal_at_center takes", target)
                return res(t["status"], t["reason"], self._state(), hint, doors=t.get("doors"), resume="walk there with travel_to first (see hint), then call "
                           "heal_at_center again", **extra)
            flags = {k: True for k in ("double", "two_trainers", "detour") if t.get(k)}
            if t.get("trainers"):
                flags["trainers"] = t["trainers"]
            if trip:
                return res(t["status"], t["reason"], self._state(), said_for(t.get("hint") or "", "heal_at_center") or None,
                           **extra, **flags, **trip_stop(t, "heal_at_center"))
            return res(t["status"], t["reason"], self._state(), t.get("hint"), **extra, **flags,
                       resume="call heal_at_center again"
                              + (" with fight_trainers=True (or detour_limit=None to walk around)" if t.get("detour")
                                 else " with fight_trainers=True" if t["reason"] == "trainer_ahead" else "")
                              + " to continue")

        if s.mode != "overworld":
            return res(*self._not_walkable(s))
        nav = self._nav()
        centers = {p["map"]: p for p in nav.places if p["kind"] == "pokemon_center"}
        if not centers:
            return res("failed", "no_places", hint="extracted/places.json has no Pokémon Center (run nuz extract --only places)")
        wanted = set(centers)
        if town:                                # a town, "<town> pokemon center" or the Center's map "g.n"
            want = _norm(town)
            m = PLACE_RE.fullmatch(want)
            want = (m.group("town") or "") if m and m.group("center") else want
            hits = match_towns(want, (p.get("town") for p in centers.values()))
            if len(hits) > 1 and town.strip() not in centers:
                return res("failed", "bad_target", hint=f"{town!r} matches several towns: pass one of `candidates`; "
                           "nothing was pressed", candidates=hits)
            wanted = {k for k, p in centers.items() if k == town.strip() or (hits and p.get("town") == hits[0])}
            if not wanted:
                return res("failed", "bad_target", hint=f"no Pokémon Center in {town!r}; nothing was pressed",
                           towns=sorted({p.get("town") for p in centers.values() if p.get("town")}))
        key = f"{s.map_group}.{s.map_num}"
        if key not in wanted and getattr(self, "_graph_stale", bool)():
            return res("failed", "world_graph_stale", hint=STALE_HINT)
        if key not in wanted:
            target = "pokemon_center" if not town else [int(v) for v in sorted(wanted)[0].split(".")]
            routes = self._routes(list(centers), s, limit=CENTERS_LISTED) if hasattr(self, "_routes") else []
            listing[:] = [{"town": centers[r["map"]].get("town"), "map": r["map"], "steps": r["steps"],
                           "trainers_on_path": r["trainers_on_path"],
                           **({"two_trainers": True} if r.get("two_trainers") else {})}
                          for r in sorted(routes, key=lambda r: r["steps"])]
            if town:
                routes = [r for r in routes if r["map"] in wanted] or self._routes(sorted(wanted), s)
            if routes:
                # fewest trainers whose sight the way crosses (none if any way is safe), then fewest steps
                pick = min(routes, key=lambda r: (bool(r.get("two_trainers")), len(r["trainers_on_path"]), r["steps"]))
                near = min(routes, key=lambda r: r["steps"])
                def seen_one(t):
                    if t.get("trigger"):     # a battle step trigger: walk_to onto its tile is its own way through
                        x, y = t["at"]
                        return (f"the step trigger at {(x, y)} on map {t['map']}, which "
                                f"{'may start' if t.get('unread_var') else 'starts'} a battle with {t['trainer']}"
                                + (f" ({t['unread_var']})" if t.get("unread_var") else "")
                                + f" (walk_to({x}, {y}) to exactly that tile steps onto it"
                                + ("" if t["map"] == key else f" once you are on map {t['map']}")
                                + ", then call heal_at_center again)")
                    return (f"{t['trainer']}" + (f" ({', '.join(t['team'])})" if t.get("team") else "")
                            + f" at {tuple(t['at'])} on map {t['map']}"
                            + (' (a double battle: battle_turn({"orders": [...]}))' if t.get("double") else ""))
                seen = "; ".join(seen_one(t) for t in pick["trainers_on_path"])
                if town:
                    why = f"the town you named ({town})"
                elif pick["trainers_on_path"]:
                    why = "every way to a Pokémon Center crosses an unbeaten trainer's sight; this one crosses the fewest"
                elif near is not pick:
                    why = (f"{centers[near['map']].get('town')} is nearer ({near['steps']} steps) but its way crosses the "
                           f"sight of {', '.join(t['trainer'] for t in near['trainers_on_path'])}; this is the nearest safe one")
                else:
                    why = "the nearest in steps; no unbeaten trainer sees the way"
                if not town:
                    why += "; heal_at_center(town=...) goes to another Center"
                center.update(town=centers[pick["map"]].get("town"), map=pick["map"], steps=pick["steps"],
                              trainers_on_path=pick["trainers_on_path"], why=why)
                if not town and near["steps"] < pick["steps"]:     # a far default is offered, never walked unasked
                    return res("interrupted", "choose_center", hint=(
                        f"the pick, {center['town']} ({pick['steps']} steps), is not the nearest Center "
                        f"({centers[near['map']].get('town')}, {near['steps']} steps): {why}. Nothing was pressed: call "
                        "heal_at_center(town=<name>) with a town of `centers`"))
                if pick["trainers_on_path"] and not fight_trainers:
                    lead = (f"the way to {center['town']} ({pick['steps']} steps) passes" if town else
                            "every way to a Pokémon Center crosses an unbeaten trainer's sight; the best, "
                            f"{center['town']} ({pick['steps']} steps), passes")
                    return res("interrupted", "trainer_ahead", hint=(
                        f"{lead} {seen}. Nothing was pressed: heal here with use_item, pick another Center with "
                        "town=, or call heal_at_center(fight_trainers=True) to go anyway"))
                target = [int(v) for v in pick["map"].split(".")]
            t = self.travel_to(target, fight_trainers=fight_trainers, confirm=confirm, detour_limit=detour_limit,
                               **wild_kw(on_wild))
            steps += t.get("steps", 0)
            wild_runs += t.get("wild_runs") or []
            if t["status"] != "done":
                if t.get("repeated_stop"):      # a scripted stop: calling again would stop here again
                    return res(t["status"], t["reason"], self._state(), t.get("hint"), legs=t.get("legs"),
                               repeated_stop=True)
                return stopped(t, trip=True, legs=t.get("legs"))
            s = self._state()
            key = f"{s.map_group}.{s.map_num}"
            if key not in centers:
                return res("failed", "not_in_center", s, hint=f"travel ended on map {key}, not in a Pokémon Center")
        nurse = centers[key]["object"]
        world = self.world_cache.get(self.client, self.profile, self.rom, s)
        # matched by local id: a nurse far from the camera (a big lobby) is not spawned yet, so not live (D-342)
        live = next((o for o in s.objects if o.local_id == nurse.get("local_id") and not o.is_follower), None)
        if live is not None and (live.x, live.y) != (nurse["x"], nurse["y"]):
            return res("failed", "nurse_not_found", s, hint=f"the nurse's object (local id {live.local_id}) is at "
                       f"{(live.x, live.y)}, not at her tile {(nurse['x'], nurse['y'])} in places.json")
        spot, s, held = self._front_spot(world, s, nurse)
        if s.mode != "overworld":
            return res(*self._not_walkable(s))
        if spot is None and held:
            return res("failed", "nurse_blocked", s, held_hint(held, "the nurse", "another Center's nurse: "
                       "heal_at_center(town='<town>')"), blocked_by={k: held[0][k] for k in ("local_id", "at")})
        if spot is None:
            return res("failed", "no_access_to_nurse", s, hint="no reachable tile in front of the nurse")
        stand, face = spot
        if (s.x, s.y) != stand:
            w = self.walk_to(*stand, fight_trainers=fight_trainers, confirm=True, detour_limit=detour_limit)
            steps += w.get("steps", 0)
            if w["status"] != "done":
                return stopped(w)
        r = self.interact(face)
        steps += r.get("steps", 0)
        st = self._state()
        text = " ".join(x for x in (r.get("hint"), st.text) if x)
        if r["status"] == "interrupted" and r["reason"] == "battle":
            return res("interrupted", "battle", st)
        if r["status"] == "interrupted" and r["reason"] == "moved" or r["reason"] in INTERACT_REFUSALS:
            return res(r["status"], r["reason"], st, r.get("hint"))
        hurt = lambda st: [m for m in st.party or [] if hasattr(m, "hp") and not getattr(m, "is_egg", False)   # noqa: E731
                           and (m.hp != m.max_hp or getattr(m, "status", 0))]
        pp = {(m.personality, tuple(m.moves)): m.pp for m in s.party or [] if hasattr(m, "pp")}
        pp_up = any(b > a for m in st.party or [] if hasattr(m, "pp")
                    for a, b in zip(pp.get((m.personality, tuple(m.moves)), ()), m.pp))
        unhurt = st.mode == "overworld" and not hurt(st) and bool(st.party) and all(hasattr(m, "hp") for m in st.party)
        shorter = lambda st: len(st.party or []) < len(s.party or [])   # noqa: E731

        def visited(reason, st, hint, **extra):
            """How every done visit to the nurse ends."""
            if shorter(st):     # no save: it would overwrite the last one with a party that may have lost a member
                return res("done", "healed_unverified", st, "the party reads shorter after the nurse, so the heal "
                           "is not confirmed and the game was not saved; check `team`", saved=False)
            return res("done", reason, st, hint, **extra, **self._save_after_heal())

        if r["status"] == "done" and (hurt(s) or pp_up) and unhurt:
            # a hack's nurse option heals with no question; an unhurt party would prove nothing
            return visited("healed", st, r.get("hint"), healed=True)
        if r["status"] == "done" and unhurt and (HEALED_TEXT.search(text) or shorter(st)):
            return visited("healed_unverified", st, f"{text}\nthe nurse says the party is healed; it was at full HP "
                           "with no status and no PP rose, so nothing could show it")
        if r["reason"] != "choice_prompt" and unhurt:
            return res("failed", "no_heal_prompt", st, text or None, text_seen=text or None, healed=None,
                       note="whether she healed is unknown: the party was at full HP with no status and no PP rose")
        if r["reason"] != "choice_prompt":
            return res("failed", "no_heal_prompt", st, text or None,
                       text_seen=text or None)
        # only the open prompt's own message counts (as _field_move): an earlier page may name a heal
        if not (st.text and HEAL_PROMPT.search(st.text)):
            return res("interrupted", "unexpected_prompt", st, text or None)
        a = self.choose(0)
        steps += a.get("steps", 0)
        st = self._state()
        if a["status"] == "interrupted" and a["reason"] == "choice_prompt":
            return res("interrupted", "unexpected_prompt", st, a.get("hint"))
        if a["status"] != "done":
            return res(a["status"], a["reason"], st, a.get("hint"))
        if st.mode == "dialogue":
            end = self.advance_dialog()
            steps += end.get("steps", 0)
            st = self._state()
            if st.mode == "dialogue":
                return res("interrupted", end["reason"], st, end.get("hint"))
        # the Center revives fainted mons too (deaths are tracked by the rules engine), so full HP and no status for all
        party = st.party or []
        readable = [m for m in party if hasattr(m, "hp")]
        if hurt(st):
            return res("failed", "not_healed", st,
                       "the nurse dialogue ended but these are not healed: "
                       + ", ".join(f"{getattr(m, 'nickname', '') or m.species} {m.hp}/{m.max_hp}" for m in hurt(st))
                       + ". Check the prompt with get_state before calling heal_at_center again.")
        if not readable or len(readable) != len(party):
            return visited("healed_unverified", st,
                           "the nurse dialogue ended but some party slots could not be read, so the heal is not confirmed")
        return visited("healed", st, a.get("hint"), healed=True)

    def _save_after_heal(self) -> dict:
        """The game is saved at every Center heal (item 82); a failed save never undoes the heal's done."""
        try:
            r = self.save_game()
        except Exception as e:  # noqa: BLE001 - the heal happened whatever the save did
            return {"saved": False, "save": {"status": "failed", "reason": "error", "hint": f"{type(e).__name__}: {e}"}}
        if r.get("saved"):
            return {"saved": True}
        return {"saved": False, "save": {k: r.get(k) for k in ("status", "reason", "hint")}}

    def _heal_items_line(self, s) -> str | None:
        """One line for a hurt party: the HP healers in the bag for a member under half HP, and for every member with a
        status the status, what its ability does with it (a fact, never a verdict: curing is the player's call), its
        cure and, for poison, what walking does to it in this game (profile mechanics.field_poison)."""
        alive = [(i, m) for i, m in enumerate(s.party or []) if hasattr(m, "hp") and m.hp > 0 and not getattr(m, "is_egg", False)]
        low = [(i, m) for i, m in alive if m.hp * 2 < m.max_hp]
        sick = [(i, m, b) for i, m in alive if (b := status_name(m))]
        if not low and not sick:
            return None
        name = lambda i, m: f"{getattr(m, 'nickname', '') or m.species} (slot {i})"  # noqa: E731
        parts = []
        if low:
            try:
                table = self._item_table()
                rows = [r for v in self._read_bag().values() if isinstance(v, list) for r in v]
                meds = [f"{r['name']} x{r['qty']}" for r in rows if HEAL_EFFECTS & set((table.get(r["id"]) or {}).get("effect") or {})]
            except Exception:  # noqa: BLE001 - no bag reader: no advice
                meds = []
            if meds:
                parts.append(f"hurt: {', '.join(f'{name(i, m)} {m.hp}/{m.max_hp}' for i, m in low)}; the bag has "
                             f"{', '.join(meds)}: use_item(item, slot) heals right here in the field, with no walk past trainers")
        fp = ((getattr(self.profile, "mechanics", None) or {}).get("field_poison") or {}).get("kind")
        for i, m, b in sick:
            walk = FIELD_POISON.get(fp, "whether walking hurts it here is unknown") if b in ("psn", "tox") else None
            notes = "; ".join(x for x in (walk, self._ability_clause(m, b)) if x)
            parts.append(f"{name(i, m)} is {status_word(m)}{f' ({notes})' if notes else ''}: {self._status_cure(b)}")
        return "; ".join(parts) or None

    def _nurse_spot(self, world, s, nurse, held: list | None = None) -> tuple[tuple[int, int], str] | None:
        """(tile to stand on, direction to face the nurse): the tile on the player's side of the counter
        (A works across one counter tile in Gen 3), else the plain neighbour tile. With a ``held`` list, a front
        tile an object stands on is skipped and added to it as {local_id, at, still} (still: its template never moves)."""
        nx, ny = nurse["x"], nurse["y"]
        on = {(o.x, o.y): o.local_id for o in (s.objects if held is not None else ()) if not o.is_follower}
        still = still_objects(world, s.objects) if on else {}
        options = []
        for d, (dx, dy, _) in _DIRS.items():
            front = (nx + dx, ny + dy)
            if not world.on_map(*front):
                continue
            face = OPP[d]
            if world.behavior(*front) == B.MB_COUNTER:
                far = (nx + 2 * dx, ny + 2 * dy)
                if world.on_map(*far):
                    options.append((far, face, 0))
            else:
                options.append((front, face, 1))
        reach = []
        for stand, face, rank in options:
            if stand in on:     # held only if the player could reach it with that object gone (else: not a front tile)
                if plan_path(world, (s.x, s.y), s.elevation, stand, [o for o in s.objects if (o.x, o.y) != stand]):
                    held.append({"local_id": on[stand], "at": list(stand), "still": stand in still})
                continue
            path = [] if stand == (s.x, s.y) else plan_path(world, (s.x, s.y), s.elevation, stand, s.objects)
            if path is not None:
                reach.append((rank, len(path), stand, face))
        if not reach:
            return None
        _, _, stand, face = min(reach)
        return stand, face

    def _front_spot(self, world, s, target):
        """(spot, state, held): ``_nurse_spot`` with the held front tiles. When objects hold every reachable front
        tile and one of them may wander, waits HELD_WAIT frames once, pressing nothing, and looks again on a fresh
        state (the caller hands back a dialogue or battle that started meanwhile)."""
        held: list = []
        spot = self._nurse_spot(world, s, target, held)
        if spot is None and held and not all(h["still"] for h in held):
            self.client.advance(HELD_WAIT)
            s = self._state()
            held = []
            if s.mode == "overworld":
                spot = self._nurse_spot(world, s, target, held)
        return spot, s, held


def held_hint(held: list, what: str, other: str) -> str:
    """The front tiles of ``what`` held by objects, and what the player can do instead (``other``)."""
    who = " and ".join(f"object local id {h['local_id']} stands on ({h['at'][0]},{h['at'][1]})" for h in held)
    where = "the only reachable tile" if len(held) == 1 else "the tiles"   # an unreachable front tile is not counted
    waited = "" if all(h["still"] for h in held) else f" (still there after waiting {HELD_WAIT} frames)"
    return f"{who}, {where} in front of {what}{waited}; {other}"
