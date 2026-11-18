"""The run's Nuzlocke rules: rules.yaml with the template's defaults for missing keys."""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

import yaml

TEMPLATE = Path(__file__).resolve().parent.parent / "rom" / "templates" / "rules.yaml"


def _merge(base: dict, over: dict) -> dict:
    out = dict(base)
    for k, v in (over or {}).items():
        out[k] = _merge(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else v
    return out


@dataclass(frozen=True)
class Rules:
    whiteout: str = "run_ends"
    first_per_area: bool = True
    dupes_clause: bool = True
    shiny_clause: bool = True
    static_and_gift_count: bool = True
    shedinja: str = "standard_encounter"
    separate_fishing_surf: bool = False
    level_cap_enabled: bool = True
    over_cap: str = "bench"
    grinding: str = "up_to_cap"
    nicknames_required: bool = True
    nicknames_unique: bool = True
    repel_manipulation: str = "allowed"   # "forbidden" refuses use_repel
    banned_items: tuple = ()
    graveyard_box: object = "last"      # "last", a 1-based box number or a box name
    watchdog_goals: int = 25            # goals without progress before the result says "consider ask_user"
    raw: dict | None = None

    @property
    def shedinja_separate(self) -> bool:
        return self.shedinja == "standard_encounter"

    @classmethod
    def from_dict(cls, data: dict) -> "Rules":
        d = _merge(yaml.safe_load(TEMPLATE.read_text()) or {}, data or {})
        enc, cap, nick = d.get("encounters") or {}, d.get("level_cap") or {}, d.get("nicknames") or {}
        return cls(
            whiteout=d.get("whiteout", "run_ends"),
            first_per_area=bool(enc.get("first_per_area", True)),
            dupes_clause=bool(enc.get("dupes_clause", True)),
            shiny_clause=bool(enc.get("shiny_clause", True)),
            static_and_gift_count=bool(enc.get("static_and_gift_count", True)),
            shedinja=enc.get("shedinja", "standard_encounter"),
            separate_fishing_surf=bool(enc.get("separate_fishing_surf", False)),
            level_cap_enabled=bool(cap.get("enabled", True)),
            over_cap=cap.get("over_cap", "bench"),
            grinding=cap.get("grinding", "up_to_cap"),
            nicknames_required=bool(nick.get("required", True)),
            nicknames_unique=bool(nick.get("unique", True)),
            repel_manipulation=str(enc.get("repel_manipulation", "allowed")),
            banned_items=tuple(str(x).lower() for x in (d.get("banned_items") or [])),
            graveyard_box=(d.get("pc") or {}).get("graveyard_box", "last") or "last",
            watchdog_goals=int((d.get("watchdog") or {}).get("goals_without_progress", 25)),
            raw=d,
        )


def load_rules(run_dir) -> Rules:
    f = Path(run_dir) / "rules.yaml"
    data = yaml.safe_load(f.read_text()) if f.exists() else None
    return Rules.from_dict(data or {})


def _beat(boss: dict, trainer: str) -> bool:
    """The battle's trainer text ("ELITE FOUR SIDNEY") names this boss: every word of its name and class."""
    words = set(re.findall(r"\w+", trainer.casefold()))
    return all(w in words for part in (boss.get("name"), boss.get("class_name")) if part
               for w in re.findall(r"\w+", part.casefold()))


def segment_index(segments: list, badges: int | None, bosses=None, battles=None) -> int | None:
    """The current segment. Up to the last badge it is the badge count; past it (Elite Four, Champion) it moves one
    segment per later boss the run has beaten, by the run's own won trainer battles (`battles`: the ledger's
    trainer_battles). None = unknown: badges unreadable, no run evidence, or a battle that may have been that boss."""
    if badges is None or not segments:
        return None
    nb = sum(1 for s in segments if s.get("kind", "badge") == "badge")
    i = min(max(badges, 0), len(segments) - 1)
    if badges < nb or nb >= len(segments):
        return i
    if battles is None:
        return None
    by = {b.get("id"): b for b in bosses or []}
    tail = [(t, o) for n, t, o in battles if n >= nb]
    lost = [k for k, (_, o) in enumerate(tail) if o == "lost"]
    tail = tail[lost[-1] + 1:] if lost else tail   # a lost battle sends the run back to the first league boss
    unsure = any(t is None or o not in ("won", "lost") for t, o in tail)
    for i in range(nb, len(segments)):
        boss = by.get(segments[i].get("boss"))
        if i == len(segments) - 1 or not (boss and any(t and o == "won" and _beat(boss, t) for t, o in tail)):
            return None if unsure and i < len(segments) - 1 else i
    return i


def level_cap(segments: list, rules: "Rules | None", badges: int | None, bosses=None, battles=None) -> int | None:
    """The one level-cap computation (engine, state.json and lookups share it). None = no cap, or unknown when the
    segment cannot be told (see segment_index; never segment 0 by default)."""
    if rules is not None and not rules.level_cap_enabled:
        return None
    i = segment_index(segments, badges, bosses, battles)
    return None if i is None else segments[i].get("cap")
