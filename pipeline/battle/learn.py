"""learn_move (D-059): answer a "Delete a move to make room for X?" prompt with a chosen slot, or skip.

Works from the prompt text and the callback, not from battle state, so it serves the evolution scene,
Rare Candy and later TMs as well. It needs from the profile, learned live the first time by
`nuz discover <rom> --only learn_move`: `mode_signatures["move_forget"]` (the forget screen's callback2) and
`battle_signatures["yes_no"]`; forgetting a slot also needs the summary screen's struct: the static pointer
`sMonSummaryScreen` and `layouts.SummaryScreen` {firstMoveIndex, moves}. Until then it returns
`failed/not_discovered` and presses nothing.

The forget screen is the summary screen's move page, a heap block: its cursor has no fixed address (tides-04: the
address learned in the field after a TM read 0 in battle while the screen moved), so it is read through the pointer
every time, and the struct's own move list must be the learner's (party RAM): the cursor index then names the
highlighted move. The screen fades in after its callback2 is set and drops keys meanwhile (tides-04: the first Down
or A was lost every time), so the driver waits for it and presses a key that changed nothing once more.

Key sequences (every cursor press is re-read; a mismatch stops before any A):
  forget N:  A (Yes)  ->  forget screen, faded in  ->  Down/Up to slot N  ->  A  -> A through "1, 2, and... Poof!"
  forget N at an already open forget screen (an earlier call stopped there):  Down/Up to slot N  ->  A  ->  ...
  skip:      B (No)   ->  "Stop learning X?"  ->  A (Yes)  ->  "did not learn X." (move_skipped)  ->  A through
  skip at an already open "Stop learning X?":  A (Yes)  ->  ...
The skip's presses are re-read: while the same question stays on screen the key is pressed again (the box takes
input a few frames after its text); a different, unrecognised text stops without a press.
The game's own fifth option (the new move) is never selected.
"""

from __future__ import annotations

import re
import struct

from pipeline.battle.screen import flat
from pipeline.rom.profile import Profile

SUMMARY_PTR = "sMonSummaryScreen"
SUMMARY_LAYOUT = "SummaryScreen"
FORGET_ENTER_FRAMES = 120
FORGET_SETTLE_FRAMES = 60    # the summary screen's fade-in after its callback2 is set: keys pressed meanwhile are lost
STOP_PROMPT_FRAMES = 60
HM_REFUSED_FRAMES = 90
PRESS_TRIES = 3              # a yes/no press dropped before the box takes input is pressed again


def learn_discovered(p: Profile, slot: bool = False) -> list[str]:
    """Names of the profile entries `learn_move` still lacks (``slot``: also those forgetting a move needs)."""
    miss = []
    if "move_forget" not in p.mode_signatures:
        miss.append("mode_signatures.move_forget")
    if "yes_no" not in p.battle_signatures:
        miss.append("battle_signatures.yes_no")
    if slot:
        if SUMMARY_PTR not in p.symbols:
            miss.append(SUMMARY_PTR)
        if not {"firstMoveIndex", "moves"} <= set(p.layouts.get(SUMMARY_LAYOUT) or {}):
            miss.append(f"layouts.{SUMMARY_LAYOUT}")
    return miss


def forget_cursor(client, p: Profile, move_ids=None) -> tuple[int | None, list[int], str]:
    """(address of the forget screen's cursor byte, the move ids the screen lists, "") or (None, ids, why). Read
    through the static pointer `sMonSummaryScreen` every time (the struct is a heap block); with ``move_ids`` (the
    learner's four moves, party RAM) the struct must list exactly those."""
    sym, lay = p.symbols.get(SUMMARY_PTR), p.layouts.get(SUMMARY_LAYOUT) or {}
    if sym is None or not {"firstMoveIndex", "moves"} <= set(lay):
        return None, [], f"not discovered: {SUMMARY_PTR} and layouts.{SUMMARY_LAYOUT}"
    base = struct.unpack("<I", client.read(sym.addr, 4))[0]
    if not 0x02000000 <= base < 0x02040000:
        return None, [], f"{SUMMARY_PTR} reads 0x{base:08X}: no summary screen is open"
    shown = list(struct.unpack("<4H", client.read(base + lay["moves"], 8)))
    if move_ids is not None and shown != list(move_ids):
        return None, shown, f"the summary screen lists move ids {shown}, not the learner's {list(move_ids)}"
    return base + lay["firstMoveIndex"], shown, ""


def forget_by_hand(name: str | None, slot: int) -> str:
    """The hand steps that finish a forget on the open forget screen."""
    return (f"press_buttons Up/Down one row at a time (`look` after each: the cursor starts on the top move) until "
            f"{name or f'move slot {slot}'} is highlighted, then press_buttons A, then battle_turn({{'advance': True}}); "
            "the move_learned event is logged from the party's moves either way")


