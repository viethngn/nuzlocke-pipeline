"""The run's Nuzlocke rules: rules.yaml with the template's defaults for missing keys."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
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
    count_from: str = "first_balls"       # "start": encounters count before the first Poké Balls too
    dupes_clause: bool = True
    shiny_clause: bool = True
    static_and_gift_count: bool = True
    shedinja: str = "standard_encounter"
    separate_fishing_surf: bool = False
    level_cap_enabled: bool = True
    over_cap: str = "bench"
    grinding: str = "up_to_cap"
    league_cap: str = "per_boss"        # level_cap.league "champion": past the last badge, the Champion's cap (D-338)
    nicknames_required: bool = True
    nicknames_unique: bool = True
    repel_manipulation: str = "allowed"   # "forbidden" refuses use_repel
    banned_items: tuple = ()
    battle_items: bool = True           # battle.items_allowed: False refuses battle_turn({"item": ...})
    graveyard_box: object = "last"      # "last", a 1-based box number or a box name
    watchdog_goals: int = 25            # goals without progress before the result carries a watchdog block
    exempt_maps: dict = field(default_factory=dict, hash=False)   # "group.num" -> reason: a catch there uses no area (D-330)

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
            count_from=str(enc.get("count_from", "first_balls")),
            dupes_clause=bool(enc.get("dupes_clause", True)),
            shiny_clause=bool(enc.get("shiny_clause", True)),
            static_and_gift_count=bool(enc.get("static_and_gift_count", True)),
            shedinja=enc.get("shedinja", "standard_encounter"),
            separate_fishing_surf=bool(enc.get("separate_fishing_surf", False)),
            level_cap_enabled=bool(cap.get("enabled", True)),
            over_cap=cap.get("over_cap", "bench"),
            grinding=cap.get("grinding", "up_to_cap"),
            league_cap=_league_cap(cap.get("league", "per_boss")),
            nicknames_required=bool(nick.get("required", True)),
            nicknames_unique=bool(nick.get("unique", True)),
            repel_manipulation=str(enc.get("repel_manipulation", "allowed")),
            banned_items=tuple(str(x).lower() for x in (d.get("banned_items") or [])),
            battle_items=bool((d.get("battle") or {}).get("items_allowed", True)),
            graveyard_box=(d.get("pc") or {}).get("graveyard_box", "last") or "last",
            watchdog_goals=int((d.get("watchdog") or {}).get("goals_without_progress", 25)),
            exempt_maps=_exempt_maps(enc.get("exempt_maps")),
        )


def _exempt_maps(raw) -> dict:
    """encounters.exempt_maps: {"group.num": reason}. An unquoted id is a YAML float ("0.10" reads 0.1), so only
    strings are taken."""
    if not isinstance(raw or {}, dict):
        raise ValueError("rules.yaml encounters.exempt_maps must be a mapping of \"group.num\" map ids to a reason")
    for k in raw or {}:
        if not (isinstance(k, str) and re.fullmatch(r"(0|[1-9]\d*)\.(0|[1-9]\d*)", k)):
            raise ValueError(f"rules.yaml encounters.exempt_maps: map id {k!r} must be a quoted \"group.num\" "
                             "string with no leading zeros")
    return {k: str(v or "").strip() or "exempt map" for k, v in (raw or {}).items()}


def _league_cap(v) -> str:
    if v not in ("per_boss", "champion"):
        raise ValueError(f'rules.yaml level_cap.league must be "per_boss" or "champion", not {v!r}')
    return v


def load_rules(run_dir) -> Rules:
    f = Path(run_dir) / "rules.yaml"
    data = yaml.safe_load(f.read_text()) if f.exists() else None
    return Rules.from_dict(data or {})


def _beat(boss: dict, trainer: str) -> bool:
    """The battle's trainer text ("ELITE FOUR SIDNEY") names this boss: every word of its name and class."""
    words = set(re.findall(r"\w+", trainer.casefold()))
    return all(w in words for part in (boss.get("name"), boss.get("class_name")) if part
               for w in re.findall(r"\w+", part.casefold()))


def _maybe(boss: dict | None, trainer: str | None, lead: int | None) -> bool:
    """A trainer battle may have been this boss: its text names it, or (no text) its lead is the boss's lead or unread."""
    if boss is None:
        return False
    if trainer:
        return _beat(boss, trainer)
    team = boss.get("team") or []
    return lead is None or not team or team[0].get("species") == lead


def segment_index(segments: list, badges: int | None, bosses=None, battles=None) -> int | None:
    """The current segment. Up to the last badge it is the badge count; past it (Elite Four, Champion) it moves one
    segment per later boss the run has beaten, by the run's own won trainer battles (`battles`: the ledger's
    trainer_battles). None = unknown: badges unreadable, no run evidence, or a battle that may have been an unbeaten
    league boss (unnamed or unfinished); any other trainer battle changes nothing."""
    if badges is None or not segments:
        return None
    nb = sum(1 for s in segments if s.get("kind", "badge") == "badge")
    i = min(max(badges, 0), len(segments) - 1)
    if badges < nb or nb >= len(segments):
        return i
    if battles is None:
        return None
    by = {b.get("id"): b for b in bosses or []}
    tail = [(b[1], b[2], b[3] if len(b) > 3 else None) for b in battles if b[0] >= nb]
    lost = [k for k, (_, o, _) in enumerate(tail) if o == "lost"]
    tail = tail[lost[-1] + 1:] if lost else tail   # a lost battle sends the run back to the first league boss
    for i in range(nb, len(segments)):
        boss = by.get(segments[i].get("boss"))
        if i == len(segments) - 1 or not (boss and any(t and o == "won" and _beat(boss, t) for t, o, _ in tail)):
            if i < len(segments) - 1:
                ahead = [by.get(s.get("boss")) for s in segments[i:-1]]
                if any((t is None or o != "won") and any(_maybe(b, t, ld) for b in ahead) for t, o, ld in tail):
                    return None
            return i
    return i


