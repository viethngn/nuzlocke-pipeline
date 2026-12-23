import json
import sys
from pathlib import Path

import pytest

from pipeline import paths
from pipeline.autoboard import agent, live
from pipeline.autoboard.driver import Ctx
from pipeline.autoboard.state import State
from pipeline.launch import launch
from pipeline.rom.discover.progress import Progress
from pipeline.rom.profile import Profile, load_reference, save_profile

ROM_ID = "x-1"
QUESTION = "How many POKé BALLs do you have? (type the number)"


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch, real_active_run):
    monkeypatch.setattr(paths, "ROMS", tmp_path / "roms")
    monkeypatch.setattr(agent, "ROMS", tmp_path / "roms")
    monkeypatch.setattr(agent, "CONFIG", tmp_path / "agent.json")
    monkeypatch.setattr(launch, "SESSION", tmp_path / "session.json")
    monkeypatch.delenv("NUZ_AGENT", raising=False)
    (tmp_path / "roms" / ROM_ID).mkdir(parents=True)


def fake_agent(tmp_path, body):
    """An agent command that echoes its prompt, counts its calls, then runs ``body``."""
    script = tmp_path / "fake_agent.py"
    script.write_text(
        "import sys, pathlib\n"
        f"c = pathlib.Path({str(tmp_path / 'count')!r})\n"
        "c.write_text(str(int(c.read_text()) + 1) if c.exists() else '1')\n"
        "print(sys.stdin.read())\n" + body
    )
    return f"{sys.executable} {script}"


def ctx(setting=None):
    st = State(ROM_ID)
    st.agent = setting
    return Ctx(Path("rom.gba"), ROM_ID, st)


def fake_discover(question):
    """Stands in for pipeline.rom.discover.discover: Progress names the asking step, then the step asks."""
    got = []

    def discover(rom_id, ask):
        p = Progress(paths.rom_dir(rom_id) / "discovery.json", rom_id)
        p.start("battle_bag")
        p.asking("battle_bag", question)
        try:
            got.append(ask(question))
        except BaseException as e:
            p.failed("battle_bag", e)
            raise
    return discover, got


def test_discover_question_reaches_the_agent_and_answer_returns(tmp_path, monkeypatch):
    c = ctx(fake_agent(tmp_path, "print('ANSWER: 5')\n"))
    discover, got = fake_discover(QUESTION)
    monkeypatch.setattr(live, "discover", discover)
    assert live.phase_discover(c) is True
    assert got == ["5"]
    sent = next((tmp_path / "roms" / ROM_ID / "onboarding" / "calls").glob("*-discover.txt")).read_text()
    assert QUESTION in sent and "battle_bag" in sent and "ANSWER:" in sent    # the brief and the step go too


def test_enter_answer_is_empty_string(tmp_path):
    ask = live.agent_ask(ctx(fake_agent(tmp_path, "print('ANSWER: enter')\n")), "position")
    assert ask("Walk one tile, then press Enter") == ""


def test_failed_agent_reply_counts_an_attempt_and_stops_after_two(tmp_path, monkeypatch):
    c = ctx(fake_agent(tmp_path, "print('no idea')\n"))
    discover, got = fake_discover(QUESTION)
    monkeypatch.setattr(live, "discover", discover)
    assert live.phase_discover(c) is False
    assert c.state.attempts == {"discover:battle_bag": 2}
    assert (tmp_path / "count").read_text() == "4"      # two attempts, each with the agent's one retry
    assert got == [] and any("battle_bag" in n and "no ANSWER line" in n for n in c.state.notes)


def test_flag_signature_from_profile_bases():
    save_profile(Profile(rom_id=ROM_ID, sha1="0" * 40, base="E", layout="vanilla",
                         mechanics=load_reference("BPEE_vanilla").mechanics))
    sig = live.flag_signature(ROM_ID)
    assert 0x860 in sig["set"]
    assert set(range(0x867, 0x86F)) <= set(sig["clear"])
    assert sig["badge_flags"] == list(range(0x867, 0x86F))
    assert json.loads((paths.rom_dir(ROM_ID) / "flag_signature.json").read_text()) == sig


def test_flag_signature_from_the_engine_data_unless_the_profile_has_ids():
    engine = "pokeemerald-expansion 1.15.2"
    (paths.rom_dir(ROM_ID) / "engine_patch.json").write_text(json.dumps(
        {"engine": engine, "mechanics": {"system_flags": 0x900, "badge01_flag": 0x880, "num_badges": 16}}))
    own = {"flag_bases": {"system_flags": 0x700, "trainer_flags_start": 0x500}, "badge_flags": [0x701, 0x702]}
    for mechanics, got, badges in (({}, 0x900, list(range(0x880, 0x890))), (own, 0x700, [0x701, 0x702])):
        save_profile(Profile(rom_id=ROM_ID, sha1="0" * 40, base="E", layout="expansion",
                             mechanics={"engine": engine, **mechanics}))
        sig = live.flag_signature(ROM_ID)
        assert (sig["set"], sig["clear"], sig["badge_flags"]) == ([got], badges, badges)
        (paths.rom_dir(ROM_ID) / "flag_signature.json").unlink()


@pytest.mark.parametrize("engine", ["pokeemerald-expansion 1.9.3", "pokeemerald-expansion 1.12.0"])
def test_flag_signature_never_guesses_ids_for_an_engine_without_them(engine):
    save_profile(Profile(rom_id=ROM_ID, sha1="0" * 40, base="E", layout="expansion",
                         mechanics={"engine": engine, "badge_flags": [0x867]}))      # the badges alone do not do
    assert live.flag_signature(ROM_ID) is None


