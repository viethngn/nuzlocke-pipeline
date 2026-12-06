#!/usr/bin/env python3
"""Read Nuzlocke run logs (events.jsonl) into short story lines.

record.py RUN_DIR [RUN_DIR ...] [--from ID] [--until ID] [--kinds a,b] [--about X]
record.py RUN_DIR [RUN_DIR ...] --state-at ID     (the team at that event, as JSON)
record.py RUN_DIR [RUN_DIR ...] --graveyard       (one line per death)
"""
import argparse
import json
import os
import sys
from functools import lru_cache
from pathlib import Path

GROUPS = {
    "outcome": frozenset({"gift", "catch", "nickname", "evolution", "death", "badge", "whiteout", "run_end"}),
    "drama": frozenset({"turn", "ko", "battle_item", "item_used"}),
    "scene": frozenset({"dialogue", "map_enter"}),
    "mood": frozenset({"narration"}),
}


def load_runs(run_dirs):
    events = []
    for run_dir in map(Path, run_dirs):
        with open(run_dir / "events.jsonl", encoding="utf-8") as f:
            for n, raw in enumerate(f, 1):
                if raw.strip():
                    try:
                        ev = json.loads(raw)
                    except json.JSONDecodeError as e:
                        raise ValueError(f"{run_dir / 'events.jsonl'} line {n}: bad JSON ({e.msg})") from None
                    ev["run"] = run_dir.name
                    ev["run_dir"] = str(run_dir)
                    ev["qid"] = f"{run_dir.name}:{ev['id']}" if len(run_dirs) > 1 else ev["id"]
                    events.append(ev)
    return events


def group_of(ev):
    t = ev.get("type")
    if t == "map_enter" and not (ev.get("data") or {}).get("first_visit"):
        return None
    return next((g for g, types in GROUPS.items() if t in types), None)


@lru_cache(maxsize=None)
def _species_file(path):
    try:
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    return {int(k): (v["name"] if isinstance(v, dict) else v) for k, v in raw.items()}


def species_path(run_dir):
    return Path(run_dir).parent.parent / "extracted" / "species.json"


def species_names(run_dir):
    return dict(_species_file(str(species_path(run_dir))))


def resolve(ref, events):
    runs = list(dict.fromkeys(e["run"] for e in events))
    if ":" not in ref and len(runs) > 1:
        raise ValueError(f"bare id {ref!r} is ambiguous across runs {', '.join(runs)}; use <run>:{ref}")
    for i, ev in enumerate(events):
        if ev["qid"] == ref:
            return i
    raise ValueError(f"unknown id {ref!r} in runs {', '.join(runs)}")


def _sp(value, names):
    """A species field: int id -> name or #id; a string is already a name."""
    if value is None:
        return "?"
    return names.get(value, f"#{value}") if isinstance(value, int) else str(value)


def _mon(d, names):
    nick = d.get("nickname") or d.get("name") or d.get("mon")
    sp = _sp(d.get("species"), names) if d.get("species") is not None else None
    who = f"{nick} ({sp})" if nick and sp and nick != sp else (nick or sp or "?")
    return f"{who} Lv{d['level']}" if d.get("level") is not None else who


def _killer(cause, names):
    """Who killed a mon: attacker species, else its species_id, else cause.opponent (older logs); '?' if none."""
    att = cause.get("attacker") or {}
    killer = _sp(next((x for x in (att.get("species"), att.get("species_id"), cause.get("opponent"))
                       if x is not None), None), names)
    return killer + (f" of {cause['trainer']}" if cause.get("trainer") else "")


def _text(ev, names):
    t, d = ev.get("type"), ev.get("data") or {}
    if t in ("gift", "catch"):
        return f"{'received' if t == 'gift' else 'caught'} {_mon(d, names)}"
    if t == "nickname":
        return f"{_sp(d.get('species'), names)} named {d.get('name')}"
    if t == "evolution":
        to = d.get("to") or (_sp(d["to_species"], names) if d.get("to_species") is not None else "?")
        return f"{d.get('from') or '?'} {'stopped evolving into' if d.get('decision') == 'cancel' else 'evolved into'} {to}"
    if t == "death":
        return f"{_mon(d, names)} died to {_killer(d.get('cause') or {}, names)}"
    if t == "badge":
        return f"won badge {d.get('badge')}"
    if t in ("whiteout", "run_end"):
        return ": ".join(str(x) for x in (d.get("status"), d.get("why")) if x)
    if t == "turn":
        act = d.get("action") or {}
        move = act.get("move")
        if isinstance(move, int):
            mine = (d.get("preview") or {}).get("mine") or []
            move = mine[move].get("move") if move < len(mine) else f"move {move}"
        used = f"used {move}" if move is not None else ", ".join(act) or "turn"
        close = [f"{h.get('target')} left at {h['hp_after']} HP" for h in d.get("hits") or []
                 if h.get("side") == "foe" and h.get("damage") and isinstance(h.get("hp_after"), int) and h["hp_after"] > 0]
        return "; ".join([used, *close])
    if t == "ko":
        h = d.get("hit") or {}
        return f"{h.get('attacker')} {h.get('move')} KO'd {h.get('target')} ({h.get('hp_before')}->{h.get('hp_after')})"
    if t == "battle_item":
        return f"{d.get('user')} used {d.get('item')}"
    if t == "item_used":
        return f"used {d.get('item')}"
    if t == "dialogue":
        return " / ".join((d.get("lines") or [])[:2])
    if t == "map_enter":
        return f"entered {d.get('name') or ev.get('map_name')}"
    if t == "narration":
        return str(d.get("text", ""))
    if t == "level_up":
        return f"{d.get('mon')} reached Lv{d.get('level')}"
    if t == "party_change":
        add = ", ".join(_mon(m, names) for m in d.get("added") or [])
        rem = ", ".join(_mon(m, names) for m in d.get("removed") or [])
        return "; ".join(x for x in (f"+ {add}" if add else "", f"- {rem}" if rem else "") if x)
    return ev.get("map_name") or ""


