"""recap: the run so far for a fresh player, read back from events.jsonl, the ledger and state.json. Read-only."""
from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

from pipeline.nuzlocke import lookups
from pipeline.nuzlocke.ledger import RunLedger
from pipeline.nuzlocke.rules import load_rules
from pipeline.run.cast import how_died
from pipeline.run.events import EventLog

# the recap is read by an LLM: these keep it at most about 10,000 characters (tests/test_recap.py worst case)
CUT = 150               # an open question or a story narration
QUESTIONS = 5           # the newest open questions
NOTE_TOPICS, NOTE_CHARS = 20, 4000      # the newest topics, whole, while their texts add up to NOTE_CHARS
TRAINER_NAMES = 10      # the last names of beaten trainers (the count stays whole)


def _death(ex, ev, faints) -> str:
    """`faints`: faint event id -> (its data, the battle open at it: {kind, trainer} or None). The battle is the one
    its `cause_event` sat in, never the one open when the death was written (a grind writes it after the next start)."""
    d = ev["data"]
    c = d.get("cause") if isinstance(d.get("cause"), dict) else {}
    f, b = faints.get(d.get("cause_event")) or ({}, None)
    how = how_died(c, f.get("hit") or {})    # older deaths keep the hit only on the faint
    kind, trainer = (b or {}).get("kind") or f.get("battle_kind"), (b or {}).get("trainer") or f.get("trainer")
    if not kind:        # no faint read: the cause as the engine wrote it
        kind, trainer = c.get("battle"), c.get("trainer")
    by = "wild" if kind == "wild" else (trainer or "trainer") if kind else "unknown battle"
    sp = (ex.species.get(d.get("species")) or {}).get("name") or "unknown species"
    return f"{d.get('nickname') or 'unnamed'} ({sp} Lv {d.get('level')}): {how}, {by} at {ev.get('map_name') or 'unknown'}"


def _cut(text: str, key: str, n: int) -> dict:
    """The full text stays in the log; the recap keeps n characters."""
    return {key: text[:n], **({"cut": True} if len(text) > n else {})}


def _area(ex, key: str) -> str:
    """An area key is "<area id>", "<area id>:<method>" (fishing and surfing counted apart) or "map:g.n" (no area)."""
    aid, _, method = key.partition(":")
    name = (ex.areas.get(aid) or {}).get("name")
    return (f"{name} ({method})" if method else name) if name else key


