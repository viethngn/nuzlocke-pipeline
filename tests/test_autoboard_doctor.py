import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from pipeline import dev, paths
from pipeline.autoboard import agent, driver, report
from pipeline.autoboard.agent import ask_agent
from pipeline.autoboard.driver import Ctx
from pipeline.autoboard.state import State
from pipeline.launch import launch
from pipeline.rom import doctor
from pipeline.rom.discover.progress import Progress
from pipeline.rom.profile import Profile, save_profile

ROM_ID = "x-1"
WHEN = "after putting an item of that pocket in the bag (a TM, a berry, a key item)"
STEP = {"command": f"nuz discover {ROM_ID} --only bag", "when": WHEN}


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch, real_active_run):
    monkeypatch.setattr(paths, "ROMS", tmp_path / "roms")
    monkeypatch.setattr(agent, "ROMS", tmp_path / "roms")
    monkeypatch.setattr(agent, "CONFIG", tmp_path / "agent.json")
    monkeypatch.setattr(launch, "SESSION", tmp_path / "session.json")
    monkeypatch.delenv("NUZ_AGENT", raising=False)
    (tmp_path / "roms" / ROM_ID).mkdir(parents=True)


def fake_agent(tmp_path, answer="5"):
    script = tmp_path / "fake_agent.py"
    script.write_text(f"import sys\nprint(sys.stdin.read())\nprint('ANSWER: {answer}')\n")
    return f"{sys.executable} {script}"


def tool(name, ready, rows=()):
    return {"tool": name, "status": "ready" if ready else "missing", "missing": [r["need"] for r in rows],
            "missing_optional": [],
            "requires": [{**r, "present": False} for r in rows]}


def rep(tools, steps=(), unverified=()):
    return {"rom_id": ROM_ID, "tools": tools, "steps_to_run": list(steps), "unverified": list(unverified)}


def fake_diagnose(monkeypatch, reports):
    """diagnose answers reports[0], reports[1], ... then the last one again."""
    calls = []

    def diagnose(rom_id):
        calls.append(rom_id)
        return reports[min(len(calls), len(reports)) - 1]
    monkeypatch.setattr(doctor, "diagnose", diagnose)
    return calls


def fake_discover(monkeypatch, fail=None, pending=None):
    """Writes discovery.json as discover's Progress does: each step done, or pending with ``pending`` as the reason."""
    got = []

    def discover(rom_id, ask, only):
        prog = Progress(paths.rom_dir(rom_id) / "discovery.json", rom_id)
        got.append((only, ask("Put the item in, then press Enter")))
        if fail:
            raise RuntimeError(fail)
        for step in only:
            if pending:
                prog.pending(step, pending)
            else:
                prog.done(step, SimpleNamespace(symbols={}), SimpleNamespace(symbols={}))
    monkeypatch.setattr(driver, "discover", discover)
    return got


def ctx(setting=None):
    st = State(ROM_ID)
    st.agent = setting
    return Ctx(Path("rom.gba"), ROM_ID, st)


def test_loop_runs_named_steps_until_ready(tmp_path, monkeypatch):
    extract_row = {"need": "extracted:trainers", "fix": {"command": f"nuz extract {ROM_ID} --only trainers",
                                                         "when": "anytime (reads the ROM)"}}
    bag_row = {"need": "layout:Bag", "fix": STEP}
    cheat = tool("dev_give_item", False, [{"need": "symbol:gFoo"}])     # a test cheat: never waited on
    not_ready = rep([tool("bag", False, [bag_row, extract_row]), cheat], [STEP])
    fake_diagnose(monkeypatch, [not_ready, not_ready, rep([tool("bag", True), cheat])])
    got = fake_discover(monkeypatch)
    extracts = []
    monkeypatch.setattr(driver, "run_extract", lambda rom_id, only: extracts.append((rom_id, only)) or 0)
    c = ctx(fake_agent(tmp_path))
    assert driver.phase_doctor(c) is True
    assert got == [({"bag"}, "5"), ({"bag"}, "5")]
    assert c.state.attempts == {"doctor:bag": 2}
    assert extracts == [(ROM_ID, ["trainers"])]                       # once, though two reports name it
    assert "doctor: discover --only bag: done (attempt 1)" in c.state.notes
    sent = next((tmp_path / "roms" / ROM_ID / "onboarding" / "calls").glob("*-discover.txt")).read_text()
    assert WHEN in sent and "`bag`" in sent


def test_step_failing_twice_is_reported_and_loop_ends(tmp_path, monkeypatch):
    fake_diagnose(monkeypatch, [rep([tool("bag", False, [{"need": "layout:Bag", "fix": STEP}])], [STEP])])
    got = fake_discover(monkeypatch, fail="no pocket changed")
    c = ctx(fake_agent(tmp_path))
    assert driver.phase_doctor(c) is False
    assert len(got) == 2 and c.state.attempts == {"doctor:bag": 2}
    assert driver.phase_doctor(c) is False and len(got) == 2         # a resume keeps the count: no third try
    text = report.write_report(c).read_text()
    assert "no pocket changed" in text and "bag" in text and "layout:Bag" in text
    assert "0/1 tools ready" in text


