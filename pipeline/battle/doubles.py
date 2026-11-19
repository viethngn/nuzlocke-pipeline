"""Double and partner battles on `BattleActor`: read-only views (get_state's battle block, battle_preview).

Taken only when the battle screen reads the double bit; single battles never reach this code.
"""

from __future__ import annotations

from dataclasses import replace

from pipeline.battle.field_screen import FieldScreen, read_field_screen
from pipeline.battle.preview_doubles import doubles_preview
from pipeline.battle.screen import prompt_kind
from pipeline.battle.seats import BATTLER, PARTNER_SLOTS, POSITIONS, can_back_out, screen_for, target_battler
from pipeline.battle.state import FieldState, read_field
from pipeline.state.pokemon import Mon

# Polling caps only (plan's call); Task 15 replaces them with measured values.
PICKER_FRAMES = 120         # a committing A: the seat's controller leaves its screen; a target screen opens
SEAT_FRAMES = 240           # a seat's next menu (move menu, party menu) opens
BACK_FRAMES_D = 300         # after a B: the screen one level back shows
AIM_KEYS = 4                # Right presses at most in the target picker
D_IDLE, D_CURSOR_WAIT = 10, 24
MENU_OF = {"action": "action_menu", "move": "move_menu"}
SCREEN_PHASE = {"picker": "target_picker", "show_targets": "show_targets", "show_field": "show_field"}
BACK_TO = {"target_picker": "move_menu", "show_targets": "move_menu", "show_field": "move_menu",
           "move_menu": "action_menu"}