class LearnMixin:
    """Expects the BattleActor primitives (_screen, _tap, _wait, _await, _res, _drive, ...)."""

    def _prompt_text(self, scr, needle: str) -> str | None:
        """The buffer that holds the question (battle text, or gStringVar4 outside battle)."""
        for t in (scr.text, scr.vartext):
            if needle in flat(t):
                return " ".join(t.split())
        return None

    def _on_yes_no(self, scr) -> bool:
        """In battle the controller must be the yes/no box; elsewhere the text alone identifies it."""
        if scr.cb2 == self.profile.mode_signatures.get("move_forget"):
            return False                          # the forget screen keeps the question text: A would pick a move
        want = self.profile.battle_signatures.get("yes_no")
        if scr.mode == "battle" and want is not None:
            return scr.ctrl == want
        return True

    def owns_forget_screen(self) -> bool:
        """The forget screen of a learn this actor raised is open (read_state does not call it a battle). Presses nothing."""
        sig = self.profile.mode_signatures.get("move_forget")
        return self._pending_learn is not None and sig is not None and self._screen().cb2 == sig

    def learn_move(self, forget: int | None, reason: str) -> dict:
        call = self._begin({"type": "learn_move", "forget": forget, "reason": reason})
        scr = self._screen()
        evo = self._evo
        if evo is not None and evo.get("decision") == "allow" and scr.cb2 == evo["cb2"]:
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
        stop = self._prompt_text(scr, "stop learning")
        prompt = self._prompt_text(scr, "delete a move")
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
        mm = re.search(r"make room for (.+?)\?", prompt, re.I)
        new_move = mm.group(1).strip() if mm else None
        if forget is None:
            return self._skip(call, scr, new_move, reason)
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
        mm = re.search(r"stop learning (.+?)\?", stop, re.I)
        return self._say_stop(call, scr, mm.group(1).strip() if mm else None, reason)

    def _skip(self, call, scr, new_move: str | None, reason: str) -> dict:
        s = self._answer(call, scr, "B", "delete a move") and self._await(   # No at "Delete a move?"
            call, lambda s: self._prompt_text(s, "stop learning") is not None and self._on_yes_no(s), STOP_PROMPT_FRAMES)
        if s is None:
            return self._res(call, "failed", "menu_desync", self._basic(None, self._screen()),
                             "'Stop learning?' did not appear after No; nothing further was pressed")
        return self._say_stop(call, s, new_move, reason)

    def _say_stop(self, call, scr, move: str | None, reason: str) -> dict:
        """Yes (A) at the open 'Stop learning X?'; move_skipped only once the game says "did not learn"."""
        s = self._answer(call, scr, "A", "stop learning")
        if s is None or "did not learn" not in flat(s.text if "stop learning" in flat(scr.text) else s.vartext):
            return self._res(call, "interrupted", "unexpected_text", self._basic(None, self._screen()),
                             "after Yes (A) at 'Stop learning X?' the screen does not say 'did not learn X': the skip "
                             "is not confirmed and nothing further was pressed")
        call.events.append({"type": "move_skipped", "move": move, "reason": reason})
        self._pending_learn = None
        return self._drive(call)

    def _answer(self, call, scr, key: str, needle: str):
        """Press `key` at the open question holding `needle` until its text or callback changes. The box takes input
        a few frames after its text is printed, so a press can be dropped: it is pressed again (PRESS_TRIES in all)
        only while the same question is re-read on a yes/no screen. The changed screen, or None."""
        q, attr = self._prompt_text(scr, needle), ("text" if needle in flat(scr.text) else "vartext")
        call.stale.add(q)
        for _ in range(PRESS_TRIES):
            self._tap(call, key)
            s = self._await(call, lambda s: flat(getattr(s, attr)) != flat(q) or s.cb2 != scr.cb2, STOP_PROMPT_FRAMES)
            if s is not None:
                return s
            s = self._screen()
            if flat(getattr(s, attr)) != flat(q) or s.cb2 != scr.cb2 or not self._on_yes_no(s):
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
        addr, shown, why = forget_cursor(self.client, p, pend.get("ids"))
        if addr is None:
            return stop(f"the forget screen's cursor cannot be read: {why}")
        cur = self.client.read(addr, 1)[0]
        if cur > 3:
            return stop(f"the forget cursor reads {cur}, not 0-3")
        while cur != slot:
            key, want = ("Down", cur + 1) if slot > cur else ("Up", cur - 1)
            for _ in range(2):                    # a key the screen dropped (still fading in) is pressed once more
                self._tap(call, key, 4, 8)
                pressed.append(key)
                self._wait(call, 24)
                now = self.client.read(addr, 1)[0]
                if now != cur:
                    break
            if now != want:
                return stop(f"the forget cursor is {now}, expected {want} after {key}")
            cur = now
        again, shown, why = forget_cursor(self.client, p, pend.get("ids"))
        if again != addr or self.client.read(addr, 1)[0] != slot:
            return stop(f"the forget screen changed before A ({why or 'cursor moved'})")
        mid = shown[slot]
        self._learn_ctx = {"forgot": name if name is not None else (self.tables.move(mid).name if mid else None),
                           "reason": reason, "learned": new_move, "mon": pend.get("mon")}
        ctx, n = self._learn_ctx, len(call.events)    # before the A: the screens read after it observe "learned"
        gone = None
        for _ in range(2):                        # an A the screen dropped is pressed once more (an HM: it shows
            self._tap(call, "A")                  # "can't be forgotten" and the second A only closes that)
            pressed.append("A")
            gone = self._await(call, lambda s: s.cb2 != sig, HM_REFUSED_FRAMES)
            if gone is not None or self.client.read(addr, 1)[0] != slot:
                break
        if gone is None:
            self._learn_ctx = None
            return self._res(call, "failed", "forget_refused", self._basic(None, self._screen()),
                             f"the forget screen stayed open after {', '.join(pressed)} with the cursor on "
                             f"{name or f'slot {slot}'} (an HM move can't be forgotten); press_buttons B leaves it for "
                             "'Stop learning X?': then learn_move(None, reason) stops learning, or press_buttons B "
                             "(No) again back to 'Delete a move?' and learn_move(another slot)", slot=slot)
        r = self._drive(call)                     # may end the battle, which clears self._learn_ctx
        if r["status"] == "failed":               # keep ctx for the call that sees "learned"
            return r
        self._learn_ctx = None
        if not any(e["type"] == "move_learned" for e in call.events[n:]):
            r["new_events"].append({"type": "move_learned", "learned": ctx["learned"], "forgot": ctx["forgot"],
                                    "reason": ctx["reason"], "mon": ctx.get("mon")})   # "learned" not seen: committed
        return r
