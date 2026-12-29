"""fly: Fly to a visited town through the party menu and the Fly map.

The player picks the town; this only presses the way there and says what happened. Before any press it refuses what the
game would refuse: a town not in extracted/fly.json or not visited yet (its FLAG_VISITED flag), a map whose type does not
allow Fly, no healthy party member that knows or can learn Fly (learnsets.json), the Fly badge missing (when the profile read it from this ROM).
Then: Start > POKéMON > the Fly user > its Fly entry > the Fly map. The map's cursor and the section under it
are read from the open map's own struct (_region_map): the cursor goes to the town's square and A is pressed only with
the town under it. A game with several region maps (fly.json `squares`) has the town on another square of each: they
are tried in turn. Without that struct the cursor is driven blind: first pushed into the grid's top-left corner (it stops
at the edges, expansion 1.9.3 region_map.c ProcessRegionMapInput_Full), then square by square to the town. Success is
judged only by the arrival: the player on the town's map.
"""
from __future__ import annotations

import json
import re
import struct

from pipeline.emu.client import MAX_STEPS, KeyPress
from pipeline.exec.menus import MenuDriver, MenuError
from pipeline.exec.result import goal_result
from pipeline.exec.travel import _norm, match_towns
from pipeline.rom.field_moves import BASE_BASIS, field_moves

# expansion 1.9.3 party_menu.c sFieldMoves: the moves that get a field-move entry in the party submenu
FIELD_MOVE_NAMES = {"cut", "flash", "rocksmash", "strength", "surf", "fly", "dive", "waterfall", "teleport", "dig",
                    "secretpower", "milkdrink", "softboiled", "sweetscent"}
# overworld.c Overworld_MapTypeAllowsTeleportAndFly: MAP_TYPE_TOWN, CITY, ROUTE, OCEAN_ROUTE
FLY_MAP_TYPES = {1: "town", 2: "city", 3: "route", 6: "ocean route"}
MAP_TYPE_NAMES = {0: "none", 4: "underground", 5: "underwater", 7: "unknown", 8: "indoor", 9: "secret base"}
GRID_W = 28           # region_map.h MAP_WIDTH: more presses than this reach the left edge from anywhere
# a 2-frame hold moves one square (region_map.c cursorMovementFrameCounter is 4): measured live on Seaglass (D-299)
CURSOR_HOLD, CURSOR_RELEASE = 2, 10
# struct RegionMap (region_map.h, the same in vanilla and expansion 1.15.2): u16 mapSecId @0, u16 cursorPosX, Y @0x54;
# the grid's top-left square is cursor (1, 2) (MAPCURSOR_X_MIN, MAPCURSOR_Y_MIN)
CURSOR_OFF, CURSOR_MIN, GRID_H = 0x54, (1, 2), 15
EWRAM, EWRAM_SIZE, READ_CHUNK = 0x02000000, 0x40000, 0x4000
AIM_TRIES = 3         # times the way to a square is pressed again when a press was not taken
OPEN_POLLS, STABLE_POLLS, FADE_FRAMES = 20, 4, 60
ARRIVE_POLLS, ARRIVE_FRAMES, STAYED_POLLS = 30, 30, 4    # after A: wait for the map change; the Fly map still up
                                                        # after STAYED_POLLS reads means A flew nowhere
UNVERIFIED = "the Fly map is known only by what A on Fly opened (no profile mode_signatures.fly_map)"


def _plain(name) -> str:
    return re.sub(r"[^a-z]", "", str(name or "").lower())


def _cursor_path(x: int, y: int) -> list[tuple[str, ...]]:
    """Key steps from anywhere to square (x, y): Up+Left into the top-left corner, then Right+Down, Right, Down."""
    return [("Up", "Left")] * GRID_W + _cursor_moves(x, y)


