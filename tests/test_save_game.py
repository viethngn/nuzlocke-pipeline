"""save_game against the simulated field-menu game of tests/test_menus.py, the save after a Center heal, and the
launcher's per-run battery save (each run's own .sav in its ignored saves/ folder)."""
import json
import subprocess

from pipeline.launch import launch
from pipeline.paths import REPO
from tests import test_menus as tm

CONFIRM = "Would you like to save the game?"
OVERWRITE = "There is already a saved file. Is it okay to overwrite it?"
WARNING = ("WARNING! There is a different game file that is already saved. If you save now, the other file's adventure, "
           "including items and POKéMON, will be entirely lost. Are you sure you want to save now and overwrite the "
           "other save file?")
SAVING = "SAVING… DON'T TURN OFF THE POWER."
SAVED = "MAY saved the game."


class SaveGame(tm.Game):
    """START -> SAVE runs expansion 1.9.3's save dialog (start_menu.c): the confirm YES/NO, then the overwrite question
    (`exists`) or the WARNING pages with NO preselected (`different`), SAVING, '<player> saved the game', back to
    the field after a timer. `battery` is the file the emulator writes when the game saves."""

    def __init__(self, battery, exists=True, different=False, confirm=CONFIRM, result=SAVED, **kw):
        self.battery, self.exists, self.different, self.confirm_text, self.result = battery, exists, different, confirm, result
        self.step, self.ticks = None, 0
        super().__init__(**kw)

    def on_start(self, k):
        t = [tm.START_TEXTS[i] for i in (0, 1, 2, 7, 4, 5, 6)]
        if k == "A" and t[self.cur] == "SAVE":
            self.screen, self.step, self.msg, self.yn = "save", "confirm", self.confirm_text, 0
            return
        super().on_start(k)

    def yes_no_up(self):
        return self.step in ("confirm", "overwrite", "warn_q")

    def on_save(self, k):
        if self.step == "warn_page":
            if k == "A":
                self.step, self.yn = "warn_q", 1
            return
        if self.step == "error" and k == "A":
            self.screen, self.step = "over", None
            return
        if not self.yes_no_up():
            return
        if k in ("Up", "Down"):
            self.yn = 0 if k == "Up" else 1
        elif k == "B" or (k == "A" and self.yn == 1):
            self.screen, self.cur, self.step = "start", 5, None
        elif k == "A":
            if self.step == "confirm" and self.different:
                self.step, self.msg = "warn_page", WARNING
            elif self.step == "confirm" and self.exists:
                self.step, self.msg = "overwrite", OVERWRITE
            else:
                self.step, self.msg = "saving", SAVING

    def advance(self, n):
        if self.screen == "save" and self.step == "saving":
            if self.result == SAVED:
                self.battery.write_bytes(b"save")
            self.step, self.msg = ("saved" if self.result == SAVED else "error"), self.result
        elif self.screen == "save" and self.step == "saved":
            self.ticks += 1
            if self.ticks >= 2:
                self.screen, self.step = "over", None
        self.sync()
        return 0

    def sync(self):
        super().sync()
        if getattr(self, "step", None) is None or self.screen != "save":
            return
        struct = tm.struct
        struct.pack_into("<II", self.iw, tm.GMAIN - tm.IW, 0, tm.CB_OVER)
        self.iw[tm.LOCK - tm.IW] = 1
        for i in range(32):
            self.ew[tm.GWIN - tm.EW + 12 * i] = 0xFF
        if self.yes_no_up():                    # the YES/NO: an open window 4 tiles high, two entries
            self.ew[tm.GWIN - tm.EW + 12 * 3] = 0
            self.ew[tm.GWIN - tm.EW + 12 * 3 + 4] = 4
            self.ew[tm.SMENU - tm.EW + 2:tm.SMENU - tm.EW + 6] = bytes((self.yn, 0, 1, 3))


def make(tmp_path, monkeypatch, **kw):
    battery = tmp_path / "runs" / "r1" / "saves" / "Game.sav"
    battery.parent.mkdir(parents=True)
    sess = tmp_path / "session.json"
    sess.write_text(json.dumps({"rom_id": "t", "run_id": "r1", "battery_save": str(battery)}))
    monkeypatch.setattr(launch, "SESSION", sess)
    g = SaveGame(battery, **kw)
    g.msg = "Welcome to our POKéMON CENTER!"          # a stale text from before the menu
    g.sync()
    return g, tm.make_exec(g)


def after_save(g):
    return [k for k, s in g.log if s == "save"]


def test_save_answers_confirm_and_overwrite_and_needs_the_saved_text(tmp_path, monkeypatch):
    g, ex = make(tmp_path, monkeypatch)
    r = ex.save_game()
    assert (r["status"], r["reason"], r["saved"]) == ("done", "saved", True)
    assert after_save(g) == ["A", "A"] and g.screen == "over" and g.battery.exists()
    assert any("saved the game" in t for t in r["texts"])


def test_save_without_a_save_file_answers_the_confirm_only(tmp_path, monkeypatch):
    g, ex = make(tmp_path, monkeypatch, exists=False)
    r = ex.save_game()
    assert (r["status"], r["saved"]) == ("done", True) and after_save(g) == ["A"]


def test_save_pages_the_warning_and_moves_the_cursor_from_no_to_yes(tmp_path, monkeypatch):
    g, ex = make(tmp_path, monkeypatch, different=True)
    r = ex.save_game()
    assert (r["status"], r["saved"]) == ("done", True)
    assert after_save(g) == ["A", "A", "Up", "A"]       # YES, page the warning, NO -> YES (read back), YES


