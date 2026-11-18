"""The run's Nuzlocke rules: rules.yaml with the template's defaults for missing keys."""
from __future__ import annotations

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


def level_cap(segments: list, rules: "Rules | None", badges: int | None) -> int | None:
    """The one level-cap computation (engine, state.json and lookups share it). None = no cap, or unknown when the
    badges could not be read (never segment 0 by default)."""
    if badges is None or not segments or (rules is not None and not rules.level_cap_enabled):
        return None
    return segments[min(max(badges, 0), len(segments) - 1)].get("cap")
