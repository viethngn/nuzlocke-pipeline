"""scripts/gen_engine_data.py (D-522): compile probes on a tiny source tree, the event.inc parser, the patch diff, and
the committed 1.15.2 files equal a fresh run on the pinned source trees (when .scratch has them)."""
import importlib.util
import shutil
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("gen_engine_data", ROOT / "scripts/gen_engine_data.py")
gen = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(gen)

needs_gcc = pytest.mark.skipif(shutil.which("arm-none-eabi-gcc") is None, reason="arm-none-eabi-gcc not installed")

HEADER = """
typedef unsigned char u8; typedef unsigned short u16; typedef unsigned int u32;
#define NAME_LEN 10
#define FLAG_X (0x800 + 0x20)
enum __attribute__((packed)) Kind { KIND_A, KIND_B = 5, KIND_C, KIND_ALIAS = KIND_B, KIND_COUNT };
struct Thing { const u8 *name; u16 id; u8 kind:3, shiny:1; u8 pad:4; u8 label[NAME_LEN + 1]; u32 word; };
"""


@needs_gcc
def test_probe_reads_offsets_bits_and_enums_from_the_trees_headers(tmp_path):
    src = tmp_path / "src"
    (src / "include").mkdir(parents=True)
    (src / "include/global.h").write_text(HEADER)
    work = tmp_path / "work"
    work.mkdir()
    p = gen.Probe(src, "EMERALD", work)
    assert p.members("Thing") == {"name": "", "id": "", "kind": "3", "shiny": "1", "pad": "4", "label": "",
                                  "word": ""}
    assert p.fields("Thing", {"name_ptr": "name", "id": "id", "kind": "kind", "shiny": "shiny", "label": "label",
                              "word": "word"}) == \
        {"name_ptr": 0, "id": 4, "kind": [6, 0, 3], "shiny": [6, 3, 1], "label": 7, "word": 20}
    assert p.values({"size": "sizeof(struct Thing)", "flag": "FLAG_X"}) == {"size": 24, "flag": 0x820}
    assert p.enum_values("Kind") == {"KIND_A": 0, "KIND_B": 5, "KIND_C": 6}   # no alias, no COUNT
    assert "FLAG_X" in p.defines and "I_COMBINE_BAG_POCKETS" not in p.defines


TABLE = """
	script_cmd_table_entry SCR_OP_END            ScrCmd_end,            requests_effects=1  @ 0x00
	script_cmd_table_entry SCR_OP_CALLNATIVE     ScrCmd_callnative,     requests_effects=1  @ 0x01
	script_cmd_table_entry SCR_OP_SETVAR         ScrCmd_setvar,         requests_effects=1  @ 0x02
	script_cmd_table_entry SCR_OP_APPLYMOVEMENT  ScrCmd_applymovement,  requests_effects=1  @ 0x03
	script_cmd_table_entry SCR_OP_APPLYMOVEMENTAT ScrCmd_applymovementat, requests_effects=1 @ 0x04
	script_cmd_table_entry SCR_OP_GIVEMON        ScrCmd_nop1,           requests_effects=1  @ 0x05
	script_cmd_table_entry SCR_OP_SHOWOBJECTAT   ScrCmd_showobjectat,   requests_effects=1  @ 0x06
	script_cmd_table_entry SCR_OP_TRAINERBATTLE  ScrCmd_trainerbattle,  requests_effects=1  @ 0x07
	script_cmd_table_entry SCR_OP_DYNMULTICHOICE ScrCmd_dynmultichoice, requests_effects=1  @ 0x08
"""
EVENT = r"""
	.macro end
	.byte SCR_OP_END
	.endm
	.macro callnative func:req, requests_effects=0
	.byte SCR_OP_CALLNATIVE
	.if \requests_effects == 0
	.4byte \func
	.else
	.4byte \func + ROM_SIZE
	.endif
	.endm
	.macro setvar destination:req, value:req, warn=TRUE
	.if \warn && (\value >= VARS_START)
	.warning "setvar with a value that might be a VAR_ constant"
	.endif
	.byte SCR_OP_SETVAR
	.2byte \destination
	.2byte \value
	.endm
	.macro applymovement localId:req, movements:req, map
		.ifb \map
			.byte SCR_OP_APPLYMOVEMENT
			.2byte \localId
			.4byte \movements
		.else
			.byte SCR_OP_APPLYMOVEMENTAT
			.2byte \localId
			.4byte \movements
			map \map
		.endif
	.endm
	.macro showplayer
	.byte SCR_OP_SHOWOBJECTAT
	.2byte 255
	.endm
	.macro showobjectat localId:req, map:req
	.byte SCR_OP_SHOWOBJECTAT
	.2byte \localId
	.endm
	.macro trainerbattle type:req, trainer_a:req, intro_text_a:req, event_script_a:req, cannot_battle:req
	.byte SCR_OP_TRAINERBATTLE
	.set trainerbattle_flags, 0
	.ifgt \type; .set trainerbattle_flags, trainerbattle_flags | (\type << 4); .endif
	.byte trainerbattle_flags
	.2byte \trainer_a           @ opponentA
	.4byte \intro_text_a        @ introTextA
	.4byte \event_script_a      @ retAddrA
	.4byte \cannot_battle       @ cannotBattle
	.endm
	.macro _dynmultichoice left:req
	.byte SCR_OP_DYNMULTICHOICE
	.byte \left
	.4byte .Ldyn_\@
	.endm
	.macro msgbox text:req
	loadword 0, \text
	.endm
"""