def test_step_that_found_nothing_is_noted_with_its_reason(tmp_path, monkeypatch):
    fake_diagnose(monkeypatch, [rep([tool("bag", False, [{"need": "layout:Bag", "fix": STEP}])], [STEP])])
    got = fake_discover(monkeypatch, pending="no pocket changed; nothing written")
    c = ctx(fake_agent(tmp_path))
    assert driver.phase_doctor(c) is False
    assert len(got) == 2 and c.state.attempts == {"doctor:bag": 2}
    notes = [n for n in c.state.notes if "discover --only bag" in n]
    assert notes == [f"doctor: discover --only bag: attempt {n} found nothing: no pocket changed; nothing written"
                     for n in (1, 2)]


def test_a_step_that_asks_nothing_gets_the_state_set_up_then_runs_again(tmp_path, monkeypatch):
    mart = {"command": f"nuz discover {ROM_ID} --only mart", "when": "in front of a Mart clerk, facing them"}
    fake_diagnose(monkeypatch, [rep([tool("buy", False, [{"need": "mode:mart_list", "fix": mart}])], [mart]),
                                rep([tool("buy", True)])])
    runs = []

    def discover(rom_id, ask, only):        # pends (wrong place, asks nothing) until the agent has set the state up
        prog = Progress(paths.rom_dir(rom_id) / "discovery.json", rom_id)
        runs.append(only)
        if len(runs) == 1:
            prog.pending("mart", "the faced tile is not a mart; pressed nothing")
        else:
            prog.done("mart", SimpleNamespace(symbols={}), SimpleNamespace(symbols={}))
    monkeypatch.setattr(driver, "discover", discover)
    c = ctx(fake_agent(tmp_path, "ready"))
    assert driver.phase_doctor(c) is True
    assert runs == [{"mart"}, {"mart"}] and c.state.attempts == {"doctor:mart": 1}
    assert "doctor: discover --only mart: done (attempt 1)" in c.state.notes
    sent = next((tmp_path / "roms" / ROM_ID / "onboarding" / "calls").glob("*-discover.txt")).read_text()
    assert "Mart clerk" in sent and "asks no question" in sent


def test_a_step_that_asked_is_not_run_again_in_the_attempt(tmp_path, monkeypatch):
    fake_diagnose(monkeypatch, [rep([tool("bag", False, [{"need": "layout:Bag", "fix": STEP}])], [STEP])])
    got = fake_discover(monkeypatch, pending="no pocket changed")
    assert driver.phase_doctor(ctx(fake_agent(tmp_path))) is False
    assert len(got) == 2                     # one run per attempt: the agent already set the state for its question


@pytest.mark.parametrize("prereq", ["party", "saveblock2"])
@pytest.mark.parametrize("how", [{"pending": "nothing there"}, {"fail": "the bridge went away"}])
def test_a_failed_prerequisite_stops_the_pass(tmp_path, monkeypatch, prereq, how):
    steps = [{"command": f"nuz discover {ROM_ID} --only {s}", "when": "in the overworld"} for s in (prereq, "flags")]
    fake_diagnose(monkeypatch, [rep([tool("bag", False)], steps)])
    got = fake_discover(monkeypatch, **how)
    c = ctx(fake_agent(tmp_path))
    assert driver.phase_doctor(c) is False
    assert [only for only, _ in got] == [{prereq}] * 2 and c.state.attempts == {f"doctor:{prereq}": 2}
    assert c.state.notes[-1].startswith(f"doctor: stopped, `{prereq}` has no attempts left")


def test_steps_after_the_prerequisites_run_once_those_are_done(tmp_path, monkeypatch):
    names = ["party", "saveblock2", "flags"]
    steps = [{"command": f"nuz discover {ROM_ID} --only {s}", "when": "in the overworld"} for s in names]
    fake_diagnose(monkeypatch, [rep([tool("bag", False)], steps), rep([tool("bag", True)])])
    got = fake_discover(monkeypatch)
    assert driver.phase_doctor(ctx(fake_agent(tmp_path))) is True
    assert [only for only, _ in got] == [{n} for n in names]


def test_unverified_items_never_block(tmp_path, monkeypatch):
    State(ROM_ID, done=["static", "launch", "intro", "discover", "story_order"]).save()
    monkeypatch.setattr(driver, "identify", lambda p: None)
    monkeypatch.setattr(driver, "rom_id_for", lambda info: ROM_ID)
    monkeypatch.setattr(driver, "phase_launch", lambda ctx: True)
    fake_diagnose(monkeypatch, [rep([tool("bag", True)], unverified=[
        {"what": "layout:Storage", "why": "slot size not confirmed by a boxed Pokémon's checksum", "fix": None}])])
    monkeypatch.setattr(driver, "discover", lambda *a, **k: pytest.fail("discover ran with every tool ready"))
    assert driver.run(Path("rom.gba")) == 0
    text = (paths.ROMS / ROM_ID / "onboarding_report.md").read_text()
    assert "layout:Storage" in text and "slot size not confirmed" in text
    assert State.load(ROM_ID).done[-2:] == ["doctor", "report"]


