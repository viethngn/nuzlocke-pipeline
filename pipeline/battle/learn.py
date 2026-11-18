"""learn_move (D-059): answer a "Delete a move to make room for X?" prompt with a chosen slot, or skip.

Works from the prompt text and the callback, not from battle state, so it serves the evolution scene,
Rare Candy and later TMs as well. It needs three things from the profile, learned live the first time
by `nuz discover <rom> --only learn_move`: `mode_signatures["move_forget"]` (the forget screen's
callback2), a cursor byte for that screen (symbol `gMoveForgetCursor`, +1 per Down) and
`battle_signatures["yes_no"]`. Until then it returns `failed/not_discovered` and presses nothing.

Key sequences (every cursor press is re-read; a mismatch stops before any A):
  forget N:  A (Yes)  ->  forget screen  ->  Down/Up to slot N  ->  A  -> A through "1, 2, and... Poof!"
  skip:      B (No)   ->  "Stop learning X?"  ->  A (Yes)  ->  A through "did not learn X."
  skip at an already open "Stop learning X?":  A (Yes)  ->  ...
The game's own fifth option (the new move) is never selected.
"""

from __future__ import annotations

import re

from pipeline.battle.screen import flat
from pipeline.rom.profile import Profile

FORGET_SYMBOL = "gMoveForgetCursor"
FORGET_ENTER_FRAMES = 120
STOP_PROMPT_FRAMES = 60
HM_REFUSED_FRAMES = 60


def learn_discovered(p: Profile) -> list[str]:
    """Names of the profile entries `learn_move` still lacks."""
    miss = []
    if "move_forget" not in p.mode_signatures:
        miss.append("mode_signatures.move_forget")
    sym = p.symbols.get(FORGET_SYMBOL)
    if sym is None or not sym.evidence:
        miss.append(FORGET_SYMBOL)
    if "yes_no" not in p.battle_signatures:
        miss.append("battle_signatures.yes_no")
    return miss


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

    def learn_move(self, forget: int | None, reason: str) -> dict:
        call = self._begin({"type": "learn_move", "forget": forget, "reason": reason})
        scr = self._screen()
        evo = self._evo
        if evo is not None and evo.get("decision") == "allow" and scr.cb2 == evo["cb2"]:
            call.evo_mode = "allow"               # the agent allowed this scene: finish it, don't ask again
        stop = self._prompt_text(scr, "stop learning")
        prompt = self._prompt_text(scr, "delete a move")
        if stop is not None and (prompt is None or flat(stop) in flat(scr.text)) and self._on_yes_no(scr):
            return self._stop_learning(call, scr, stop, forget, reason)   # battle text beats a stale gStringVar4
        if prompt is None or not self._on_yes_no(scr):
            return self._res(call, "failed", "not_my_turn", self._basic(None, scr),
                             "learn_move needs the open 'Delete a move to make room for X?' prompt")
        if forget is not None and (not isinstance(forget, int) or isinstance(forget, bool) or not 0 <= forget <= 3):
            return self._res(call, "failed", "bad_action", self._basic(None, scr),
                             "forget must be a move slot 0-3 or None to skip")
        missing = learn_discovered(self.profile)
        if missing:
            return self._res(call, "failed", "not_discovered", self._basic(None, scr),
                             "not discovered yet: " + ", ".join(missing) + ". Nothing was pressed; the prompt "
                             "is still open. Run `nuz discover <rom> --only learn_move` at this prompt.")
        mm = re.search(r"make room for (.+?)\?", prompt, re.I)
        new_move = mm.group(1).strip() if mm else None
        pend = self._pending_learn or {}
        call.stale.add(prompt)
        if forget is None:
            return self._skip(call, new_move, reason)
        return self._forget(call, forget, new_move, reason, pend)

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
        call.stale.add(stop)
        self._tap(call, "A")                      # Yes: stop learning
        call.events.append({"type": "move_skipped", "move": mm.group(1).strip() if mm else None, "reason": reason})
        return self._drive(call)

    def _skip(self, call, new_move: str | None, reason: str) -> dict:
        self._tap(call, "B")                      # No at "Delete a move?"
        scr = self._await(call, lambda s: self._prompt_text(s, "stop learning") is not None
                          and self._on_yes_no(s), STOP_PROMPT_FRAMES)
        if scr is None:
            return self._res(call, "failed", "menu_desync", self._basic(None, self._screen()),
                             "'Stop learning?' did not appear after No; nothing further was pressed")
        call.stale.add(self._prompt_text(scr, "stop learning"))
        self._tap(call, "A")                      # Yes: stop learning
        call.events.append({"type": "move_skipped", "move": new_move, "reason": reason})
        return self._drive(call)

    def _forget(self, call, slot: int, new_move: str | None, reason: str, pend: dict) -> dict:
        p = self.profile
        self._tap(call, "A")                      # Yes: delete a move
        scr = self._await(call, lambda s: s.cb2 == p.mode_signatures["move_forget"], FORGET_ENTER_FRAMES)
        if scr is None:
            return self._res(call, "failed", "menu_desync", self._basic(None, self._screen()),
                             "the forget-move screen did not open after Yes; nothing further was pressed")
        addr = p.symbols[FORGET_SYMBOL].addr
        cur = self.client.read(addr, 1)[0]
        if cur > 4:
            return self._res(call, "failed", "menu_desync", self._basic(None, scr),
                             f"forget cursor reads {cur}, not 0-4: the symbol looks wrong; no A pressed")
        while cur != slot:
            key = "Down" if slot > cur else "Up"
            expect = cur + (1 if key == "Down" else -1)
            self._tap(call, key, 4, 8)
            self._wait(call, 24)
            cur = self.client.read(addr, 1)[0]
            if cur != expect:
                return self._res(call, "failed", "menu_desync", self._basic(None, self._screen()),
                                 f"forget cursor is {cur}, expected {expect} after {key}; no A pressed")
        names = pend.get("moves") or []
        self._learn_ctx = {"forgot": names[slot] if slot < len(names) else None, "reason": reason,
                           "learned": new_move, "mon": pend.get("mon")}
        self._tap(call, "A")                      # forget this slot
        gone = self._await(call, lambda s: s.cb2 != p.mode_signatures["move_forget"], HM_REFUSED_FRAMES)
        if gone is None:
            self._learn_ctx = None
            return self._res(call, "failed", "forget_refused", self._basic(None, self._screen()),
                             "the forget screen stayed open after A (an HM move?); press_buttons B leaves it for "
                             "'Stop learning X?': then learn_move(None, reason) stops learning, or press_buttons B "
                             "(No) again back to 'Delete a move?' and learn_move(another slot)", slot=slot)
        ctx, n = self._learn_ctx, len(call.events)
        r = self._drive(call)                     # may end the battle, which clears self._learn_ctx
        if r["status"] == "failed":               # keep ctx for the call that sees "learned"
            return r
        self._learn_ctx = None
        if not any(e["type"] == "move_learned" for e in call.events[n:]):
            r["new_events"].append({"type": "move_learned", "learned": ctx["learned"], "forgot": ctx["forgot"],
                                    "reason": ctx["reason"], "mon": ctx.get("mon")})   # "learned" not seen: committed
        return r
