"""Double and partner battles on `BattleActor`: read-only views (get_state's battle block, battle_preview), the seat
primitives, and the turn (`_doubles_turn`), its drive-loop screen (`_on_double`) and forced replacements.

Taken only when the battle screen reads the double bit; single battles never reach this code.
"""

from __future__ import annotations

from dataclasses import replace

from pipeline.battle.catch import NO_EFFECT
from pipeline.battle.field_screen import CHOOSING, FieldScreen, read_field_screen
from pipeline.battle.orders import Order, _check_slot, acting_battlers, check_orders, parse_orders, switch_refusal
from pipeline.battle.mechanics import rules_for
from pipeline.battle.preview_doubles import doubles_preview, seat_trap
from pipeline.battle.screen import flat, prompt_kind
from pipeline.battle.seats import (BATTLER, POSITIONS, can_back_out, move_target, partner_slots, screen_for,
                                   target_battler, you_battlers)
from pipeline.battle.state import FieldState, move_entry, read_field
from pipeline.battle.texts import MOVE_REFUSALS, SWITCH_REFUSALS
from pipeline.state.pokemon import Mon

# Polling caps: twice the largest of 3 live measures on Seaglass (Twins test copy, plan Task 15), frames from the press, or what the unit fakes need when larger
PICKER_FRAMES = 60          # a committing A: controller leaves its screen <=5, refusal text <=4, turn text <=7 (2x = 14); 60 for the fakes' late menu (test_refused_move_not_reported_committed)
SEAT_FRAMES = 100           # FIGHT -> move menu 5, POKéMON -> party menu 18, left commit -> right's menu 5, replacement pick -> in gBattleMons 50 (2x = 100)
BACK_FRAMES_D = 60          # B: picker/show -> move menu 4, move -> action 5, right -> left menu 5, party/bag -> action 30
AIM_KEYS = 4                # Right presses at most in the target picker
D_IDLE, D_CURSOR_WAIT = 10, 24
SETTLE_FRAMES = 240         # a menu after a switch-in: a seat's moves and party struct can read none or part (372, 391)
MENU_OF = {"action": "action_menu", "move": "move_menu"}
SCREEN_PHASE = {"picker": "target_picker", "show_targets": "show_targets", "show_field": "show_field"}
SEAT_SCREENS = ("move_menu", "target_picker", "show_targets", "show_field")   # a move order not yet taken
NO_CURSOR = 0xFF            # a cursor value grid_path never routes from (Up/Left lead nowhere valid): seat not open
UNKNOWN = "unknown"         # third item of a failure: the game may hold the order that failed
BACK_TO = {"target_picker": "move_menu", "show_targets": "move_menu", "show_field": "move_menu",
           "move_menu": "action_menu"}


