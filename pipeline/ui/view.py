"""Overlay view reducer: run events (and live state.json) -> the small view the page draws (M7 P1)."""
import copy
import json
import re
from pathlib import Path
from typing import Callable

from pipeline.battle.state import decode_status

Species = Callable[[int], tuple[str, str | None]]

GOAL_TOOLS = {"travel_to", "walk_to", "find_encounter", "heal_at_center", "buy", "grind", "catch"}
QUIET_KINDS = {"battle_turn", "step", "interact", "party_order", "press_buttons", "advance_dialog", "answer_prompt"}
FEED_MAX = 30


def species_lookup(sprites_json: Path) -> Species:
    mons = json.loads(Path(sprites_json).read_text())["pokemon"]

    def look(species_id: int) -> tuple[str, str | None]:
        mon = mons.get(str(species_id))
        if not mon:
            return f"#{species_id}", None
        icon = mon.get("icon") or []
        return mon.get("name") or f"#{species_id}", f"/sprites/{icon[0]}" if icon else None
    return look


def new_view(run_json: dict, species: Species, title: str | None = None, narrator: str | None = None) -> dict:
    return {
        "header": {"story": title or run_json.get("story", ""), "attempt": run_json.get("attempt", 1), "episode": 1,
                   "badges": 0, "cap": None, "cap_lifted": False, "deaths": 0, "caught": 0,
                   "goal": None, "area": None, "narrator": narrator or "Claude"},
        "team": [], "card": {"mode": "area", "area": None, "encounter": None},
        "feed": [], "end": None, "last_id": None,
        "_pids": {},  # personality (str) -> nickname, to match battle_start's party (no nicknames there)
        "_dead": [],  # nicknames of the fallen: a Center heals a dead mon that is not boxed yet, the run does not
    }


def _mon(species: Species, nickname, species_id, level, hp=None, max_hp=None, status=0) -> dict:
    name, icon = species(species_id)
    return {"nickname": nickname or name, "species": name, "icon": icon, "level": level,
            "hp": hp, "max_hp": max_hp, "status": decode_status(status)["name"] if status else None}


def _say(view: dict, event: dict, kind: str, text: str, mood=None, mon=None) -> None:
    item = {"id": event["id"], "kind": kind, "text": text, "mood": mood, "mon": mon}
    view["feed"] = (view["feed"] + [item])[-FEED_MAX:]


def _feed_mon(species: Species, nickname, species_id) -> dict:
    name, icon = species(species_id)
    return {"nickname": nickname or name, "species": name, "icon": icon}


def _keep_dead(view: dict) -> None:
    for m in view["team"]:
        if m["nickname"] in view["_dead"]:
            m.update(hp=0, status=None)


def _no_map(src: dict, xy_key: str) -> bool:
    # shortcut: map 0.0 at tile 0,0 means no map loaded yet, upgrade if a hack lets the player stand there
    return list(src.get("map") or []) == [0, 0] and list(src.get(xy_key) or []) == [0, 0]