def test_unknown_text_stops_without_a_press(tmp_path, monkeypatch):
    g, ex = make(tmp_path, monkeypatch, confirm="Do you want to delete your save?")
    r = ex.save_game()
    assert (r["status"], r["reason"], r["saved"]) == ("interrupted", "unknown_text", False)
    assert after_save(g) == [] and "delete your save" in r["hint"]
    assert not g.battery.exists()


def test_save_error_is_a_failure(tmp_path, monkeypatch):
    g, ex = make(tmp_path, monkeypatch, result="Save error. Please exchange the backup memory.")
    r = ex.save_game()
    assert (r["status"], r["reason"], r["saved"]) == ("failed", "save_error", False)


def test_saved_text_without_the_run_file_written_is_not_saved(tmp_path, monkeypatch):
    g, ex = make(tmp_path, monkeypatch)
    g.battery = tmp_path / "elsewhere.sav"            # the emulator wrote another file (savegamePath ignored)
    r = ex.save_game()
    assert (r["status"], r["reason"], r["saved"]) == ("failed", "battery_not_written", False)


def test_no_run_battery_refuses_before_any_press(tmp_path, monkeypatch):
    g, ex = make(tmp_path, monkeypatch)
    launch.SESSION.write_text(json.dumps({"rom_id": "t", "run_id": None}))
    r = ex.save_game()
    assert (r["status"], r["reason"], r["saved"]) == ("failed", "no_run_battery", False) and g.log == []


# -- heal_at_center saves after a heal --------------------------------------------------------
def test_heal_reports_saved_and_a_failed_save_does_not_fail_the_heal():
    from tests.test_field import center_sim
    sim = center_sim()
    r = sim.heal_at_center()
    assert (r["status"], r["reason"], r["saved"]) == ("done", "healed", True) and sim.saves == 1
    sim = center_sim()
    sim.save_result = {"status": "failed", "reason": "save_error", "saved": False, "hint": "Save error."}
    r = sim.heal_at_center()
    assert (r["status"], r["reason"], r["saved"]) == ("done", "healed", False)
    assert r["save"] == {"status": "failed", "reason": "save_error", "hint": "Save error."}
    sim = center_sim()
    sim.save_result = RuntimeError("bridge gone")
    r = sim.heal_at_center()
    assert (r["status"], r["saved"]) == ("done", False) and "bridge gone" in r["save"]["hint"]
    sim = center_sim()
    sim.after_choose = lambda: None                   # not healed: no save
    assert "saved" not in sim.heal_at_center() and sim.saves == 0


# -- the launcher: each run has its own battery save ----------------------------------------
def _start(tmp_path, monkeypatch, run_id):
    romdir = tmp_path / "rom"
    romdir.mkdir(exist_ok=True)
    rom = romdir / "Game.gba"
    rom.write_bytes(b"rom")
    calls = []
    monkeypatch.setattr(launch, "port_in_use", lambda p: False)
    monkeypatch.setattr(launch, "find_rom", lambda rid: rom)
    monkeypatch.setattr(launch, "ensure_calc_deps", lambda: None)
    monkeypatch.setattr(launch, "supports_script_flag", lambda b: True)
    monkeypatch.setattr(launch, "rom_dir", lambda rid: tmp_path)
    monkeypatch.setattr(launch, "wait_for_bridge", lambda t: {"title": "T", "code": "C", "frame": 0})
    monkeypatch.setattr(launch, "SESSION", tmp_path / "nuz" / "session.json")
    monkeypatch.setattr(launch, "LOG", tmp_path / "mgba.log")
    monkeypatch.setattr(launch.subprocess, "Popen", lambda cmd, **k: calls.append(cmd) or type("P", (), {"pid": 1})())
    if run_id:                                        # start refuses a run with no run.json
        (tmp_path / "runs" / run_id).mkdir(parents=True, exist_ok=True)
        (tmp_path / "runs" / run_id / "run.json").touch()
    launch.start("t", run_id, False)
    return rom, calls[-1], json.loads(launch.SESSION.read_text())


def test_start_points_mgba_at_the_runs_own_battery_and_seeds_it_once(tmp_path, monkeypatch):
    (tmp_path / "rom").mkdir()
    (tmp_path / "rom" / "Game.sav").write_bytes(b"shared")
    rom, cmd, sess = _start(tmp_path, monkeypatch, "real-01")
    own = tmp_path / "runs" / "real-01" / "saves" / "Game.sav"
    assert cmd[1:3] == ["-C", f"savegamePath={own.parent}"] and sess["battery_save"] == str(own)
    assert own.read_bytes() == b"shared"                               # first start: a copy of what was there
    own.write_bytes(b"real run")
    _, cmd2, sess2 = _start(tmp_path, monkeypatch, "test-01")         # another run: its own file
    assert sess2["battery_save"] != sess["battery_save"] and own.read_bytes() == b"real run"
    _start(tmp_path, monkeypatch, "real-01")                           # a restart never overwrites the run's file
    assert own.read_bytes() == b"real run" and (tmp_path / "rom" / "Game.sav").read_bytes() == b"shared"


def test_start_without_a_run_names_no_battery(tmp_path, monkeypatch):
    _, cmd, sess = _start(tmp_path, monkeypatch, None)
    assert "-C" not in cmd and "battery_save" not in sess and launch.battery_save() is None


def test_battery_paths_are_ignored_by_git():
    paths = ["roms/x/runs/r1/saves/Pokemon Seaglass V3.0.sav", "roms/x/rom/Pokemon Seaglass V3.0.sav"]
    out = subprocess.run(["git", "check-ignore", *paths], cwd=REPO, capture_output=True, text=True)
    assert out.stdout.split("\n")[:2] == paths