def test_report_lists_cheats_and_agent_calls(tmp_path, monkeypatch):
    run = paths.ROMS / ROM_ID / "runs" / "autoboard-1"
    run.mkdir(parents=True)
    dev.log_cheat(SimpleNamespace(dir=run), "give_item", {"item": "POKE BALL", "count": 5})
    reply = ask_agent(ROM_ID, "How many balls?", kind="discover", setting=fake_agent(tmp_path, "7"))
    save_profile(Profile(ROM_ID, "0" * 40, "E", "vanilla", area_order={
        "order": ["littleroot-town", "route-101"], "confirmed": True, "by": "agent", "evidence": str(reply.transcript)}))
    fake_diagnose(monkeypatch, [rep([tool("bag", True)])])
    c = ctx("claude")
    text = report.write_report(c).read_text()
    assert "give_item" in text and "POKE BALL" in text
    assert "discover" in text and "7" in text and str(reply.transcript) in text
    assert "littleroot-town, route-101" in text and "confirmed" in text
    assert "claude" in text and "sonnet" in text
    assert "1/1 tools ready" in text


def test_report_written_when_a_phase_raises(monkeypatch):
    monkeypatch.setattr(driver, "identify", lambda p: None)
    monkeypatch.setattr(driver, "rom_id_for", lambda info: ROM_ID)

    def boom(ctx):
        raise RuntimeError("static broke")
    monkeypatch.setattr(driver, "phase_static", boom)
    monkeypatch.setattr(report, "write_report", lambda ctx, stopped=None: (_ for _ in ()).throw(OSError("disk")))
    assert driver.run(Path("rom.gba")) == 1                         # a failing report never masks the stop
    notes = "\n".join(State.load(ROM_ID).notes)
    assert "static broke" in notes and "disk" in notes


def test_tool_missing_only_what_no_step_fills_is_not_waited_on(tmp_path, monkeypatch):
    fish = tool("fish", False, [{"need": "symbol:gTextPrinters"}])
    fake_diagnose(monkeypatch, [rep([tool("bag", True), fish])])
    monkeypatch.setattr(driver, "discover", lambda *a, **k: pytest.fail("discover ran"))
    c = ctx(fake_agent(tmp_path))
    assert driver.phase_doctor(c) is True
    text = report.write_report(c).read_text()
    assert "Needs a person" in text and "fish: needs a person: no discover step fills symbol:gTextPrinters" in text


def test_engine_still_blocks(tmp_path, monkeypatch):
    fake_diagnose(monkeypatch, [rep([tool("battle_turn", False, [{"need": "mechanics:engine"}])])])
    assert driver.phase_doctor(ctx(fake_agent(tmp_path))) is False


def test_system_exit_in_a_phase_is_a_stop_with_a_report(monkeypatch):
    monkeypatch.setattr(driver, "identify", lambda p: None)
    monkeypatch.setattr(driver, "rom_id_for", lambda info: ROM_ID)

    def boom(ctx):
        raise SystemExit("expected exactly one .gba")
    monkeypatch.setattr(driver, "phase_static", boom)
    assert driver.run(Path("rom.gba")) == 1
    assert "expected exactly one .gba" in (paths.ROMS / ROM_ID / "onboarding_report.md").read_text()


def test_quiet_turns_system_exit_into_its_code():
    def fn():
        print("half")
        raise SystemExit(3)
    code, out = driver._quiet(fn)
    assert code == 3 and "half" in out


def test_refuses_a_rom_dir_with_profile_data_and_no_onboarding_state(monkeypatch):
    monkeypatch.setattr(driver, "identify", lambda p: None)
    monkeypatch.setattr(driver, "rom_id_for", lambda info: ROM_ID)
    save_profile(Profile(ROM_ID, "0" * 40, "E", "vanilla", rom_tables={"species": {"addr": "0x08000000"}}))
    monkeypatch.setattr(driver, "phase_static", lambda ctx: pytest.fail("a phase ran"))
    assert driver.run(Path("rom.gba")) == 2
    assert not State.path(ROM_ID).exists()


def test_rom_dir_with_onboarding_state_resumes(monkeypatch):
    monkeypatch.setattr(driver, "identify", lambda p: None)
    monkeypatch.setattr(driver, "rom_id_for", lambda info: ROM_ID)
    save_profile(Profile(ROM_ID, "0" * 40, "E", "vanilla", rom_tables={"species": {"addr": "0x08000000"}}))
    State(ROM_ID).save()
    monkeypatch.setattr(driver, "phase_static", lambda ctx: True)
    assert driver.run(Path("rom.gba"), until="static") == 0


def test_report_paths_are_relative_to_the_repo(monkeypatch):
    fake_diagnose(monkeypatch, [rep([tool("bag", True)])])
    c = ctx("claude")
    c.state.notes.append(f"intro: ready (transcript {paths.REPO / 'roms' / ROM_ID / 'onboarding' / 'calls' / '1-intro.txt'})")
    text = report.write_report(c).read_text()
    assert str(paths.REPO) not in text and f"transcript roms/{ROM_ID}/onboarding/calls/1-intro.txt" in text
