"""nickname: type a name on the game's keyboard and confirm it.

The keyboard is modelled from what discovery saw (``nuz discover --only naming_screen``): three character grids
decoded from ROM tables (rows x columns per page), the cursor cell read from RAM, and a cursor graph (where
Left/Right/Up/Down and SELECT take the cursor from every cell: the keyboard wraps, the button column is shorter, a
page switch lands on a clamped cell). For each character the planner finds the shortest key sequence over that
graph from the cursor cell to the character's cell (switching page first when it is on another page), every
press is followed by a read of the cursor cell (a press that lands elsewhere than planned is re-planned from the
actual cell), A is pressed only when the RAM cursor is on the target cell, and the name buffer is checked after
every A: it must have gained exactly that character (a wrong one is backspaced with B and retyped once). The name
is confirmed with START (the cursor must land on the OK cell) and A; the party/PC is read back after.
Nothing is ever confirmed with a wrong buffer, and B is pressed only while the buffer is not empty.
"""
from __future__ import annotations

import struct

from pipeline.exec.menus import MenuDriver, MenuError
from pipeline.exec.result import goal_result
from pipeline.rom.charmap import decode_text
from pipeline.rom.discover.core import EWRAM, snapshot
from pipeline.rom.discover.naming_screen import bfs, decode_graph, heap_headers, template_max_chars
from pipeline.world.rom_image import ROM_BASE
from pipeline.state.pokemon import NICKNAME_MAX

SELECT, START = "Select", "Start"
READ_POLLS = 10
TEMPLATE_KINDS = {1: "player", 2: "box", 3: "pokemon", 4: "walda"}    # iconFunction -> what is being named


def char_cells(layout: dict) -> dict[str, list[tuple[str, int, int]]]:
    """{character: [(page name, x, y)]} from the decoded grids (a blank cell types a space)."""
    out: dict[str, list] = {}
    for page, rows in layout["grids"].items():
        for y, row in enumerate(rows):
            for x, ch in enumerate(row):
                out.setdefault(ch, []).append((page, x, y))
    return out


def plan_char(graph: dict, pages: dict, cells: dict, ch: str, here: tuple) -> tuple[tuple, list[str]] | None:
    """(target state, keys): the cheapest way from ``here`` (page value, x, y) to a cell holding ``ch``."""
    best = None
    for page, x, y in cells.get(ch, []):
        target = (pages[page], x, y)
        keys = bfs(graph, here, target)
        if keys is not None and (best is None or len(keys) < len(best[1])):
            best = (target, keys)
    return best