def test_flag_signature_unknown_ids_is_none():
    save_profile(Profile(rom_id=ROM_ID, sha1="0" * 40, base="E", layout="vanilla"))
    assert live.flag_signature(ROM_ID) is None
    assert not (paths.rom_dir(ROM_ID) / "flag_signature.json").exists()


def test_flag_signature_keeps_an_existing_file():
    f = paths.rom_dir(ROM_ID) / "flag_signature.json"
    f.write_text(json.dumps({"set": [1], "clear": []}))
    assert live.flag_signature(ROM_ID) == {"set": [1], "clear": []}


def test_launch_refuses_on_real_run(monkeypatch):
    run = paths.ROMS / "some-rom" / "runs" / "r1"
    run.mkdir(parents=True)
    (run / "run.json").write_text(json.dumps({"story": "tides", "status": "active"}))
    launch.SESSION.write_text(json.dumps({"rom_id": "some-rom", "run_id": "r1"}))
    monkeypatch.setattr(live, "start", lambda *a, **k: pytest.fail("mGBA started on a real run"))
    c = ctx()
    assert live.phase_launch(c) is False
    assert "real run" in c.state.notes[-1]
    assert not (paths.ROMS / ROM_ID / "runs").exists()


def test_launch_creates_the_test_run_then_starts(monkeypatch):
    started = []
    monkeypatch.setattr(live, "start", lambda rom_id, run_id, recover, reason=None: started.append((rom_id, run_id, recover)))
    assert live.phase_launch(ctx()) is True
    info = json.loads((paths.ROMS / ROM_ID / "runs" / "autoboard-1" / "run.json").read_text())
    assert info["story"] == "pipeline-tests" and started == [(ROM_ID, "autoboard-1", False)]
    assert live.phase_launch(ctx()) is True          # the run exists and is active: reused


def test_launch_relaxes_the_test_run_rules(monkeypatch):
    import yaml
    from pipeline.nuzlocke.rules import load_rules
    from pipeline.run.context import rules_hash
    monkeypatch.setattr(live, "start", lambda *a, **k: None)
    assert live.phase_launch(ctx()) is True
    run = paths.ROMS / ROM_ID / "runs" / "autoboard-1"
    r = yaml.safe_load((run / "rules.yaml").read_text())
    assert r["whiteout"] == "continue_with_penalty" and r["level_cap"]["enabled"] is False
    assert r["encounters"]["static_and_gift_count"] is False and r["encounters"]["first_per_area"] is False
    assert r["encounters"]["shiny_clause"] is True and r["nicknames"]["unique"] is True   # the rest is kept
    assert json.loads((run / "run.json").read_text())["rules_hash"] == rules_hash(run)
    rules = load_rules(run)                         # what the rules engine reads
    assert not rules.static_and_gift_count and not rules.first_per_area and rules.whiteout == "continue_with_penalty"


def test_intro_answer_ready_or_stuck(tmp_path):
    assert live.phase_intro(ctx(fake_agent(tmp_path, "print('ANSWER: ready')\n"))) is True
    c = ctx(fake_agent(tmp_path, "print('ANSWER: stuck: no title screen')\n"))
    assert live.phase_intro(c) is False and "no title screen" in c.state.notes[-1]


def test_resume_relaunches_mgba_when_launch_is_done(monkeypatch):
    from pipeline.autoboard import driver

    State(ROM_ID, done=["static", "launch"]).save()
    started = []
    monkeypatch.setattr(driver, "identify", lambda p: None)
    monkeypatch.setattr(driver, "rom_id_for", lambda info: ROM_ID)
    monkeypatch.setattr(live, "start", lambda *a, **k: started.append((a, k)))
    monkeypatch.setattr(driver, "phase_intro", lambda ctx: True)
    assert driver.run(Path("rom.gba"), until="intro") == 0
    assert started == [((ROM_ID, "autoboard-1"), {"recover": False, "reason": None})]   # no state saved yet
    assert State.load(ROM_ID).done == ["static", "launch", "intro"]


def test_launch_with_the_bridge_up_does_not_start_again(monkeypatch):
    from pipeline.rom.onboard import new_run

    new_run(ROM_ID, "autoboard-1", story="pipeline-tests")
    launch.SESSION.write_text(json.dumps({"rom_id": ROM_ID, "run_id": "autoboard-1", "port": 8888}))
    monkeypatch.setattr(live, "port_in_use", lambda port: True)
    monkeypatch.setattr(live, "start", lambda *a, **k: pytest.fail("started a second mGBA"))
    assert live.phase_launch(ctx()) is True


def test_relaunch_with_a_saved_state_recovers_it(monkeypatch):
    State(ROM_ID, done=["static", "launch"]).save()
    from pipeline.rom.onboard import new_run

    new_run(ROM_ID, "autoboard-1", story="pipeline-tests")
    saves = paths.ROMS / ROM_ID / "runs" / "autoboard-1" / "saves"
    saves.mkdir(parents=True, exist_ok=True)
    (saves / "stop-20261208-120000.ss0").write_bytes(b"")
    started = []
    monkeypatch.setattr(live, "start", lambda *a, **k: started.append(k))
    c = ctx()
    c.state.done = ["static", "launch"]
    assert live.phase_launch(c) is True
    assert started == [{"recover": True, "reason": "autoboard resume"}]


def test_intro_asks_for_an_in_game_save():
    assert "SAVE" in live.INTRO and "CONTINUE" in live.BRIEF.read_text()