def _cursor_moves(dx: int, dy: int) -> list[tuple[str, ...]]:
    """Key steps for a move of (dx, dy) squares: the diagonal part first."""
    h, v = "Right" if dx > 0 else "Left", "Down" if dy > 0 else "Up"
    dx, dy = abs(dx), abs(dy)
    d = min(dx, dy)
    return [(h, v)] * d + [(h,)] * (dx - d) + [(v,)] * (dy - d)


_LEARNSETS: dict = {}     # {(learnsets.json path, mtime): its records}: the last file read


class FlyMixin:
    """Expects Executor's client, profile, rom, world_cache, _state(), menus, _goal_run, _await."""

    _fly_cache: dict | None = None
    _fly_tables = None

    def _fly_data(self) -> dict | None:
        if not self._fly_cache:          # a missing file is not cached: `nuz extract` may write it mid-session
            from pipeline import paths
            p = paths.rom_dir(self.profile.rom_id) / "extracted" / "fly.json"
            self._fly_cache = json.loads(p.read_text()) if p.exists() else None
        return self._fly_cache or None

    def _fly_move_names(self, mon) -> list[str | None]:
        """Names of `mon`'s moves in slot order (None for an unread one)."""
        if self._fly_tables is None:
            from pipeline.rom.tables import RomTables
            self._fly_tables = RomTables(self.rom, self.profile)
        out = []
        for m in getattr(mon, "moves", None) or []:
            if m:
                try:
                    out.append(self._fly_tables.move(m).name)
                except Exception:  # noqa: BLE001 - unread: the entry check below refuses on it
                    out.append(None)
        return out

    def _fly_learnsets(self) -> dict:
        from pipeline import paths
        from pipeline.nuzlocke.lookups import Extracted
        d = paths.rom_dir(self.profile.rom_id) / "extracted"
        f = d / "learnsets.json"
        key = (str(f), f.stat().st_mtime_ns if f.exists() else None)    # read once per file version (travel's legs)
        if key not in _LEARNSETS:
            _LEARNSETS.clear()
            _LEARNSETS[key] = Extracted(d).learnsets
        return _LEARNSETS[key]

    def fly(self, destination: str) -> dict:
        goal = {"type": "fly", "destination": destination}
        s = self._state()

        def no(reason, hint, **extra):
            out = goal_result("failed", goal, reason, 0, s, hint + "; nothing was pressed")
            out.update(extra)
            return out

        if s.mode != "overworld":
            return no("not_in_overworld", f"Fly is used from the overworld (mode is {s.mode})")
        data = self._fly_data()
        if not data:
            return no("not_extracted", "extracted/fly.json is missing: run `nuz extract <rom-id>`")
        dests = {d["name"]: d for d in data["destinations"]}
        known = bool(s.flags) and all(d["visited_flag"] // 8 < len(s.flags) for d in dests.values())
        if not known:
            return no("flags_unread", "the game's flags could not be read, so which towns Fly can reach is unknown")
        flyable = [n for n, d in dests.items() if s.flag(d["visited_flag"])]
        hits = match_towns(_norm(destination or ""), dests)
        if len(hits) != 1:
            return no("bad_target", f"{destination!r} names {'several towns' if hits else 'no town on the Fly map'}",
                      **({"candidates": hits} if hits else {}), flyable=flyable)
        dest = dests[hits[0]]
        if dest["name"] not in flyable:
            return no("not_visited", f"{dest['name']} is not visited yet: Fly reaches only towns you have been to",
                      flyable=flyable)
        if f"{s.map_group}.{s.map_num}" == dest["map"]:
            return no("already_there", f"you are in {dest['name']} already")
        try:
            mt = self.world_cache.get(self.client, self.profile, self.rom, s).map.map_type
        except Exception:  # noqa: BLE001 - unread: the game's own reply decides
            mt = None
        if mt is not None and mt not in FLY_MAP_TYPES:
            return no("fly_not_allowed_here", f"this map's type is {MAP_TYPE_NAMES.get(mt, mt)}: the game allows Fly "
                      "only in towns, cities and on routes (\"Can't use that here\"). Go outside first")
        ls = self._fly_learnsets()
        users = []                  # (slot, mon, move names, knows Fly): knowers, then those that can learn it (D-320)
        for i, m in enumerate(s.party):
            if not hasattr(m, "personality") or getattr(m, "is_egg", False) or (getattr(m, "hp", 0) or 0) <= 0:
                continue
            names = self._fly_move_names(m)
            rec = ls.get(str(getattr(m, "species", ""))) or {}
            tm = {_plain(n) for mid, n in zip(rec.get("teachable", []), rec.get("teachable_names", []))
                  if mid in rec.get("tm", [])}
            knows = "fly" in map(_plain, names)
            if knows or "fly" in tm:
                users.append((i, m, names, knows))
        users.sort(key=lambda u: not u[3])
        if not users:
            return no("no_fly_user", "no party Pokémon with HP left knows or can learn Fly" + (
                "" if ls else " (extracted/learnsets.json is missing: only Pokémon that know Fly were counted)"))
        fm = field_moves(self.profile)
        badge = fm["badges"].get("Fly")
        read_here = fm.get("basis") is None and BASE_BASIS not in (fm.get("evidence") or {}).get("Fly", BASE_BASIS)
        if read_here and badge and s.badges is not None and badge not in s.badges:
            return no("badge_missing", f"Fly needs badge {badge} (profile mechanics.field_moves, read from this ROM)")
        slot, mon, names, knows = users[0]
        hm = [r for r in self._item_table().values() if _plain(r.get("tm_move_name")) == "fly"]
        teach = f"teach it {hm[0]['name'] if hm else 'Fly'} (`use_item`)"
        unlearned = fm.get("unlearned_hm_use")       # discovery step hm_unlearned; absent: the menu decides
        untaught = not knows and None not in names     # an unread move might be Fly: no claim either way (D-320)
        if untaught and unlearned is False:
            return no("fly_not_learned", f"{mon.nickname} can learn Fly but this game lets a Pokémon use an HM move only "
                      f"once learned (profile mechanics.field_moves.unlearned_hm_use): {teach}")
        if untaught and unlearned and hm:
            bag = self._read_bag()
            rows = [bag.get(r.get("pocket")) for r in hm]
            if all(isinstance(x, list) for x in rows) and not any(
                    e["id"] == r["id"] and e["qty"] > 0 for r, x in zip(hm, rows) for e in x):
                return no("hm_not_in_bag", f"{mon.nickname} can use Fly unlearned only with {hm[0]['name']} in the bag")
        squares = dest.get("squares") or [dest["square"]]
        prev = (s.map_group, s.map_num)

        def body(d: MenuDriver, res):
            d.open_party()
            d.open_submenu(slot)
            texts = d.entries("party_submenu")
            named = [i for i, t in enumerate(texts) if _plain(t) == "fly"]
            fields = [i for i, t in enumerate(texts) if t == "<field move>"]
            mine = [n for n in names if _plain(n) in FIELD_MOVE_NAMES]
            if len(named) == 1:
                idx = named[0]
            elif untaught and not fields:
                raise MenuError("fly_not_learned", f"{mon.nickname} can learn Fly but this game lists it only once "
                                f"learned (its menu {texts}): {teach}; nothing flown")
            elif knows and None not in names and len(fields) >= len(mine):    # known moves' entries first (D-299)
                idx = fields[[_plain(n) for n in mine].index("fly")]
            else:
                raise MenuError("entry_not_found", f"{mon.nickname}'s menu {texts} does not show which entry is Fly "
                                f"(its field moves {mine}{', a move unread' if None in names else ''}); nothing chosen")
            d.move_cursor("gPartySubmenuCursor", idx, f"{mon.nickname}'s menu -> Fly")
            prompt = d.message()
            d.tap("A", 30)
            try:
                cb2 = self._fly_map_open(d)
            except MenuError as e:        # B on a screen not known to be the Fly map could do anything: leave it
                return res("interrupted", e.reason, self._state(), e.hint + ". The screen Fly opened (the Fly map?) "
                           "is still open: close it by hand (B)", **({"menu": e.facts} if e.facts else {}))
            if cb2 is None:
                msg = d.message()            # the refusal may be drawn without gStringVar4: never quote the old prompt
                raise MenuError("fly_refused", f"Fly did not open the Fly map; the game says {msg!r}" if msg and
                                msg != prompt else f"the game refused Fly (text unread; screen {d.screen()})", d.screen())
            rmap = self._region_map()
            if rmap is None:
                sq, seen = squares[0], ""
                self._press_cursor(d, _cursor_path(*sq))
            else:
                sq, seen = self._aim(d, rmap, cb2, dest["mapsec"], squares)
            if sq is None:
                closed = self._close_fly_map(d, cb2) if self._cb2() == cb2 else "nothing more was pressed: check get_state"
                return res("failed", "not_flown", self._state(), f"the cursor was not put on {dest['name']}, so A was "
                           f"not pressed ({seen}): {closed}",
                           destination=dest["name"], fly_map={"cb2": hex(cb2), "square": None})
            d.tap("A", 30)
            st = self._fly_arrival(prev, cb2)
            fly_map = {"cb2": hex(cb2), "square": sq} | ({} if self.profile.mode_signatures.get("fly_map") else
                                                         {"unverified": UNVERIFIED})
            here = f"{st.map_group}.{st.map_num}"
            if here == dest["map"]:
                return res("done", "flew", st, destination=dest["name"], user=mon.nickname, fly_map=fly_map)
            if (st.map_group, st.map_num) != prev:
                return res("failed", "wrong_destination", st, f"landed on map {here}, expected {dest['map']} "
                           f"({dest['name']})" + (": the Fly map cursor missed (it could not be read)"
                                                  if rmap is None else ""),
                           destination=dest["name"], fly_map=fly_map)
            if self._cb2() != cb2:        # the Fly map closed yet no map change: the field may be locked, press nothing
                return res("failed", "not_flown", st, f"the Fly map closed but the player is still on map {here} "
                           f"after {ARRIVE_POLLS * ARRIVE_FRAMES} frames; nothing more was pressed: check get_state",
                           destination=dest["name"], fly_map=fly_map)
            closed = self._close_fly_map(d, cb2)
            return res("failed", "not_flown", self._state(), "A on the Fly map did not fly (" + (
                       "the cursor, which could not be read, was not on a town you can fly to" if rmap is None else
                       f"{dest['name']} was under the cursor: the game does not fly there now")
                       + f", or the game asked something): {closed}", destination=dest["name"],
                       fly_map=fly_map)

        return self._goal_run(self.menus, goal, s, body, failed=("fly_refused", "fly_not_learned"), noun="the party menu")

    def _press_cursor(self, d: MenuDriver, path: list[tuple[str, ...]]) -> None:
        for i in range(0, len(path), MAX_STEPS):
            chunk = path[i:i + MAX_STEPS]
            self.client.press([KeyPress(k, CURSOR_HOLD, CURSOR_RELEASE) for k in chunk])
            d.presses += len(chunk)

    def _region_map(self) -> int | None:
        """Address of the open Fly map's struct RegionMap, or None unless exactly one place fits. region_map.c keeps
        sRegionMap and sFlyMap side by side, both into one heap block: struct FlyMap {callback; u16 state, mapSecId;
        struct RegionMap @8}, so sRegionMap == sFlyMap + 8."""
        ram = b"".join(self.client.read(EWRAM + o, READ_CHUNK) for o in range(0, EWRAM_SIZE, READ_CHUNK))
        words = struct.unpack(f"<{len(ram) // 4}I", ram)
        hits = set()
        for region, fly in zip(words, words[1:]):
            off = fly - EWRAM
            if region != fly + 8 or off % 4 or not 0 <= off <= len(ram) - 8 - CURSOR_OFF - 4:
                continue
            x, y = struct.unpack_from("<HH", ram, off + 8 + CURSOR_OFF)
            if words[off // 4] >> 25 == 4 and words[off // 4] & 1 and 0 <= x - CURSOR_MIN[0] < GRID_W \
                    and 0 <= y - CURSOR_MIN[1] < GRID_H:        # its callback is a ROM function
                hits.add(region)
        return hits.pop() if len(hits) == 1 else None

    def _aim(self, d: MenuDriver, rmap: int, cb2: int, mapsec: int, squares: list) -> tuple[list | None, str]:
        """Move the cursor to the first of `squares` that has `mapsec` under it: (that square, ""), or (None, what was
        seen). Stops at once when the Fly map is no longer open or the position read is off the grid."""
        seen = []
        for sq in squares:
            for left in range(AIM_TRIES, -1, -1):
                x, y = struct.unpack("<HH", self.client.read(rmap + CURSOR_OFF, 4))
                at = [x - CURSOR_MIN[0], y - CURSOR_MIN[1]]
                if self._cb2() != cb2:
                    return None, "; ".join([*seen, "the Fly map closed while the cursor was moving"])
                if not (0 <= at[0] < GRID_W and 0 <= at[1] < GRID_H):
                    return None, "; ".join([*seen, f"the cursor read {at}, off the {GRID_W}x{GRID_H} grid"])
                if at == list(sq) or not left:
                    break
                self._press_cursor(d, _cursor_moves(sq[0] - at[0], sq[1] - at[1]))
            if at != list(sq):
                seen.append(f"the cursor did not reach {sq}: it stayed at {at} after {AIM_TRIES} tries")
                continue
            under = int.from_bytes(self.client.read(rmap, 2), "little")
            if under == mapsec:
                return sq, ""
            seen.append(f"at {sq} the map section under the cursor read {under}, not the town's {mapsec}")
        return None, "; ".join(seen)

    def _fly_map_open(self, d: MenuDriver) -> int | None:
        """callback2 of the screen A on Fly opened, once it holds still (STABLE_POLLS reads) and has faded in; None
        when the party menu stayed (the game refused). The profile's `mode_signatures.fly_map`, when present, must
        match; without it the screen is known only by what opened it."""
        sig = self.profile.mode_signatures
        last, same = None, 0
        for _ in range(OPEN_POLLS):
            self.client.advance(15)
            cb2 = self._cb2()
            if cb2 in (sig.get("party_menu"), sig.get("overworld")):
                last, same = None, 0
                continue
            same = same + 1 if cb2 == last else 1
            last = cb2
            if same >= STABLE_POLLS:
                if sig.get("fly_map") not in (None, cb2):
                    raise MenuError("menu_desync", f"Fly opened callback2 {cb2:#x}, not the profile's fly_map "
                                    f"{sig['fly_map']:#x}; nothing pressed on it", "other")
                self.client.advance(FADE_FRAMES)
                return cb2
        return None

    def _cb2(self) -> int:
        return int.from_bytes(self.client.read(self.profile.symbols["gMain"].addr + 4, 4), "little")

    def _fly_arrival(self, prev, cb2: int):
        """The state once the map changed and settled; the state now when it did not (the Fly map stayed up)."""
        for i in range(ARRIVE_POLLS):
            self.client.advance(ARRIVE_FRAMES)
            st = self._state()
            if (st.map_group, st.map_num) != prev:
                return self._await(prev)
            if i + 1 >= STAYED_POLLS and self._cb2() == cb2:
                break
        return st

    def _close_fly_map(self, d: MenuDriver, cb2: int) -> str:
        """B on the Fly map (it goes back to the party menu), then B out of the menus. B only, and only on that screen."""
        if self._cb2() == cb2:
            d.tap("B", 60)
            d.wait(lambda: d.screen() != "other", 20)
        if d.screen() == "other":
            return "the Fly map did not close with B: close it by hand (B)"
        return "closed it with B" if d.back_to_overworld() else "the menus did not close with B: close them by hand"