class DoublesMixin:
    _format = None      # the battle's format: set from a fresh read at every doubles entry point, reset by
                        # actor._reset_battle when the battle ends (the hit tracker and `actives` key on it)
    _replaced: dict = {}   # pos -> personality chosen at a forced replacement not yet in gBattleMons (reassigned only)

    def _field(self) -> FieldState | None:
        fs = self._tracked(read_field(self.client, self.profile, self.tables, was_in_battle=True))
        if fs is not None:
            self._ram_traps(fs)
        return fs

    def _fscreen(self) -> FieldScreen:
        f = read_field_screen(self.client, self.profile)
        raw = " ".join(f.text.split())
        # every turn page a call reads, even one it then fails on (D-160); prompts and the menu prompt too (its
        # read resets the re-read check), as _on_battle's own observe did before 382/387
        if self._call is not None and self._doubles() and f.mode == "battle" and raw and (
                f.phase in ("busy", "prompt") or raw.lower().startswith("what will")):
            self._observe(self._call, f.text)
        return f

    def _set_format(self, fscr: FieldScreen) -> str:
        """`self._format` from this fresh read (only double-battle code calls it); the format."""
        self._format = fscr.format or "double"
        return self._format

    def _screens(self) -> set[str]:
        """The target screens this ROM's profile can drive (a move opening another one is refused)."""
        s, sigs = self.profile.symbols, self.profile.battle_signatures
        wide = all((s.get(k) is not None and s[k].size >= 4) for k in ("gActionSelectionCursor",
                                                                          "gMoveSelectionCursor"))
        tcur = s.get("gMultiUsePlayerCursor")
        out = {"picker"} if wide and sigs.get("target_picker") is not None and tcur and tcur.evidence else set()
        return out | {k for k in ("show_targets", "show_field") if sigs.get(k) is not None}

    def _partner_slots(self, fs: FieldState | FieldScreen | None = None) -> set[int]:
        """The slots of `_party` with a partner's Pokemon (seats.partner_slots), by `fs`'s format or the battle's."""
        fmt = fs.format if fs is not None else self._format
        if fmt != "partner":
            return set()
        party = self._party()
        try:
            led = self.run_ledger() if self.run_ledger else None
        except Exception:  # noqa: BLE001 - an unreadable run log: the slots alone
            led = None
        return partner_slots(fmt, party, led, self._party_order)

    def _field_bench(self, fs: FieldState) -> list[tuple[int, Mon]]:
        """[(slot, Mon)] living, not an Egg, not dead by the rules, not on the field, not the partner's."""
        partner = self._partner_slots(fs)
        party = self._party()
        dead = self._dead(party)
        out_now = self._fielded(party, [(fs.battlers[b].personality, fs.battlers[b].species_id) for b in (0, 2)
                                        if fs.battlers[b] is not None])
        return [(i, m) for i, m in enumerate(party) if m is not None and m.hp > 0 and not m.is_egg
                and i not in out_now and i not in partner and i not in dead]

    def _doubles_block(self, scr) -> dict:
        """get_state's battle block in a double battle: {phase, format, chooser, battlers, prompt_kind?}."""
        fscr = self._fscreen()
        self._set_format(fscr)
        fs = self._field()
        out = {"phase": fscr.phase, "format": fscr.format,
               "chooser": POSITIONS[fscr.chooser] if fscr.chooser is not None else None,
               "battlers": fs.rows() if fs is not None else []}
        if fscr.phase == "prompt":
            out["prompt_kind"] = prompt_kind(fscr.text)
        return out

    def _party_moves(self, fs: FieldState) -> FieldState:
        """`fs` with each of our battlers whose gBattleMons moves read none given its party mon's moves and PP
        (matched by personality; the party struct is authoritative for our moves): the preview and the order check."""
        battlers = list(fs.battlers)
        for b in (0, 2):
            bm = battlers[b]
            if bm is not None and not bm.moves and (me := self._mon_by_pers(bm.personality)) is not None:
                battlers[b] = replace(bm, moves_from_party=True, moves=[move_entry(self.tables, mid, pp)
                                                                        for mid, pp in zip(me.moves, me.pp) if mid])
        return replace(fs, battlers=battlers)

    def _settled_field(self, call) -> FieldState | None:
        """A fresh read; while a living seat of ours reads no moves even from the party, or (its party mon read, not
        Transformed) moves other than its party mon's (a menu can open a moment before both are whole: notes 372,
        391), poll idle up to SETTLE_FRAMES, never pressing."""
        waited = 0
        while True:
            fs = self._field()
            pf = fs and self._party_moves(fs)
            if pf is None or waited >= SETTLE_FRAMES or all(self._whole(pf.battlers[b]) for b in (0, 2)
                                                             if b in pf.alive()):
                return fs
            self._wait(call, D_IDLE)
            waited += D_IDLE

    def _whole(self, bm) -> bool:
        """`bm` (one of our battlers, party-filled) reads moves, and its party mon's when that reads (a Mimic waits
        out the window: shortcut: no Mimic flag is read, upgrade if a Mimic user plays doubles often)."""
        me = self._mon_by_pers(bm.personality)
        if me is None or bm.moves_from_party or bm.volatile.get("transformed"):
            return bool(bm.moves)
        return [m["id"] for m in bm.moves] == [mid for mid in me.moves if mid]

    def _doubles_preview_of(self, fs: FieldState, fscr: FieldScreen) -> dict:
        self._set_format(fscr)
        fs = self._party_moves(fs)
        battlers, evs = list(fs.battlers), {}
        for b in (0, 2):        # the partner's mons are in gPlayerParty too: same facts for them
            if battlers[b] is not None:
                battlers[b], e = self._party_facts(battlers[b])
                if e is not None:
                    evs[b] = e
        fs = replace(fs, battlers=battlers)
        if rules_for(self.profile).get("badge_boost"):
            fs = replace(fs, badges=self._boost_badges())
        out = doubles_preview(fs, self.tables, self.calc, screens=self._screens(), bench=self._field_bench(fs),
                              evs=evs, partner_slots=self._partner_slots(fs))
        if cap := self._exp_cap_note([m.personality for m in battlers if m is not None]):   # foes too: which are out
            out["exp_over_cap"] = cap
        if fs.is_trainer and (items := self._trainer_items(two=fs.two_opponents)):
            out["trainer_items"] = items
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
            if self._turn_told(call):        # FIGHT was the whole order and its turn is over: the menu is the next one
                return None
            if f.all_text != text:           # text was paged: the press was not dropped, never re-press
                return "menu_desync"
        return "menu_desync"

    def _enter_move(self, call, order, battler: int, fs: FieldState) -> tuple | None:
        """FIGHT, the move (cursor read back), then the target screen the move opens, or none. None once the game
        took the order; else (reason, hint), or (reason, hint, UNKNOWN) when the game may hold it."""
        if bad := self._seat_open(battler):
            return bad
        self.field_hits.aims.pop(order.pos, None)    # a retry this turn may pick no target: the old pick is stale
        moves = fs.battlers[battler].moves
        struggle = bool(moves) and all(m["pp"] <= 0 for m in moves)    # the game uses Struggle on FIGHT
        scr = want = None
        if not struggle:
            if order.move is None or order.move >= len(moves):
                return "illegal_action", f"{order.pos}: move slot {order.move} is empty; nothing was pressed"
            bits = move_target(self.tables.move(moves[order.move]["id"]), fs.battlers[battler], fs.field)
            if bits is None:
                return "illegal_action", (f"{order.pos}: which battlers the move targets is unknown (the game's "
                                          "override hangs on what is not read); nothing was pressed")
            scr = screen_for(bits, battler, fs.alive())
            if scr and scr not in self._screens():
                return "not_discovered", f"{order.pos}: the move opens the {scr} screen, not discovered; nothing was pressed"
            if scr == "picker":
                if order.target is None:
                    return "illegal_action", f"{order.pos}: the move opens the target picker: give 'target'"
                want = target_battler(order.target, battler)
                self.field_hits.aims[order.pos] = (self.conditions.turn, POSITIONS[want])   # a miss names no target
        if self._grid_to_seat(call, "action", battler, 0, {0, 1, 2, 3}) or self._commit_a(
                call, battler, "action_menu", lambda: self._fscreen().action_cursors[battler] == 0):
            return self._seat_fail(battler, "FIGHT was not reached or A on it was not taken")
        if struggle:
            return None
        if self._await_seat(call, battler, ("move_menu",), SEAT_FRAMES) is None:
            # 1.9.3 HandleTurnActionSelectionState (STATE_WAIT_ACTION_CHOSEN): under Encore, or with every move
            # unusable, FIGHT is the whole order and no move menu opens. The game moved on (another seat's menu, or
            # turn text) only once it holds that order.
            f = self._fscreen()
            if f.mode == "battle" and (self._turn_told(call) or (f.phase in CHOOSING and f.chooser != battler) or (
                    f.phase == "busy" and (raw := " ".join(f.text.split())) and not raw.lower().startswith("what will"))):
                call.forced = [*(call.forced or []), order.pos]
                return None
            return (*self._seat_fail(battler, "the move menu did not open after A on FIGHT: under Encore, or with "
                                              "every move unusable, the game skips it and holds the order itself, "
                                              "so whether it holds one is unknown"), UNKNOWN)
        if self._grid_to_seat(call, "move", battler, order.move, set(range(len(moves)))) or self._commit_a(
                call, battler, "move_menu", lambda: self._fscreen().move_cursors[battler] == order.move):
            return self._seat_fail(battler, f"the move cursor did not reach slot {order.move} or A on it was not taken")
        phase = SCREEN_PHASE.get(scr)
        name = self._what(order, fs)
        if phase:
            _, err = self._after_move(call, battler, phase, name)
            if err:
                return err
            ok = lambda: True                                                 # noqa: E731 - a show screen: no cursor
            if scr == "picker":
                if self._aim(call, battler, want):
                    return self._seat_fail(battler, f"the target cursor did not reach {order.target}; A was not "
                                                    "pressed in the picker")
                ok = lambda: self._fscreen().target_cursor == want          # noqa: E731
            if self._commit_a(call, battler, phase, ok):
                return self._seat_fail(battler, f"A on the {phase} screen was not taken")
        return self._after_move(call, battler, None, name)[1]

    def _what(self, order, fs: FieldState) -> str:
        """The order's move by name ("its move" when not readable), for a refusal's hint."""
        moves = fs.battlers[BATTLER[order.pos]].moves if fs.battlers[BATTLER[order.pos]] is not None else []
        if order.kind != "move" or order.move is None or order.move >= len(moves):
            return f"its {order.kind}"
        return self.tables.move(moves[order.move]["id"]).name

    def _after_move(self, call, battler: int, want: str | None, move: str = "the move"
                    ) -> tuple[FieldScreen | None, tuple | None]:
        """After an A in the move menu or a target screen: poll, never press. The game refuses a move only now (1.9.3
        HandleTurnActionSelectionState, TrySetCantSelectMoveBattleScript: Disable, Taunt, Torment, Choice lock,
        Imprison...): it prints why (`_refused` settles it), then the move menu opens again, and that order is not
        held. A target screen of this seat that was not predicted holds nothing yet either.

        (screen, None) once `want` opens; (None, None) once the seat moved on (the game took the order); else
        (None, failure), the failure ending in UNKNOWN when the game may hold the order."""
        pos, waited = POSITIONS[battler], 0
        while True:
            f = self._fscreen()
            if self._at_seat(f, battler, SEAT_SCREENS):
                if f.phase == want:
                    return f, None
                if f.phase == "move_menu":
                    return None, ("move_refused", f"{pos}: the game refused {move} (no refusal text read) and opened "
                                                  "the move menu again; the order is not held")
                return None, ("menu_desync", f"{pos}: the {f.phase} screen opened, not the {want or 'no'} screen "
                                             "predicted for the move; the game holds no order for this seat yet; "
                                             "nothing further was pressed")
            if self._select_refused(f.text):
                return None, self._refused(call, battler, move, f.text)
            if waited >= PICKER_FRAMES:
                break
            self._wait(call, D_IDLE)
            waited += D_IDLE
        if want:
            return None, (*self._seat_fail(battler, f"the {want} screen did not open after A on the move (a target "
                                                    "type not predicted): the game may hold the move"), UNKNOWN)
        return None, None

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

        def seat_cursor(which: str) -> int:
            f = self._fscreen()
            return getattr(f, f"{which}_cursors")[battler] if self._at_seat(f, battler, (MENU_OF[which],)) \
                else NO_CURSOR
        # `_bag_use` moves the cursor with `_grid_to`, whose singles read is battler 0's byte: read this seat's
        self._read_cursor = seat_cursor
        try:
            fail, info = self._choose_item(call, action, fs.pair(battler, foe), self._screen())
        finally:
            self.__dict__.pop("_read_cursor", None)
        return ((fail["reason"], fail.get("hint", "")) if fail else None), info

    def _back_out(self, call, entered: list) -> dict:
        """B back toward the first seat's action menu, through identified screens only, each read fresh before its B.

        {"backed_out", "held": positions whose order the game still holds, "at": {"pos", "phase"}, "unknown":
        positions whose hold is unknown (only when any)}. On a screen not identified (text, a prompt, the party menu,
        anything else) nothing is pressed."""
        held, unknown = [o.pos for o in entered], []

        def out(ok: bool, f: FieldScreen) -> dict:
            who = f.chooser if f.chooser is not None else f.selecting
            d = {"backed_out": ok, "held": held, "at": {"pos": POSITIONS[who] if who is not None else None,
                                                        "phase": f.phase if f.mode == "battle" else f.mode}}
            return {**d, "unknown": unknown} if unknown else d
        fscr = self._fscreen()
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
            # 1.9.3 HandleInputChooseAction: B here always cancels the left order (a non-flute item goes back to the
            # bag). Spec issue 3 assumed it could be ignored; the read-back still handles both
            self._tap(call, "B")
            back = self._await_seat(call, 0, ("action_menu",), BACK_FRAMES_D)
            if back is not None:
                held.remove("left")
                return out(True, back)
            now = self._fscreen()
            if self._at_seat(now, b, ("action_menu",)):
                return out(True, now)               # B was ignored: the left order stays held
            held.remove("left")                     # B taken, the left's menu not shown yet: cancelled or not
            unknown.append("left")
            return out(False, now)

    # -- the turn: validate every order, enter them seat by seat, then the drive loop ----------------------------
    def _dfail(self, call, reason: str, hint: str, **extra) -> dict:
        return self._res(call, "failed", reason, self._basic(None, self._screen()), hint, format=self._format, **extra)

    def _dead(self, party) -> set[int]:
        """Slots of `party` dead by the rules (by slot: Ninjask and Shedinja share a personality); none when the run
        ledger cannot be read (the rules engine checked the call before it ran)."""
        try:
            led = self.run_ledger() if self.run_ledger else None
        except Exception:  # noqa: BLE001
            led = None
        return {i for i, m in enumerate(party) if m is not None and led is not None and led.key(m) in led.dead}

    def _refused_orders(self, orders: list, fs: FieldState) -> tuple[list[dict], list]:
        """(every refusal {pos, reason, hint}, the party read for them): check_orders, then the item and trap checks."""
        party = self._party()
        out = check_orders(orders, fs, party, screens=self._screens(), dead=self._dead(party),
                           partner_slots=self._partner_slots(fs), tables=self.tables)
        bad = {r["pos"] for r in out}
        for o in orders:
            if o.kind == "switch" and o.pos not in bad and (
                    why := seat_trap(fs, BATTLER[o.pos], rules_for(self.profile)).get("switch_blocked")):
                out.append({"pos": o.pos, "reason": "illegal_action", "hint": f"the switch is blocked: {why}"})
            if o.kind == "item" and o.pos not in bad:
                b = BATTLER[o.pos]
                why, _ = self._check_item({"item": o.item, "target": o.item_target}, fs.pair(b, b ^ 1))
                if why:
                    out.append({"pos": o.pos, "reason": why[0], "hint": why[1].removesuffix("; nothing was pressed")})
        return out, party

    def _select_refused(self, text: str) -> bool:
        """The game's refusal of an order (a disabled or taunted move, a Pokémon already in battle), not turn text.
        "has no moves left" is not one: the game then holds Struggle (1.9.3 AreAllMovesUnusable)."""
        t = flat(text)
        return (" used " not in f" {t} " and "no moves left" not in t
                and self.texts.any(MOVE_REFUSALS + SWITCH_REFUSALS, t))

    def _await_menu(self, call, seats: tuple) -> FieldScreen | None:
        """Poll (never press) up to SEAT_FRAMES for the move or action menu of one of `seats`."""
        for i in range(SEAT_FRAMES // D_IDLE + 1):
            f = self._fscreen()
            if any(self._at_seat(f, b, ("move_menu", "action_menu")) for b in seats):
                return f
            if i < SEAT_FRAMES // D_IDLE:
                self._wait(call, D_IDLE)
        return None

    def _refusal_back(self, call, seats: tuple) -> tuple[FieldScreen | None, bool, str]:
        """A refusal text (`_select_refused`) is on screen: wait for a menu of one of `seats`. Seaglass (live, Task 15):
        the text WAITS FOR A instead; then, with that same refusal still read, no seat choosing and no controller
        changed over the wait, ONE A (it is battle text read and recognised) and the menu read back. Never a second A,
        never an A on a text that does not match. (the menu or None, whether A was pressed, what was done)."""
        first = self._fscreen()
        if back := self._await_menu(call, seats):
            return back, False, "its menu opened again"
        f = self._fscreen()
        if not (f.mode == "battle" and f.phase == "busy" and f.text == first.text and f.ctrls == first.ctrls
                and self._select_refused(f.text) and f.paging is not False):    # a read printer must wait for A
            return None, False, "no menu of the seat opened; nothing was pressed on that text"
        self._tap(call, "A")
        if back := self._await_menu(call, seats):
            return back, True, "one A paged that text and its menu opened again"
        return None, True, "one A paged that text and no menu of the seat opened; nothing further was pressed"

    def _refused(self, call, battler: int, what: str, text: str) -> tuple:
        """`battler`'s order refused with `text` on screen: `_refusal_back`, then the failure: not held once the
        seat's own menu is open again, else ending in UNKNOWN (turn text can read so too)."""
        said = " ".join(text.split())
        back, _, done = self._refusal_back(call, (battler,))
        hint = f"{POSITIONS[battler]}: the game refused {what}: {said!r}; {done}"
        return ("move_refused", f"{hint}; the order is not held") if back else ("move_refused", hint, UNKNOWN)

    def _next_seat(self, call, battler: int, prev: int, what: str = "the order") -> tuple | None:
        """After seat `prev`'s commit: poll (never press) until `battler`'s action menu shows. The game prints a
        refusal of the previous order before the next seat's menu (1.9.3 HandleTurnActionSelectionState): then
        `_refused` on `prev` (the back-out settles what is held from `prev`'s menu)."""
        for _ in range(SEAT_FRAMES // D_IDLE + 1):
            f = self._fscreen()
            if self._at_seat(f, battler, ("action_menu",)):
                return None
            if self._select_refused(f.text):
                return self._refused(call, prev, what, f.text)
            self._wait(call, D_IDLE)
        return self._seat_fail(battler, "its action menu did not open after the previous order")

    def _bag_back(self, call, battler: int) -> bool:
        """After the game refused an item with a text the battle bag is open again (the singles path presses no B in a
        double battle): B per bag level, until this seat's action menu reads back."""
        from pipeline.battle.actor import BACKS
        for _ in range(BACKS["bag"]):
            if self._screen().mode != "bag" or not self._battle_bag():
                return False
            self._tap(call, "B")
            if self._await_seat(call, battler, ("action_menu",), BACK_FRAMES_D) is not None:
                return True
        return False

    def _entry_failed(self, call, err: tuple, entered: list, maybe=None) -> dict:
        """Back out through identified screens only, then say which orders the game surely holds (`held`), which it
        may hold (`unknown`, only when any: `maybe`, the order that failed with its hold unknown, or a back-out not
        read back) and where it is."""
        bo = self._back_out(call, entered + ([maybe] if maybe else []))
        held, unknown, at = bo["held"], bo.get("unknown", []), bo["at"]
        if at["phase"] == "action_menu" and at["pos"] in BATTLER:     # a seat's menu is open: only earlier seats hold
            held = [p for p in held if BATTLER[p] < BATTLER[at["pos"]]]
            unknown = [p for p in unknown if BATTLER[p] < BATTLER[at["pos"]]]
        if maybe and maybe.pos in held:
            held = [p for p in held if p != maybe.pos]
            unknown = unknown + [maybe.pos]
        note = f"the game holds the order for {', '.join(held)}" if held else "the game holds no order of this turn"
        if held and at["phase"] == "action_menu":
            note += " (the game kept it: B on the right's action menu did not take it back)"
        if unknown:
            note += f"; whether it holds the order for {', '.join(unknown)} is unknown"
        if not bo["backed_out"]:
            note += "; nothing was pressed after the failure (no back-out from a screen not identified)"
        return self._dfail(call, err[0], f"{err[1]}; {note}; now at {at['pos']} {at['phase']}",
                           entered=[o.pos for o in entered], held=held, at=at,
                           **({"unknown": unknown} if unknown else {}))

    def _holds(self, call, out: dict, entered: list) -> dict:
        """{held, unknown?} for a drive stop once every order was entered (none backed out): none held once turn text
        was paged (the game played them); all unknown after a bridge error; a menu of one of our seats open again puts
        that seat's order and later ones in doubt (unknown); else the game holds them all."""
        if call.text_after_move:
            return {"held": []}
        if out.get("reason") == "bridge_error":
            return {"held": [], "unknown": [o.pos for o in entered]}
        f = self._fscreen()
        who = f.chooser if f.chooser is not None else f.selecting
        mine = who in you_battlers(self._format)
        held = [o.pos for o in entered if not mine or BATTLER[o.pos] < who]
        unknown = [o.pos for o in entered if o.pos not in held]
        return {"held": held, **({"unknown": unknown} if unknown else {})}

    def _doubles_turn(self, call, action: dict, scr) -> dict:
        """battle_turn in a double battle: advance, a forced replacement, or one order per acting seat of ours."""
        fscr = self._fscreen()
        fmt = self._set_format(fscr)     # first: the hit tracker of an advance-only call keys on it
        you = you_battlers(fmt)
        if action.get("advance") is True and len(action) == 1:
            if fscr.mode == "battle" and fscr.phase == "busy" and self._select_refused(fscr.text) \
                    and (left := self._leftover_refusal(call, you)) is not None:
                return left             # never paged as turn text: no done/turn for it
            return self._drive(call)
        if list(action) == ["switch"]:
            if fscr.mode == "party_menu":
                return self._doubles_replacement(call, action["switch"], scr)
            if not (fscr.mode == "battle" and fscr.phase == "action_menu"):
                return self._dfail(call, "not_my_turn", f"no party menu and no action menu is open (screen: "
                                                        f"{self._where(fscr)}); nothing was pressed")
        orders, bad = parse_orders(action, fmt)
        if bad:
            return self._dfail(call, *bad)
        if fscr.mode != "battle" or fscr.phase != "action_menu" or fscr.chooser not in you:
            hint = f"battle_turn needs one of your action menus (screen: {self._where(fscr)}); nothing was pressed"
            if fscr.mode == "battle" and fscr.phase == "busy":
                hint += "; call battle_turn({'advance': true}) first"
            if fscr.mode == "party_menu":
                hint += "; the party menu is open: battle_turn({'switch': n}) picks a slot"
            return self._dfail(call, "not_my_turn", hint)
        fs = self._settled_field(call)
        if fs is None:
            return self._dfail(call, "not_my_turn", "no battle state readable; nothing was pressed")
        fs = self._party_moves(fs)
        refused, party = self._refused_orders(orders, fs)
        if refused:
            return self._dfail(call, "illegal_action", "; ".join(f"{r['pos']}: {r['hint']}" for r in refused)
                               + "; nothing was pressed", refused=refused)
        self._replaced = {}
        first = POSITIONS[you[0]]
        if fscr.chooser != you[0] and you[0] in acting_battlers(fs):
            # the right's menu while the left can act: the game holds a left order from before this call; B takes it back
            bo = self._back_out(call, [Order(first, "move")])
            if bo["held"] or bo["at"] != {"pos": first, "phase": "action_menu"}:
                return self._dfail(call, "menu_desync", f"the {first} order held from before was not taken back; "
                                   "nothing further was pressed", entered=[], held=bo["held"], at=bo["at"])
        by_pos = {o.pos: o for o in orders}
        entered, items = [], []
        for b in you:
            o = by_pos.get(POSITIONS[b])
            if o is None:                       # no menu this turn (empty, recharging): check_orders allowed it
                continue
            if entered and (err := self._next_seat(call, b, BATTLER[entered[-1].pos], self._what(entered[-1], fs))):
                sure = entered[:-1] if len(err) > 2 or err[0] == "move_refused" else entered
                return self._entry_failed(call, err, sure, entered[-1] if len(err) > 2 else None)
            call.before = len(call.lines)       # only the last order's A starts the turn
            if o.kind == "move":
                err = self._enter_move(call, o, b, fs)
            elif o.kind == "switch":
                err = self._enter_switch(call, o, b, fs)
            else:
                err, info = self._enter_item(call, o, b, fs)
                if err is None:
                    items.append((o, info))
                elif "the game's response:" in err[1] and self._bag_back(call, b):
                    err = ("no_effect" if NO_EFFECT in flat(err[1]) else "refused_by_game",
                           err[1].split("; the action menu did not come back")[0])
            if err:
                return self._entry_failed(call, err, entered, o if len(err) > 2 else None)
            entered.append(o)
        self._turn_open = True
        call.expect_leave = True
        self._item_watch = [info for _, info in items]
        try:
            out = self._drive(call)
        finally:
            self._item_watch = []
        if out.get("reason") == "move_refused":     # the last order's refusal, read by the drive before any turn text
            last = entered[-1]
            err = self._refused(call, BATTLER[last.pos], self._what(last, fs), self._fscreen().text)
            return self._entry_failed(call, err, entered[:-1], last if len(err) > 2 else None)
        if out.get("status") in ("failed", "interrupted") and "held" not in out:
            out.update(self._holds(call, out, entered))
        if call.forced:
            out["forced"] = {"positions": call.forced, "note": "FIGHT opened no move menu for these positions: the game "
                             "chose the move itself (Encore, or another lock) and took the order; read `hits` for it"}
        out.update(format=fmt, entered=[o.pos for o in entered],
                   item_events=[ev for o, info in items if (ev := self._item_event(info, {"target": o.item_target}))])
        if out.get("status") != "failed":
            out["switched_in"] = {o.pos: {"nickname": party[o.switch].nickname,
                                          "personality": party[o.switch].personality}
                                  for o in entered if o.kind == "switch"}
        return out

    def _leftover_refusal(self, call, you: tuple) -> dict | None:
        """An advance starts on a refusal text an earlier call left: `_refusal_back` on our seats, then back out to the
        first seat's menu (a left order is held when the right's menu came back and the left can act). None when the
        text did not wait for A (turn text can read so: the drive goes on from what is open now)."""
        text = " ".join(self._fscreen().text.split())
        back, pressed, done = self._refusal_back(call, you)
        hint = f"the game refused an order of this turn: {text!r}; {done}"
        if not pressed:
            return None
        if back is None:
            return self._dfail(
                call, "move_refused", f"{hint}; whether the game holds orders of this turn is unknown",
                entered=[], held=[], unknown=[POSITIONS[b] for b in you])
        fs = self._field()
        prior = [Order(POSITIONS[you[0]], "move")] if back.chooser != you[0] and fs is not None \
            and you[0] in acting_battlers(fs) else []
        return {**self._entry_failed(call, ("move_refused", hint), prior), "entered": []}

    def _on_double(self, call, scr) -> dict | None:
        """The drive loop on a battle screen of a double battle (after the evolution check)."""
        from pipeline.battle.actor import IDLE_STEP, LEVEL_BOX_FRAMES, MENU_LEAVE_POLLS
        f = self._fscreen()
        self._set_format(f)
        if f.mode != "battle":                  # the screen changed between the two reads: read it again
            self._wait(call, IDLE_STEP)
            return None
        ph = f.phase
        self._sync_turns(call)          # _fscreen synced first when it observed the page
        if ph in CHOOSING:
            if f.chooser not in you_battlers(f.format or "double"):
                return self._dfail(call, "menu_desync", f"{self._where(f)} is not a seat of yours; nothing was pressed")
            if call.expect_leave and not call.seen_busy and self._turn_told(call):
                call.seen_busy = call.text_after_move = True     # it passed inside one press or wait: this menu is the next
            if call.expect_leave and not call.seen_busy:      # orders committed, no turn text seen yet
                if call.leave_polls < MENU_LEAVE_POLLS:
                    call.leave_polls += 1
                    self._wait(call, 20)
                    return None
                return self._dfail(call, "menu_desync", f"{self._where(f)} is open and no turn text was seen after "
                                   "the orders: the game did not take the turn; nothing further was pressed")
            if ph == "action_menu":
                return self._doubles_turn_done(call, f)
            if call.text_after_move:            # the turn played; an A on its last page opened this screen
                bo = self._back_out(call, [])
                if bo["backed_out"] and bo["at"]["phase"] == "action_menu":
                    return self._doubles_turn_done(call, self._fscreen())
            return self._dfail(call, "menu_desync", f"{self._where(self._fscreen())} is open with no order of this "
                                                    "call to finish; nothing further was pressed")
        raw = " ".join(f.text.split())
        if ph == "prompt":
            if raw in call.stale:
                self._wait(call, IDLE_STEP)     # the buffer still holds the question just answered
                return None
            return self._prompt_stop(call, replace(scr, text=f.text, vartext=f.vartext))   # the read that judged it
        if not raw or raw.lower().startswith("what will"):
            self._wait(call, IDLE_STEP)         # between seats or before a menu takes input: never an A here
            return None
        if call.expect_leave and not call.text_after_move and self._select_refused(raw):
            return self._dfail(call, "move_refused", f"the game refused the order: {raw!r}; nothing was retried")
        call.seen_busy = call.text_after_move = True
        # the singles rule (`_on_battle`): an A only on a page the printer holds for it (unread printer: every page);
        # of the others only the level-up box and the Pokédex page, held past LEVEL_BOX_FRAMES, take one
        if f.paging is False and (call.idle_frames < LEVEL_BOX_FRAMES or not (
                self.texts.match("grew_to", raw) or self.texts.match("dex_added", raw))):
            self._wait(call, IDLE_STEP)
            call.idle_frames += IDLE_STEP if f.printer == "idle" else 0     # a page still printing is not held yet
            return None
        call.idle_frames = 0
        self._tap(call, "A")
        return None

    def _doubles_turn_done(self, call, fscr: FieldScreen) -> dict:
        self._sync_turns(call)
        if self._turn_open:                     # once per committed turn, however many calls it took
            self._turn_open = False
            if call.turn_ctr is None:           # else the game's turn counter ran end_turn (_sync_turns)
                self.conditions.end_turn()
        self._replaced = {}
        fs = self._settled_field(call)
        summary = {"phase": fscr.phase, "format": fscr.format, "battlers": fs.rows() if fs is not None else []}
        if fs is not None and self.calc is not None:
            try:
                summary = self._compact_turn(self._doubles_preview_of(fs, fscr))
            except Exception as e:  # noqa: BLE001 - a calc failure must not hide the decision point
                summary["preview_error"] = f"{type(e).__name__}: {e}"
        return self._res(call, "done", "turn", summary, self._log(call), format=fscr.format)

    # -- forced replacements -----------------------------------------------------------------------------------
    def _seated(self, fmt: str) -> tuple[list, dict[int, int]]:
        """(party, {our battler: personality} for the living ones), from gBattleMons and gPlayerParty directly:
        read_field reads nothing while the party menu is open."""
        party = self._party()
        hp = {m.personality: m.hp for m in party if m is not None}
        on = {}
        for b in you_battlers(fmt):
            p = self._active_personality(b)
            if hp.get(p, 0) > 0:
                on[b] = p
        return party, on

    def _choose_switch_stop(self, call, scr) -> dict:
        """The party menu is open in a double battle: which position it fills and which stay empty (no bench left)."""
        f = self._fscreen()
        fmt = self._set_format(f)
        party, on = self._seated(fmt)
        partner, sent = self._partner_slots(f), set(self._replaced.values())
        bench = [m for i, m in enumerate(party) if m is not None and m.hp > 0 and not m.is_egg and i not in partner
                 and m.personality not in on.values() and m.personality not in sent]
        sel = f.selecting
        gaps = ([sel] if sel is not None else []) + [b for b in you_battlers(fmt) if b != sel and b not in on
                                                     and POSITIONS[b] not in self._replaced]
        return self._res(call, "interrupted", "choose_switch", self._basic(None, scr), self._log(call),
                         observed_callback2=scr.cb2, party=self._party_list(), format=fmt,
                         position=POSITIONS[sel] if sel is not None else None,
                         empty=[POSITIONS[b] for b in gaps[len(bench):]])

    def _other_menu_opens(self, call, battler: int, pers: int, fmt: str) -> bool:
        """After a pick: True when the game opens the party menu for our other position first (two empty positions:
        both are chosen, then both go in); False once `pers` is in `battler`'s place, or after SEAT_FRAMES."""
        others = [b for b in you_battlers(fmt) if b != battler]
        for _ in range(SEAT_FRAMES // D_IDLE):
            if self._active_personality(battler) == pers:
                return False
            f = self._fscreen()
            if any(self._at_seat(f, b, ("party_select",)) for b in others):
                return True
            self._wait(call, D_IDLE)
        return False

    def _doubles_replacement(self, call, slot, scr) -> dict:
        """battle_turn({"switch": n}) at the party menu of a double battle: fills the position whose menu is open."""
        f = self._fscreen()
        fmt = self._set_format(f)
        miss = self._switch_missing() + ([] if self.profile.battle_signatures.get("party_select") is not None
                                         else ["battle_signatures.party_select"])
        if miss:
            return self._dfail(call, "not_discovered", f"a replacement in a double battle needs {', '.join(miss)} in "
                                                       "the profile; nothing was pressed")
        sel = f.selecting
        if f.mode != "party_menu" or sel not in you_battlers(fmt):
            return self._dfail(call, "menu_desync", f"the party menu is not open for one of your positions "
                                                    f"({self._where(f)}); nothing was pressed")
        pos = POSITIONS[sel]
        party, on = self._seated(fmt)
        why = _check_slot(slot, party, self._dead(party), self._partner_slots(f), "switch:")
        if why is None:
            m = party[slot]
            other = next((q for q, p in self._replaced.items() if p == m.personality and q != pos), None)
            if (seated := switch_refusal(party, slot, [(pv, None) for pv in on.values()])):
                why = seated
            elif other:
                why = f"{m.nickname} is already sent to the {other} position this turn"
        if why:
            reason, hint = why if isinstance(why, tuple) else ("illegal_action", why)
            return self._dfail(call, reason, f"{pos}: {hint}; nothing was pressed", party=self._party_list(),
                               position=pos)
        mon = party[slot]
        fail = self._pick_switch(call, mon.personality)
        if fail:
            return {**fail, "format": fmt, "position": pos}
        self._replaced = {**self._replaced, pos: mon.personality}
        if not self._other_menu_opens(call, sel, mon.personality, fmt):
            fail = self._confirm_switched(call, mon.personality, battler=sel)
            if fail:
                return {**fail, "format": fmt, "position": pos}
        out = self._drive(call)
        out.setdefault("position", pos)
        out["format"] = fmt
        if out.get("status") != "failed":
            out["switched_in"] = {pos: {"nickname": mon.nickname, "personality": mon.personality}}
        return out
