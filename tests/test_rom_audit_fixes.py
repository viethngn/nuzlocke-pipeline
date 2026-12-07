import json
import types

import pytest

import pipeline.rom.discover.runner as runner
import pipeline.rom.profile as pm
from pipeline.rom.discover import merge_profile
from pipeline.rom.profile import Profile, ProfileError, Symbol, load_profile, save_profile

BASE = dict(rom_id="r", sha1="s", base="b", layout="expansion", fingerprint={})


def _pocket(by, off=0x10):
    return {"index": 1, "offset": off, "slots": 30, "named_by": by, "unverified": by != "contents", "evidence": ["e"]}


def test_merge_layouts_keeps_confirmed_pockets_and_subfields():
    old = Profile(layouts={"Bag": {"pockets": {"Items": _pocket("contents"), "TM/HM": _pocket("contents", 0x20)},
                                   "extra": 1}}, **BASE)
    new = Profile(layouts={"Bag": {"pockets": {"Items": _pocket("contents", 0x11), "TM/HM": _pocket("enum order", 0x99),
                                               "Key Items": _pocket("enum order", 0x30)}}}, **BASE)
    b = merge_profile(old, new).layouts["Bag"]
    assert b["extra"] == 1                                    # sub-field this run did not produce
    assert b["pockets"]["Items"]["offset"] == 0x11            # confirmed -> confirmed: new wins
    assert b["pockets"]["TM/HM"]["named_by"] == "contents"    # confirmed kept over unconfirmed
    assert b["pockets"]["Key Items"]["unverified"] is True    # new pocket added


def test_merge_layouts_ambiguous_run_does_not_drop_pockets():
    old = Profile(layouts={"Bag": {"pockets": {"TM/HM": _pocket("contents")}}}, **BASE)
    new = Profile(layouts={"Bag": {"pockets": {"Items": _pocket("contents")}}}, **BASE)
    assert set(merge_profile(old, new).layouts["Bag"]["pockets"]) == {"TM/HM", "Items"}


@pytest.fixture
def env(tmp_path, monkeypatch, real_active_run):
    monkeypatch.setattr(pm, "rom_dir", lambda i: tmp_path)
    monkeypatch.setattr(runner, "rom_dir", lambda i: tmp_path)
    rom = tmp_path / "x.gba"
    rom.write_bytes(bytes(0x100200))
    monkeypatch.setattr(runner, "identify", lambda p: types.SimpleNamespace(sha1="s", title="T", game_code="BPEE"))
    monkeypatch.setattr("pipeline.launch.launch.find_rom", lambda i: rom)
    monkeypatch.setattr("pipeline.launch.launch.SESSION", tmp_path / "session.json")   # never this machine's live session
    client = types.SimpleNamespace(ping=lambda: {"title": "T", "code": "BPEE"},       # the emulator runs this ROM
                                   read_many=lambda rs: [bytes(n) for _, n in rs])
    return tmp_path, rom, client


def _run(env, **kw):
    _, rom, client = env
    return runner.discover("r", ask=lambda q: "", client=client, rom_path=rom, **kw)


def test_discover_saves_earlier_steps_when_a_later_one_fails(env, monkeypatch):
    def boom(c, ask, layout, out, **kw):
        out.add("gMain", 0x03000000, 4, "e")
        raise KeyboardInterrupt
    monkeypatch.setattr(runner, "run_discovery", boom)
    save_profile(Profile(**BASE))      # discovery needs the profile `nuz onboard` wrote
    with pytest.raises(KeyboardInterrupt):
        _run(env)
    assert "gMain" in load_profile("r").symbols


def test_discover_keeps_layout_base_and_verified(env, monkeypatch):
    save_profile(Profile(verified=True, symbols={"gMain": Symbol(1, 1, ["e"])},
                         **{**BASE, "layout": "vanilla", "base": "pokeemerald",
                            "fingerprint": {"offset": 0x100000, "hex": "00" * 64}}))   # the test ROM's own
    monkeypatch.setattr(runner, "run_discovery", lambda c, ask, layout, out, **kw: out)
    got = _run(env, only={"battle"})
    assert (got.layout, got.base, got.verified) == ("vanilla", "pokeemerald", True)   # nothing new found
    monkeypatch.setattr(runner, "run_discovery", lambda c, ask, layout, out, **kw: out.add("gX", 2, 1, "e") or out)
    assert _run(env, only={"battle"}).verified is False                               # run changed covered data
    assert _run(env, layout="expansion", only={"battle"}).layout == "expansion"


def test_discover_bag_rerun_keeps_confirmed_pocket(env, monkeypatch):
    save_profile(Profile(layouts={"Bag": {"pockets": {"TM/HM": _pocket("contents")}}}, **BASE))

    def rerun(c, ask, layout, out, **kw):
        out.layouts["Bag"]["pockets"] = {"TM/HM": _pocket("enum order")}   # what step_bag_pockets does
        return out
    monkeypatch.setattr(runner, "run_discovery", rerun)
    assert _run(env, only={"bag"}).layouts["Bag"]["pockets"]["TM/HM"]["named_by"] == "contents"


