"""M6 Task 8: discovery on a vanilla pokeemerald ROM.

Expected values are pret/pokeemerald (.scratch/pret/pokeemerald), file cited per assertion; tests marked `pret`
cross-check against the checkout and skip when it is absent. Nothing here touches the real `roms/` dirs or an emulator.
"""
import json
import re
from pathlib import Path
from types import SimpleNamespace as NS

import pytest

import pipeline.cli as cli
import pipeline.rom.discover as discover_pkg
import pipeline.rom.discover.runner as runner
from pipeline.paths import rom_dir
from pipeline.rom import doctor
from pipeline.rom.charmap import encode_text
from pipeline.rom.discover import EWRAM, IWRAM, Found, find_battle_mons, run_discovery, step_battle_ram
from pipeline.rom.discover.doubles import step_battle_doubles
from pipeline.rom.discover.progress import Progress
from pipeline.rom.layout import load_layout
from pipeline.rom.profile import Profile, ProfileError, load_profile, load_reference, save_profile
from pipeline.rom.tables import VANILLA_TYPE_NAMES
from pipeline.state.pokemon import decode_party_mon
from tests.helpers.mon_builder import build_party_mon
from tests.test_discover_battle import (
    ABILITIES, BMONS, ENEMY, MUDKIP, PARTY, TEXTBUF, TORCHIC, TYPES, BattleSim, Tables, _out, bmon, lead_enemy,
)
from tests.test_discover_doubles import GROWL, HAZE, PECK, TACKLE, SnapFake, nodes
from tests.test_discover_doubles import Tables as DoublesTables
from tests.test_rom_audit_fixes import BASE, _run, env  # noqa: F401  (env is a fixture)
from tests.helpers.fake_battle import bmon as fake_bmon, make_profile

EW, IW = EWRAM[0], IWRAM[0]
PRET = Path(__file__).resolve().parents[1] / ".scratch" / "pret" / "pokeemerald"
needs_pret = pytest.mark.skipif(not PRET.exists(), reason="pret checkout absent")
EMERALD = "emerald-us-f3ae0881"
ROM_FILES = sorted((rom_dir(EMERALD) / "rom").glob("*.gba"))
VANILLA = {**BASE, "layout": "vanilla", "base": "pokeemerald"}

# include/pokemon.h struct BattlePokemon (pret acea1ac): the offsets in its own comments
PRET_BM = dict(species=0x00, attack=0x02, defense=0x04, speed=0x06, spAttack=0x08, spDefense=0x0A, moves=0x0C,
               ivs=0x14, statStages=0x18, ability=0x20, types=0x21, pp=0x24, hp=0x28, level=0x2A, maxHP=0x2C,
               item=0x2E, nickname=0x30, personality=0x48, status1=0x4C, status2=0x50, otId=0x54)
PRET_BM_SIZE = 0x58


# -- (a) discovery refuses a missing or layout-less profile ----------------------------------------
@pytest.fixture
def emu(env, monkeypatch):
    """The `env` fixture (tmp rom dir, ROM matching the emulator) with the CLI's EmuClient replaced by its fake."""
    monkeypatch.setattr(runner, "EmuClient", lambda: env[2])
    return env


def _no_steps(monkeypatch):
    ran = []
    monkeypatch.setattr(runner, "run_discovery", lambda *a, **kw: ran.append(1))
    return ran


@pytest.mark.parametrize("layout", [None, "expansion"])
def test_discover_without_a_profile_refuses_and_does_not_default_to_expansion(env, monkeypatch, layout):
    ran = _no_steps(monkeypatch)
    with pytest.raises(ProfileError, match="nuz onboard"):
        _run(env, layout=layout, only={"battle"})
    assert ran == []                                   # no step ran, so nothing could be written as expansion
    assert not (env[0] / "profile.json").exists()


def test_discover_with_a_layoutless_profile_refuses(env, monkeypatch):
    ran = _no_steps(monkeypatch)
    save_profile(Profile(**{**BASE, "layout": ""}))
    with pytest.raises(ProfileError, match="run `nuz onboard"):
        _run(env, only={"battle"})
    assert ran == []
    assert load_profile("r").layout == ""              # not rewritten to expansion


def test_discover_without_onboard_also_refuses_a_full_run(env, monkeypatch):
    ran = _no_steps(monkeypatch)
    with pytest.raises(ProfileError, match="nuz onboard"):
        _run(env)
    assert ran == []