class NamingDriver(MenuDriver):
    _ptr: int | None = None

    def check(self) -> None:
        """Also forgets the keyboard struct's address: each nickname call finds the live one again."""
        self._ptr = None
        lay = self.p.layouts.get("NamingScreen") or {}
        miss = [f"layouts.NamingScreen.{k}" for k in ("grids", "moves", "pages", "buffer_off", "page_off", "template_off",
                                                      "start_cell") if k not in lay]
        if "sNamingCursor" not in self.p.symbols:
            miss.append("symbol:sNamingCursor")
        if "naming_screen" not in self.p.mode_signatures:
            miss.append("mode:naming_screen")
        if miss:
            raise MenuError("not_discovered", f"needs {', '.join(miss)}: run `nuz discover <rom> --only naming_screen` with "
                            "the keyboard open (nothing was pressed)")

    @property
    def lay(self) -> dict:
        return self.p.layouts["NamingScreen"]

    def graph(self) -> dict:
        if not hasattr(self, "_graph"):
            self._graph = decode_graph(self.lay["moves"])
        return self._graph

    def on_keyboard(self) -> bool:
        return struct.unpack_from("<I", self.c.read(self._addr("gMain"), 8), 4)[0] == self.p.mode_signatures["naming_screen"]

    def struct_ptr(self) -> int:
        """The keyboard struct: the one allocated heap block whose data holds a ROM naming-screen template pointer at
        ``template_off``, found by walking EWRAM's heap headers once per nickname call. A RAM word that pointed at the
        struct when discovery ran can be an incidental copy that dies with the emulator session."""
        if self._ptr is None:
            off, (lo, _) = self.lay["template_off"], EWRAM
            ew = snapshot(self.c, (EWRAM,))[lo]
            data = self.rom.bytes_at(ROM_BASE, len(self.rom))
            live = [h + 16 for h, (alloc, size) in heap_headers(ew, self.p).items()
                    if alloc and size >= off + 4 and h - lo + 16 + off + 4 <= len(ew)
                    and template_max_chars(data, struct.unpack_from("<I", ew, h - lo + 16 + off)[0])]
            if len(live) != 1:
                raise MenuError("not_discovered", f"{len(live)} allocated heap blocks hold a naming-screen template at "
                                f"+0x{off:X} (need one): re-run `nuz discover <rom> --only naming_screen` with the keyboard open")
            self._ptr = live[0]
        return self._ptr

    def state(self) -> tuple[int, int, int]:
        x, y = struct.unpack("<HH", self.c.read(self._addr("sNamingCursor"), 4))
        return self.c.read(self.struct_ptr() + self.lay["page_off"], 1)[0], x, y

    def buffer(self) -> str:
        raw = self.c.read(self.struct_ptr() + self.lay["buffer_off"], 16)
        end = raw.find(b"\xff")
        return decode_text(raw[:end if end >= 0 else len(raw)] + b"\xff")

    def template(self) -> bytes:
        """The live NamingScreenTemplate {copyExistingString, maxChars, iconFunction, ...} in ROM."""
        tp = struct.unpack("<I", self.c.read(self.struct_ptr() + self.lay["template_off"], 4))[0]
        return self.rom.bytes_at(tp, 6)

    def max_chars(self) -> int:
        return self.template()[1]

    def kind(self) -> str | None:
        """What the keyboard names, from the template's iconFunction (expansion 1.9.3 naming_screen.c sIconFunctions)."""
        return TEMPLATE_KINDS.get(self.template()[2])

    def ok_state(self) -> tuple[int, int, int]:
        p, xy = self.lay["start_cell"].split(":")
        x, y = xy.split(",")
        return int(p), int(x), int(y)

    # -- moving -------------------------------------------------------------------------------
    def go(self, goal: tuple, what: str) -> None:
        """Press the planned keys to ``goal``, re-planning from the actual cell after any press that landed elsewhere."""
        g = self.graph()
        for _ in range(6):
            here = self.state()
            if here == goal:
                return
            keys = bfs(g, here, goal)
            if keys is None:
                raise MenuError("menu_desync", f"{what}: no known path from cell {here} to {goal}")
            for k in keys:
                want = g.get(here, {}).get(k)
                if k == SELECT:            # the page swap is animated and drops keys: the full wait
                    self.tap(k, 30)
                else:
                    self.tap_until(k, lambda want=want: self.state() == want, 30)
                nxt = self.state()
                if nxt != want:
                    break                      # a dropped press (or an unexpected jump): re-plan from where we are
                here = nxt
        if self.state() != goal:
            raise MenuError("menu_desync", f"{what}: the cursor never reached {goal} (at {self.state()})")

    def type_char(self, ch: str, want: str) -> None:
        plan = plan_char(self.graph(), self.lay["pages"], char_cells(self.lay), ch, self.state())
        if plan is None:
            raise MenuError("bad_char", f"{ch!r} is not on the keyboard")
        target = plan[0]
        for attempt in range(2):
            self.go(target, f"move to {ch!r}")
            if self.state() != target:
                raise MenuError("menu_desync", f"the cursor is not on {ch!r} before A")
            self.tap("A", 40)
            if self.wait(lambda: self.buffer() == want, 6):
                return
            prev = want[:-1]
            for _ in range(4):                 # a wrong or doubled letter is deleted; a dropped A needs nothing
                got = self.buffer()
                if got == prev or not got:
                    break
                self.tap("B", 40)
            if self.buffer() != prev:
                break
        raise MenuError("menu_desync", f"typing {ch!r}: the buffer reads {self.buffer()!r}, expected {want!r}")

    def clear(self) -> None:
        for _ in range(self.max_chars() + 2):
            if not self.buffer():
                return
            self.tap("B", 40)                  # B only while there is something to delete
        if self.buffer():
            raise MenuError("menu_desync", f"could not empty the name buffer ({self.buffer()!r})")

    def confirm(self, name: str) -> None:
        if self.buffer() != name:
            raise MenuError("menu_desync", f"the buffer reads {self.buffer()!r}, not {name!r}: nothing confirmed")
        ok = self.ok_state()
        if self.state()[1:] != ok[1:]:
            self.tap(START, 40)
        if self.state()[1:] != ok[1:]:
            raise MenuError("menu_desync", f"START did not put the cursor on OK {ok} (at {self.state()}): nothing confirmed")
        self.tap("A", 60)

    def finish_sent_to_pc(self) -> bool:
        """A caught Pokémon named with a full party: the game shows "sent to the PC" inside the naming screen
        (naming_screen.c MainState_WaitSentToPCMessage) and closes the keyboard only after A. True when it closed."""
        before = self.message()
        for _ in range(READ_POLLS):            # only that the message string is set; the printer may still be typing it
            self.c.advance(30)
            now = self.message()
            if now == before:
                break
            before = now
        for _ in range(2):
            if not self.on_keyboard():         # it closed by itself: an A now would land on the next screen
                return True
            if self.state()[1:] != self.ok_state()[1:]:
                return False                   # the cursor left OK: an A here would type or press something else
            self.tap("A", 30)
            if self.wait(lambda: not self.on_keyboard(), 12):
                return True
        return False


