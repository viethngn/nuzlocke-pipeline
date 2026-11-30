"""`pokenav` discovery (note 344): the PokéNav's callback2, read while the user holds it open. Presses nothing."""
from pipeline.rom.discover.core import ALL_STEPS, EXTRA_STEPS, PRESSING_STEPS, Found
from pipeline.rom.discover.pokenav import step_pokenav
from tests.test_discover_title import OW, Client, found

NAV = 0x081C4F21


def test_a_stable_thumb_rom_value_is_written_with_evidence():
    f, c = found(), Client(NAV)
    assert step_pokenav(c, c.ask, f)
    assert f.mode_signatures["pokenav"] == NAV and "pokenav" not in f.pending
    assert f.mechanics["pokenav"]["kind"] == "verified" and "0x081C4F21" in f.mechanics["pokenav"]["evidence"][0]


def test_an_unstable_read_writes_nothing():
    f, c = found(), Client([NAV] * 30 + [NAV + 2] * 30)
    assert not step_pokenav(c, c.ask, f)
    assert "pokenav" not in f.mode_signatures and "not stable" in f.pending["pokenav"]


def test_a_non_rom_or_even_value_writes_nothing():
    for v in (0x02001001, NAV - 1):
        f, c = found(), Client(v)
        assert not step_pokenav(c, c.ask, f)
        assert "pokenav" not in f.mode_signatures and "not a Thumb ROM function" in f.pending["pokenav"]


def test_another_screens_value_writes_nothing_and_names_it():
    f, c = found(), Client(OW)
    assert not step_pokenav(c, c.ask, f)
    assert "pokenav" not in f.mode_signatures and "overworld" in f.pending["pokenav"]


def test_a_different_recorded_value_is_a_conflict_and_is_kept():
    f, c = found(), Client(NAV)
    f.mode_signatures["pokenav"] = NAV + 0x100
    assert not step_pokenav(c, c.ask, f)
    assert f.mode_signatures["pokenav"] == NAV + 0x100 and "conflict" in f.pending["pokenav"]


def test_the_same_recorded_value_is_rewritten():
    f, c = found(), Client(NAV)
    f.mode_signatures["pokenav"] = NAV
    assert step_pokenav(c, c.ask, f) and f.mode_signatures["pokenav"] == NAV


def test_without_gmain_it_reads_nothing():
    f = Found()
    assert not step_pokenav(Client(), lambda q: "", f) and "needs gMain" in f.pending["pokenav"]


def test_it_runs_only_through_only_and_is_never_a_pressing_step():
    from pipeline.rom.discover.runner import run_discovery
    assert "pokenav" in EXTRA_STEPS and "pokenav" not in ALL_STEPS and "pokenav" not in PRESSING_STEPS
    f, c = found(), Client(NAV)
    run_discovery(c, c.ask, "expansion", f, only={"pokenav"})
    assert f.mode_signatures["pokenav"] == NAV