def line(ev, names):
    kind = ev.get("type", "?") + (f" @ {' '.join(str(ev['map_name']).split())}" if ev.get("map_name") else "")
    return " · ".join((ev["qid"], kind, " ".join(_text(ev, names).split())))


def _names_in(ev, names):
    d = ev.get("data") or {}
    mons = [d] + list(d.get("added") or []) + list(d.get("removed") or [])
    cause = d.get("cause") or {}
    hit = d.get("hit") or {}
    out = [d.get("from"), d.get("to"), (cause.get("attacker") or {}).get("species"),
           hit.get("attacker"), hit.get("target")]
    out += [h.get(k) for h in d.get("hits") or [] for k in ("attacker", "target")]
    for m in mons:
        out += [m.get("nickname"), m.get("name"), m.get("mon")]
        if m.get("species") is not None:
            out.append(_sp(m["species"], names))
    if d.get("to_species") is not None:
        out.append(_sp(d["to_species"], names))
    return {x.lower() for x in out if isinstance(x, str)}  # map_enter from/to are coordinate lists


def _personalities(ev):
    d = ev.get("data") or {}
    return {m.get("personality") for m in [d] + list(d.get("added") or []) + list(d.get("removed") or [])} - {None}


def select(events, start=None, until=None, kinds=None, about=None):
    lo = resolve(start, events) if start else 0
    hi = resolve(until, events) if until else len(events) - 1
    picked = events[lo:hi + 1]
    if kinds:
        kinds = set(kinds)
        bad = kinds - set(GROUPS) - {t for ts in GROUPS.values() for t in ts} - {e.get("type") for e in events}
        if bad:
            raise ValueError(f"unknown kind(s) {', '.join(sorted(bad))}; use a group ({', '.join(GROUPS)}) "
                             "or an event type in the log")
        picked = [e for e in picked if e.get("type") in kinds or group_of(e) in kinds]
    else:
        picked = [e for e in picked if group_of(e)]
    if about:
        want = about.lower()
        names_of = {}  # run_dir -> species names
        seen = {}      # (run, personality) -> every name that mon has had, across the whole run
        for e in events:
            nm = names_of.setdefault(e["run_dir"], species_names(e["run_dir"]))
            d = e.get("data") or {}
            for m in [d] + list(d.get("added") or []) + list(d.get("removed") or []):
                if m.get("personality") is not None:
                    seen.setdefault((e["run"], m["personality"]), set()).update(
                        x.lower() for x in (m.get("nickname"), m.get("name"), m.get("mon")) if isinstance(x, str))
        picked = [e for e in picked
                  if want in _names_in(e, names_of[e["run_dir"]])
                  or any(want in seen.get((e["run"], p), ()) for p in _personalities(e))]
    return picked


# event types whose personality is one of the player's own mons (ko, encounter... also name foes)
MON_TYPES = frozenset({"gift", "catch", "nickname", "evolution", "level_up", "party_change", "death"})


def _entries(ev):
    if ev.get("type") not in MON_TYPES:
        return []
    d = ev.get("data") or {}
    return [d] + list(d.get("added") or []) + list(d.get("removed") or [])


