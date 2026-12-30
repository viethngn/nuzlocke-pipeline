"""learn_move (D-059): answer a "Delete a move to make room for X?" prompt with a chosen slot, or skip.

Works from the prompt text and the callback, not from battle state, so it serves the evolution scene,
Rare Candy and later TMs as well. It needs from the profile, learned live the first time by
`nuz discover <rom> --only learn_move`: `mode_signatures["move_forget"]` (the forget screen's callback2) and
`battle_signatures["yes_no"]`. Until then it returns `failed/not_discovered` and presses nothing.

The forget screen is the summary screen's move page, a heap struct: its cursor has no fixed address (tides-04: the
address learned in the field after a TM read 0 in battle while the screen moved; the summary struct has no malloc
header of its own and no verified pointer). So the screen calibrates the cursor itself every time: EWRAM is
snapshotted idle and after each of Down, Down, Up, Up (Down/Up on that list change nothing); the cursor is the one
steady byte that went v, v+1, v+2, v+1, v (or the mirror from the bottom rows). Assumption (seen live, field TM): the rows are the learner's four moves in party order, then the
new move, so row == move slot; the party's moves before and after (move_learned) catch a wrong forget, and a
mismatch is reported in `warning`. The screen fades in after its callback2 is set and drops keys meanwhile
(tides-04: the first Down or A was lost every time), so the driver waits for it and presses a key that changed
nothing once more.

Key sequences (every cursor press is re-read; a mismatch stops before any A):
  forget N:  A (Yes)  ->  forget screen, faded in  ->  Down, Down, Up, Up (calibrate)  ->  Down/Up to slot N  ->  A  -> A
             through "1, 2, and... Poof!"
  forget N at an already open forget screen (an earlier call stopped there):  Down/Up to slot N  ->  A  ->  ...
  skip:      B (No)   ->  "Stop learning X?"  ->  A (Yes)  ->  "did not learn X." (move_skipped)  ->  A through
  skip at an already open "Stop learning X?":  A (Yes)  ->  ...
  skip where the game asks no confirmation (expansion P_ASK_MOVE_CONFIRMATION FALSE):  B (No)  ->  "did not learn X."
The questions are matched by the ROM's own strings (texts.py); in either wording Yes is the top entry, and Yes means
"forget a move" at the first question and "give up the new move" at the second.
The skip's presses are re-read: while the same question stays on screen the key is pressed again (the box takes
input a few frames after its text); a different, unrecognised text stops without a press.
The game's own fifth option (the new move) is never selected.
"""

from __future__ import annotations

from pipeline.battle.screen import flat
from pipeline.rom.discover.core import EWRAM, snapshot
from pipeline.rom.profile import Profile

FORGET_ENTER_FRAMES = 120
FORGET_SETTLE_FRAMES = 60    # the summary screen's fade-in after its callback2 is set: keys pressed meanwhile are lost
STOP_PROMPT_FRAMES = 60
HM_REFUSED_FRAMES = 90
PRESS_TRIES = 3              # a yes/no press dropped before the box takes input is pressed again
LATE_FRAMES = 120            # a press that shows nothing for this long is called dropped, and pressed again


IDLE_FRAMES = 30            # between the two no-press snapshots that drop bytes changing by themselves


def learn_discovered(p: Profile, slot: bool = False) -> list[str]:
    """Names of the profile entries `learn_move` still lacks (a slot needs nothing more: its cursor is calibrated)."""
    miss = []
    if "move_forget" not in p.mode_signatures:
        miss.append("mode_signatures.move_forget")
    if "yes_no" not in p.battle_signatures:
        miss.append("battle_signatures.yes_no")
    return miss