class NamingMixin:
    """Expects Executor's client, profile, rom, _state(), _read_pc()."""

    _naming_cache: NamingDriver | None = None

    @property
    def naming(self) -> NamingDriver:
        if self._naming_cache is None:
            self._naming_cache = NamingDriver(self.client, self.profile, self.rom)
        return self._naming_cache

    def taken_names(self) -> set[str]:
        out = {m.nickname.strip().casefold() for m in self._state().party if getattr(m, "nickname", "")}
        try:
            for b in self._read_pc().get("boxes") or []:
                out |= {m["mon"].nickname.strip().casefold() for m in b["mons"] if getattr(m["mon"], "nickname", "")}
        except Exception:  # noqa: BLE001 - the PC is not discovered or readable: the party alone is checked here
            pass
        return out

    def _find_named(self, name: str):
        want = name.strip().casefold()
        for i, m in enumerate(self._state().party):
            if getattr(m, "nickname", "").strip().casefold() == want:
                return m, "party", i + 1, None
        try:
            for b in self._read_pc().get("boxes") or []:
                for e in b["mons"]:
                    if getattr(e["mon"], "nickname", "").strip().casefold() == want:
                        return e["mon"], "box", b["index"] + 1, e["slot"] + 1
        except Exception:  # noqa: BLE001
            pass
        return None

    def _name_raters(self) -> str:
        """Who names a Pokémon the game did not ask about, and where, from the maps' own names."""
        try:
            at = [f"{nm} (map {k})" for k, nm in self._nav().map_names.items() if "name rater" in nm.casefold()]
        except Exception:  # noqa: BLE001 - no extracted maps: where he lives is unknown
            at = []
        return "a Name Rater renames a party Pokémon: " + (", ".join(at) or "the map data names none")

    def nickname(self, name: str) -> dict:
        goal = {"type": "nickname", "name": name}
        s = self._state()
        d = self.naming
        try:
            d.check()
        except MenuError as e:
            return goal_result("failed", goal, e.reason, 0, s, e.hint)
        if not d.on_keyboard():
            return goal_result("failed", goal, "not_on_keyboard", 0, s,
                               "the naming keyboard is not open; nothing pressed. If the game asks \"give a nickname?\", answer "
                               "yes first (answer_prompt in a battle, choose(0) out of one). If it asks nothing, as with some "
                               "gifts, " + self._name_raters())
        if not isinstance(name, str) or not name.strip() or name != name.strip():
            return goal_result("failed", goal, "bad_name", 0, s, "give a name without leading or trailing spaces; nothing pressed")
        cells = char_cells(d.lay)
        bad = sorted({ch for ch in name if ch not in cells})
        if bad:
            out = goal_result("failed", goal, "unsupported_character", 0, s,
                              f"the keyboard has no {bad}: use letters, digits and the symbols it shows; nothing pressed")
            out["keyboard"] = {p: rows for p, rows in d.lay["grids"].items()}
            return out
        stored = NICKNAME_MAX[self.profile.layout]
        try:
            what, screen = d.kind(), d.max_chars()
        except MenuError as e:
            return goal_result("failed", goal, e.reason, 0, s, e.hint)
        mon = what in ("pokemon", None)           # an unreadable kind keeps the Pokémon rules
        limit = min(screen, stored) if mon else screen
        if len(name) > limit:
            return goal_result("failed", goal, "too_long", 0, s,
                               f"the name has {len(name)} characters, the limit is {limit} (the screen takes {screen}"
                               + (f"; a Pokémon stores {stored} on the {self.profile.layout} layout" if mon else "")
                               + "); nothing pressed")
        if mon and name.strip().casefold() in self.taken_names():
            return goal_result("failed", goal, "name_taken", 0, s, f"{name!r} is already a nickname in the party or the PC; nothing pressed")
        presses0, full, sent = d.presses, len(s.party) == 6, False
        foes = self._foes()       # read now: the battle's end zeroes gEnemyParty while a full party's PC message shows

        def res(status, reason, st=None, hint=None, **kw):
            out = goal_result(status, goal, reason, d.presses - presses0, st or s, hint)
            out.update(kw)
            if sent and kw.get("where") == "box":     # nothing on screen proves the message: the box readback does
                out["sent_to_pc"] = True
            return out

        try:
            d.clear()
            for i, ch in enumerate(name):
                d.type_char(ch, name[:i + 1])
            d.confirm(name)
            if not d.wait(lambda: not d.on_keyboard(), 12):
                if not (what == "pokemon" and full and d.finish_sent_to_pc()):
                    raise MenuError("menu_desync", "the keyboard is still open after OK")
                sent = True
        except MenuError as e:
            if e.reason == "bad_char":
                return res("failed", e.reason, hint=e.hint)
            return res("interrupted" if d.on_keyboard() else "failed", e.reason, self._state(),
                       e.hint + (" The keyboard is still open: call nickname again or press B to back out." if d.on_keyboard() else ""))
        if what == "player":
            for _ in range(READ_POLLS):
                if self._state().player_name == name:
                    return res("done", "named", self._state(), name=name, what=what)
                self.client.advance(30)
            return res("done", "named_unverified", self._state(), f"the keyboard closed after OK but the player's name "
                       f"reads {self._state().player_name!r}, not {name!r}", what=what)
        if not mon:
            return res("done", "named_unverified", self._state(),
                       f"this keyboard named the {what}, not a Pokémon: nothing was read back", what=what)
        found = None
        for _ in range(READ_POLLS):
            found = self._find_named(name)
            if found:
                break
            self.client.advance(30)
        st = self._field_unlocked()
        if not found and (m := self._named_catch(name)):
            # the battle still asks where a catch goes (a full party): named, in neither the party nor the PC yet
            ev = {"type": "nickname", "personality": m.personality, "name": name, "species": m.species, "where": None}
            return self._battle_goes_on(foes, res("done", "named", st, nickname_event=ev, name=name, where=None,
                                                  what="pokemon"))
        if not found:
            return self._battle_goes_on(foes, res("done", "named_unverified", st,
                       f"the keyboard closed after OK but no party/PC Pokémon reads {name!r} yet"
                       + ("; the keyboard's kind could not be read: this may be the player's or a box's name" if what is None else ""),
                       what=what))
        found_mon, where, a, b = found
        ev = {"type": "nickname", "personality": found_mon.personality, "name": name, "species": found_mon.species,
              "where": where, **({"party_slot": a} if where == "party" else {"box": a, "box_slot": b})}
        return self._battle_goes_on(foes, res("done", "named", st, nickname_event=ev, name=name, where=where,
                                        what="pokemon"))

    def _field_unlocked(self):
        """The state once the field is back: the return from the keyboard (or a catch's battle) loads the map (unknown),
        then keeps the field locked with no text while it fades in, which reads as an empty dialogue. An unknown screen
        with a catch's battle still open is after_naming's to read. Bounded, nothing pressed."""
        in_battle = getattr(getattr(self, "_battle", None), "naming_open", False)
        s = self._state()
        for _ in range(READ_POLLS):
            if not (s.mode == "dialogue" and not s.text and not s.prompt_open or s.mode == "unknown" and not in_battle):
                break
            self.client.advance(30)
            s = self._state()
        return s

    def _battle_goes_on(self, foes: set | None, out: dict) -> dict:
        """A catch's keyboard (the battle actor stopped at it): naming does not end the battle. Off the field the actor
        drives on as battle_turn would, so an evolution after the battle stops at interrupted/evolution with its packet
        (issues 385/386); the naming's keys ride on its result, `named` keeping the naming's reason."""
        b = getattr(self, "_battle", None)        # _battle, not .battle: never builds the actor here
        if b is None or not b.naming_open:
            return out                            # a gift's or an Egg's keyboard: no battle goes on
        b.naming_open = False
        if self._state().mode in ("overworld", "dialogue"):
            return out
        p = (out.get("nickname_event") or {}).get("personality")
        if p is not None and foes is not None and p not in foes:
            return out                            # a stale flag (keyboard left by press_buttons): an Egg's or a gift's
        r = b.after_naming()
        hint = "\n".join(h for h in (out.get("hint"), r.get("hint")) if h)
        keep = {k: out[k] for k in ("goal", "nickname_event", "name", "where", "what", "sent_to_pc") if k in out}
        return {**r, **keep, "named": out["reason"], **({"hint": hint} if hint else {})}

    def _named_catch(self, name: str):
        """The Pokémon in gEnemyParty that carries `name`, while the battle that caught it goes on; None otherwise."""
        if not getattr(getattr(self, "_battle", None), "naming_open", False):
            return None
        want = name.casefold()
        return next((m for m in self._foe_mons() or [] if getattr(m, "nickname", "").strip().casefold() == want), None)

    def _foes(self) -> set | None:
        """The personalities in gEnemyParty, read while the keyboard is open: a catch's Pokémon is there, an Egg's, a
        gift's or a renamed one is not. None when unreadable (naming_open alone decides)."""
        mons = self._foe_mons()
        return None if mons is None else {m.personality for m in mons}

    def _foe_mons(self) -> list | None:
        from pipeline.state.reader import PARTY_BYTES, _decode_slots, _optional

        sym = _optional(self.profile, "gEnemyParty")
        try:
            raw = self.client.read(sym.addr, PARTY_BYTES) if sym is not None else None
        except Exception:  # noqa: BLE001 - unreadable: the flag decides
            raw = None
        return None if raw is None else [m for m in _decode_slots(raw, 6, self.profile.layout) if hasattr(m, "personality")]