def _walk(run_events, upto, names):
    """Replay one run's events[0..upto] into mons keyed by personality, inferring the gaps the log leaves."""
    mons, badges, deaths = {}, 0, 0
    for i, ev in enumerate(run_events[:upto + 1]):
        t, d = ev.get("type"), ev.get("data") or {}
        badges += t == "badge"
        deaths += t == "death"
        if t == "evolution" and d.get("decision") == "cancel":
            continue  # canceled: the mon kept its form
        if t == "level_up" and d.get("personality") is None:
            m = next((m for m in mons.values() if m["alive"] and (m["name"] or m["species"]) == d.get("mon")), None)
            if m and d.get("level") is not None:
                m["level"] = d["level"]
                m["inferred"].append("level")
            continue
        if t == "evolution" and d.get("personality") in mons and d.get("to_species") is None and not d.get("to"):
            m, p = mons[d["personality"]], d["personality"]
            found = "unknown"
            for e in run_events[i + 1:]:
                if e.get("type") == "evolution" and (e.get("data") or {}).get("personality") == p \
                        and (e.get("data") or {}).get("decision") != "cancel":
                    break  # it evolved again first: the next snapshot may be either form
                x = next((x for x in _entries(e) if x.get("personality") == p and x.get("species") is not None), None)
                if x:
                    found = x["species"]
                    break
            m["species"] = _sp(found, names)
            m["inferred"].append("species")
            continue
        for x in _entries(ev):
            p = x.get("personality")
            if p is None:
                continue
            m = mons.setdefault(p, {"key": p, "name": None, "names": [], "species": "unknown", "level": None,
                                    "alive": True, "inferred": [], "first": ev["qid"]})
            sp = x.get("to_species") if t == "evolution" else x.get("species")
            if sp is not None or (t == "evolution" and x.get("to")):
                m["species"] = _sp(sp, names) if sp is not None else x["to"]
                m["inferred"] = [f for f in m["inferred"] if f != "species"]  # recorded now, no longer inferred
            if x.get("level") is not None:
                m["level"] = x["level"]
                m["inferred"] = [f for f in m["inferred"] if f != "level"]
            nick = x.get("name") if t == "nickname" else x.get("nickname")
            if nick:
                m["name"] = nick
                if nick not in m["names"]:
                    m["names"].append(nick)
            if t == "death":
                m["alive"] = False
    for m in mons.values():
        m["name"] = m["name"] or m["species"]
        m["inferred"] = sorted(set(m["inferred"]))
    return mons, badges, deaths


def state_at(events, ref, names):
    ev = events[resolve(ref, events)]
    run_events = [e for e in events if e["run"] == ev["run"]]
    mons, badges, deaths = _walk(run_events, run_events.index(ev), names)
    return {"run": ev["run"], "at": ev["qid"], "badges": badges, "deaths": deaths, "mons": list(mons.values())}


def graveyard(events, names):
    runs = list(dict.fromkeys(e["run"] for e in events))
    mons = {}  # (run, personality) -> mon, as of the end of each run
    for r in runs:
        run_events = [e for e in events if e["run"] == r]
        mons.update(((r, k), m) for k, m in _walk(run_events, len(run_events) - 1, names)[0].items())
    defaults = {v.lower() for v in names.values()}
    out = []
    for ev in events:
        if ev.get("type") != "death":
            continue
        d = ev.get("data") or {}
        me = (ev["run"], d.get("personality"))
        name = d.get("nickname") or (mons.get(me) or {}).get("name") or "?"
        # a species-default name (e.g. a gift logged under its species) is not a chosen name, so not reuse
        reused = name.lower() not in defaults and any(name in m["names"] for k, m in mons.items() if k != me)
        out.append({"qid": ev["qid"], "run": ev["run"], "name": name,
                    "species": _sp(d.get("species"), names), "level": d.get("level"),
                    "cause": _killer(d.get("cause") or {}, names), "reused": reused})
    return out


def main(argv):
    ap = argparse.ArgumentParser(prog="record.py", description=__doc__.splitlines()[0])
    ap.add_argument("run_dirs", nargs="+", type=Path)
    ap.add_argument("--from", dest="start")
    ap.add_argument("--until")
    ap.add_argument("--kinds", type=lambda s: [k.strip() for k in s.split(",") if k.strip()])
    ap.add_argument("--about")
    ap.add_argument("--state-at", metavar="ID")
    ap.add_argument("--graveyard", action="store_true")
    a = ap.parse_args(argv)
    try:
        events = load_runs(a.run_dirs)
        names = species_names(a.run_dirs[0])
        for path in dict.fromkeys(map(species_path, a.run_dirs)):
            if not path.is_file():
                print(f"note: no {path}; species show as #id", file=sys.stderr)
        if a.state_at:
            print(json.dumps(state_at(events, a.state_at, names), indent=1))
        elif a.graveyard:
            for g in graveyard(events, names):
                lv = f" Lv{g['level']}" if g["level"] is not None else ""
                again = " · name reused" if g["reused"] else ""
                print(f"{g['qid']} · {g['name']} ({g['species']}){lv} · {g['cause']}{again}")
        else:
            for ev in select(events, a.start, a.until, a.kinds, a.about):
                print(line(ev, species_names(ev["run_dir"])))
    except BrokenPipeError:
        raise
    except (ValueError, OSError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except BrokenPipeError:  # piped into head: stop quietly
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
        sys.exit(0)
