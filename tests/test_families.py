from pipeline.nuzlocke.families import families
from pipeline.rom.evo_methods import EVO_LEVEL_SHEDINJA


def ev(target, method=4):
    return {"method": method, "param": 0, "target": target}


def test_eevee_and_eeveelutions_one_family_rooted_at_eevee():
    evo = {133: [ev(i, 7) for i in (134, 135, 136, 196, 197)], 134: [], 135: [], 136: [], 196: [], 197: []}
    f = families(evo)
    assert set(f.values()) == {133}


def test_wurmple_branches_one_family():
    evo = {265: [ev(266, 11), ev(268, 12)], 266: [ev(267)], 268: [ev(269)], 267: [], 269: []}
    f = families(evo)
    assert {f[i] for i in (265, 266, 267, 268, 269)} == {265}


def test_shedinja_separate():
    evo = {290: [ev(291, 13), ev(292, EVO_LEVEL_SHEDINJA)], 291: [], 292: []}
    assert families(evo)[292] == 290
    f = families(evo, shedinja_separate=True)
    assert f[292] == 292 and f[290] == f[291] == 290


def test_family_id_is_root_not_lowest_id():
    f = families({900: [ev(5)], 5: []})
    assert f[900] == 900 and f[5] == 900


def test_same_name_forms_join_family():
    evo = {172: [ev(25)], 25: [ev(26)], 26: [], 958: [], 1009: []}
    names = {172: "Pichu", 25: "Pikachu", 26: "Raichu", 958: "Raichu", 1009: " pikachu "}
    f = families(evo, names=names)
    assert set(f.values()) == {172}
    assert families(evo)[1009] == 1009


def test_isolated_species_is_own_family():
    assert families({7: []}) == {7: 7}
