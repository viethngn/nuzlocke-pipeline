"""RulesEngine: turns the run's rules into verdict events and refusals. Pure: it writes only through the
`emit` callable it is given (plus `set_status` when the run ends); its state is a fold over events.jsonl."""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

from pipeline.nuzlocke.families import families as build_families
from pipeline.nuzlocke.ledger import RunLedger
from pipeline.nuzlocke.rules import Rules
from pipeline.run import context

PLAY_TOOLS = ("walk_to", "travel_to", "interact", "advance_dialog", "press_buttons", "choose",
              "battle_turn", "catch", "learn_move", "answer_prompt", "find_encounter", "heal_at_center",
              "party_order", "give_item", "take_item", "use_item", "use_repel", "fish")
BATTLE_TOOLS = ("battle_turn", "catch", "learn_move", "answer_prompt")
CATCHABLE = ("counts", "shiny", "no_area")
# battle layer outcome (pipeline/battle/actor.py _outcome) -> encounter_end outcome
OUTCOMES = {"caught": "caught", "foe_fled": "fled", "won": "fainted", "ran": "ran", "lost": "lost"}


def _load(path: Path):
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return None


def _badge_count(state) -> int | None:
    b = getattr(state, "badges", None)
    if b is None:
        return None
    return b if isinstance(b, int) else len(b)