def test_cmd_discover_prints_the_onboard_first_refusal_and_exits_1(emu, monkeypatch, capsys):
    ran = _no_steps(monkeypatch)
    rc = cli.cmd_discover(NS(rom_id="r", layout=None, only="battle"))
    err = capsys.readouterr().err
    assert rc == 1 and ran == []
    assert err.startswith("refused: ") and "run `nuz onboard <rom>` first" in err


def test_cmd_discover_with_a_layoutless_profile_exits_1(emu, monkeypatch, capsys):
    _no_steps(monkeypatch)
    save_profile(Profile(**{**BASE, "layout": ""}))
    assert cli.cmd_discover(NS(rom_id="r", layout=None, only="battle")) == 1
    assert "nuz onboard" in capsys.readouterr().err


def test_discover_with_a_vanilla_profile_keeps_its_layout_and_base(env, monkeypatch):
    save_profile(Profile(fingerprint={"offset": 0x100000, "hex": "00" * 64}, **{k: v for k, v in VANILLA.items()
                                                                                if k != "fingerprint"}))
    seen = []
    monkeypatch.setattr(runner, "run_discovery", lambda c, ask, layout, out, **kw: seen.append(layout) or out)
    got = _run(env, only={"battle"})
    assert seen == ["vanilla"] and (got.layout, got.base) == ("vanilla", "pokeemerald")


# -- (b) a step returning ("skipped", why) is skipped, not failed ----------------------------------
def test_cmd_discover_lists_a_skipped_step_not_as_pending_or_failed(monkeypatch, capsys):
    def fake(rom_id, layout=None, ask=None, only=None, out=None, **kw):
        out.skipped["run_state"] = "not applicable: no auto-run toggle"
        return Profile(**VANILLA)
    monkeypatch.setattr(discover_pkg, "discover", fake)
    assert cli.cmd_discover(NS(rom_id="r", layout=None, only="run_state")) == 0
    out = capsys.readouterr()
    assert "skipped run_state: not applicable: no auto-run toggle" in out.out
    assert "pending run_state" not in out.out and "failed" not in out.out + out.err


def test_progress_skipped_keeps_the_reason_and_none_adds_no_reason(tmp_path):
    p = Progress(tmp_path / "d.json", "x")
    p.skipped("a", "not applicable here")
    p.skipped("b")
    on_disk = {e["name"]: e for e in json.loads((tmp_path / "d.json").read_text())["steps"]}
    assert on_disk["a"]["status"] == "skipped" and on_disk["a"]["reason"] == "not applicable here"
    assert on_disk["b"]["status"] == "skipped" and "reason" not in on_disk["b"]


def test_a_tuple_skipped_step_is_listed_as_skipped_by_progress_and_found(tmp_path):
    prof = Profile(mechanics={"run": {"kind": "hold_b"}}, **VANILLA)
    out, prog = Found(), Progress(tmp_path / "d.json", "r")
    got = run_discovery(None, lambda q: "", "vanilla", out, only={"run_state"}, profile=prof, progress=prog)
    (e,) = prog.steps
    assert e["name"] == "run_state" and e["status"] == "skipped" and "hold_b" in e["reason"]
    assert list(got.skipped) == ["run_state"] and "autoRun" not in got.pending     # not pending, not failed
    assert "error" not in e


# -- (c) discover/battle.py on a vanilla BattlePokemon: u8 ability, ??? is type id 9 ---------------
@needs_pret
@pytest.mark.parametrize("name,off", sorted(PRET_BM.items()))
def test_the_expected_battle_pokemon_offsets_are_pret_s(name, off):
    """include/pokemon.h `struct BattlePokemon` field comments (ability u8 at 0x20, types[2] u8 at 0x21)."""
    text = (PRET / "include" / "pokemon.h").read_text()
    body = text[text.index("struct BattlePokemon\n{"):].split("};")[0]
    fields = {m[2]: (int(m[0], 16), m[1]) for m in re.findall(r"/\*0x([0-9A-F]+)\*/ (\w+) (\w+)", body)}
    assert fields["hpIV" if name == "ivs" else name][0] == off          # the IVs are a u32 bitfield starting at hpIV
    if name == "ability":
        assert fields[name][1] == "u8"        # not u16: the expansion widened it
    assert fields["otId"][0] + 4 == PRET_BM_SIZE


@needs_pret
def test_mystery_is_type_9_and_vanilla_type_names_agree():
    consts = (PRET / "include" / "constants" / "pokemon.h").read_text()
    assert re.search(r"#define TYPE_MYSTERY\s+9\b", consts)
    assert [i for i, n in VANILLA_TYPE_NAMES.items() if n == "???"] == [9]


