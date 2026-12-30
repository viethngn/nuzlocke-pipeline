"""Dialogue handling for the executor: interact / advance_dialog / choose.

Never presses A while a choice prompt (yes/no, multichoice) is open.
"""
from __future__ import annotations

from pipeline.emu.client import KeyPress
from pipeline.exec import hatch
from pipeline.exec.navigator import DELTA
from pipeline.world import behaviors as B
from pipeline.world.world import warps
from pipeline.exec.menus import START_MENU_HINT
from pipeline.exec.result import goal_result
from pipeline.state.reader import CALL_UNREAD, SCREEN_NOTES, GameState

CHUNK = 10
LOCK_WAIT_FRAMES = 60
A_HOLD, A_RELEASE = 4, 20
CURSOR_HOLD, CURSOR_RELEASE = 4, 8
TURN_HOLD, TURN_RELEASE = 2, 8
UNLOCK_GRACE_FRAMES = 20
SETTLE_FRAMES = 120       # after a press moved the player: a door warp changes the map ~50 frames after the step (live)
MAX_UNKNOWN_POLLS = 6
# after text, a trainer battle's intro reads `unknown` for longer than one scene poll (tides-03 e000427):
# wait it out (bounded, nothing pressed) before calling it an unknown scene
MAX_UNKNOWN_POLLS_AFTER_TEXT = 60
# mode unknown: a full-screen scene with its own callback2 (title, intro, wall clock, starter bag), not a field dialogue
UNKNOWN_SCREEN_HINT = ("the screen is not a field dialogue this tool knows (mode unknown): call `look` to see it; "
                       "in a menu (the PokéNav, a list) press_buttons A picks or pages and B backs out; at the start of a new game see help(\"new_game\")")
# a script's "choose a Pokémon" (a move tutor's or relearner's, a trade's) opens the party screen: mode unknown, but named
PARTY_SCREEN_HINT = ("the party screen is open (a script asks for a Pokémon): pick with press_buttons Up/Down, `look` "
                     "after each, then A")
SCREEN_HINTS = {**SCREEN_NOTES, "party_menu": PARTY_SCREEN_HINT}
HATCH_PROMPT_HINT = ("an Egg hatched and the game asks to nickname it (YES/NO): answer_prompt(\"yes\") opens the naming "
                     "keyboard, then nickname(name); the run's rules require a nickname")
INTERACT_REFUSALS = ("door_ahead", "facing_unknown", "tiles_unread")   # interact's refusals: nothing was pressed
MAX_PRESSES = 200       # hard cap; a story scene took 47 presses (tides-01 e000361..e000368)
STALL_PRESSES = 20       # presses with no new text: A is not moving this screen on
MATCH_CALL_PRESSES = 60  # a PokéNav call is up to about 20 pages


