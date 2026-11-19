"""Dialogue handling for the executor: interact / advance_dialog / choose.

Never presses A while a choice prompt (yes/no, multichoice) is open.
"""
from __future__ import annotations

from pipeline.emu.client import KeyPress
from pipeline.exec.navigator import DELTA
from pipeline.exec.result import goal_result
from pipeline.state.reader import GameState

CHUNK = 10
LOCK_WAIT_FRAMES = 60
A_HOLD, A_RELEASE = 4, 20
CURSOR_HOLD, CURSOR_RELEASE = 4, 8
TURN_HOLD, TURN_RELEASE = 2, 8
UNLOCK_GRACE_FRAMES = 20
MAX_UNKNOWN_POLLS = 6
# after text, a trainer battle's intro reads `unknown` for longer than one scene poll (tides-03 e000427):
# wait it out (bounded, nothing pressed) before calling it an unknown scene
MAX_UNKNOWN_POLLS_AFTER_TEXT = 60
# mode unknown: a full-screen scene with its own callback2 (title, intro, wall clock, starter bag), not a field dialogue
UNKNOWN_SCREEN_HINT = ("the screen is not a field dialogue this tool knows (mode unknown): call `look` to see it; "
                       "at the start of a new game see help(\"new_game\")")
MAX_PRESSES = 200        # hard cap; a story scene took 47 presses (tides-01 e000361..e000368)
STALL_PRESSES = 20       # presses with no new text: A is not moving this screen on


class DialogueMixin:
    """Expects ``self.client``, ``self.profile``, ``self.naming`` and ``self._state()`` (see Executor)."""

    # -- dialogue ---------------------------------------------------------------
    def _tap(self, key: str, hold: int, release: int) -> None:
        self.client.press([KeyPress(keys=(key,), hold=hold, release=release)])

    def _wait_dialogue(self) -> GameState:
        """After pressing A: advance until dialogue (or battle) shows, up to LOCK_WAIT_FRAMES."""
        s = self._state()
        waited = 0
        while s.mode not in ("dialogue", "battle") and waited < LOCK_WAIT_FRAMES:
            self.client.advance(CHUNK)
            waited += CHUNK
            s = self._state()
        return s

    def _advance_loop(self, goal: dict, steps: int, lines: list[str], max_presses: int) -> dict:
        """Press A through dialogue; never while a choice prompt is open. Goes on while the text keeps changing:
        stops after max_presses, or after STALL_PRESSES presses that showed no new text."""
        presses = 0
        stalled = 0
        unknown = 0
        graced = False

        def res(status, reason, st):
            return goal_result(status, goal, reason, steps + presses, st,
                               "\n".join(lines) if lines else None)

        while True:
            s = self._state()
            if s.mode == "battle":
                return res("interrupted", "battle", s)     # the MCP layer adds the battle_turn hint
            if s.mode == "dialogue":
                unknown, graced = 0, False
                if s.text and (not lines or lines[-1] != s.text):
                    lines.append(s.text)
                    stalled = 0
                if s.prompt_open:
                    return res("interrupted", "choice_prompt", s)
                if presses >= max_presses or stalled >= STALL_PRESSES:
                    return res("interrupted", "step_budget", s)
                self._tap("A", A_HOLD, A_RELEASE)
                presses += 1
                stalled += 1
            elif s.mode == "overworld":
                if graced:
                    return res("done", "closed", s)
                graced = True  # a script can re-lock right after a message closes
                self.client.advance(UNLOCK_GRACE_FRAMES)
            else:
                if self.profile is not None and "naming_screen" in self.profile.mode_signatures \
                        and self.naming.on_keyboard():      # yes to "give a nickname?": the expected screen
                    return goal_result("interrupted", goal, "naming_keyboard", steps + presses, s,
                                       "the naming keyboard is open: call nickname(name)")
                graced = False
                unknown += 1
                if unknown > (MAX_UNKNOWN_POLLS_AFTER_TEXT if lines else MAX_UNKNOWN_POLLS):
                    return goal_result("interrupted", goal, "script_lock", steps + presses, s,
                                       "\n".join(lines + [UNKNOWN_SCREEN_HINT]))
                self.client.advance(CHUNK)

    def advance_dialog(self, max_presses: int = MAX_PRESSES) -> dict:
        goal = {"type": "advance_dialog", "max_presses": max_presses}
        return self._advance_loop(goal, 0, [], max_presses)

    def interact(self, direction: str | None = None) -> dict:
        goal = {"type": "interact", "direction": direction}
        s = self._state()
        if s.mode == "battle":
            return goal_result("interrupted", goal, "battle", 0, s)
        if s.mode == "dialogue":
            return self._advance_loop(goal, 0, [], MAX_PRESSES)
        if s.mode != "overworld":
            return goal_result("failed", goal, "not_in_overworld", 0, s)
        steps = 0
        if direction is not None:
            if direction not in DELTA:
                return goal_result("failed", goal, "bad_direction", 0, s)
            self._tap(direction.capitalize(), TURN_HOLD, TURN_RELEASE)
            steps += 1
        self._tap("A", A_HOLD, A_RELEASE)
        steps += 1
        s = self._wait_dialogue()
        if s.mode == "battle":
            return goal_result("interrupted", goal, "battle", steps, s)
        if s.mode != "dialogue":
            return goal_result("done", goal, "no_dialogue", steps, s)
        return self._advance_loop(goal, steps, [], MAX_PRESSES)

    def choose(self, option: int) -> dict:
        goal = {"type": "choose", "option": option}
        s = self._state()
        if s.mode != "dialogue" or not s.prompt_open:
            return goal_result("failed", goal, "no_prompt", 0, s,
                               UNKNOWN_SCREEN_HINT if s.mode == "unknown" else None)
        if option < 0:
            return goal_result("failed", goal, "bad_option", 0, s)
        steps = 0
        lines = [s.text] if s.text else []
        delta = option - s.cursor
        key = "Down" if delta > 0 else "Up"
        for _ in range(abs(delta)):
            self._tap(key, CURSOR_HOLD, CURSOR_RELEASE)
            steps += 1
        if delta:
            s = self._state()
            if s.mode != "dialogue" or not s.prompt_open or s.cursor != option:
                return goal_result("failed", goal, "cursor_mismatch", steps, s,
                                   "\n".join(lines) or None)
        self._tap("A", A_HOLD, A_RELEASE)
        steps += 1
        return self._advance_loop(goal, steps, lines, MAX_PRESSES)