def test_the_vanilla_layout_says_the_species_ability_is_one_byte():
    assert load_layout(NS(layout="vanilla")).structs["species"]["abilities_width"] == 1
    assert load_layout(NS(layout="expansion")).structs["species"]["abilities_width"] == 2


def vanilla_world(lead, enemy, *, lead_third=9, decoy=False):
    """gBattleMons at BMONS with the pret layout: u8 ability at 0x20, types at 0x21, ??? (9) as a third byte."""
    ew = bytearray(0x40000)
    off = BMONS - EW
    ew[off:off + PRET_BM_SIZE] = bmon(PRET_BM, PRET_BM_SIZE, lead, ability=66)
    ew[off + 0x20] = 66                                         # u8: byte 0x21 belongs to types, not the ability
    ew[off + 0x23] = lead_third
    ew[off + PRET_BM_SIZE:off + 2 * PRET_BM_SIZE] = bmon(PRET_BM, PRET_BM_SIZE, enemy, ability=67, types=(12, 12, 0))
    ew[off + PRET_BM_SIZE + 0x20] = 67
    if decoy:                                                   # the lead's types again, third byte 0, farther on
        ew[off + 0x70:off + 0x73] = bytes((11, 11, 0))
    return ew


def _find(ew, lead, enemy, **kw):
    return find_battle_mons({EW: bytes(ew), IW: bytes(0x8000)}, lead, TYPES[lead.species], ABILITIES[lead.species],
                            enemy=enemy, **kw)


def test_battle_ability_u8_on_vanilla():
    lead, enemy = lead_enemy()
    ew = vanilla_world(lead, enemy)
    (m,) = _find(ew, lead, enemy, ability_width=1, mystery=9)
    assert m.addr == BMONS and m.stride == PRET_BM_SIZE and not m.missing
    assert (m.offsets["ability"], m.offsets["types"]) == (0x20, 0x21)
    assert "u8 66" in m.evidence["ability"]
    assert m.offsets == {**PRET_BM, "stats": PRET_BM["attack"]}
    # the expansion reading (u16 ability) cannot see it: 0x20..0x21 is 66 | types[0] << 8
    (m2,) = _find(ew, lead, enemy)
    assert "ability" in m2.missing or m2.offsets.get("ability") != 0x20


def test_battle_types_find_the_mystery_third_byte_as_9_on_vanilla():
    lead, enemy = lead_enemy()
    ew = vanilla_world(lead, enemy, decoy=True)
    (m,) = _find(ew, lead, enemy, ability_width=1, mystery=9)
    assert m.offsets["types"] == 0x21 and "0x09" in m.evidence["types"]
    # with the expansion's 10 the third byte 9 would not count and the decoy (third byte 0) would win
    (m10,) = _find(ew, lead, enemy, ability_width=1, mystery=10)
    assert m10.offsets["types"] == 0x70


def test_step_battle_ram_end_to_end_on_a_vanilla_layout():
    """The step itself takes the u8 ability and the ??? id from the layout and the type names (no arguments)."""
    raw_l = build_party_mon(layout="vanilla", species=TORCHIC, nickname="TORCHIC", moves=(10, 45, 0, 0), pp=(35, 40, 0, 0),
                            hp=19, max_hp=20, level=5, stats=(12, 10, 11, 14, 13))
    raw_e = build_party_mon(layout="vanilla", species=MUDKIP, nickname="MUDKIP", moves=(33, 45, 0, 0), pp=(35, 40, 0, 0),
                            hp=21, max_hp=21, level=3, stats=(9, 8, 7, 6, 5), personality=0x0BADF00D, ot_id=0x00070008,
                            ivs=(1, 2, 3, 4, 5, 6))
    lead, enemy = decode_party_mon(raw_l, "vanilla"), decode_party_mon(raw_e, "vanilla")
    c = BattleSim()
    c.lead, c.enemy = lead, enemy
    c.ew[:] = vanilla_world(lead, enemy)
    c.ew[PARTY - EW:PARTY - EW + 100] = raw_l
    c.ew[ENEMY - EW:ENEMY - EW + 100] = raw_e
    t = encode_text("Wild MUDKIP appeared!")
    c.ew[TEXTBUF - EW:TEXTBUF - EW + len(t)] = t
    c._sync()

    class VTables(Tables):
        type_names = VANILLA_TYPE_NAMES

    out = _out()
    assert step_battle_ram(c, lambda q: "", "vanilla", VTables(), out), out.pending
    assert out.layouts["BattlePokemon"]["ability"] == 0x20 and out.layouts["BattlePokemon"]["types"] == 0x21
    assert out.symbols["gBattleMons"].addr == BMONS and out.layouts["BattlePokemon.stride"] == PRET_BM_SIZE


