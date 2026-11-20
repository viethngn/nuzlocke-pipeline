"""cast.json: the run's Pokémon as a fold over events.jsonl, keyed by personality (hex). For the comic writer."""

from __future__ import annotations

import json
import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from pipeline.battle.state import NATURES
from pipeline.nuzlocke.ledger import mon_key

CAST_TYPES = ("battle_start", "turn", "catch", "gift", "nickname", "level_up", "move_learned", "evolution", "ko", "faint", "death",
              "pc_deposit", "pc_withdraw", "pc_move", "party_change", "tm_taught", "hatch")


def _key(p) -> str | None:
    return f"{p:08x}" if isinstance(p, int) else None


def _first(v):
    return v[0] if isinstance(v, list) and v else v if isinstance(v, str) else None


def _sprites(sprites, species) -> dict:
    s = ((sprites or {}).get("pokemon") or {}).get(str(species)) or {}
    return {"front": _first(s.get("front")), "back": _first(s.get("back")), "shiny": _first(s.get("shiny_front")),
            "icon": _first(s.get("icon"))}


def _status(ev_type, d) -> str:
    """Where a new mon is: a catch carries `in_party` (False = sent to the PC, None = not readable); older logs
    and gifts, which always land in the party, have no such key."""
    if ev_type == "catch" and "in_party" in d:
        return "party" if d["in_party"] else "benched" if d["in_party"] is False else "unknown"
    return "party"