def close_message(client, screen, ours, max_presses: int = 4) -> tuple[bool, str, str | None, int]:
    """Close one identified message box as advance_dialog does: A only while `ours(text)` is on screen, then wait
    (bounded) for the field or a change; an A while the text prints only finishes it, so a still-open box gets another
    A. Any other screen or text: stop, pressing nothing more. `screen(client)` -> (mode, text).
    Returns (closed, mode, text, presses)."""
    presses = 0
    mode, text = screen(client)
    while True:
        if mode == "overworld":
            client.advance(UNLOCK_GRACE_FRAMES)       # a script can re-lock right after a message closes
            mode, text = screen(client)
            if mode == "overworld":
                return True, mode, text, presses
        if not (mode == "dialogue" and text and ours(text)) or presses >= max_presses:
            return False, mode, text, presses
        client.press([KeyPress(keys=("A",), hold=A_HOLD, release=A_RELEASE)])
        presses += 1
        shown, waited = text, 0
        mode, text = screen(client)
        while mode == "dialogue" and text in (shown, None, "") and waited < LOCK_WAIT_FRAMES:
            client.advance(CHUNK)
            waited += CHUNK
            mode, text = screen(client)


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

    def _advance_loop(self, goal: dict, steps: int, lines: list[str], max_presses: int,
                      call_only: bool = False) -> dict:
        """Press A through dialogue; never while a choice prompt is open. Goes on while the text keeps changing:
        stops after max_presses, or after STALL_PRESSES presses that showed no new text and no new page.
        `call_only`: it is on a phone call's window: any other message, question or screen after it ends the loop unpressed."""
        presses = 0
        stalled = 0
        sig = None              # window 0's pixels at the last read: a new page of one long message changes them
        page_resets = 0         # the blinking arrow redraws them too: a redraw is a new page at most once per break
        unknown = 0
        graced = False
        start = None            # the first state read: an Egg due then, or hatched since, makes an unknown screen a hatch
        in_scene = 0
        in_call = False         # a Match Call was seen: no A on its screens but a page that waits for one, nor after it
        call_waits = 0
        call_unread = False     # a call was paged whose text this profile cannot read: the result says so

        def res(status, reason, st):
            return goal_result(status, goal, reason, steps + presses, st,
                               "\n".join(lines + [CALL_UNREAD] * call_unread) or None)

        while True:
            s = self._state()
            start = start or s
            if s.mode == "battle":
                return res("interrupted", "battle", s)     # the MCP layer adds the battle_turn hint
            if call_only and s.screen != "match_call" and s.mode != "overworld" and (
                    s.mode != "dialogue" or s.text or s.prompt_open):
                return res("interrupted", "call_over", s)
            if s.mode == "dialogue":
                unknown, graced = 0, False
                if s.screen == "start_menu":        # its list reads as a prompt: never a choice, nothing pressed on it, its clock no page
                    return goal_result("interrupted", goal, "menu_open", steps + presses, s,
                                       "\n".join(lines + [START_MENU_HINT]))
                if s.text and (not lines or lines[-1] != s.text):
                    lines.append(s.text)
                    stalled = page_resets = 0
                elif s.box_sig is not None and s.box_sig != sig and page_resets < s.text.count("\n"):
                    stalled = 0
                    page_resets += 1
                sig = s.box_sig
                if not s.text and lines and hatch.looks_like_hatch(lines[-1], start.party, s.party):
                    in_scene += CHUNK               # "Oh?" / "Huh?" closed: the fade into the hatch scene, no A on it
                    if in_scene > hatch.HATCH_WAIT_FRAMES:
                        return res("interrupted", "egg_hatching", s)
                    self.client.advance(CHUNK)
                    continue
                if s.prompt_open:
                    return res("interrupted", "choice_prompt", s)
                call_unread = call_unread or getattr(s, "call_unread", False)
                in_call = in_call or s.screen == "match_call"
                if in_call and not s.call_waits and (s.screen == "match_call" or not s.text):
                    call_waits += 1             # printing, sliding, hanging up: wait (bounded), press nothing
                    if call_waits > MAX_UNKNOWN_POLLS_AFTER_TEXT:
                        return res("interrupted", "step_budget", s)
                    self.client.advance(CHUNK)
                    continue
                call_waits = 0
                if presses >= max_presses or stalled >= STALL_PRESSES or \
                        (s.screen == "match_call" and presses >= MATCH_CALL_PRESSES):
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
                    out = goal_result("interrupted", goal, "naming_keyboard", steps + presses, s,
                                      "the naming keyboard is open: call nickname(name)")
                    if lines:                       # the pages read on the way: the hint is the tool's own
                        out["text"] = "\n".join(lines)
                    return out
                if s.screen == "bag_choose":
                    return goal_result("interrupted", goal, "choose_item", steps + presses, s,
                                       "\n".join(lines + [SCREEN_NOTES[s.screen]]))
                graced = False
                sc = hatch.scene(self.client, self.profile)
                if sc is not None and sc["on"]:            # the hatch scene plays by itself: wait, press nothing
                    if sc["prompt"]:
                        return goal_result("interrupted", goal, "hatch_nickname_prompt", steps + presses, s,
                                           "\n".join(lines + [" ".join(sc["text"].split()),
                                                               HATCH_PROMPT_HINT]))
                    in_scene += CHUNK
                    if in_scene > hatch.HATCH_WAIT_FRAMES:
                        return goal_result("interrupted", goal, "egg_hatching", steps + presses, s,
                                           "\n".join(lines + [f"the hatch scene did not reach its nickname question in "
                                                              f"{hatch.HATCH_WAIT_FRAMES} frames (nothing was pressed in "
                                                              "it): call `look`"]))
                    self.client.advance(CHUNK)
                    continue
                if sc is None and hatch.looks_like_hatch(lines[-1] if lines else "", start.party, s.party):
                    return goal_result("interrupted", goal, "egg_hatching", steps + presses, s,
                                       "\n".join(lines + ["this looks like an Egg hatching (an Egg at 0 egg cycles, or one "
                                                          "that just hatched): " + hatch.HAND_STEPS]))
                unknown += 1
                # a press of ours can start a battle with no text first (a static Pokémon that only cries)
                if unknown > (MAX_UNKNOWN_POLLS_AFTER_TEXT if lines or steps or presses else MAX_UNKNOWN_POLLS):
                    return goal_result("interrupted", goal, "script_lock", steps + presses, s, "\n".join(
                        lines + [SCREEN_HINTS.get(s.screen, UNKNOWN_SCREEN_HINT)]))
                self.client.advance(CHUNK)

    def _read_call(self, s: GameState) -> tuple[GameState, str | None]:
        """Page the phone call open in `s` (screen match_call: its window's whole ROM template, and a printer the profile
        reads) to its end, its text kept in `calls`. (state after it, why the goal must not go on: a script that ran on
        after the call moved the player)."""
        lines: list[str] = []
        self._advance_loop({"type": "phone_call"}, 0, lines, MATCH_CALL_PRESSES, call_only=True)
        t = self._state()
        self.calls.append({"map": f"{s.map_group}.{s.map_num}", "at": [s.x, s.y], "text": "\n".join(lines),
                           **({"open": True} if t.screen == "match_call" else {})})
        if t.mode != "overworld" or (t.map_group, t.map_num, t.x, t.y) == (s.map_group, s.map_num, s.x, s.y):
            return t, None
        return t, (f"a phone call rang at {(s.x, s.y)} of map {s.map_group}.{s.map_num}, and after it a script moved you to "
                   f"{(t.x, t.y)} of map {t.map_group}.{t.map_num}: look (get_state), then call again to go on")

    def hatch_answer(self, answer: str, s: GameState) -> dict:
        """YES (A) or NO (B) at the hatch scene's "nickname the newly hatched X?" question, only once it is identified
        (the scene's callback2, the nickname text and an open two-option sMenu). YES with the cursor on NO moves it Up
        first and reads it back. Nothing is pressed on any other screen."""
        goal = {"type": "answer_prompt", "answer": answer}
        if answer not in ("yes", "no"):
            return goal_result("failed", goal, "bad_action", 0, s, "answer must be 'yes' or 'no'; nothing was pressed")
        sc = hatch.scene(self.client, self.profile)
        if sc is None:
            return goal_result("failed", goal, "not_discovered", 0, s,
                               "no battle prompt is open and the screen is not the field; if this is an Egg's hatch "
                               "scene, " + hatch.HAND_STEPS + "; nothing was pressed")
        if not sc["prompt"]:
            return goal_result("failed", goal, "no_prompt", 0, s,
                               ("the hatch scene is still playing: call advance_dialog (it waits for the question)"
                                if sc["on"] else UNKNOWN_SCREEN_HINT) + "; nothing was pressed")
        steps = 0
        if answer == "yes" and sc["cursor"] != 0:
            self._tap("Up", CURSOR_HOLD, CURSOR_RELEASE)
            steps += 1
            sc = hatch.scene(self.client, self.profile)
            if not sc["prompt"] or sc["cursor"] != 0:
                return goal_result("failed", goal, "cursor_mismatch", steps, self._state(),
                                   "the YES/NO cursor did not reach YES after Up; nothing answered")
        self._tap("A" if answer == "yes" else "B", A_HOLD, A_RELEASE)        # B answers NO wherever the cursor is
        steps += 1
        for _ in range(MAX_UNKNOWN_POLLS_AFTER_TEXT):
            self.client.advance(CHUNK)
            if answer == "yes" and "naming_screen" in self.profile.mode_signatures and self.naming.on_keyboard():
                return goal_result("interrupted", goal, "naming_keyboard", steps, self._state(),
                                   "the naming keyboard is open: call nickname(name)")
            st = self._state()
            if st.mode == "overworld":
                return goal_result("done", goal, "answered", steps, st,
                                   "the hatchling was not nicknamed: the run's rules require one (noted)"
                                   if answer == "no" else None)
        return goal_result("interrupted", goal, "script_lock", steps, self._state(),
                           f"answered {answer}; the next screen is not one this tool knows: call `look`")

    def advance_dialog(self, max_presses: int = MAX_PRESSES) -> dict:
        goal = {"type": "advance_dialog", "max_presses": max_presses}
        return self._advance_loop(goal, 0, [], max_presses)

    def interact(self, direction: str | None = None, *, button: str = "A") -> dict:
        goal = {"type": "interact", "direction": direction}
        s = self._state()
        if s.mode == "battle":
            return goal_result("interrupted", goal, "battle", 0, s)
        if s.mode == "dialogue":
            return self._advance_loop(goal, 0, [], MAX_PRESSES)
        if s.mode != "overworld":         # the walk tools' hint: what the screen is (the title screen too), nothing pressed
            status, reason, s, hint = self._not_walkable(s)
            return goal_result(status, goal, reason, 0, s, hint)
        steps = 0
        if direction is not None and direction not in DELTA:
            return goal_result("failed", goal, "bad_direction", 0, s)
        if direction is not None and s.facing is None:
            s = self._state()                        # facing unread: once more, then never a blind tap
            if s.mode != "overworld" or s.facing is None:
                return goal_result("failed", goal, "facing_unknown", 0, s,
                                   "the player's facing could not be read; a direction tap facing that way already "
                                   "would step; nothing was pressed")
        if direction is not None and s.facing != direction:
            # a direction press toward a door, or along an arrow warp, warps whatever the facing: never pressed here
            door = self._warp_ahead(s, direction)
            if door:
                return goal_result("failed", goal, door[0], 0, s, door[1])
            # a tap only turns when facing another way; facing it already, it would step
            self._tap(direction.capitalize(), TURN_HOLD, TURN_RELEASE)
            steps += 1
            if moved := self._moved(goal, s, steps, "the turn tap"):
                return moved
        self._tap(button, A_HOLD, A_RELEASE)
        steps += 1
        t = self._wait_dialogue()
        if t.mode == "battle":
            return goal_result("interrupted", goal, "battle", steps, t)
        if t.mode != "dialogue":
            return self._moved(goal, s, steps, button) or goal_result("done", goal, "no_dialogue", steps, t)
        r = self._advance_loop(goal, steps, [], MAX_PRESSES)
        t = self._state()
        if (t.map_group, t.map_num) == (s.map_group, s.map_num) and (t.x, t.y) != (s.x, s.y):
            r["moved"] = {"from": [s.x, s.y], "to": [t.x, t.y],     # e.g. a following Pokémon that takes his tile to use a move
                          "why": "the game's own script moved you: interact pressed no direction after it began"}
        return r

    def _warp_ahead(self, s: GameState, direction: str) -> tuple[str, str] | None:
        """(reason, hint) when a `direction` press would take a warp: a door or warp tile ahead, or an arrow warp
        underfoot pointing that way; or when the tiles cannot be read. None when the press can only turn."""
        dx, dy = DELTA[direction]
        x, y = s.x + dx, s.y + dy
        try:
            world = self.world_cache.get(self.client, self.profile, self.rom, s)
            warp = (x, y) in {(w.x, w.y) for w in warps(world)} \
                or (world.in_bounds(x, y) and B.is_door(world.behavior(x, y)))
            arrow = world.in_bounds(s.x, s.y) and B.arrow_warp_dir(world.behavior(s.x, s.y)) == \
                {"up": "north", "down": "south", "left": "west", "right": "east"}[direction]
        except Exception as e:  # noqa: BLE001 - unread tiles: a turn tap could warp, so none is pressed
            return "tiles_unread", (f"the tiles around the player could not be read ({type(e).__name__}); a {direction} "
                                    "tap could take a door or warp; nothing was pressed")
        if warp or arrow:
            where = f"the door or warp at ({x}, {y})" if warp else f"the arrow warp under the player at ({s.x}, {s.y})"
            return "door_ahead", (f"pressing {direction} would go through {where}; nothing was pressed. To go through, "
                                  "walk_to it; to press A on something else, face it from another tile")
        return None

    def _moved(self, goal: dict, s: GameState, steps: int, what: str) -> dict | None:
        """interrupted/moved when the position or the map changed since `s` (waiting out a warp the step started,
        pressing nothing), with `map_changed`; None when the player is where it was."""
        t = self._state()
        if (t.x, t.y, t.map_group, t.map_num) == (s.x, s.y, s.map_group, s.map_num):
            return None
        waited = 0
        while (t.map_group, t.map_num) == (s.map_group, s.map_num) and waited < SETTLE_FRAMES:
            self.client.advance(CHUNK)
            waited += CHUNK
            t = self._state()
        changed = (t.map_group, t.map_num) != (s.map_group, s.map_num)
        where = f"map {t.map_group}.{t.map_num} at ({t.x}, {t.y})" if changed else f"({t.x}, {t.y})"
        out = goal_result("interrupted", goal, "moved", steps, t,
                          f"{what} moved the player from ({s.x}, {s.y}) on map {s.map_group}.{s.map_num} to {where}"
                          f"{' (the map changed)' if changed else ''}; nothing was pressed after it")
        out["map_changed"] = changed
        return out

    def choose(self, option: int | str) -> dict:
        goal = {"type": "choose", "option": option}
        s = self._state()
        if s.mode != "dialogue" or not s.prompt_open:
            return goal_result("failed", goal, "no_prompt", 0, s,
                               SCREEN_HINTS.get(s.screen, UNKNOWN_SCREEN_HINT) if s.mode == "unknown" else None)
        if isinstance(option, str):
            names = [n or "" for n in s.options or []]
            hits = [i for i, n in enumerate(names) if n.strip().casefold() == option.strip().casefold() and n]
            if len(hits) != 1 and (names or not option.strip().isdecimal()):     # names unread: a digit string is an index
                why = (f"{len(hits)} options read {option!r}" if hits else f"no option reads {option!r}") + \
                    f"; the options, from 0: {names}" if names else "this prompt's option names cannot be read: pass the index, 0 = top"
                return goal_result("failed", goal, "bad_option", 0, s, why + "; nothing was pressed")
            option = hits[0] if hits else int(option)
        if option < 0 or s.choices and option >= s.choices:
            return goal_result("failed", goal, "bad_option", 0, s, "the index counts from 0 (the top)" + (
                f" to {s.choices - 1}" if s.choices else "") + (f"; the options: {s.options}" if s.options else "") + "; nothing was pressed")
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