# -- (d) doubles: no show-targets/show-field screens on vanilla ------------------------------------
def _doubles(tables_cls):
    p = make_profile(known=("over", "battle", "party"))
    out = Found(symbols=dict(p.symbols), mode_signatures=dict(p.mode_signatures), layouts=dict(p.layouts),
                battle_signatures=dict(p.battle_signatures))
    moves = (TACKLE, GROWL, HAZE)
    f = SnapFake(nodes(list(moves)), "act", trainer=True, double=True,
                 player=fake_bmon(moves=moves + (0,), pp=(10,) * 3 + (0,)), ally=fake_bmon(personality=0x22),
                 foe2=fake_bmon(263, name="Foe2", personality=0x33))
    ok = step_battle_doubles(f, lambda q: "", out, tables_cls())
    return ok, out, f


def test_doubles_skips_show_targets_and_show_field_on_vanilla_and_never_presses_for_them():
    class Vanilla(DoublesTables):
        vanilla = True
    ok, out, f = _doubles(Vanilla)
    assert ok, out.pending
    assert "show_targets" not in out.battle_signatures and "show_field" not in out.battle_signatures
    assert not [k for k in out.pending if "show_" in k]                      # skipped, not pending
    assert list(out.skipped) == ["battle_doubles.show_targets/show_field"]
    assert "never pressed" in out.skipped["battle_doubles.show_targets/show_field"]
    assert not {"show", "showf"} & set(f.visited)                            # A on a spread move was never pressed
    assert out.battle_signatures["target_picker"] and out.battle_signatures["party_select"]   # the rest still runs


def test_doubles_keeps_show_targets_and_show_field_on_expansion():
    ok, out, f = _doubles(DoublesTables)
    assert ok, out.pending
    assert "show_targets" in out.battle_signatures and "show_field" in out.battle_signatures
    assert out.skipped == {}


# -- (e) run_state: skipped on hold B, and the doctor does not send you to run it ------------------
def test_run_state_is_skipped_when_the_run_kind_is_hold_b_and_never_touches_the_emulator():
    prof = Profile(mechanics={"run": {"kind": "hold_b", "key": "B"}}, **VANILLA)
    out = run_discovery(None, lambda q: "", "vanilla", Found(), only={"run_state"}, profile=prof)
    assert "hold_b" in out.skipped["run_state"] and out.pending == {}


def test_run_state_is_skipped_for_kind_none_too():
    prof = Profile(mechanics={"run": {"kind": "none"}}, **VANILLA)
    assert "run_state" in run_discovery(None, lambda q: "", "vanilla", Found(), only={"run_state"}, profile=prof).skipped


def _run_row(monkeypatch, run):
    prof = Profile(mechanics={"run": run}, **VANILLA)
    monkeypatch.setattr(doctor, "load_profile", lambda _id: prof)
    rep = doctor.diagnose("r", ["running"])
    row = next(r for r in rep["tools"][0]["optional"] if r["need"] == "layout:AutoRun")
    return rep, row


def test_doctor_does_not_send_a_hold_b_rom_to_run_run_state(monkeypatch):
    rep, row = _run_row(monkeypatch, {"kind": "hold_b"})
    assert not row["present"] and "not applicable" in row["why"] and "fix" not in row
    assert not [s for s in rep["steps_to_run"] if "run_state" in s["command"]]


def test_doctor_still_sends_an_auto_run_rom_to_run_run_state(monkeypatch):
    rep, row = _run_row(monkeypatch, {"kind": "auto_run_toggle", "key": "R"})
    assert row["fix"]["command"] == "nuz discover r --only run_state"
    assert [s for s in rep["steps_to_run"] if "run_state" in s["command"]]


# -- (f) `nuz tables` on a copy of the Emerald profile records the vanilla mechanics ---------------
needs_rom = pytest.mark.skipif(not ROM_FILES, reason="Emerald ROM not present")


def _tables_on_copy(tmp_path, monkeypatch, mutate=None):
    """cmd_tables on a temp copy of the Emerald rom dir; returns the profile it wrote."""
    import pipeline.rom.extract as ex
    import pipeline.rom.extract.output as eo
    import pipeline.rom.profile as pm
    (tmp_path / "rom").mkdir()
    (tmp_path / "rom" / ROM_FILES[0].name).symlink_to(ROM_FILES[0].resolve())
    d = json.loads((rom_dir(EMERALD) / "profile.json").read_text())
    if mutate:
        mutate(d)
    (tmp_path / "profile.json").write_text(json.dumps(d))
    for mod in (cli, ex, eo, pm):
        monkeypatch.setattr(mod, "rom_dir", lambda i: tmp_path)
    assert cli.cmd_tables(NS(rom_id=EMERALD, json=False)) == 0
    return json.loads((tmp_path / "profile.json").read_text())


