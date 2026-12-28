"""state.json: atomic snapshot of the live run for the UI and the comic writer."""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path

from pipeline.battle.seats import partner_slots
from pipeline.nuzlocke.rules import LIFTED, badge_count, cap_lifted, cap_segment, live_segments, unsure_cap


def write_state(dir, snapshot: dict) -> None:
    d = Path(dir)
    d.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=d, prefix=".state-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(snapshot, f, indent=1, ensure_ascii=False)
            f.write("\n")
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, d / "state.json")
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def _name(fn, i):
    try:
        return fn(i).name
    except Exception:
        return None


def _mon(m, tables) -> dict:
    if isinstance(m, dict):
        return {"bad_checksum": True}
    moves = [{"id": mv, "name": _name(tables.move, mv), "pp": pp}
             for mv, pp in zip(m.moves, m.pp) if mv]
    return {"species": m.species, "species_name": _name(tables.species, m.species),
            "nickname": m.nickname, "level": m.level, "hp": m.hp, "max_hp": m.max_hp,
            "status": m.status, "moves": moves}


def snapshot_from(state, profile, tables, extracted, goal, last_event_id, nuzlocke=None, extra=None, rules=None,
                  ledger=None) -> dict:
    """`extracted` = {"bosses": bosses.json, "areas": areas.json}.

    badges and money come from `state.badges` / `state.money` when the reader provides them,
    else null (null when the profile has no flags/money symbols); `badges` is the count, `badge_numbers` the list; level_cap is null when badges is null.
    """
    owned = getattr(state, "badges", None)
    badges = badge_count(state, ledger)    # the count the rules enforce: never above the run ledger's (D-133)
    money = getattr(state, "money", None)
    bosses = extracted.get("bosses") or {}
    # the ledger's trainer_battles move the cap through the league past the last badge
    segs = live_segments(bosses.get("segments"), state, badges)
    seg_args = (segs, rules, badges, bosses.get("bosses"))
    begun = getattr(ledger, "trainer_begun", None)
    seg = cap_segment(*seg_args, getattr(ledger, "trainer_battles", None), begun, owned)
    cap = (seg or {}).get("cap")
    key = f"{state.map_group}.{state.map_num}"
    area = next((a for a in (extracted.get("areas") or {}).get("areas") or []
                 if key in a.get("maps", [])), None)
    partner = partner_slots(getattr(state, "battle_format", None), state.party, ledger, getattr(state, "party_order", "team"))
    snap = {
        "frame": state.frame,
        "mode": state.mode,
        "map": [state.map_group, state.map_num],
        "area": area["id"] if area else None,
        "area_name": area.get("name") if area else None,
        "pos": [state.x, state.y],
        "party": [{**_mon(m, tables), **({"partner": True} if i in partner else {})} for i, m in enumerate(state.party)],
        "badges": badges,
        "badge_numbers": list(owned) if isinstance(owned, (list, tuple)) else None,
        "money": money,
        "goal": goal,
        "level_cap": cap,
        "last_event_id": last_event_id,
    }
    if unsure := unsure_cap(seg):
        snap["level_cap_unsure"] = unsure
    if teams := {t["boss"]: t["applies"] for s in segs for t in s.get("teams") or []}:
        snap["boss_teams"] = teams      # which team each such boss's script picks now (rules.team_applies)
    if cap_lifted(*seg_args, begun):
        snap["level_cap_lifted"] = LIFTED
    if nuzlocke is not None:
        snap["nuzlocke"] = nuzlocke
    for k, v in (extra or {}).items():
        if v is not None:
            snap[k] = v
    return snap
