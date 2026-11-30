"""cast.json: the run's Pokémon as a fold over events.jsonl, keyed by personality (hex). For the comic writer."""

from __future__ import annotations

import json
import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from pipeline.battle.state import NATURES
from pipeline.nuzlocke.ledger import mon_key

CAST_TYPES = ("battle_start", "battle_end", "battle_info", "turn", "catch", "gift", "nickname", "level_up", "move_learned",
              "evolution", "ko", "faint", "death", "pc_deposit", "pc_withdraw", "pc_move", "party_change", "tm_taught", "hatch",
              "rule_note", "moves_read")
LINKS = ("catch_named_in_box", "catch_seen_in_party")     # rule notes that give an unread catch its Pokémon


def how_died(c: dict, hit: dict | None = None) -> str:
    """What killed it, in words, without the battle: "Altaria's Aerial Ace", "its own Explosion", "cause unknown".
    `c` is a death's cause (engine _cause); `hit` the faint's hit, the only record older deaths keep."""
    hit = hit or {}
    att = (c.get("attacker") or {}).get("species") or hit.get("attacker")
    move = c.get("move") or hit.get("move")
    if c.get("self"):     # engine _cause: it hurt itself; self_kind "confusion" is the only kind with no move
        return "hurt itself in its confusion" if c.get("self_kind") == "confusion" else f"its own {move or 'unknown move'}"
    return f"{att or 'unknown attacker'}'s {move or 'unknown move'}" if att or move else "cause unknown"


def cause_text(cause: dict, hit: dict | None = None) -> str:
    """A death's cause for a reader: "Foe Altaria's Dragon Breath (Leader Winona)", "a wild Masquerain's Bubble Beam",
    "its own Double-Edge", "hurt itself in its confusion", "cause unknown"."""
    c = cause if isinstance(cause, dict) else {}      # the oldest logs and tests carry a bare string
    how = how_died(c, hit)
    a = c.get("attacker") or {}
    if c.get("self") or how == "cause unknown" or not a.get("species"):   # a display name ("Wild X") says it already
        return how
    foe = a.get("side") in (None, "foe")
    pre = "ally " if a.get("side") == "you" else {"trainer": "Foe ", "wild": "a wild "}.get(c.get("battle"), "") if foe else ""
    by = f" ({c['trainer']})" if foe and c.get("battle") == "trainer" and c.get("trainer") else ""
    return pre + how + by


def _key(p) -> str | None:
    return f"{p:08x}" if isinstance(p, int) else None


def _first(v):
    return v[0] if isinstance(v, list) and v else v if isinstance(v, str) else None


def _sprites(sprites, species) -> dict:
    s = ((sprites or {}).get("pokemon") or {}).get(str(species)) or {}
    return {"front": _first(s.get("front")), "back": _first(s.get("back")), "shiny": _first(s.get("shiny_front")),
            "icon": _first(s.get("icon"))}


def _status(ev_type, d) -> str:
    """Where a new mon is: a catch carries `in_party` (False = sent to the PC, None = not readable); a gift sent to the
    PC carries `where: "box"`; older logs have no such keys."""
    if ev_type == "catch" and "in_party" in d:
        return "party" if d["in_party"] else "benched" if d["in_party"] is False else "unknown"
    return "benched" if d.get("where") == "box" else "party"