@pytest.fixture
def real_profile_untouched():
    path = rom_dir(EMERALD) / "profile.json"
    before = path.read_bytes() if path.exists() else None
    yield
    assert (path.read_bytes() if path.exists() else None) == before       # the real profile was never written


@needs_rom
def test_cmd_tables_records_the_vanilla_mechanics_with_evidence(tmp_path, monkeypatch, real_profile_untouched):
    def clear(d):                                          # the state `nuz onboard` leaves: no seeded mechanics yet
        for k in ("badge_flags", "flag_bases", "weather_bits", "run"):
            d["mechanics"].pop(k, None)
        d["mechanics"].pop("engine", None)
    d = _tables_on_copy(tmp_path, monkeypatch, clear)
    m = d["mechanics"]
    assert m["gen"] == 3 and m["engine"] == "pokeemerald"
    assert m["badge_flags"] == list(range(0x867, 0x86F))                  # flags.h: SYSTEM_FLAGS (0x860) + 0x7..0xE
    assert m["flag_bases"]["trainer_flags_start"] == 0x500 and m["flag_bases"]["system_flags"] == 0x860
    assert m["flag_bases"]["evidence"]
    assert m["weather_bits"] == {"0": "rain", "1": "rain", "2": "rain", "3": "sand", "4": "sand", "5": "sun",
                                 "6": "sun", "7": "hail"}                  # battle.h B_WEATHER_*
    assert m["run"]["kind"] == "hold_b" and m["run"]["evidence"]
    ev = "\n".join(m["evidence"])
    assert "badge_flags" in ev and "weather_bits" in ev and "pret" in ev
    from pipeline.rom.profile import from_dict
    assert doctor.engine_mismatch(from_dict(d)) is None


@needs_rom
def test_cmd_tables_keeps_values_already_recorded(tmp_path, monkeypatch, real_profile_untouched):
    mine = [1, 2, 3, 4, 5, 6, 7, 8]

    def preset(d):
        d["mechanics"]["badge_flags"] = mine                              # e.g. `discover --only flags` found these
        d["mechanics"]["run"] = {"kind": "none", "evidence": ["mine"]}
    m = _tables_on_copy(tmp_path, monkeypatch, preset)["mechanics"]
    assert m["badge_flags"] == mine and m["run"] == {"kind": "none", "evidence": ["mine"]}
    assert m["weather_bits"] and m["flag_bases"]                          # the rest is still seeded
    assert len(m["evidence"]) == len(set(m["evidence"]))                  # a rerun would not duplicate evidence


@needs_rom
def test_cmd_tables_is_idempotent(tmp_path, monkeypatch, real_profile_untouched):
    first = _tables_on_copy(tmp_path, monkeypatch)["mechanics"]
    assert cli.cmd_tables(NS(rom_id=EMERALD, json=False)) == 0
    assert json.loads((tmp_path / "profile.json").read_text())["mechanics"] == first


def test_the_seed_values_are_the_reference_profiles():
    ref = load_reference("BPEE_vanilla").mechanics
    assert set(cli.VANILLA_SEED) <= set(ref)
    assert all(ref[k] for k in ("badge_flags", "weather_bits", "run", "flag_bases"))


@needs_pret
def test_the_reference_seed_matches_pret_s_flags_and_weather():
    flags = (PRET / "include" / "constants" / "flags.h").read_text()
    battle = (PRET / "include" / "constants" / "battle.h").read_text()
    sys_flags = int(re.search(r"#define TRAINER_FLAGS_START\s+(0x[0-9A-F]+)", flags).group(1), 16) + 0x360   # 0x860
    ref = load_reference("BPEE_vanilla").mechanics
    assert ref["flag_bases"]["system_flags"] == sys_flags
    for n in range(1, 9):
        assert re.search(rf"#define FLAG_BADGE0{n}_GET\s+\(SYSTEM_FLAGS \+ 0x{n + 6:X}\)", flags)
    assert ref["badge_flags"] == [sys_flags + n + 6 for n in range(1, 9)]
    bits = {}
    for kind, bit in re.findall(r"#define B_WEATHER_(RAIN|SANDSTORM|SUN|HAIL)_(?:TEMPORARY|PERMANENT|DOWNPOUR)\s+\(1 << (\d)\)",
                                battle):
        bits[str(bit)] = {"SANDSTORM": "sand"}.get(kind, kind.lower())
    assert ref["weather_bits"] == bits