def recap(run_dir: Path, ex: lookups.Extracted, ledger: RunLedger, narrations: int = 5, state=None) -> dict:
    run_dir = Path(run_dir)
    evs = EventLog(run_dir / "events.jsonl").since(None)
    try:
        st = json.loads((run_dir / "state.json").read_text())
    except (OSError, ValueError):
        st = None
    faints, battle = {}, None
    for e in evs:
        t, d = e["type"], e.get("data") or {}
        if t == "battle_start":
            battle = {"id": e["id"], "kind": d.get("kind"), "trainer": d.get("trainer")}
        elif t == "battle_info" and battle and d.get("battle_start") == battle["id"] and d.get("trainer"):
            battle["trainer"] = d["trainer"]
        elif t == "battle_end":
            battle = None
        elif t == "faint":
            faints[e["id"]] = (d, battle)
    answered = {e["data"].get("qid") for e in evs if e["type"] == "user_answer"}
    said = [e for e in evs if e["type"] == "narration"]
    notes = [e for e in said if e["data"].get("kind") == "note"]
    stories = [e for e in said if e["data"].get("kind", "story") == "story"]
    newest: dict[str, dict] = {}
    for e in reversed(notes):
        if e["data"].get("topic"):
            newest.setdefault(e["data"]["topic"], e)
    # the owned badge numbers (a free gym order, D-539), only while state.json is level with the log's count
    owned = (st or {}).get("badge_numbers")
    owned = SimpleNamespace(badges=owned, boss_teams=st.get("boss_teams") or {}) if isinstance(owned, list) and len(owned) == ledger.badges else None
    # the log holds no badge yet but the game reads some: unknown, not 0
    unconfirmed = bool(getattr(state, "badges", None)) and lookups.badge_count(state, ledger) is None
    nb = lookups.next_boss(ex, ledger, state if unconfirmed else owned, load_rules(run_dir))
    boss = nb.get("boss")
    won = [t for _, t, o, _ in ledger.trainer_battles if o == "won"]
    names = [t for t in won if t]
    asked = [e for e in evs if e["type"] == "user_help" and e["data"].get("qid") not in answered]
    pc = (st or {}).get("pc")
    party = (st or {}).get("party") or []
    team = (st or {}).get("team")
    # state.json's party has no personality; its `team` (written with it) marks the dead by mon key, slot by slot. A
    # slot without it (no team, a bad checksum) and the unusable (gifts after their area was used, D-177: never fielded)
    # are matched by name and say so; a name more than one Pokémon carries is "ambiguous", never a guess
    team = team if isinstance(team, list) and len(team) == len(party) else []
    dead = {e["data"].get("nickname") for e in evs if e["type"] == "death"} - {None}
    unusable = {(m.get("species"), m.get("nickname")) for k, m in ledger.party_mons.items() if k in ledger.unusable}
    owned = [(m.get("species"), m.get("nickname")) for m in ledger.party_mons.values()]
    in_party = [m.get("nickname") for m in party]

    def shown(nick, species) -> str:       # the name the game shows: an unnamed Pokémon carries its species name
        return str(nick or (ex.species.get(species) or {}).get("name") or "").casefold()
    holders: dict[str, set] = {}           # a shown name -> the keys (the cast's) of every Pokémon the log gave it
    for k, m in ledger.party_mons.items():
        holders.setdefault(shown(m.get("nickname"), m.get("species")), set()).add(k)
    for e in evs:
        if e["type"] == "death":
            holders.setdefault(shown(e["data"].get("nickname"), e["data"].get("species")), set()).add(ledger.key(e["data"]))

    def flags(i, m) -> dict:
        if team and isinstance(team[i], dict) and team[i].get("partner"):
            return {"partner": True}
        name, slot = m.get("nickname"), team[i] if team and isinstance(team[i], dict) and "dead" in team[i] else None
        out = {}
        if slot is not None:
            out = {"dead": True} if slot["dead"] else {}
        elif name in dead:
            many = max(len(holders.get(shown(name, m.get("species"))) or ()), in_party.count(name)) > 1
            out = {"dead": "ambiguous" if many else True, "matched_by": "name"}
        if slot is not None and "unusable" in slot:
            out |= {"unusable": True} if slot["unusable"] else {}
        elif (m.get("species"), name) in unusable:
            out |= {"unusable": "ambiguous" if owned.count((m.get("species"), name)) > 1 else True, "matched_by": "name"}
        return out
    kept, used = [], 0
    for t, e in list(newest.items())[:NOTE_TOPICS]:     # newest topics whole, never a note cut
        used += len(e["data"].get("text") or "")
        if used > NOTE_CHARS:
            break
        kept.append({"topic": t, "text": e["data"].get("text")})
    out = {
        "as_of": evs[-1]["id"] if evs else None,
        "state_as_of": st and st.get("last_event_id"),
        "where": st and {"area": st.get("area_name"), "map": st.get("map"), "pos": st.get("pos"), "mode": st.get("mode")},
        "party": st and [{"slot": i, "name": m.get("nickname"), "species": m.get("species_name"), "level": m.get("level"),
                          "hp": f"{m['hp']}/{m.get('max_hp')}" if m.get("hp") is not None else None,
                          **flags(i, m)}
                         for i, m in enumerate(party)],
        "pc": pc and {"boxes": {k: n for k, n in (pc.get("counts") or {}).items() if n},
                      "graveyard": (pc.get("graveyard") or {}).get("count")},
        "badges": nb.get("badges"),
        **({"badges_note": nb["error"]} if unconfirmed else {}),
        "level_cap": nb.get("cap"),
        **({"level_cap_lifted": nb["cap_lifted"]} if nb.get("cap_lifted") else {}),
        **({"level_cap_unsure": nb["cap_unsure"]} if nb.get("cap_unsure") else {}),
        "next_boss": boss and {"id": boss.get("id") or [s["id"] for s in boss["sheets"]], "name": boss["name"]},
        "dead": [_death(ex, e, faints) for e in evs if e["type"] == "death"],
        "areas_used": [_area(ex, k) for k in ledger.areas_used],
        "families_caught": len(ledger.families_caught),
        "trainers_beaten": {"count": len(won), "names": names[-TRAINER_NAMES:],
                            **({"names_left_out": len(names) - TRAINER_NAMES} if len(names) > TRAINER_NAMES else {}),
                            # battles won whose trainer name the log does not hold
                            **({"names_unknown": len(won) - len(names)} if len(won) > len(names) else {})},
        "open_questions": [{"qid": e["data"].get("qid"), "kind": e["data"].get("kind"),
                            **_cut(e["data"].get("question") or "", "question", CUT)} for e in asked[-QUESTIONS:]],
        "notes": kept,
        "narrations": [{"id": e["id"], **_cut(e["data"]["text"], "text", CUT)}
                       for e in (stories[-narrations:] if narrations > 0 else [])],
    }
    if len(asked) > QUESTIONS:
        out["questions_left_out"] = len(asked) - QUESTIONS
    if len(kept) < len(newest):
        out["notes_left_out"] = len(newest) - len(kept)
    return out