class RulesEngine:
    def __init__(self, run_dir, rules: Rules, extracted_dir):
        self.run_dir, self.rules, self.extracted_dir = Path(run_dir), rules, Path(extracted_dir)
        areas = (_load(self.extracted_dir / "areas.json") or {}).get("areas") or []
        self.areas = {a["id"]: a for a in areas}
        self.map_area = {m: a["id"] for a in areas for m in a.get("maps") or []}
        self.segments = (_load(self.extracted_dir / "bosses.json") or {}).get("segments") or []
        species = _load(self.extracted_dir / "species.json") or {}
        self.species = {int(k): v for k, v in species.items()}
        self.families = self._families()
        self._ledger: RunLedger | None = None
        self._whiteout_open = False

    # -- state ----------------------------------------------------------------------------------
    def _families(self) -> dict[int, int]:
        fam = {s: v["family"] for s, v in self.species.items()}
        if self.rules.shedinja_separate and self.species:
            evos = {s: v.get("evolutions") or [] for s, v in self.species.items()}
            names = {s: v.get("name", "") for s, v in self.species.items()}
            fam = build_families(evos, shedinja_separate=True, names=names)
        return fam

    def area_key(self, map_, method: str = "unknown") -> str | None:
        """The ledger key a wild encounter on `map_` uses: the area id (plus the method when fishing and
        surfing count apart), or `map:g.n` for a map in no area."""
        area = self.area_of(map_)
        if area is None:
            return f"map:{map_[0]}.{map_[1]}" if map_ else None
        return f"{area}:{method}" if self.rules.separate_fishing_surf else area

    def area_of(self, map_):
        return self.map_area.get(f"{map_[0]}.{map_[1]}") if map_ else None

    @property
    def ledger(self) -> RunLedger:
        if self._ledger is None:
            events = []
            f = self.run_dir / "events.jsonl"
            if f.exists():
                for ln in f.read_text().splitlines():
                    try:
                        e = json.loads(ln)
                    except ValueError:
                        continue
                    if isinstance(e, dict):
                        events.append(e)
            self._ledger = RunLedger.from_events(events, self.area_of, self.families)
        return self._ledger

    def cap(self, badges: int | None) -> int | None:
        if not self.rules.level_cap_enabled or not self.segments:
            return None
        i = min(max(badges or 0, 0), len(self.segments) - 1)
        return self.segments[i].get("cap")

    def _name(self, m) -> str:
        sp = self.species.get(getattr(m, "species", None), {})
        return getattr(m, "nickname", "") or sp.get("name") or str(getattr(m, "species", "?"))

    def reload(self) -> None:
        """Drop the cached ledger; it is re-folded from events.jsonl on next use."""
        self._ledger = None
        self._whiteout_open = False

    # -- before a tool --------------------------------------------------------------------------
    def check(self, tool: str, args: dict, state) -> str | None:
        led = self.ledger
        if tool not in PLAY_TOOLS:
            return None
        if led.run_over:
            return "run_over: the run has ended (lost); no further play"
        if tool in ("give_item", "use_item", "use_repel") and str(args.get("item", "")).lower() in self.rules.banned_items:
            return f"rule_blocked: {args.get('item')} is banned by this run's rules (banned_items)"
        if tool == "use_repel" and self.rules.repel_manipulation == "forbidden":
            return "rule_blocked: repel_manipulation is forbidden in this run's rules"
        if tool == "use_item" and state is not None:
            slot, party = args.get("slot"), getattr(state, "party", None) or []
            if isinstance(slot, int) and 1 <= slot <= len(party):
                m = party[slot - 1]
                if getattr(m, "personality", None) in led.dead or getattr(m, "hp", 1) <= 0:
                    return (f"rule_blocked: {self._name(m)} is dead (fainted means dead in a Nuzlocke); no item, a "
                            "Revive included, is used on it")
                if getattr(m, "is_egg", False):
                    return "rule_blocked: items are not used on an egg"
                if str(args.get("item", "")).lower() == "rare candy" and not args.get("allow_over_cap"):
                    cap = self.cap(_badge_count(state))
                    if cap is not None and m.level + 1 > cap:
                        return (f"rule_blocked: a Rare Candy would take {self._name(m)} (Lv. {m.level}) over the level cap "
                                f"{cap}; pass allow_over_cap=True to do it anyway (logged as a rule_note)")
        if tool in ("give_item", "take_item") and state is not None:
            slot, party = args.get("slot"), getattr(state, "party", None) or []
            if isinstance(slot, int) and 1 <= slot <= len(party):
                m = party[slot - 1]
                if getattr(m, "personality", None) in led.dead:
                    return f"rule_blocked: {self._name(m)} is dead; items are not given to or taken from a fallen Pokémon"
        if tool == "find_encounter" and args.get("purpose") != "grind" and self.rules.first_per_area \
                and state is not None:
            map_ = [state.map_group, state.map_num]
            key = self.area_key(map_)
            if key is not None and key in led.areas_used:
                name = (self.areas.get(self.area_of(map_)) or {}).get("name") or key
                return (f"rule_blocked: this area's encounter is already used ({name}); a wild battle here cannot "
                        "be caught. Pass purpose=\"grind\" to look for battles for experience")
        if tool == "catch":
            if led.battle_kind == "trainer":
                return "rule_blocked: you cannot catch a trainer's Pokémon"
            oe = led.open_encounter
            if oe and oe.get("verdict") not in CATCHABLE:
                return f"rule_blocked: {oe.get('verdict')}: {oe.get('why')}"
        return None

    # -- after a tool ---------------------------------------------------------------------------
    def after(self, tool, args, result, before, after, events, emit) -> dict:
        led = self.ledger
        res: dict = {}
        rules = self.rules
        st = after if after is not None else before

        def put(type_, data, *, state=None, shot=False, milestone=None) -> str:
            eid = emit(type_, data, state=state if state is not None else st, shot=shot, milestone=milestone)
            led.apply({"id": eid, "type": type_, "data": data})
            return eid

        had_battle_end = False
        for ev in events or []:
            t, d = ev.get("type"), ev.get("data") or {}
            if t == "battle_start":
                self._on_battle_start(tool, args, d, before, after, put, res)
            elif t == "battle_end":
                had_battle_end = True
                self._on_battle_end(d, before, after, put)
            led.apply(ev)

        in_battle = lambda s: s is not None and getattr(s, "mode", None) == "battle"  # noqa: E731
        if not had_battle_end and not in_battle(before) and not in_battle(after) and led.open_encounter is None:
            self._on_gifts(before, after, put)

        # deaths, white-out, run end
        party = list(getattr(after, "party", None) or [])
        lost_battle = any(e.get("type") == "battle_end" and (e.get("data") or {}).get("outcome") == "lost"
                          for e in events or [])
        for m in party:
            if hasattr(m, "personality") and m.hp <= 0 and m.personality not in led.dead and not getattr(m, "is_egg", False):
                put("death", {"personality": m.personality, "species": m.species, "nickname": m.nickname,
                              "level": m.level, "cause": self._cause(before, after)},
                    state=after, shot=True, milestone="death")
        alive = [m for m in party if m.hp > 0]
        if alive:
            self._whiteout_open = False
        all_hp0 = bool(party) and not alive
        if (all_hp0 or lost_battle) and not self._whiteout_open:
            self._whiteout_open = True
            why = "all party HP 0" if all_hp0 else "battle lost"
            put("whiteout", {"why": why}, state=after)
            if rules.whiteout == "run_ends" and not led.run_over:
                self._end_run(put, f"white-out: {why}")
        owned = {m.personality for m in party if hasattr(m, "personality")} | set(led.party_mons)
        if owned and not led.run_over and all(p in led.dead for p in owned):
            self._end_run(put, "all party Pokémon dead")

        # badges
        nb, na = _badge_count(before), _badge_count(after)
        if nb is not None and na is not None and na > nb:
            for n in range(nb + 1, na + 1):
                put("badge", {"badge": n, "new_cap": self.cap(n)}, state=after, shot=True, milestone="badge")

        # level cap
        cap = self.cap(na)
        over = []
        warnings = []
        if cap is not None:
            over = [self._name(m) for m in party if m.level > cap]
            if tool == "battle_turn":
                warnings = [f"{self._name(m)} is within one level of the cap ({cap})"
                            for m in party if m.level in (cap - 1, cap)]
        if over and had_battle_end:
            put("rule_note", {"note": "over_cap", "over_cap": over, "cap": cap}, state=after)
        if tool == "use_item" and args.get("allow_over_cap") and over and (result or {}).get("status") == "done":
            put("rule_note", {"note": "over_cap", "over_cap": over, "cap": cap, "via": str(args.get("item"))}, state=after)
        res.update({"over_cap": over, "cap": cap, "warnings": warnings})
        oe = led.open_encounter
        if oe:  # the encounter may have been written by an earlier call
            res.setdefault("verdict", oe.get("verdict"))
            res.setdefault("species", oe.get("species"))
        return res

    # -- helpers --------------------------------------------------------------------------------
    def _end_run(self, put, why: str) -> None:
        put("run_end", {"status": "lost", "why": why})
        context.set_status(self.run_dir, "lost", datetime.now().isoformat(timespec="seconds"))

    def _cause(self, before, after) -> dict:
        src = None
        for s in (after, before):
            if s is not None and getattr(s, "enemy_party", None):
                src = s
                break
        return {"opponent": src.enemy_party[0].species} if src else {}

    def _on_battle_start(self, tool, args, d, before, after, put, res) -> None:
        led = self.ledger
        for m in getattr(after, "party", None) or []:
            if getattr(m, "personality", None) in led.dead and m.hp > 0:
                put("rule_note", {"note": "dead_pokemon_used", "personality": m.personality,
                                  "species": m.species}, state=after)
        src = after if getattr(after, "enemy_party", None) else before
        enemy = list(getattr(src, "enemy_party", None) or [])
        kind = d.get("kind")
        if kind is None:
            kind = "trainer" if d.get("trainer") or len(enemy) > 1 else "wild"
        if kind != "wild" or not enemy:
            return
        e = enemy[0]
        rules = self.rules
        map_ = [after.map_group, after.map_num] if after is not None else None
        area = self.area_of(map_)
        if tool == "interact":
            method = "static"
        elif tool in ("fish", "find_encounter"):     # the tool says how it found the battle
            method = str(args.get("rod") or args.get("method") or "land").lower().replace(" ", "_")
            if method in ("old_rod", "good_rod", "super_rod", "fishing", "fish"):
                method = "rod"                        # every rod is one fishing method for the rules
        else:
            method = "rod" if "rod" in str(args.get("item", args.get("name", ""))).lower() else "unknown"
        fam = self.families.get(e.species, e.species)
        key = self.area_key(map_, method)
        used = key is not None and key in led.areas_used
        verdict, why, uses = self._verdict(area, used, fam, e.shiny, method)
        data = {"area_id": area, "area_name": (self.areas.get(area) or {}).get("name"), "area_key": key,
                "method": method, "species": e.species, "species_name": self.species.get(e.species, {}).get("name"),
                "family": fam, "level": e.level, "shiny": bool(e.shiny), "personality": e.personality,
                "verdict": verdict, "why": why, "uses_area": uses}
        put("encounter", data, state=after)
        res["verdict"] = verdict

    def _verdict(self, area, used, fam, shiny, method) -> tuple[str, str, bool]:
        r, led = self.rules, self.ledger
        if shiny and r.shiny_clause:
            return "shiny", "shiny clause: always catchable, does not use the area", False
        if area is None:
            if used:
                return "area_used", "this map has no area in areas.json and its encounter is already used", False
            return "no_area", "map belongs to no area in areas.json; the map itself is the area", True
        if not r.first_per_area:
            return "counts", "first_per_area is off", False
        if used:
            if method == "static" and not r.static_and_gift_count:
                return "counts", "static Pokémon do not use the area's encounter", False
            return "area_used", "this area's encounter is already used", False
        if r.dupes_clause and fam in led.families_caught:
            return "dupe", "family already caught (dupes clause); area not used", False
        if method == "static" and not r.static_and_gift_count:
            return "counts", "static Pokémon do not use the area's encounter", False
        return "counts", "first encounter in the area", True

    def _on_battle_end(self, d, before, after, put) -> None:
        led = self.ledger
        oe = led.open_encounter
        if not oe:
            return
        outcome = OUTCOMES.get(d.get("outcome"), "ran")
        put("encounter_end", {"encounter": oe["id"], "outcome": outcome}, state=after)
        if outcome == "caught":
            put("catch", {"encounter": oe["id"], "species": oe["species"], "family": oe["family"],
                          "personality": oe.get("personality"), "nickname": None, "level": oe["level"]},
                state=after, shot=True, milestone="catch")

    def _on_gifts(self, before, after, put) -> None:
        if before is None or after is None:
            return
        led = self.ledger
        have = {m.personality for m in getattr(before, "party", None) or []}
        starter = not have
        map_ = [after.map_group, after.map_num]
        area = self.area_of(map_)
        for m in getattr(after, "party", None) or []:
            if m.personality in have or m.personality in led.party_mons:
                continue
            fam = self.families.get(m.species, m.species)
            key = None if area is None else (f"{area}:static" if self.rules.separate_fishing_surf else area)
            if starter:
                counts, why = False, "starter"
                starter = False
            elif not self.rules.static_and_gift_count:
                counts, why = False, "static_and_gift_count is off"
            elif area is None:
                counts, why = False, "no area"
            elif key in led.areas_used:
                counts, why = False, "area already used"
            else:
                counts, why = True, "gift uses the area's encounter"
            put("gift", {"area_id": area, "area_key": key, "species": m.species, "family": fam,
                         "personality": m.personality, "nickname": m.nickname, "level": m.level,
                         "counts": counts, "why": why}, state=after)

