"""The run's Nuzlocke rules: rules.yaml with the template's defaults for missing keys."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from types import SimpleNamespace

import yaml

from pipeline.names import norm_words

TEMPLATE = Path(__file__).resolve().parent.parent / "rom" / "templates" / "rules.yaml"
NO_TRAINER_ITEMS = "trainers use no bag items in this run (rules.yaml battle.trainer_items: false)"


def _merge(base: dict, over: dict) -> dict:
    out = dict(base)
    for k, v in (over or {}).items():
        out[k] = _merge(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else v
    return out


class ItemNames(tuple):
    """Item names from rules.yaml: `in` ignores case and accents, so a ban on "Poke Ball" holds for "Poké Ball"."""

    def __contains__(self, name) -> bool:
        want = norm_words(str(name))
        return want != "" and any(norm_words(x) == want for x in self)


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
    trainer_evs: tuple = ()             # battle.trainer_evs_by_badges: the game setting that gives trainers EVs, by badges owned
    trainer_items: bool = True          # battle.trainer_items: False = the game setting that trainers never use bag items
    graveyard_box: object = "last"      # "last", a 1-based box number or a box name
    watchdog_goals: int = 25            # goals without progress before the result carries a watchdog block
    exempt_maps: dict = field(default_factory=dict, hash=False)   # "group.num" -> reason: a catch there uses no area (D-330)

    @property
    def shedinja_separate(self) -> bool:
        return self.shedinja == "standard_encounter"

    def trainer_ev(self, badges: int | None) -> tuple[int, str] | None:
        """(the EV a trainer's Pokémon get at `badges` owned, why); None without trainer_evs_by_badges. Past the table's
        end its last value; badges unread (None): its highest, the worst case for us."""
        if not self.trainer_evs:
            return None
        if badges is None:
            return max(self.trainer_evs), "badges unread: the highest value"
        return self.trainer_evs[min(badges, len(self.trainer_evs) - 1)], f"badges owned: {badges}"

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
            banned_items=ItemNames(str(x).lower() for x in (d.get("banned_items") or [])),
            battle_items=bool((d.get("battle") or {}).get("items_allowed", True)),
            trainer_evs=_trainer_evs((d.get("battle") or {}).get("trainer_evs_by_badges")),
            trainer_items=_trainer_items((d.get("battle") or {}).get("trainer_items", True)),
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


def _trainer_evs(v) -> tuple:
    if v is None:
        return ()
    if not isinstance(v, list) or any(type(x) is not int or not 0 <= x <= 252 for x in v):
        raise ValueError(f"rules.yaml battle.trainer_evs_by_badges must be a list of EVs (0 to 252), not {v!r}")
    return tuple(v)


def _trainer_items(v) -> bool:
    if not isinstance(v, bool):      # an empty key would read as "trainers use none", the unsafe side
        raise ValueError(f"rules.yaml battle.trainer_items must be true or false, not {v!r}")
    return v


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


def _league_at(segments: list) -> int:
    """The badge segments before the league's (the badge count the Elite Four follow); all of them when the league is
    last."""
    return next((k for k, s in enumerate(segments) if s.get("kind", "badge") != "badge"), len(segments))


def _league_end(segments: list) -> int:
    """The first badge segment after the league (badges that follow it, e.g. a second region's); len when none."""
    nb = _league_at(segments)
    return next((k for k in range(nb, len(segments)) if segments[k].get("kind", "badge") == "badge"), len(segments))


def team_applies(team: dict, state) -> bool | None:
    """Whether the boss's script picks this team now (`when`, story.team_picks), by the state's flags and variables; None
    when they or the condition are unread. `team`: a segment's `teams` row or a boss entry. state.json keeps the
    answers as `boss_teams`, for a state read back from it (recap)."""
    known = getattr(state, "boss_teams", None)
    if known is not None:
        return known.get(team.get("boss") or team.get("id"))
    if state is None or team.get("when") is None:
        return None
    from pipeline.exec.navigator import map_var
    from pipeline.exec.travel import when_holds
    flags = getattr(state, "flags", None) or b""
    return when_holds(team["when"], map_var(state),
                      lambda n: bool(flags[n // 8] >> (n % 8) & 1) if n // 8 < len(flags) else None, lambda i: None)


def trusted(state, badges: int | None):
    """The state, for its flags and variables; when it claims more badges than the guarded count (`badge_count`: a stale
    read sets every flag, D-133, or the rise is not confirmed yet), one with no team pick known, its ability option kept."""
    b = getattr(state, "badges", None)
    n = b if b is None or isinstance(b, int) else len(b)
    if n is None or badges is not None and n <= badges:
        return state
    return SimpleNamespace(boss_teams={}, ability_overrides=getattr(state, "ability_overrides", {}))


def live_segments(segments: list | None, state, badges: int | None) -> list:
    """The segments with the cap of the team that applies now, where a boss's script picks one of several: `teams` then
    has them all with `applies`, those not known to be of this fight (`maybe_teams`) too. None known to apply: the
    lowest cap of the fight's own teams that may, with `cap_unsure` true. `badges`: the guarded count (`trusted`)."""
    state, out = trusted(state, badges), []
    for s in segments or []:
        if s.get("teams") or s.get("maybe_teams"):
            own = s.get("teams") or [{"boss": s.get("boss"), "cap": s.get("cap"), "when": s.get("when")}]
            own, maybe = ([{**t, "applies": team_applies(t, state)} for t in ts] for ts in (own, s.get("maybe_teams") or []))
            on = [t for t in own + maybe if t["applies"]]
            may = on or [t for t in own if t["applies"] is None] or own
            s = {**s, "teams": own + maybe, "cap": min(t["cap"] for t in may), "cap_unsure": not on}
        out.append(s)
    return out


def unbeaten_low(segments: list, i: int | None, badges: int | None, owned) -> int | None:
    """D-539, option C: at a badge segment, the badge segment with the lowest cap among those not owned in its run of
    badges (before the league, or after it), since the game may leave their order free; `i` when all are owned. A list
    longer than the guarded count (a rise not yet confirmed): the lower cap of the count's segment and that one."""
    # shortcut: a count alone, unread badges, a list shorter than the guarded count or segments without badge numbers
    # keep the count's segment (badge-flag order); upgrade if a caller with only a count needs the free order
    if i is None or not isinstance(owned, (list, tuple, set, frozenset)) or len(owned) < badges \
            or segments[i].get("kind", "badge") != "badge" or segments[i].get("badge") is None:
        return i
    nb, end = _league_at(segments), _league_end(segments)
    left = [k for k in (range(nb) if i < nb else range(end, len(segments)))
            if segments[k].get("badge") not in owned and segments[k].get("cap") is not None]
    c = min(left, key=lambda k: segments[k]["cap"], default=i)
    if len(owned) == badges or segments[i].get("cap") is None:
        return c
    return c if segments[c]["cap"] < segments[i]["cap"] else i


def segment_index(segments: list, badges: int | None, bosses=None, battles=None) -> int | None:
    """The current segment. Up to the badge the league follows it is the badge count; in the league (Elite Four,
    Champion) it moves one segment per later boss the run has beaten, by the run's own won trainer battles (`battles`:
    the ledger's trainer_battles); once the league is beaten, or past its badge count, badge segments after it (when
    any) go on by the badge count. None = unknown: badges unreadable, no run evidence, or a battle that may have been
    an unbeaten league boss (unnamed or unfinished); any other trainer battle changes nothing."""
    if badges is None or not segments:
        return None
    nb, end = _league_at(segments), _league_end(segments)
    if badges < nb or nb >= len(segments):
        return min(max(badges, 0), len(segments) - 1)
    if badges > nb and end < len(segments):     # past the league's badge: the next badge after it (a rematch of
        return min(end + badges - nb, len(segments) - 1)    # the league is never a new cap)
    if battles is None:
        return None
    by = {b.get("id"): b for b in bosses or []}
    tail = [(b[1], b[2], b[3] if len(b) > 3 else None) for b in battles if b[0] >= nb]
    lost = [k for k, (_, o, _) in enumerate(tail) if o == "lost"]
    tail = tail[lost[-1] + 1:] if lost else tail   # a lost battle sends the run back to the first league boss
    for i in range(nb, end):
        boss = by.get(segments[i].get("boss"))
        if i == len(segments) - 1 or not (boss and any(t and o == "won" and _beat(boss, t) for t, o, _ in tail)):
            if i < end - 1:
                ahead = [by.get(s.get("boss")) for s in segments[i:end - 1]]
                if any((t is None or o != "won") and any(_maybe(b, t, ld) for b in ahead) for t, o, ld in tail):
                    return None
            return i
    return min(end, len(segments) - 1)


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
    """level_cap.league "champion" with league segments: the badge count the league follows, else None."""
    nb = _league_at(segments or [])
    on = rules is not None and rules.level_cap_enabled and rules.league_cap == "champion"
    return nb if on and nb < len(segments) else None


def _past_league(segments, badges, bosses=None, begun=None) -> bool:
    """Badge segments follow the league and the league is behind the run: a badge past the league's, or the league
    won (league_victory over `begun`). Never when the league is the last segments (vanilla, Seaglass)."""
    if _league_end(segments) >= len(segments):
        return False
    return badges is not None and badges > _league_at(segments) or league_victory(segments, bosses, begun) is not None


def _past_badges(segments, rules, badges, bosses=None, begun=None) -> int | None:
    """level_cap.league "champion" past the badge the league follows (and not past the league): that badge count,
    else None."""
    nb = _league_badges(segments, rules)
    return nb if nb is not None and badges is not None and nb <= badges \
        and not _past_league(segments, badges, bosses, begun) else None


LIFTED = "lifted for the rest of the league (checked once, before the first Elite Four battle)"


def _champion(segments: list) -> dict:
    return next((s for s in segments if s.get("kind") == "champion"), segments[-1])


def _champion_cap(segments: list) -> int | None:
    return _champion(segments).get("cap")


def league_bosses(segments: list, bosses, kinds=("elite_four", "champion")) -> list[dict]:
    ids = {s.get("boss") for s in segments or [] if s.get("kind") in kinds}
    return [b for b in bosses or [] if b.get("id") in ids]


def league_match(boss: dict, battle: dict) -> str | None:
    """"verified": the ROM trainer id is the boss's, or the trainer text names it (a variant or rematch row shares
    the name; a two-trainer text names both). "unverified": D-339's weaker evidence, the boss's lead with no text or
    with a text naming only its class ("ELITE FOUR SIONEY"), and never when the battle's trainer id is known and is
    not the boss's. None: not this boss (a text naming another trainer)."""
    tid, bid = battle.get("trainer_id"), boss.get("trainer")
    if tid is not None and tid == bid:
        return "verified"
    text, lead, cls = battle.get("trainer"), battle.get("lead"), boss.get("class_name") or ""
    if text and _beat(boss, text):
        return "verified"
    other_id = tid is not None and bid is not None and tid != bid
    by_lead = not other_id and lead is not None and (boss.get("team") or [{}])[0].get("species") == lead
    return "unverified" if by_lead and (not text or bool(cls) and _beat({"name": cls}, text)) else None


def league_entry(segments: list, rules: Rules | None, bosses) -> tuple[list[dict], int | None, int] | None:
    """(the Elite Four bosses, the Champion's cap, the badge count) under level_cap.league "champion", else None."""
    nb = _league_badges(segments, rules)
    four = league_bosses(segments, bosses, ("elite_four",))
    return (four, _champion_cap(segments), nb) if nb is not None and four else None


def cap_lifted(segments: list, rules: Rules | None, badges: int | None, bosses=None, begun=None) -> bool:
    """level_cap.league "champion": lifted from the start of the first League battle (any Elite Four room, in any
    order) to the run's end, on verified or D-339 evidence alike (D-339). `begun`: the ledger's trainer_begun; each
    carries its own badge count, so an unread `badges` (unused) never undoes the lift."""
    nb = _league_badges(segments, rules)
    if nb is None or not begun or _past_league(segments, badges, bosses, begun):
        return False
    league = league_bosses(segments, bosses)
    return any(b["badges"] >= nb and any(league_match(boss, b) for boss in league) for b in begun)


def league_victory(segments: list, bosses, begun) -> tuple[dict, dict, bool] | None:
    """(Champion, its won battle, verified) once a Champion is beaten after every Elite Four boss, in any order since
    the last lost battle past the badges; verified is False when any of them matched only by D-339's lead evidence."""
    four, champs = league_bosses(segments, bosses, ("elite_four",)), league_bosses(segments, bosses, ("champion",))
    if not champs or len(four) != sum(1 for s in segments if s.get("kind") == "elite_four"):
        return None
    nb = _league_at(segments)
    beaten: dict = {}
    for battle in begun or []:
        if battle["badges"] < nb:
            continue
        if battle.get("outcome") == "lost":
            beaten = {}
        elif battle.get("outcome") == "won":
            beaten |= {b["id"]: m for b in four if (m := league_match(b, battle))}
            champ = next(((c, m) for c in champs if (m := league_match(c, battle))), None)
            if champ and all(b["id"] in beaten for b in four):
                return champ[0], battle, champ[1] == "verified" and "unverified" not in beaten.values()
    return None


def level_cap(segments: list, rules: "Rules | None", badges: int | None, bosses=None, battles=None,
              begun=None, owned=None) -> int | None:
    """The one level-cap computation (engine, state.json and lookups share it, all with `badge_count`'s guarded
    count). None = no cap, lifted (cap_lifted), or unknown when the segment cannot be told (see segment_index; never
    segment 0 by default). `owned`: the owned badge numbers (state.badges), for a free gym order (D-539). `segments`:
    live_segments', so that a boss with several teams counts with the one that applies."""
    return (cap_segment(segments, rules, badges, bosses, battles, begun, owned) or {}).get("cap")


def cap_segment(segments: list, rules: "Rules | None", badges: int | None, bosses=None, battles=None,
                begun=None, owned=None) -> dict | None:
    """The segment whose cap is `level_cap`."""
    if rules is not None and not rules.level_cap_enabled:
        return None
    if cap_lifted(segments, rules, badges, bosses, begun):
        return None
    if _past_badges(segments, rules, badges, bosses, begun) is not None:   # one cap for the league run (D-338, D-339)
        return _champion(segments)
    i = unbeaten_low(segments, segment_index(segments, badges, bosses, battles), badges, owned)
    return None if i is None else segments[i]


def unsure_cap(segment: dict | None) -> dict | None:
    """What to say when the cap in force is a boss's with several teams and none is known to apply; else None."""
    if not (segment or {}).get("cap_unsure"):
        return None
    return {"why": "this boss has several teams and which one its script picks now is not read: the cap is the lowest "
                   "that may apply", "by_team": {t["boss"]: t["cap"] for t in segment["teams"]}}
