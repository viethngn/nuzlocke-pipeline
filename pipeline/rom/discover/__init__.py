"""RAM discovery package. Public API is re-exported here so ``pipeline.rom.discover`` imports
keep working after the split into core / m1 / map / dialogue / runner."""

from pipeline.rom.discover.core import (  # noqa: F401
    ALL_STEPS, CHUNK, EXTRA_STEPS, EWRAM, EWRAM_IWRAM, IDLE_FRAMES, IWRAM, M1_STEPS, PENDING_M2,
    PENDING_NOTES, PRESSING_STEPS, ROM_RANGE, SETTLE_FRAMES, Ask, Found, Snapshot, _read, _u32, _vanilla,
    diff_candidates, find_party, find_pointers_to, merge_profile, render_report, snapshot,
    step_dir, _valid_mon, _fmt,
)
from pipeline.rom.discover.battle import (  # noqa: F401
    BattleMonMatch, find_ball_slots, find_battle_mons, find_battle_text,
    find_battle_type_flags, choose_controller, find_controller_signature, find_cursor_byte, step_bag,
    step_battle_ram, step_trainer,
)
from pipeline.rom.discover.m1 import (  # noqa: F401
    _axis_pass, pick_gmain, step_battle, step_location, step_party, step_position,
    step_saveblock1, step_saveblock2,
)
from pipeline.rom.discover.map import (  # noqa: F401
    FOLLOWER_LOCAL_ID, GAMEPLAY_OBJ_FLAGS_ACTIVE, GAMEPLAY_OBJ_FLAGS_PLAYER, MAP_OFFSET,
    MAP_SYMBOLS, OBJ_SIZE, OBJ_SLOTS, OBJECT_SYMBOLS, find_backup_layout, find_map_header,
    find_object_events, find_player_object, step_map, step_objects,
)
from pipeline.rom.discover.dialogue import (  # noqa: F401
    DIALOGUE_SYMBOLS, GOOD_BG, PC_PHRASE, PICK_NEAR, TEXT_GAP, WINDOW_BYTES, WINDOW_COUNT,
    _fmt_cands, _pick, _player_name, _record, find_lock_byte, find_menu_cursor,
    find_text_buffer, find_windows, menu_struct_ok, step_dialogue,
)
from pipeline.rom.discover.flags import (  # noqa: F401
    find_flag_array, find_money, step_flags,
)
from pipeline.rom.discover.learn_move import step_learn_move  # noqa: F401
from pipeline.rom.discover.runner import discover, run_discovery  # noqa: F401
from pipeline.rom.discover.field_menus import step_field_menus  # noqa: F401
