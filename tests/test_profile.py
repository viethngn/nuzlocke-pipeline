import pytest

from pipeline.rom import profile as prof
from pipeline.rom.profile import (
    Profile, ProfileError, Symbol, load_profile, load_reference, require, save_profile,
)

REQUIRED = [
    "gPlayerParty", "gPlayerPartyCount", "gEnemyParty", "gSaveBlock1Ptr",
    "gSaveBlock2Ptr", "gMain", "gBattleTypeFlags", "gObjectEvents", "gMapHeader",
    "gBackupMapLayout", "sb1.pos", "sb1.location", "sb2.playerName",
    "sb2.playerTrainerId",
]


def _p(evidence):
    return Profile("x", "sha", "pokeemerald", "vanilla",
                   {"gMain": Symbol(0x030022C0, 0x43C, evidence)})


def test_require_rejects_unverified():
    with pytest.raises(ProfileError, match="symbol gMain not verified"):
        require(_p([]), "gMain")
    with pytest.raises(ProfileError):
        require(_p(["e"]), "nope")
    with pytest.raises(ProfileError):
        require(None, "gMain")
    assert require(_p(["e"]), "gMain").addr == 0x030022C0


def test_roundtrip_save_load(tmp_path, monkeypatch):
    monkeypatch.setattr(prof, "rom_dir", lambda rid: tmp_path / rid)
    p = _p(["e"])
    p.rom_id = "rt"
    p.fingerprint = {"offset": 1, "hex": "ab"}
    p.verified = True
    save_profile(p)
    assert load_profile("rt") == p


def test_vanilla_profile_has_required_symbols():
    p = load_reference("BPEE_vanilla")
    assert p.verified and p.layout == "vanilla" and p.base == "pokeemerald"
    assert p.mode_signatures == {} and p.hack_features == {}
    for n in REQUIRED:
        require(p, n)
    assert p.symbols["gPlayerParty"].addr == 0x020244EC
    assert p.symbols["gPlayerParty"].size == 0x258