def fold_cast(members: dict, events: list[dict], sprites: dict | None, move_name=None, shed=frozenset()) -> dict:
    """Apply `events` (in order) to `members` in place; folding the log in pieces equals folding it whole.
    `move_name(id) -> str` turns the move ids some events carry (field learns, TMs) into names. `shed`: the
    Shedinja-type species (ledger.mon_key); an event with no species id goes to the personality's first member."""

    def key(d) -> str | None:  # a battle snapshot (faint target, ko attacker) has its numeric id in species_id
        return _key(mon_key(d.get("personality"), d.get("species_id", d.get("species")), shed))

    def mv_name(v, m):
        """A move as its name; an id that cannot be named stays as the id's string, and the member says moves unknown."""
        if not isinstance(v, int):
            return v
        try:
            return str(move_name(v))
        except Exception:  # noqa: BLE001 - no tables, or an id out of range
            if m is not None and "moves" not in m["unknown"]:
                m["unknown"].append("moves")
            return str(v)

    def new(ev, d) -> dict | None:
        k = key(d)
        if k is None:
            return None
        sp = d.get("species")
        # an older log may name the mon before its catch: a catch/gift with no name never erases a known one
        nick = d.get("nickname") or names.pop(k, None) or (members.get(k) or {}).get("nickname")
        m = members[k] = {
            "nickname": nick, "species": sp, "species_history": [{"species": sp, "event": ev["id"]}],
            "nature": d.get("nature") or NATURES[d["personality"] % 25],   # older logs carry no nature
            "gender": d.get("gender"), "shiny": d.get("shiny"),
            "met": {"area": ev.get("town") or ev.get("map_name") or d.get("area_id"), "level": d.get("level"), "ball": d.get("ball"),
                    "event": ev["id"]},
            "status": _status(ev["type"], d), "level": d.get("level"), "moves": list(d.get("moves") or []), "kos": 0,
            "unknown": [*d.get("unknown", []), *(["ball"] if d.get("ball") is None else [])],
            "sprites": _sprites(sprites, sp), "moments": []}
        m["moves"] = [mv_name(x, m) for x in m["moves"]]
        return m

    def moment(m, ev, kind, line):
        m["moments"].append({"event": ev["id"], "kind": kind, "line": line})

    # shortcut: a name waiting for its member lives for this call only; the recorder folds a goal's events at once
    names: dict[str, str] = {}  # member key -> a nickname event's name that came before the member existed
    for ev in events:
        t, d = ev.get("type"), ev.get("data") or {}
        if t not in CAST_TYPES:
            continue
        if t in ("catch", "gift"):
            m = new(ev, d)
            if m:
                moment(m, ev, t, f"{'Caught' if t == 'catch' else 'Received'} {m['nickname'] or m['species']}"
                                 f" at level {d.get('level')}")
            continue
        def appeared(x):  # only a mon that was out gets a first battle
            m = members.get(key(x))
            if m and not any(k["kind"] == "first_battle" for k in m["moments"]):
                moment(m, ev, "first_battle", f"First battle: {d.get('trainer') or d.get('kind') or 'a'} fight")

        if t == "battle_start":
            lead = next((x for x in d.get("party") or [] if (x.get("hp") or 0) > 0), None)
            appeared(lead or {})
            continue
        if t == "turn":
            appeared({"personality": d.get("active")})
            for p in (d.get("actives") or {}).values():     # a double battle: every position of ours
                appeared({"personality": p})
            continue
        if t == "ko":
            m = members.get(key(d.get("attacker") or {}))
            if m:
                m["kos"] += 1
                moment(m, ev, "ko", f"KO'd {(d.get('target') or {}).get('nickname') or (d.get('target') or {}).get('species') or 'a foe'}")
            continue
        if t == "party_change":
            for x in d.get("added") or []:
                m = members.get(key(x))
                if m and m["status"] != "dead":
                    m["status"] = "party"
            for x in d.get("removed") or []:
                m = members.get(key(x))
                if m and m["status"] == "party":
                    m["status"] = "benched"
            continue
        m = members.get(key({**(d.get("target") or {}), "personality": d.get("personality")} if t == "faint" else d))
        if m is None:
            if t == "nickname" and key(d) is not None and d.get("name"):
                names[key(d)] = d["name"]
            continue
        if t == "nickname":
            m["nickname"] = d.get("name")
        elif t == "level_up":
            m["level"] = d.get("level", m["level"])
        elif t in ("move_learned", "tm_taught"):
            mv, forgot = mv_name(d.get("learned") or d.get("move"), m), mv_name(d.get("forgot"), m)
            if forgot in m["moves"]:
                m["moves"].remove(forgot)
            if mv is not None and mv not in m["moves"]:
                m["moves"].append(mv)
        elif t == "evolution" and d.get("decision") != "cancel":
            to = d.get("to_species")
            if to is None:  # the recorder could not read it from the party either
                m["unknown"].append("species")
            else:
                m["species"] = to
                m["species_history"].append({"species": to, "event": ev["id"]})
                m["sprites"] = _sprites(sprites, to)
            moment(m, ev, "evolution", f"Evolved from {d.get('from')} into {d.get('to')}")
        elif t == "hatch":
            moment(m, ev, "hatch", "Hatched from its Egg")
        elif t == "faint":
            moment(m, ev, "faint", "Fainted")
        elif t == "death":
            m["status"] = "dead"
            moment(m, ev, "death", f"Died: {d.get('cause')}")
        elif t in ("pc_deposit", "pc_move") and m["status"] != "dead":
            m["status"] = "benched"
        elif t == "pc_withdraw" and m["status"] != "dead":
            m["status"] = "party"
    return members


def build_cast(events: list[dict], sprites: dict | None, run: str | None = None, members: dict | None = None,
               move_name=None, shed=frozenset()) -> dict:
    members = fold_cast({} if members is None else members, events, sprites, move_name, shed)
    return {"run": run, "updated": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "members": members}


def write_cast(run_dir, events: list[dict], sprites: dict | None, members: dict | None = None, move_name=None,
               shed=frozenset()) -> Path:
    """`members`: a fold kept by the caller; `events` are then only the ones it has not seen yet."""
    d = Path(run_dir)
    d.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=d, prefix=".cast-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(build_cast(events, sprites, d.name, members, move_name, shed), f, indent=1, ensure_ascii=False)
            f.write("\n")
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, d / "cast.json")
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise
    return d / "cast.json"