def calibrate_cursor(client, tap, start: int | None = None) -> tuple[list[int] | None, str]:
    """(addresses, "") of the open forget screen's cursor byte, or (None, why). ``tap(key)`` presses a key and lets the
    screen settle. Two steps each way: Down, Down, Up, Up, the byte reading v, v+1, v+2, v+1, v (one step is not
    enough: live, 81 tile/window bytes redraw with the highlighted row and pass a single Down/Up); when no byte does
    (the cursor on one of the two bottom rows) Up, Up, Down, Down from where it then is, v, v-1, v-2, v-1, v. The list
    has 5 rows, so one of the two always fits. The byte must also be steady while idle and stay within 0-4; exactly
    one must, else (None, why). The cursor may end away from where it began: it is read after. Two or more bytes that
    pass are taken when they read alike at every snapshot (a copy of the cursor: tides-05 note 369, in battle), else
    those that started at ``start`` (the row the screen opens on, 0, when the caller just opened it). Every surviving
    address is returned: bytes that start equal pass alike whatever they are, so the caller must see them all read
    the target row before A (review of note 369)."""
    def snap() -> bytes:
        return snapshot(client, (EWRAM,))[EWRAM[0]]

    a = snap()
    client.advance(IDLE_FRAMES)
    b = snap()
    seen = []
    for first, back, d in (("Down", "Up", 1), ("Up", "Down", -1)):
        xs = [b if d == 1 else snap()]
        for k in (first, first, back, back):
            tap(k)
            xs.append(snap())
        x0 = xs[0]
        cands = [i for i in range(len(x0)) if a[i] == b[i] and xs[1][i] - x0[i] == d and xs[2][i] - x0[i] == 2 * d
                 and xs[3][i] == xs[1][i] and xs[4][i] == x0[i] and 0 <= x0[i] + 2 * d <= 4 and x0[i] <= 4]
        if len(cands) > 1 and start is not None and d == 1:
            cands = [i for i in cands if x0[i] == start] or cands
        if cands and all(x[i] == x[cands[0]] for i in cands for x in xs):
            return [EWRAM[0] + i for i in cands], ""
        seen.append(f"{first}x2/{back}x2: {len(cands)} bytes")
        if cands:
            break
    return None, "no single byte followed the cursor presses (" + "; ".join(seen) + ")"


def forget_by_hand(name: str | None, slot: int) -> str:
    """The hand steps that finish a forget on the open forget screen."""
    return (f"press_buttons Up/Down one row at a time (`look` after each: the cursor starts on the top move) until "
            f"{name or f'move slot {slot}'} is highlighted, then press_buttons A, then battle_turn({{'advance': True}}); "
            "the move_learned event is logged from the party's moves either way")