def badge_count(state, ledger=None) -> int | None:
    """The one badge count every level cap uses (engine, look-ups and state.json; D-133): the read, never above the
    ledger's count, since a stale save-block pointer reads as every badge (a real rise reaches the ledger once the
    engine confirms it). None when the badges cannot be read: no guess from the ledger. No state (no emulator): the
    ledger's count. No ledger (no run yet, or the raw read the engine checks a rise with): the read as is, as there
    is no confirmed count to guard with and no rule (bench, Rare Candy) is enforced without a run."""
    if state is None:
        return getattr(ledger, "badges", None)
    b = getattr(state, "badges", None)
    if b is None:
        return None
    n = b if isinstance(b, int) else len(b)
    return n if ledger is None else min(n, ledger.badges)


def _league_badges(segments, rules) -> int | None:
    """level_cap.league "champion" with league segments: the number of badge segments, else None."""
    nb = sum(1 for s in segments or [] if s.get("kind", "badge") == "badge")
    on = rules is not None and rules.level_cap_enabled and rules.league_cap == "champion"
    return nb if on and nb < len(segments) else None


def _past_badges(segments, rules, badges) -> int | None:
    """level_cap.league "champion" past the last badge: the number of badge segments, else None."""
    nb = _league_badges(segments, rules)
    return nb if nb is not None and badges is not None and nb <= badges else None


LIFTED = "lifted for the rest of the league (checked once, before the first Elite Four battle)"


def _champion_cap(segments: list) -> int | None:
    return next((s for s in segments if s.get("kind") == "champion"), segments[-1]).get("cap")


def league_entry(segments: list, rules: Rules | None, bosses) -> tuple[dict, int | None, int] | None:
    """The first Elite Four fight, its entry cap, and its required badge count."""
    nb = _league_badges(segments, rules)
    if nb is None:
        return None
    first = next((s.get("boss") for s in segments if s.get("kind") == "elite_four"), None)
    if first is not None and (boss := next((b for b in bosses or [] if b.get("id") == first), None)) is not None:
        return boss, _champion_cap(segments), nb
    return None


def confirmed_trainer(boss: dict, battle: dict) -> bool:
    """Require a ROM trainer id or the full intro name. A shared lead species provides no identity."""
    if len(battle.get("trainers") or []) > 1:
        return False
    if battle.get("trainer_id") is not None:
        return battle["trainer_id"] == boss.get("trainer")
    trainer = battle.get("trainer")
    if not trainer or not boss.get("name"):
        return False
    name = " ".join(part for part in (boss.get("class_name"), boss["name"]) if part)
    return re.findall(r"\w+", trainer.casefold()) == re.findall(r"\w+", name.casefold())


def entry_levels(battle: dict) -> list[int] | None:
    """The full readable party snapshot before the call that started the battle."""
    party = battle.get("party")
    if not party or battle.get("late") or battle.get("party_unreadable"):
        return None
    levels = [m.get("level") if isinstance(m, dict) else None for m in party]
    if all(type(level) is int and level > 0 for level in levels):
        return levels
    return None


def cap_lifted(segments: list, rules: Rules | None, badges: int | None, bosses=None, begun=None) -> bool:
    """After verified first Elite Four admission the cap stays lifted, even when badges cannot be read (D-339)."""
    if not begun or (entry := league_entry(segments, rules, bosses)) is None:
        return False
    boss, cap, nb = entry
    if cap is None:
        return False
    return any(battle["badges"] >= nb and confirmed_trainer(boss, battle)
               and (levels := entry_levels(battle)) is not None and max(levels) <= cap for battle in begun)


def league_victory(segments: list, bosses, begun) -> tuple[dict, dict] | None:
    """Return the confirmed Champion win after the configured Elite Four in order, restarting on a loss."""
    kinds = {"elite_four", "champion"}
    league = [s for s in segments if s.get("kind") in kinds]
    if not league or league[-1].get("kind") != "champion" or not begun:
        return None
    by = {b.get("id"): b for b in bosses or []}
    fights = [by.get(s.get("boss")) for s in league]
    if any(b is None for b in fights):
        return None
    badges = sum(1 for s in segments if s.get("kind", "badge") == "badge")
    i = 0
    for battle in begun:
        if battle["badges"] < badges:
            continue
        if battle.get("outcome") == "lost":
            i = 0
        elif battle.get("outcome") == "won" and confirmed_trainer(fights[i], battle):
            i += 1
            if i == len(fights):
                return fights[-1], battle
    return None


def level_cap(segments: list, rules: "Rules | None", badges: int | None, bosses=None, battles=None,
              begun=None) -> int | None:
    """The one level-cap computation (engine, state.json and lookups share it, all with `badge_count`'s guarded
    count). None = no cap, lifted (cap_lifted), or unknown when the segment cannot be told (see segment_index; never
    segment 0 by default)."""
    if rules is not None and not rules.level_cap_enabled:
        return None
    if cap_lifted(segments, rules, badges, bosses, begun):
        return None
    if _past_badges(segments, rules, badges) is not None:   # one cap for the whole league run (D-338, D-339)
        return _champion_cap(segments)
    i = segment_index(segments, badges, bosses, battles)
    return None if i is None else segments[i].get("cap")