def test_script_cmds_size_every_branch_and_leave_out_slots_no_macro_emits():
    assert gen.script_cmds(EVENT, TABLE) == {
        "0x00": {"name": "end", "args": []},
        "0x01": {"name": "callnative", "args": ["tptr"]},    # the `+ ROM_SIZE` path: tagged
        "0x02": {"name": "setvar", "args": ["var", "half"]},
        "0x03": {"name": "applymovement", "args": ["half", "ptr"]},
        "0x04": {"name": "applymovement_map", "args": ["half", "ptr", "byte", "byte"]},
        "0x06": {"name": "showobjectat", "args": ["half"]},
        "0x07": {"name": "trainerbattle", "args": ["byte", "half", "ptr", "ptr", "ptr"]},
        "0x08": {"name": "dynmultichoice", "args": "special"},
    }


def test_diff_keeps_only_changed_and_added_keys_and_refuses_a_dropped_key():
    base = {"cmds": {"0x00": "a", "0x01": "b"}, "size": 260, "pockets": {"ITEMS": 0, "BALLS": 1}}
    new = {"cmds": {"0x00": "a", "0x01": "b", "0x02": "c"}, "size": 268, "pockets": {"ITEMS": 0, "BALLS": 2}}
    assert gen.diff(base, new) == {"cmds": {"0x02": "c"}, "size": 268, "pockets": {"BALLS": 2}}
    with pytest.raises(ValueError, match="drops"):
        gen.diff(base, {"cmds": {"0x00": "a"}, "size": 260, "pockets": {}})


UPSTREAM, HNS = ROOT / ".scratch/exp1152", ROOT / ".scratch/hns"


@needs_gcc
@pytest.mark.skipif(not (UPSTREAM.is_dir() and HNS.is_dir()), reason="pinned source trees not in .scratch")
def test_committed_files_equal_a_fresh_run(tmp_path):
    gen.main([str(UPSTREAM), "--out", str(tmp_path / "base")])
    gen.main([str(HNS), "--game", "POKEMON_HNS", "--base", str(UPSTREAM), "--out", str(tmp_path / "patch")])
    fresh = sorted((tmp_path / "base").iterdir())
    assert [f.name for f in fresh] == sorted(f.name for f in (ROOT / "pipeline/rom/data").glob("*1_15_2*.json"))
    for f in fresh:
        assert f.read_text() == (ROOT / "pipeline/rom/data" / f.name).read_text(), f.name
    assert (tmp_path / "patch/engine_patch.json").read_text() == \
        (ROOT / "roms/pokemon-hns-79ee6df0/engine_patch.json").read_text()