class LearnMixin:
    """Expects the BattleActor primitives (_screen, _tap, _wait, _await, _res, _drive, ...)."""

    def _prompt_text(self, scr, key: str) -> str | None:
        """The buffer that holds the question of texts.py's `key` (battle text, or gStringVar4 outside battle)."""
        for t in (scr.text, scr.vartext):
            if self.texts.match(key, flat(t)):
                return " ".join(t.split())
        return None

    def _on_yes_no(self, scr) -> bool:
        """In battle the controller must be the yes/no box; elsewhere the text alone identifies it."""
        if scr.cb2 == self.profile.mode_signatures.get("move_forget"):
            return False                          # the forget screen keeps the question text: A would pick a move
        if scr.mode == "party_menu":
            return False                          # no question of the actor's is open there: gStringVar4 is stale
        want = self.profile.battle_signatures.get("yes_no")
        if scr.mode == "battle" and want is not None:
            return scr.ctrl == want
        return True

    def owns_forget_screen(self) -> bool:
        """The forget screen of a learn this actor raised is open (read_state does not call it a battle). Presses nothing."""
        sig = self.profile.mode_signatures.get("move_forget")
        return self._pending_learn is not None and sig is not None and self._screen().cb2 == sig

    def learn_move(self, forget: int | None, reason: str) -> dict:
        cb2 = self._screen().cb2                  # the question's callback2 (audit r4 #7: an evolution scene's may drift)
        r = self._learn_move(forget, reason)
        r.setdefault("observed_callback2", cb2)
        return r

    def _learn_move(self, forget: int | None, reason: str) -> dict:
        call = self._begin({"type": "learn_move", "forget": forget, "reason": reason})
        scr = self._screen()
        evo = self._evo
        if evo is not None and evo.get("decision") == "allow" and (self.in_evolution_scene() or self.owns_forget_screen()):
            call.evo_mode = "allow"               # the agent allowed this scene: finish it, don't ask again
        pend = self._pending_learn or {}
        if forget is not None and not (isinstance(forget, int) and not isinstance(forget, bool) and 0 <= forget <= 3):
            return self._res(call, "failed", "bad_action", self._basic(None, scr),
                             "forget must be a move slot 0-3 or None to skip")
        if forget is not None and self._pending_learn is not None:
            pend["reason"] = reason               # for move_learned, also when the learn is finished by hand
        if forget is not None and self.owns_forget_screen():
            missing = learn_discovered(self.profile, slot=True)
            if missing:
                return self._res(call, "failed", "not_discovered", self._basic(None, scr),
                                 "not discovered yet: " + ", ".join(missing) + ". Nothing was pressed; the forget "
                                 "screen is open: " + forget_by_hand(self._slot_name(pend, forget), forget))
            return self._forget(call, forget, pend.get("move"), reason, pend, opened=True)
        stop = self._prompt_text(scr, "stop_learning")
        prompt = self._prompt_text(scr, "delete_a_move")
        if stop is not None and (prompt is None or flat(stop) in flat(scr.text)) and self._on_yes_no(scr):
            return self._stop_learning(call, scr, stop, forget, reason)   # battle text beats a stale gStringVar4
        if prompt is None or not self._on_yes_no(scr):
            return self._res(call, "failed", "not_my_turn", self._basic(None, scr),
                             "learn_move needs the open 'Delete a move to make room for X?' prompt")
        missing = learn_discovered(self.profile, slot=forget is not None)
        if missing:
            hand = "" if forget is None else (
                " To forget by hand: press_buttons A (Yes), `look` until the forget screen has faded in, then "
                + forget_by_hand(self._slot_name(pend, forget), forget) + ".")
            return self._res(call, "failed", "not_discovered", self._basic(None, scr),
                             "not discovered yet: " + ", ".join(missing) + ". Nothing was pressed; the prompt "
                             "is still open. Run `nuz discover <rom> --only learn_move` at this prompt (test run)." + hand)
        new_move = self.texts.move_in("learn_which", prompt)
        if forget is None:
            return self._skip(call, scr, new_move, reason)
        if not pend.get("moves"):                 # the pending learn was lost (a battle reset): rebuild it from the screen
            self._learn_prompt(call, scr)
            pend = self._pending_learn or {}
        call.stale.add(prompt)
        return self._forget(call, forget, new_move, reason, pend)

    @staticmethod
    def _slot_name(pend: dict, slot: int) -> str | None:
        names = pend.get("moves") or []
        return names[slot] if slot < len(names) else None

    def _stop_learning(self, call, scr, stop: str, forget, reason: str) -> dict:
        """'Stop learning X?' is the open question (a slow _skip, or B on the forget screen): None answers Yes."""
        if forget is not None:
            return self._res(call, "failed", "not_my_turn", self._basic(None, scr),
                             "'Stop learning X?' is open: learn_move(None, reason) stops learning; to pick a slot, "
                             "press_buttons B (No) back to 'Delete a move?' and call learn_move(slot). Nothing was pressed")
        missing = learn_discovered(self.profile)
        if missing:
            return self._res(call, "failed", "not_discovered", self._basic(None, scr),
                             "not discovered yet: " + ", ".join(missing) + ". Nothing was pressed.")
        return self._say_stop(call, scr, self.texts.move_in("stop_which", stop), reason)

    def _skip(self, call, scr, new_move: str | None, reason: str) -> dict:
        attr = self._holder(scr, "delete_a_move")
        declined = lambda s: "did not learn" in flat(getattr(s, attr))   # noqa: E731 - the game asked no confirmation
        s = self._answer(call, scr, "B", "delete_a_move") and self._await(   # No at "Delete a move?"
            call, lambda s: declined(s) or (self._prompt_text(s, "stop_learning") is not None and self._on_yes_no(s)),
            STOP_PROMPT_FRAMES)
        if s is None:
            return self._res(call, "failed", "menu_desync", self._basic(None, self._screen()),
                             "neither 'Stop learning?' nor 'did not learn' appeared after No; nothing further was pressed")
        return self._skipped(call, new_move, reason) if declined(s) else self._say_stop(call, s, new_move, reason)

    def _say_stop(self, call, scr, move: str | None, reason: str) -> dict:
        """Yes (A) at the open 'Stop learning X?'; move_skipped only once the game says "did not learn"."""
        s = self._answer(call, scr, "A", "stop_learning")
        if s is None or "did not learn" not in flat(getattr(s, self._holder(scr, "stop_learning"))):
            return self._res(call, "interrupted", "unexpected_text", self._basic(None, self._screen()),
                             "after Yes (A) at 'Stop learning X?' the screen does not say 'did not learn X': the skip "
                             "is not confirmed and nothing further was pressed")
        return self._skipped(call, move, reason)

    def _skipped(self, call, move: str | None, reason: str) -> dict:
        """The game said "did not learn": log the skip and play on."""
        who = (self._pending_learn or {}).get("personality")      # the learner the prompt's packet resolved
        call.events.append({"type": "move_skipped", "move": move, "reason": reason,
                            **({"personality": who} if who is not None else {})})
        self._pending_learn = None
        return self._drive(call)

    def _holder(self, scr, question: str) -> str:
        """The Screen field that holds the open question: "text" (battle text) or "vartext" (gStringVar4)."""
        return "text" if self.texts.match(question, flat(scr.text)) else "vartext"

    def _answer(self, call, scr, key: str, question: str):
        """Press `key` at the open `question` (a texts.py key) until its text or callback changes. The box takes input
        a few frames after its text is printed, so a press can be dropped: it is pressed again (PRESS_TRIES in all)
        only while the same question is re-read on a yes/no screen. The changed screen, or None. After a repeat the first
        press may only have been late and the others still to land (on the next question): they are waited out and the
        screen read again, except on "did not learn", where a press only turns the text."""
        q, attr = self._prompt_text(scr, question), self._holder(scr, question)
        call.stale.add(q)
        at = []
        for _ in range(PRESS_TRIES):
            at.append(call.frames)
            self._tap(call, key)
            changed = lambda s: flat(getattr(s, attr)) != flat(q) or s.cb2 != scr.cb2   # noqa: E731
            s = self._await(call, changed, LATE_FRAMES) or self._screen()
            if changed(s) or not self._on_yes_no(s):
                if len(at) > 1 and "did not learn" not in flat(getattr(s, attr)):
                    self._wait(call, at[-1] - at[0])
                    s = self._screen()
                return s
        return None

    def _forget(self, call, slot: int, new_move: str | None, reason: str, pend: dict, opened: bool = False) -> dict:
        p = self.profile
        sig = p.mode_signatures["move_forget"]
        name = self._slot_name(pend, slot)
        pressed: list[str] = []

        def stop(why: str, scr=None) -> dict:
            return self._res(call, "failed", "menu_desync", self._basic(None, scr or self._screen()),
                             f"{why}. Pressed: {', '.join(pressed) or 'nothing'}; no A on a move, the forget screen is "
                             "open. " + forget_by_hand(name, slot))

        if not opened:
            # one A only: a second one could land on the forget screen as it opens and pick a move
            self._tap(call, "A")                  # Yes: delete a move
            pressed.append("A (Yes)")
            if self._await(call, lambda s: s.cb2 == sig, FORGET_ENTER_FRAMES) is None:
                return self._res(call, "failed", "menu_desync", self._basic(None, self._screen()),
                                 "the forget-move screen did not open after Yes (A); nothing further was pressed")
        self._wait(call, FORGET_SETTLE_FRAMES)

        def calib_tap(key: str) -> None:
            self._tap(call, key, 4, 8)
            pressed.append(key)
            self._wait(call, 24)

        addrs, why = calibrate_cursor(self.client, calib_tap, None if opened else 0)
        if addrs is None:
            return stop(f"the forget screen's cursor could not be found: {why}")

        def read(want: int | None = None) -> int:
            nonlocal addrs
            got = {a: self.client.read(a, 1)[0] for a in addrs}
            if want is not None:     # a candidate byte that stopped tracking the cursor is dropped, unless none reads want
                addrs = [a for a in addrs if got[a] == want] or addrs
            vals = {got[a] for a in addrs}
            return vals.pop() if len(vals) == 1 else -1   # -1: the candidate bytes disagree, so none is trusted

        cur = read()
        if cur < 0:
            return stop("the forget cursor's candidate bytes disagree")
        if cur > 4:
            return stop(f"the forget cursor reads {cur}, not 0-4")
        while cur != slot:
            key, want = ("Down", cur + 1) if slot > cur else ("Up", cur - 1)
            at = []
            for _ in range(2):                    # a key the screen dropped (still fading in) is pressed once more
                at.append(call.frames)
                self._tap(call, key, 4, 8)
                pressed.append(key)
                self._wait(call, 24)
                while (now := read(want)) == cur and call.frames - at[-1] < LATE_FRAMES:
                    self._wait(call, 12)
                if now != cur:
                    break
            if len(at) > 1:                       # the first may only have been late: let the second land, read again
                self._wait(call, at[-1] - at[0])
                now = read(want)
            if now != want:
                return stop(f"the forget cursor is {now}, expected {want} after {key}")
            cur = now
        if self._screen().cb2 != sig or read() != slot:
            return stop("the forget screen changed before A")
        self._learn_ctx = {"forgot": name, "reason": reason, "learned": new_move, "mon": pend.get("mon")}
        ctx, n = self._learn_ctx, len(call.events)    # before the A: the screens read after it observe "learned"
        gone = None
        for _ in range(2):                        # an A the screen dropped is pressed once more (an HM: it shows
            self._tap(call, "A")                  # "can't be forgotten" and the second A only closes that)
            pressed.append("A")
            gone = self._await(call, lambda s: s.cb2 != sig, HM_REFUSED_FRAMES)
            if gone is not None or read() != slot:
                break
        if gone is None:
            self._learn_ctx = None
            allowed = (getattr(self.profile, "mechanics", None) or {}).get("can_forget_hm") is True
            hm = "" if allowed else " (an HM move can't be forgotten)"
            return self._res(call, "failed", "forget_refused", self._basic(None, self._screen()),
                             f"the forget screen stayed open after {', '.join(pressed)} with the cursor on "
                             f"{name or f'slot {slot}'}{hm}; learn_move(another slot) "
                             "picks another here; press_buttons B gives the new move up, at once or after "
                             "'Stop learning X?': there learn_move(None, reason) stops learning, or press_buttons B "
                             "(No) again back to 'Delete a move?' and learn_move(another slot)", slot=slot)
        r = self._drive(call)                     # may end the battle, which clears self._learn_ctx
        if r["status"] == "failed":               # keep ctx for the call that sees "learned"
            return r
        self._learn_ctx = None
        if not any(e["type"] == "move_learned" for e in call.events[n:]):
            r["new_events"].append({"type": "move_learned", "learned": ctx["learned"], "forgot": ctx["forgot"],
                                    "reason": ctx["reason"], "mon": ctx.get("mon"),   # "learned" not seen: committed
                                    **self._learned_where(ctx.get("mon"), ctx["learned"])})
        got = next((e.get("forgot") for e in r["new_events"] if e["type"] == "move_learned"), None)
        if name and got and got != name:          # row == slot is an assumption: the party's moves are the proof
            r["warning"] = (f"asked to forget slot {slot} ({name}) but the party's moves say {got} was forgotten: the "
                            "forget screen's rows are not in party order here; check `team`")
        return r