class DoublesMixin:
    _format = None      # the format of the battle in progress (set by the doubles turn, reset at its end)

    def _field(self) -> FieldState | None:
        return read_field(self.client, self.profile, self.tables, was_in_battle=True)

    def _fscreen(self) -> FieldScreen:
        return read_field_screen(self.client, self.profile)

    def _screens(self) -> set[str]:
        """The target screens this ROM's profile can drive (a move opening another one is refused)."""
        s, sigs = self.profile.symbols, self.profile.battle_signatures
        wide = all((s.get(k) is not None and s[k].size >= 4) for k in ("gActionSelectionCursor",
                                                                          "gMoveSelectionCursor"))
        tcur = s.get("gMultiUsePlayerCursor")
        out = {"picker"} if wide and sigs.get("target_picker") is not None and tcur and tcur.evidence else set()
        return out | {k for k in ("show_targets", "show_field") if sigs.get(k) is not None}

    def _partner_slots(self, fs: FieldState) -> set[int]:
        """In a partner battle: the partner slots holding a Pokemon the run does not own (all of them, no ledger)."""
        if fs.format != "partner":
            return set()
        party = self._party()
        slots = {s for s in PARTNER_SLOTS if s < len(party) and party[s] is not None}
        try:
            led = self.run_ledger() if self.run_ledger else None
        except Exception:  # noqa: BLE001 - an unreadable run log: the slots alone
            led = None
        if led is None:
            return slots
        return {s for s in slots if led.key(party[s]) not in led.party_mons}

    def _field_bench(self, fs: FieldState) -> list[tuple[int, Mon]]:
        """[(slot, Mon)] living, not an Egg, not on the field, not the partner's."""
        out_now = {fs.battlers[b].personality for b in (0, 2) if fs.battlers[b] is not None}
        partner = self._partner_slots(fs)
        return [(i, m) for i, m in enumerate(self._party())
                if m is not None and m.hp > 0 and not m.is_egg and m.personality not in out_now and i not in partner]

    def _doubles_block(self, scr) -> dict:
        """get_state's battle block in a double battle: {phase, format, chooser, battlers, prompt_kind?}."""
        fscr = self._fscreen()
        fs = self._field()
        out = {"phase": fscr.phase, "format": fscr.format,
               "chooser": POSITIONS[fscr.chooser] if fscr.chooser is not None else None,
               "battlers": fs.rows() if fs is not None else []}
        if fscr.phase == "prompt":
            out["prompt_kind"] = prompt_kind(fscr.text)
        return out

    def _doubles_preview_of(self, fs: FieldState, fscr: FieldScreen) -> dict:
        battlers, evs = list(fs.battlers), {}
        for b in (0, 2):        # the partner's mons are in gPlayerParty too: same facts for them
            if battlers[b] is not None:
                battlers[b], e = self._party_facts(battlers[b])
                if e is not None:
                    evs[b] = e
        fs = replace(fs, battlers=battlers)
        out = doubles_preview(fs, self.tables, self.calc, screens=self._screens(), bench=self._field_bench(fs),
                              evs=evs, partner_slots=self._partner_slots(fs))
        out["phase"] = fscr.phase
        return out

    # -- seat primitives: A or B only after RAM shows the expected screen, seat (controller) and cursor ----------
    @staticmethod
    def _at_seat(fscr: FieldScreen, battler: int, phases: tuple[str, ...]) -> bool:
        """`battler`'s controller holds one of `phases`; "party_select" = the party menu open for that battler."""
        if "party_select" in phases and fscr.mode == "party_menu" and fscr.selecting == battler:
            return True
        return fscr.mode == "battle" and fscr.chooser == battler and fscr.phase in phases

    @staticmethod
    def _where(fscr: FieldScreen) -> str:
        who = fscr.chooser if fscr.chooser is not None else fscr.selecting
        return f"{fscr.mode}/{fscr.phase} for {POSITIONS[who] if who is not None else 'no seat'}"

    def _seat_fail(self, battler: int, what: str) -> tuple[str, str]:
        return "menu_desync", (f"{POSITIONS[battler]}: {what}; nothing further was pressed (the game now shows "
                               f"{self._where(self._fscreen())})")

    def _seat_open(self, battler: int) -> tuple[str, str] | None:
        f = self._fscreen()
        if self._at_seat(f, battler, ("action_menu",)):
            return None
        return "menu_desync", (f"the open screen is {self._where(f)}, not the {POSITIONS[battler]} battler's action "
                               "menu; nothing was pressed")

    def _await_seat(self, call, battler: int, phases: tuple[str, ...], max_frames: int) -> FieldScreen | None:
        """Poll (never press) until `battler`'s controller holds one of `phases`; None after `max_frames`."""
        waited = 0
        while True:
            fscr = self._fscreen()
            if self._at_seat(fscr, battler, phases):
                return fscr
            if waited >= max_frames:
                return None
            self._wait(call, D_IDLE)
            waited += D_IDLE

    def _grid_to_seat(self, call, which: str, battler: int, target: int, valid: set[int]) -> str | None:
        """`_grid_to` on `battler`'s own cursor (action_cursors / move_cursors), seat and cursor read after each key."""
        from pipeline.battle.actor import CURSOR_HOLD, CURSOR_RELEASE, GRID_KEYS, grid_path   # actor -> doubles

        def cur():
            f = self._fscreen()
            return getattr(f, f"{which}_cursors")[battler] if self._at_seat(f, battler, (MENU_OF[which],)) else None
        c = cur()
        path = grid_path(c, target, valid) if c is not None else None
        if path is None:
            return "menu_desync"
        for key in path:
            self._tap(call, key, CURSOR_HOLD, CURSOR_RELEASE)
            self._wait(call, D_CURSOR_WAIT)
            expect = next(step(c) for k, step, _ in GRID_KEYS if k == key)
            c = cur()
            if c != expect:
                return "menu_desync"
        return None if c == target else "menu_desync"

    def _aim(self, call, battler: int, want: int) -> str | None:
        """Right one key at a time (which way Right goes is not assumed), gMultiUsePlayerCursor read after each;
        None only with the cursor on `want`."""
        from pipeline.battle.actor import CURSOR_HOLD, CURSOR_RELEASE
        seen: set[int] = set()
        for presses in range(AIM_KEYS + 1):
            f = self._fscreen()
            if not self._at_seat(f, battler, ("target_picker",)) or f.target_cursor is None:
                return "menu_desync"
            if f.target_cursor == want:
                return None
            if f.target_cursor in seen or presses == AIM_KEYS:     # stuck, or around the ring without `want`
                return "menu_desync"
            seen.add(f.target_cursor)
            self._tap(call, "Right", CURSOR_HOLD, CURSOR_RELEASE)
            self._wait(call, D_CURSOR_WAIT)
        return "menu_desync"

    def _commit_a(self, call, battler: int, phase: str, cursor_ok) -> str | None:
        """A on `battler`'s `phase` screen, then wait for its controller to leave it. A dropped press (still there,
        cursor still right, no battle text since) gets ONE more A, as in singles; then it stops."""
        sig = self.profile.battle_signatures[phase]
        for _ in range(2):
            f = self._fscreen()
            if not self._at_seat(f, battler, (phase,)) or not cursor_ok():
                return "menu_desync"
            text = f.all_text
            self._tap(call, "A")
            for _ in range(PICKER_FRAMES // D_IDLE):
                self._wait(call, D_IDLE)
                f = self._fscreen()
                if f.ctrls[battler] != sig:
                    return None
            if f.all_text != text:           # text was paged: the press was not dropped, never re-press
                return "menu_desync"
        return "menu_desync"

    def _enter_move(self, call, order, battler: int, fs: FieldState) -> tuple[str, str] | None:
        """FIGHT, the move (cursor read back), then the target screen the move opens, or none. None once committed."""
        if bad := self._seat_open(battler):
            return bad
        moves = fs.battlers[battler].moves
        struggle = bool(moves) and all(m["pp"] <= 0 for m in moves)    # the game uses Struggle on FIGHT
        scr = want = None
        if not struggle:
            if order.move is None or order.move >= len(moves):
                return "illegal_action", f"{order.pos}: move slot {order.move} is empty; nothing was pressed"
            scr = screen_for(self.tables.move(moves[order.move]["id"]).target, battler, fs.alive())
            if scr and scr not in self._screens():
                return "not_discovered", f"{order.pos}: the move opens the {scr} screen, not discovered; nothing was pressed"
            if scr == "picker":
                if order.target is None:
                    return "illegal_action", f"{order.pos}: the move opens the target picker: give 'target'"
                want = target_battler(order.target, battler)
        if self._grid_to_seat(call, "action", battler, 0, {0, 1, 2, 3}) or self._commit_a(
                call, battler, "action_menu", lambda: self._fscreen().action_cursors[battler] == 0):
            return self._seat_fail(battler, "FIGHT was not reached or A on it was not taken")
        if struggle:
            return None
        if self._await_seat(call, battler, ("move_menu",), SEAT_FRAMES) is None:
            return self._seat_fail(battler, "the move menu did not open after A on FIGHT")
        if self._grid_to_seat(call, "move", battler, order.move, set(range(len(moves)))) or self._commit_a(
                call, battler, "move_menu", lambda: self._fscreen().move_cursors[battler] == order.move):
            return self._seat_fail(battler, f"the move cursor did not reach slot {order.move} or A on it was not taken")
        if scr is None:
            return None
        phase = SCREEN_PHASE[scr]
        if self._await_seat(call, battler, (phase,), PICKER_FRAMES) is None:
            return self._seat_fail(battler, f"the {phase} screen did not open after A on the move")
        ok = lambda: True                                                     # noqa: E731 - a show screen: no cursor
        if scr == "picker":
            if self._aim(call, battler, want):
                return self._seat_fail(battler, f"the target cursor did not reach {order.target}; A was not pressed "
                                                "in the picker")
            ok = lambda: self._fscreen().target_cursor == want              # noqa: E731
        if self._commit_a(call, battler, phase, ok):
            return self._seat_fail(battler, f"A on the {phase} screen was not taken")
        return None

    def _enter_switch(self, call, order, battler: int, fs: FieldState) -> tuple[str, str] | None:
        """POKéMON, the party menu open for this seat (read back), then the singles pick by personality."""
        if bad := self._seat_open(battler):
            return bad
        party = self._party()
        if not isinstance(order.switch, int) or not 0 <= order.switch < len(party) or party[order.switch] is None:
            return "illegal_action", f"{order.pos}: party slot {order.switch} is empty; nothing was pressed"
        pers = party[order.switch].personality
        if self._grid_to_seat(call, "action", battler, 2, {0, 1, 2, 3}) or self._commit_a(
                call, battler, "action_menu", lambda: self._fscreen().action_cursors[battler] == 2):
            return self._seat_fail(battler, "POKéMON was not reached or A on it was not taken")
        if self._await_seat(call, battler, ("party_select",), SEAT_FRAMES) is None:
            return self._seat_fail(battler, "the party menu did not open for this seat after A on POKéMON")
        fail = self._pick_switch(call, pers)
        return (fail["reason"], fail.get("hint", "")) if fail else None

    def _enter_item(self, call, order, battler: int, fs: FieldState) -> tuple[tuple[str, str] | None, dict | None]:
        """The singles item path (`_choose_item`) on this seat: its cursor reads are this battler's own."""
        if bad := self._seat_open(battler):
            return bad, None
        foe = next((x for x in (battler ^ 1, battler ^ 3) if not fs.empty(x)), battler ^ 1)
        action = {"item": order.item, **({"target": order.item_target} if order.item_target is not None else {})}
        # `_bag_use` moves the cursor with `_grid_to`, whose singles read is battler 0's byte: read this seat's
        self._read_cursor = lambda which: getattr(self._fscreen(), f"{which}_cursors")[battler]
        try:
            fail, info = self._choose_item(call, action, fs.pair(battler, foe), self._screen())
        finally:
            del self._read_cursor
        return ((fail["reason"], fail.get("hint", "")) if fail else None), info

    def _back_out(self, call, entered: list, fscr: FieldScreen) -> dict:
        """B back toward the first seat's action menu, through identified screens only, read back after each B.

        {"backed_out", "held": positions whose order the game still holds, "at": {"pos", "phase"}}. On a screen not
        identified (text, a prompt, the party menu, anything else) nothing is pressed."""
        held = [o.pos for o in entered]

        def out(ok: bool, f: FieldScreen) -> dict:
            who = f.chooser if f.chooser is not None else f.selecting
            return {"backed_out": ok, "held": held,
                    "at": {"pos": POSITIONS[who] if who is not None else None,
                           "phase": f.phase if f.mode == "battle" else f.mode}}
        while True:
            if fscr.mode != "battle" or fscr.chooser is None or fscr.chooser & 1:
                return out(False, fscr)
            b, phase = fscr.chooser, fscr.phase
            if phase in BACK_TO:                     # picker / show screen -> move menu -> action menu
                self._tap(call, "B")
                nxt = self._await_seat(call, b, (BACK_TO[phase],), BACK_FRAMES_D)
                if nxt is None:
                    return out(False, self._fscreen())
                fscr = nxt
                continue
            fs = self._field() if b == BATTLER["right"] and "left" in held else None
            if fs is None or not can_back_out(fscr.format, not fs.empty(0)):
                return out(True, fscr)              # an action menu; what is held stays held
            self._tap(call, "B")                    # spec issue 3: the game may ignore it (a left item order)
            back = self._await_seat(call, 0, ("action_menu",), BACK_FRAMES_D)
            if back is not None:
                held.remove("left")
                return out(True, back)
            now = self._fscreen()
            return out(self._at_seat(now, b, ("action_menu",)), now)