def fold_cast(members: dict, events: list[dict], sprites: dict | None, move_name=None, shed=frozenset(),
              species_name=None, gender_of=None) -> dict:
    """Apply `events` (in order) to `members` in place; folding the log in pieces equals folding it whole.
    `move_name(id) -> str` turns the move ids some events carry (field learns, TMs) into names; `species_name(id)`
    likewise for species (older evolution events carry ids). `gender_of(personality, species) -> "M"|"F"|None` fills
    the gender a catch/gift left unread (older logs). `shed`: the Shedinja-type species (ledger.mon_key); an
    event with no species id goes to the personality's first member."""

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
        if m["gender"] is None and gender_of is not None and sp is not None:   # older logs: unread or absent
            try:    # None from gender_of = genderless: known
                m["gender"] = gender_of(d["personality"], sp)
                m["unknown"] = [x for x in m["unknown"] if x != "gender"]
            except Exception:  # noqa: BLE001 - no tables, or an id out of range: it stays unknown
                pass
        return m

    def moment(m, ev, kind, line):
        m["moments"].append({"event": ev["id"], "kind": kind, "line": line})

    def sp_name(v):
        if isinstance(v, int) and species_name is not None:
            try:
                return str(species_name(v))
            except Exception:  # noqa: BLE001 - no tables, or an id out of range: the id stays
                pass
        return v

    def joined(ev, d, t):
        m = new(ev, d)
        if m:
            lv = f" at level {d['level']}" if d.get("level") is not None else ""     # a gift sent to the PC: unread
            moment(m, ev, t, f"{'Caught' if t == 'catch' else 'Received'} {m['nickname'] or m['species']}{lv}")

    # shortcut: what waits for a later event (a name before its member, an unread catch before the note that links it,
    # a faint and its battle before the death) lives for this call only; the recorder folds a goal's events at once
    names: dict[str, str] = {}  # member key -> a nickname event's name that came before the member existed
    unread: dict[str, dict] = {}    # catch event id -> that catch event, its personality unread
    faints: dict[str, tuple] = {}   # faint event id -> (its data, the battle open at it or None)
    battle: dict | None = None      # the battle open in this piece: {id, kind, trainer}
    for ev in events:
        t, d = ev.get("type"), ev.get("data") or {}
        if t not in CAST_TYPES:
            continue
        if t in ("catch", "gift"):
            if t == "catch" and d.get("personality") is None:
                unread[ev["id"]] = ev
            joined(ev, d, t)
            continue
        if t == "rule_note" and d.get("note") in LINKS and d.get("personality") is not None:
            c = unread.pop(d.get("catch"), None)
            cd = (c or {}).get("data") or {}
            link = {**cd, "personality": d["personality"], "species": d.get("species", cd.get("species")),
                    "nickname": d.get("name"), "unknown": [*cd.get("unknown", []), *d.get("unknown", []),
                                                           *([] if cd.get("level") is not None else ["level"])]}
            if d.get("note") == "catch_named_in_box":
                link["in_party"] = False
            joined(c or {"id": d.get("catch") or ev["id"], "type": "catch"}, link, "catch")   # its catch: an earlier call
            continue
        if t == "rule_note" and d.get("note") == "temporary_party":     # lent Pokémon are never ours; ours are away
            for x in d.get("removed") or []:
                m = members.get(key(x))
                if m and m["status"] != "dead":
                    m["status"] = "away"
            continue
        if t == "battle_info":
            if battle and battle["id"] == d.get("battle_start") and d.get("trainer"):
                battle["trainer"] = d["trainer"]
            if d.get("trainer"):    # the trainer fight it names began at its battle_start: ids sort in log order
                for m in members.values():
                    for x in m["moments"]:
                        if x["kind"] == "first_battle" and x["line"] == "First battle: trainer fight" \
                                and x["event"] >= str(d.get("battle_start")):
                            x["line"] = f"First battle: {d['trainer']} fight"
            continue
        if t == "battle_end":
            battle = None
            continue
        def appeared(x):  # only a mon that was out gets a first battle
            m = members.get(key(x))
            if m and not any(k["kind"] == "first_battle" for k in m["moments"]):
                moment(m, ev, "first_battle", f"First battle: {d.get('trainer') or d.get('kind') or 'a'} fight")

        if t == "battle_start":
            battle = {"id": ev["id"], "kind": d.get("kind"), "trainer": d.get("trainer")}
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
                if m and m["status"] == "party":   # "away" (lent out) stays: it is not in the PC
                    m["status"] = "benched"
            continue
        if t == "faint":
            faints[ev["id"]] = (d, battle and dict(battle))
        m = members.get(key({**(d.get("target") or {}), "personality": d.get("personality")} if t == "faint" else d))
        if m is None:
            if t == "nickname" and key(d) is not None and d.get("name"):
                names[key(d)] = d["name"]
            continue
        # a member still unnamed takes the name any of its events carries (death, PC moves; a level-up's text name)
        said = d.get("nickname") if t != "hatch" else None
        said = said or (d.get("mon") if t in ("level_up", "move_learned") else None)
        if not m["nickname"] and isinstance(said, str) and said.strip():
            m["nickname"] = said
        if t == "nickname":
            m["nickname"] = d.get("name")
        elif t == "level_up":
            m["level"] = d.get("level", m["level"])
        elif t == "moves_read":     # the party's moves as read: what no event named (a move tutor, a test cheat)
            m["moves"] = list(d.get("moves") or [])
        elif t in ("move_learned", "tm_taught"):
            mv, forgot = mv_name(d.get("learned") or d.get("move"), m), mv_name(d.get("forgot"), m)
            if forgot in m["moves"]:
                m["moves"].remove(forgot)
            if mv is not None and mv not in m["moves"]:
                m["moves"].append(mv)
        elif t == "evolution" and d.get("decision") != "cancel":
            to = d.get("to_species")
            frm, to_name = sp_name(d.get("from")), sp_name(d.get("to") if d.get("to") is not None else to)
            # the game renames a Pokémon that carries its species name; an evolution the log missed leaves the old
            # name only in the member's species
            was = {str(x).casefold() for x in (frm, sp_name(m["species"])) if isinstance(x, str)}
            if m["nickname"] and m["nickname"].casefold() in was and isinstance(to_name, str):
                m["nickname"] = to_name
            if to is None:  # the recorder could not read it from the party either
                m["unknown"].append("species")
            else:
                m["species"] = to
                m["species_history"].append({"species": to, "event": ev["id"]})
                m["sprites"] = _sprites(sprites, to)
            moment(m, ev, "evolution", f"Evolved from {frm} into {to_name}")
        elif t == "hatch":
            m["nickname"] = d.get("nickname") or None     # the Egg's placeholder name was never its own
            moment(m, ev, "hatch", "Hatched from its Egg")
        elif t == "faint":
            moment(m, ev, "faint", "Fainted")
        elif t == "death":
            m["status"] = "dead"
            moment(m, ev, "death", "Died: " + cause_text(*_by_faint(d, faints.get(d.get("cause_event")))))
        elif t in ("pc_deposit", "pc_move") and m["status"] != "dead":
            m["status"] = "benched"
        elif t == "pc_withdraw" and m["status"] != "dead":
            m["status"] = "party"
    return members


