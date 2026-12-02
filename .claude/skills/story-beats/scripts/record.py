#!/usr/bin/env python3
"""Read Nuzlocke run logs (events.jsonl) into short story lines.

record.py RUN_DIR [RUN_DIR ...] [--from ID] [--until ID] [--kinds a,b] [--about X]
"""
import argparse
import json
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
            for raw in f:
                if raw.strip():
                    ev = json.loads(raw)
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


def species_names(run_dir):
    return dict(_species_file(str(Path(run_dir).parent.parent / "extracted" / "species.json")))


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


def _text(ev, names):
    t, d = ev.get("type"), ev.get("data") or {}
    if t in ("gift", "catch"):
        return f"{'received' if t == 'gift' else 'caught'} {_mon(d, names)}"
    if t == "nickname":
        return f"{_sp(d.get('species'), names)} named {d.get('name')}"
    if t == "evolution":
        to = d.get("to") or (_sp(d["to_species"], names) if d.get("to_species") is not None else "?")
        return f"{d.get('from') or '?'} evolved into {to}"
    if t == "death":
        cause = d.get("cause") or {}
        killer = _sp((cause.get("attacker") or {}).get("species"), names)
        by = f" of {cause['trainer']}" if cause.get("trainer") else ""
        return f"{_mon(d, names)} died to {killer}{by}"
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
        return f"used {move}" if move is not None else ", ".join(act) or "turn"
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
    return " · ".join((ev["qid"], ev.get("type", "?"), " ".join(_text(ev, names).split())))


def _names_in(ev, names):
    d = ev.get("data") or {}
    mons = [d] + list(d.get("added") or []) + list(d.get("removed") or [])
    cause = d.get("cause") or {}
    hit = d.get("hit") or {}
    out = [d.get("from"), d.get("to"), (cause.get("attacker") or {}).get("species"),
           hit.get("attacker"), hit.get("target")]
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


def main(argv):
    ap = argparse.ArgumentParser(prog="record.py", description=__doc__.splitlines()[0])
    ap.add_argument("run_dirs", nargs="+", type=Path)
    ap.add_argument("--from", dest="start")
    ap.add_argument("--until")
    ap.add_argument("--kinds", type=lambda s: [k.strip() for k in s.split(",") if k.strip()])
    ap.add_argument("--about")
    a = ap.parse_args(argv)
    events = load_runs(a.run_dirs)
    try:
        picked = select(events, a.start, a.until, a.kinds, a.about)
    except ValueError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    for ev in picked:
        print(line(ev, species_names(ev["run_dir"])))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