def apply(view: dict, event: dict, species: Species) -> dict:
    if event.get("stream_safe") is False:
        return view
    view = copy.deepcopy(view)
    view["last_id"] = event.get("id")
    head, data, kind = view["header"], event.get("data") or {}, event.get("type")
    if (event.get("town") or event.get("map_name")) and not _no_map(event, "xy"):
        head["area"] = event.get("town") or event.get("map_name")

    if kind == "narration":
        _say(view, event, "narration", data.get("text", ""), data.get("mood"))
    elif kind == "decision":
        party = ((data.get("context") or {}).get("state") or {}).get("party")
        if party:
            team = []
            for p in party:
                if p.get("partner"):        # an in-game partner's: not our team
                    continue
                hp, _, max_hp = str(p.get("hp", "")).partition("/")
                team.append(_mon(species, p.get("nick"), p.get("species"), p.get("lv"),
                                 int(hp) if hp.isdigit() else None, int(max_hp) if max_hp.isdigit() else None,
                                 p.get("status")))
            view["team"] = team
        if data.get("reason") and data.get("kind") not in QUIET_KINDS:
            _say(view, event, "decision", f"{data['kind'].replace('_', ' ')}: {data['reason']}")
    elif kind == "party_change":
        old = {m["nickname"]: m for m in view["team"]}
        team = []
        for p in data.get("party", []):
            view["_pids"][str(p.get("personality"))] = p.get("nickname")
            m = _mon(species, p.get("nickname"), p.get("species"), p.get("level"))
            if m["nickname"] in old:  # keep the last known hp and status
                m.update({k: old[m["nickname"]][k] for k in ("hp", "max_hp", "status")})
            team.append(m)
        view["team"] = team
    elif kind == "battle_start":
        by_nick = {m["nickname"]: m for m in view["team"]}
        for p in data.get("party", []):
            m = by_nick.get(view["_pids"].get(str(p.get("personality"))))
            if m:
                m.update(level=p.get("level", m["level"]), hp=p.get("hp"), max_hp=p.get("max_hp"))
    elif kind == "goal_start":
        tool, args = data.get("tool"), data.get("args") or {}
        if tool in GOAL_TOOLS:
            target = next((v for k in ("place", "target", "town", "item")  # a map id like "16.4" is no target
                           if isinstance(v := args.get(k), str) and any(c.isalpha() for c in v)), None)
            target = target and re.sub(r"(: )?building \(door [^)]*\)$", "", target)
            if target and re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)*", target):  # area slug -> "Route 121"
                target = " ".join(w.capitalize() for w in target.split("-"))
            alone = None if tool in ("walk_to", "travel_to", "catch") else tool.replace("_", " ")
            head["goal"] = f"{tool.replace('_', ' ')} {target}" if target else alone
    elif kind == "catch":
        head["caught"] += 1
        name, _ = species(data.get("species"))
        if data.get("personality") is not None and data.get("nickname"):
            view["_pids"][str(data["personality"])] = data["nickname"]
        nick = data.get("nickname")
        _say(view, event, "catch", f"Caught {nick} the {name}" if nick else f"Caught a {name}",
             mon=_feed_mon(species, nick, data.get("species")))
    elif kind == "evolution" and data.get("decision") != "cancel" and data.get("from") and data.get("to"):
        # a cancelled one is logged too, and old logs have unnamed ones
        sid = data.get("to_species")
        nick = view["_pids"].get(str(data.get("personality")))
        _say(view, event, "evolution", f"{data.get('from')} evolved into {data.get('to')}",
             mon=_feed_mon(species, nick, sid) if sid is not None else None)
    elif kind == "badge":
        head["badges"] = data.get("badge", head["badges"] + 1)
        head["cap"] = data.get("new_cap", head["cap"])
        head["episode"] = head["badges"] + 1
        _say(view, event, "badge", f"Badge {head['badges']} won")
    elif kind == "death":
        head["deaths"] += 1
        name, _ = species(data.get("species"))
        _say(view, event, "death", f"{data.get('nickname') or name} the {name} fell",
             mon=_feed_mon(species, data.get("nickname"), data.get("species")))
        nick = view["_pids"].get(str(data.get("personality"))) or data.get("nickname") or name
        for m in view["team"]:
            if m["nickname"] == nick:
                m.update(hp=0, status=None)
        if nick != name:  # an unnamed mon shares its name with others of its species
            view["_dead"].append(nick)
    elif kind == "recovery":
        view["_dead"] = []  # an older state was loaded: its party says who lives
    elif kind == "run_end":
        _say(view, event, "run_end", f"Run {data.get('status')}: {data.get('why') or ''}".rstrip(": "))
    _keep_dead(view)
    return view


def with_state(view: dict, state: dict, species: Species) -> dict:
    view = copy.deepcopy(view)
    head = view["header"]
    if "party" in state:
        view["team"] = [_mon(species, p.get("nickname"), p.get("species"), p.get("level"),
                             p.get("hp"), p.get("max_hp"), p.get("status")) for p in state["party"] if not p.get("partner")]
        _keep_dead(view)
    if isinstance(state.get("badges"), int):
        head["badges"], head["episode"] = state["badges"], state["badges"] + 1
    if "level_cap" in state:
        head["cap"] = state["level_cap"]
    head["cap_lifted"] = bool(state.get("level_cap_lifted"))
    if state.get("area_name") and not _no_map(state, "pos"):
        head["area"] = state["area_name"]
    return view
