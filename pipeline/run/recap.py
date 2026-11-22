"""recap: the run so far for a fresh player, read back from events.jsonl, the ledger and state.json. Read-only."""
from __future__ import annotations

import json
from pathlib import Path

from pipeline.nuzlocke import lookups
from pipeline.nuzlocke.ledger import RunLedger
from pipeline.nuzlocke.rules import load_rules
from pipeline.run.events import EventLog

CUT = 300


def _death(ex, ev, faints) -> str:
    d = ev["data"]
    c = d.get("cause") or {}
    hit = (faints.get(d.get("cause_event")) or {}).get("hit") or {}    # older deaths keep the hit only there
    att = (c.get("attacker") or {}).get("species") or hit.get("attacker")
    move = c.get("move") or hit.get("move")
    how = f"{att or 'unknown attacker'}'s {move or 'unknown move'}" if att or move else "cause unknown"
    by = "wild" if c.get("battle") == "wild" else (c.get("trainer") or "trainer") if c.get("battle") else "unknown battle"
    sp = (ex.species.get(d.get("species")) or {}).get("name") or "unknown species"
    return f"{d.get('nickname') or 'unnamed'} ({sp} Lv {d.get('level')}): {how}, {by} at {ev.get('map_name') or 'unknown'}"


def _cut(text: str, key: str) -> dict:
    """The full text stays in the log; the recap keeps CUT characters."""
    return {key: text[:CUT], **({"cut": True} if len(text) > CUT else {})}


def _area(ex, key: str) -> str:
    """An area key is "<area id>", "<area id>:<method>" (fishing and surfing counted apart) or "map:g.n" (no area)."""
    aid, _, method = key.partition(":")
    name = (ex.areas.get(aid) or {}).get("name")
    return (f"{name} ({method})" if method else name) if name else key


def recap(run_dir: Path, ex: lookups.Extracted, ledger: RunLedger, narrations: int = 5) -> dict:
    run_dir = Path(run_dir)
    evs = EventLog(run_dir / "events.jsonl").since(None)
    try:
        st = json.loads((run_dir / "state.json").read_text())
    except (OSError, ValueError):
        st = None
    faints = {e["id"]: e["data"] for e in evs if e["type"] == "faint"}
    answered = {e["data"].get("qid") for e in evs if e["type"] == "user_answer"}
    said = [e for e in evs if e["type"] == "narration"]
    notes = [e for e in said if e["data"].get("kind") == "note"]
    stories = [e for e in said if e["data"].get("kind", "story") == "story"]
    newest: dict[str, dict] = {}
    for e in reversed(notes):
        if e["data"].get("topic"):
            newest.setdefault(e["data"]["topic"], e)
    nb = lookups.next_boss(ex, ledger, None, load_rules(run_dir))
    boss = nb.get("boss")
    won = [t for _, t, o, _ in ledger.trainer_battles if o == "won"]
    pc = (st or {}).get("pc")
    return {
        "as_of": evs[-1]["id"] if evs else None,
        "where": st and {"area": st.get("area_name"), "map": st.get("map"), "pos": st.get("pos"), "mode": st.get("mode")},
        "party": st and [{"slot": i, "name": m.get("nickname"), "species": m.get("species_name"), "level": m.get("level"),
                          "hp": f"{m['hp']}/{m.get('max_hp')}" if m.get("hp") is not None else None} for i, m in enumerate(st.get("party") or [])],
        "pc": pc and {"boxes": {k: n for k, n in (pc.get("counts") or {}).items() if n},
                      "graveyard": (pc.get("graveyard") or {}).get("count")},
        "badges": nb.get("badges"),
        "level_cap": nb.get("cap"),
        "next_boss": boss and {"id": boss["id"], "name": boss["name"]},
        "dead": [_death(ex, e, faints) for e in evs if e["type"] == "death"],
        "areas_used": [_area(ex, k) for k in ledger.areas_used],
        "families_caught": len(ledger.families_caught),
        "trainers_beaten": {"count": len(won), "names": [t for t in won if t]},
        "open_questions": [{"qid": e["data"].get("qid"), "kind": e["data"].get("kind"),
                            **_cut(e["data"].get("question") or "", "question")} for e in evs if e["type"] == "user_help" and e["data"].get("qid") not in answered],
        "notes": [{"topic": t, "text": e["data"].get("text")} for t, e in list(newest.items())[:20]],
        "loose_notes": [{"text": e["data"].get("text")} for e in notes if not e["data"].get("topic")][-10:],
        "narrations": [{"id": e["id"], **_cut(e["data"]["text"], "text")}
                       for e in (stories[-narrations:] if narrations > 0 else [])],
    }