def test_tables_rerun_keeps_extract_fields(tmp_path, monkeypatch):
    from pipeline import cli
    import pipeline.rom.tables as tm
    monkeypatch.setattr(cli, "rom_dir", lambda i: tmp_path)
    monkeypatch.setattr(pm, "rom_dir", lambda i: tmp_path)
    (tmp_path / "rom").mkdir()
    (tmp_path / "rom" / "x.gba").write_bytes(bytes(0x100))
    save_profile(Profile(rom_tables={
        "items": {"addr": "0x1", "count": 5, "fields": {"price": 12}, "evidence": ["x"]},
        "species": {"addr": "0x2", "count": 5, "fields": {"teachableLearnset": 0x30, "types": 6}}}, **BASE))
    monkeypatch.setattr(tm, "discover_tables", lambda rom: {
        "items": {"addr": "0x1", "stride": 1, "count": 6}, "species": {"addr": "0x2", "stride": 1, "count": 6, "fields": {"types": 6}}})
    cli.cmd_tables(types.SimpleNamespace(rom_id="r"))
    t = load_profile("r").rom_tables
    assert t["items"]["count"] == 6 and t["items"]["fields"] == {"price": 12} and t["items"]["evidence"] == ["x"]
    assert t["species"]["fields"]["teachableLearnset"] == 0x30


def test_extract_story_always_runs_reach():
    import pipeline.rom.extract as ex
    p = ex.plan(["items"])
    assert "reach" in p and p.index("story") < p.index("reach") and p.index("world_graph") < p.index("reach")


def test_extract_world_graph_runs_before_story_whose_hm_badges_it_writes():
    """Fix wave round 5, item 5: story read field_move_badges before world_graph wrote them on a first extraction."""
    import pipeline.rom.extract as ex
    for p in (ex.plan(None), ex.plan(["story"])):
        assert p.index("world_graph") < p.index("story")


def test_extract_trainers_always_runs_scripts():
    import pipeline.rom.extract as ex
    p = ex.plan(["trainers"])  # trainers.json is written with empty maps; only scripts fills them
    assert p.index("trainers") < p.index("scripts")


def test_extract_rerunning_trainers_or_encounters_rebuilds_story():
    import pipeline.rom.extract as ex
    assert "story" in ex.plan(["trainers"]) and "story" in ex.plan(["encounters"])
    assert "story" in ex.plan(["scripts"])


def test_extract_plan_reruns_every_step_reading_a_rerun_output():
    import pipeline.rom.extract as ex
    for name in ex.STEPS:
        p = ex.plan([name])
        for other, s in ex.STEPS.items():
            if name in s.deps:
                assert other in p, (name, other)
                assert p.index(name) < p.index(other), (name, other)


def test_extract_step_deps_cover_the_outputs_their_code_reads():
    import inspect
    import re
    import importlib
    import sys
    import pipeline.rom.extract as ex

    def closure(n, seen=None):
        seen = seen if seen is not None else set()
        for d in ex.STEPS[n].deps:
            if d not in seen:
                seen.add(d)
                closure(d, seen)
        return seen

    pat = re.compile(r'ctx\.data(?:\[|\.get\()\s*"(\w+)"|"(\w+)\.json"')
    for name, s in ex.STEPS.items():
        mod = sys.modules[s.fn.__module__]
        if mod is ex:  # maps and trainers live in the package: maps reads nothing, trainers.py is below
            mod = importlib.import_module("pipeline.rom.extract.trainers") if name == "trainers" else None
        if mod is None:
            continue
        for m in pat.finditer(inspect.getsource(mod)):
            key = m.group(1) or m.group(2)
            producer = ex.step_writing(key)
            if key.startswith("_") or producer is None:
                continue
            assert producer == name or producer in closure(name), (name, key, producer)
        # every file the step's code writes is declared, so plan() sees shared files (trainers.json, areas.json)
        for w in re.findall(r'write_json\(ctx\.rom_id,\s*"(\w+)"', inspect.getsource(mod)):
            assert w in {name, *s.writes}, (name, w)


def test_extract_plan_runs_every_writer_of_a_shared_file_together():
    import pipeline.rom.extract as ex
    for name in ex.STEPS:
        p = ex.plan([name])
        for n in p:
            for other, s in ex.STEPS.items():
                if {n, *ex.STEPS[n].writes} & {other, *s.writes}:
                    assert other in p, (name, n, other)
    assert ex.plan(["items"])[-1] == "reach"


def test_save_is_atomic_and_corrupt_profile_is_a_clear_error(tmp_path, monkeypatch):
    monkeypatch.setattr(pm, "rom_dir", lambda i: tmp_path)
    save_profile(Profile(**BASE))
    assert not list(tmp_path.glob("*.tmp"))
    (tmp_path / "profile.json").write_text('{"rom_id": "r", "sha')
    with pytest.raises(ProfileError, match="profile.json"):
        load_profile("r")
    (tmp_path / "profile.json").write_text(json.dumps({"sha1": "s"}))
    with pytest.raises(ProfileError, match="profile.json"):
        load_profile("r")


def test_discover_only_help_names_every_step():
    from pipeline.cli import build_parser
    from pipeline.rom.discover.core import ALL_STEPS, EXTRA_STEPS
    sub = next(a for a in build_parser()._actions if a.dest == "command").choices["discover"]
    help_ = next(a for a in sub._actions if a.dest == "only").help
    assert all(s in help_ for s in ALL_STEPS + EXTRA_STEPS), help_
