"""save_game: the game's own SAVE from the start menu, into the run's own battery file (item 82).

The flow is expansion 1.9.3 src/start_menu.c's save dialog: SaveConfirmSaveCallback shows gText_ConfirmSave with a
YES/NO (default YES, SaveYesNoCallback); YES on a game that has a save goes to SaveFileExistsCallback:
gText_AlreadySavedFile with YES/NO (default YES), or, after a new game on a cartridge with another save
(gDifferentSaveFile), the multi-page gText_DifferentSaveFile WARNING with NO preselected; then
gText_SavingDontTurnOff, TrySavingData, and gText_PlayerSavedGame (or gText_SaveError) and a timer back to the
field (SaveReturnSuccessCallback). Texts from data/text/save.inc, read lowercased from gStringVar4.

A is pressed only on a YES/NO whose question is one of those texts with the cursor read on YES, or to page the
WARNING. Any other text stops with nothing more pressed. done/saved needs the game's "saved the game" text and the
run's own battery file written after it. Saving is a safety copy: no tool loads the battery save (the game reads it
only at boot).
"""
from __future__ import annotations

from pipeline.exec.result import goal_result

CONFIRM = "would you like to save the game"
OVERWRITE = "is it okay to overwrite"
DIFFERENT = "there is a different game file"
QUESTIONS = (CONFIRM, OVERWRITE, DIFFERENT)
SAVING = "don't turn off the power"
SAVED = "saved the game"
ERROR = "save error"
SAVE_POLLS = 60
CLOSE_POLLS = 20


def _mtime(path):
    try:
        return path.stat().st_mtime_ns
    except OSError:
        return None


class SaveMixin:
    """Expects Executor's _state() and ItemsMixin's menus / _menu_run."""

    def save_game(self) -> dict:
        from pipeline.launch.launch import battery_save

        goal = {"type": "save_game"}
        s = self._state()
        battery = battery_save()
        if battery is None:
            return {**goal_result("failed", goal, "no_run_battery", 0, s,
                                  "the emulator was not started with this run's own battery save (./start.sh <rom> "
                                  "<run>): a save now would write the file every run of the ROM shares; nothing pressed"),
                    "saved": False}
        before, texts = _mtime(battery), []

        def body(d, res):
            def out(status, reason, hint=None, saved=False):
                return res(status, reason, self._state(), hint, saved=saved, texts=texts)

            stale = d.message()                                     # a text from before the menu: not the dialog's
            d.open_start()
            d.select_text("start", "SAVE", lambda: d.screen() != "start_menu", "choose SAVE")
            answered, same = [], 0
            for _ in range(SAVE_POLLS):
                msg = d.message()
                if not texts or texts[-1] != msg:
                    texts.append(msg)
                    same = 0
                else:
                    same += 1
                if SAVED in msg:
                    back = d.wait(lambda: d.screen() == "overworld", CLOSE_POLLS)
                    if _mtime(battery) in (None, before):
                        return out("failed", "battery_not_written", f"the game said {msg!r} but the run's battery file "
                                   f"{battery} did not change: the emulator writes its save elsewhere (check its "
                                   "savegamePath); this save is not a safety copy of the run")
                    if not back:
                        return out("interrupted", "not_closed", f"saved, but the screen did not return to the "
                                   "overworld; nothing more pressed", saved=True)
                    return out("done", "saved", saved=True)
                if ERROR in msg:
                    d.c.advance(90)                                 # SaveErrorTimer: A closes it after 60 frames
                    d.tap("A", 30)                                  # the recognised error text
                    d.wait(lambda: d.screen() == "overworld", CLOSE_POLLS)
                    return out("failed", "save_error", f"the game's save failed: {msg!r}")
                q = next((q for q in QUESTIONS if q in msg), None)
                if d.yes_no():
                    if q is None or q in answered:
                        return out("interrupted", "unknown_text", f"a YES/NO this tool does not know is open: {msg!r}; "
                                   "nothing pressed on it")
                    d.move_cursor(d._addr("sMenu") + 2, 0, "save YES/NO -> YES")
                    if d.sel_cursor() != 0:
                        return out("interrupted", "unknown_text", f"the YES/NO cursor is not on YES ({msg!r}); nothing pressed")
                    d.tap("A", 30)
                    answered.append(q)
                    continue
                sc = d.screen()
                if sc == "start_menu":
                    d.back_to_overworld()
                    return out("failed", "canceled", f"the save dialog closed back to the start menu ({msg!r})")
                if sc == "overworld":
                    return out("failed", "not_saved", f"back in the overworld without the game's saved text ({msg!r})")
                if q == DIFFERENT and q not in answered and same >= 2:
                    d.tap("A", 30)                                  # page the WARNING to its YES/NO
                    continue
                if q is None and SAVING not in msg and not (msg == stale and len(texts) == 1):
                    return out("interrupted", "unknown_text", f"the screen shows a text this tool does not know: {msg!r}; "
                               "nothing more pressed")
                d.c.advance(30)
            return out("interrupted", "save_timeout", f"the save dialog did not finish; last text {texts[-1]!r}; "
                       "nothing more pressed")

        return {"saved": False, **self._menu_run(goal, s, body, texts=texts)}