def _by_faint(death: dict, seen: tuple | None) -> tuple[dict, dict | None]:
    """A death's cause with its battle taken from the faint it names (`cause_event`), never from the battle open when
    the death is written (a grind writes it after the next battle's start). `seen`: (faint data, the battle open at
    it, or None when the battle began before the events read). Old causes keep their hit only on the faint."""
    c = death.get("cause") if isinstance(death.get("cause"), dict) else {}
    if seen is None:
        return c, None
    f, b = seen
    kind, trainer = (b["kind"], b["trainer"] or f.get("trainer")) if b else (f.get("battle_kind"), f.get("trainer"))
    hit = f.get("hit") if isinstance(f.get("hit"), dict) else None
    return ({**c, "battle": kind, "trainer": trainer if kind == "trainer" else None} if kind else c), hit


def build_cast(events: list[dict], sprites: dict | None, run: str | None = None, members: dict | None = None,
               move_name=None, shed=frozenset(), species_name=None, gender_of=None) -> dict:
    members = fold_cast({} if members is None else members, events, sprites, move_name, shed, species_name, gender_of)
    return {"run": run, "updated": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "members": members}


def write_cast(run_dir, events: list[dict], sprites: dict | None, members: dict | None = None, move_name=None,
               shed=frozenset(), species_name=None, gender_of=None) -> Path:
    """`members`: a fold kept by the caller; `events` are then only the ones it has not seen yet."""
    d = Path(run_dir)
    d.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=d, prefix=".cast-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(build_cast(events, sprites, d.name, members, move_name, shed, species_name, gender_of), f, indent=1, ensure_ascii=False)
            f.write("\n")
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, d / "cast.json")
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise
    return d / "cast.json"
