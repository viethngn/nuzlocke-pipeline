"""`nuz check-log`: is a run's events.jsonl complete enough for the comic writer? Meant for runs made after M5d."""

from __future__ import annotations

import json
from pathlib import Path

from pipeline.nuzlocke.engine import _load
from pipeline.nuzlocke.families import shedinja_species
from pipeline.nuzlocke.ledger import mon_key
from pipeline.run.cast import build_cast

PERSONALITY_TYPES = ("catch", "gift", "nickname", "level_up", "move_learned", "evolution", "ko", "faint")
MOMENT_TYPES = ("ko", "faint", "faint_unknown")
SHOT_TYPES = (*MOMENT_TYPES, "death", "evolution", "badge", "battle_start", "battle_end")


def _present(d: dict, k: str) -> bool:
    """A field counts as present when it has a value or is named in the event's `unknown`."""
    return d.get(k) is not None or k in (d.get("unknown") or [])


def check_log(run_dir) -> list[dict]:
    run_dir = Path(run_dir)
    events, bad = [], []
    # split on "\n" only: events are written with ensure_ascii=False, so U+2028/U+0085 appear raw (splitlines breaks them)
    for n, line in enumerate((run_dir / "events.jsonl").read_text(encoding="utf-8", errors="replace").split("\n"), 1):
        try:
            e = json.loads(line)
        except ValueError:
            e = None
        if isinstance(e, dict) and "id" in e:
            events.append(e)
        elif line.strip():
            bad.append(n)
    gaps: list[dict] = [{"kind": "unreadable_event_line", "event": "", "detail": f"events.jsonl line {n} is not an event"}
                        for n in bad]

    def gap(kind, e, detail):
        gaps.append({"kind": kind, "event": e.get("id") if isinstance(e, dict) else e, "detail": detail})

    # roms/<rom>/runs/<run>: the ROM's species data, as RulesEngine reads it; none -> no Shedinja keys (old behaviour)
    shed = shedinja_species(_load(run_dir.parent.parent / "extracted" / "species.json") or {})
    deaths = [e for e in events if e["type"] == "death"]
    dead_keys = {mon_key(x["data"].get("personality"), x["data"].get("species"), shed) for x in deaths} - {None}
    battle = None  # [start event, saw a faint, saw hits]

    def close():
        if battle and battle[1] and not battle[2]:
            gap("battle_without_hits", battle[0], "the battle text shows a faint but no turn carries hits")

    for e in events:
        t, d = e["type"], e.get("data") or {}
        if t == "battle_start":
            close()
            battle = [e, False, False]
        elif t == "battle_end":
            close()
            battle = None
        elif t == "turn" and battle:
            battle[1] |= "fainted" in (d.get("text") or "")
            battle[2] |= bool(d.get("hits"))
        if t in PERSONALITY_TYPES and not _present(d, "personality"):
            gap("missing_personality", e, f"{t} has no personality")
        if t in MOMENT_TYPES:
            need = ["hit", "target", "turn", "battle_kind"]
            if d.get("battle_kind") == "trainer":
                need.append("trainer")
            if (d.get("hit") or {}).get("source") in (None, "move"):  # residual damage (poison, weather, ...) has no attacker
                need.append("attacker")
            miss = [k for k in need if not _present(d, k)]
            if miss:
                gap("moment_missing_field", e, f"{t} lacks {', '.join(miss)}")
            hit = d.get("hit") or {}
            if "attacker" not in miss and (hit.get("source") in (None, "move") or "cause" in (hit.get("unknown") or [])) and (
                    not hit.get("move") or (d.get("attacker") is None and not hit.get("attacker"))):
                gap("moment_unattributed", e, f"{t} from a move (or an unknown cause) names no "
                                              f"{'move' if not hit.get('move') else 'attacker'}")
            # shortcut: only fatal hits carry a prediction; record it on every hit if a non-fatal miss ever matters.
            pred, max_hp = d.get("prediction"), (d.get("target") or {}).get("max_hp")
            keys = ("crit_could_be_up_to", "critMaxPct", "could_be_up_to", "maxPct") if hit.get("crit") \
                else ("could_be_up_to", "maxPct")
            # the top of every number the row showed: its bound, the doubled hit on a hidden target, a growing move's
            # next power, a spread move's full number
            # a foe's row shows its next hit: grows_to (a chain's top step) and the doubled hit are no bound on it
            shown, ours = [], hit.get("side") != "foe"
            if isinstance(pred, dict):
                x2 = pred.get("x2_if_you_move_first") if ours else None
                shown = [pred.get(k) for k in (*keys, *(("grows_to",) if ours else ()))] + \
                    ([x2.get(k) for k in keys] if isinstance(x2, dict) else []) + \
                    [v[-1] for k in ("fullPct", *(("fullPct_x2_if_you_move_first",) if ours else ()))
                     if isinstance(v := pred.get(k), list) and v]
            top = max((x for x in shown if isinstance(x, (int, float))), default=None)
            dmg = hit.get("damage")
            if top is not None and isinstance(max_hp, int) and isinstance(dmg, int) and dmg > top * max_hp / 100 + 1:
                whose = {"you": "our", "foe": "the foe's"}.get(hit.get("side"), "an unknown side's")
                gap("hit_above_preview", e, f"{whose} {hit.get('move')} hit for {dmg} HP; the preview's top was {top}% "
                                            f"of {max_hp} HP ({top * max_hp / 100:.0f} HP)")
        if t == "faint" and mon_key(d.get("personality"), (d.get("target") or {}).get("species_id"), shed) not in dead_keys \
                and not any(x["data"].get("cause_event") == e["id"] for x in deaths):
            gap("faint_without_death", e, "no death event follows this faint")
        if t in SHOT_TYPES or e.get("shot") is not None or e.get("shot_error"):
            if e.get("shot_error"):
                gap("missing_shot_file", e, f"shot failed: {e['shot_error']}")
            elif not e.get("shot") and t in SHOT_TYPES:
                gap("missing_shot_file", e, f"{t} has no shot")
            elif e.get("shot") and not (run_dir / e["shot"]).is_file():
                gap("missing_shot_file", e, f"{e['shot']} is not on disk")
        if t == "map_enter" and d.get("first_visit") and not e.get("shot") and not e.get("shot_error"):
            gap("map_without_first_shot", e, f"first visit to {e.get('map_name') or d.get('to')} has no shot")
    close()

    state_f = run_dir / "state.json"
    if state_f.is_file():
        try:
            state = json.loads(state_f.read_text(encoding="utf-8"))
            if not isinstance(state, dict):
                raise ValueError("not an object")
        except (OSError, ValueError) as err:
            gap("unreadable_state", "", f"state.json cannot be read: {err}")
            return gaps
        # shortcut: state.json holds no PC members and no personalities, so only the party is compared, by species+nickname
        party = [dict(m) for m in state.get("party") or [] if isinstance(m, dict)]
        members = build_cast(events, None, shed=shed)["members"]

        def take(m):
            hit = next((p for p in party if p.get("species") == m["species"]
                        and (m["nickname"] is None or p.get("nickname") == m["nickname"])), None)
            if hit is not None:
                party.remove(hit)
            return hit
        for k, m in members.items():
            if m["status"] == "party" and take(m) is None:
                gap("cast_out_of_step", m["met"]["event"], f"{m['nickname'] or m['species']} ({k}) is in the party in cast.json but not in state.json")
        for m in members.values():      # the dead stay in the party until buried (a white-out even revives them)
            if m["status"] == "dead":
                take(m)
        for p in party:
            gap("cast_out_of_step", state.get("last_event_id") or "", f"{p.get('nickname') or p.get('species')} is in state.json's party but not in the cast")
    return gaps
