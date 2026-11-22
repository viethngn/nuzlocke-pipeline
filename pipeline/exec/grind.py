"""grind: train party members up to a target level (never above the level cap), by the owner's fixed order of methods.

1. Exp. Candies (if the ROM has them: in the extracted items an Exp. Candy has Rare Candy's field function and
   hold_param 1-5) and then 2. Rare Candies: no battle, anywhere. Counted before use from the exp tables: only what
   keeps the member at or under the cap (a Rare Candy only for a whole level up to the target), each one through
   ``use_item``.
3. Exp. Share on, the strongest living member under the cap in front, other than the one method 4 would lead with
   (a party Exp. Share only): the weak ones level without taking a hit. It ends once a KO would take anyone over the
   cap, or nobody else is under the cap to lead. The skip reason names who is at the cap and that method 4 was used
   instead.

Before 3 and 4, a living member at the cap that the battles would give exp (through a party Exp. Share that will be on,
one of unknown kind, or a held one it holds) stops grind: interrupted/capped_in_party, the hint names it and says to
pc_deposit it, call grind again, then pc_withdraw it before the gym (owner's ruling: its exp share ends grind early at
the cap). ``keep_capped=True`` keeps it in the party (it gains, never past the cap). With the share off it is never a
lead, only the switch-in that saves a lead in danger, so it does not stop grind.
4. Exp. Share off, the lowest member to train in front. Each turn it is on the field the battle preview must show that
   no foe hit (or crit) can KO it; else it switches to a strong member whose ``switch_ins`` row has no warning, or runs.

Battles: ``find_encounter("land", purpose="grind")`` on a used area, the best damaging move from the preview, never a
ball. It switches when the lead is in danger only to a member whose ``switch_ins`` row has no warning and whom the
foe's strongest hit leaves at 30% HP or more (healthy, no status, damaging PP left), else it runs. Before each attack the
experience the foe would give is bounded from the species' ``exp_yield`` and the growth-rate table (exp_estimate, with
every bonus of exp_bonus: Lucky Egg, trade, Exp. Charm...), over every
living member (only over the battlers when the Exp. Share is known off): if one would pass the cap, it runs. Without
an ``exp_yield`` it stops at target - 1. The party order and the Exp. Share are put back at the end (overworld only);
``restored`` is read back after, and what is not restored comes with found, now and the exact calls (``fix``): grind
never does them later by itself (a party order changed by a later call would surprise the player).

Stops (status/reason): done/target_reached, done/cap_limit (the next KO would pass the cap: ran from it),
done/near_target (no exp data: stopped at target - 1), done/max_battles, done/target_can_be_one_shot (nobody could
take the hit for it: ran), interrupted/status (a member that fought is poisoned, burned, asleep, frozen or paralyzed:
checked between battles; with ``allow_status`` only a status gained during the call, or a lead that is asleep or
frozen; the hint says what its ability does with it), interrupted/no_pp (the lead's damaging
moves are out of PP: before a battle, or it ran), interrupted/low_hp (a living member under 40% HP: heal first), interrupted/fainted_member
(0 HP, or dead by the rules engine's check whatever its HP: bury it first), interrupted/capped_in_party (before any
battle: put the member at the cap in the PC, or keep_capped=True), interrupted/party_unreadable,interrupted/trainer_battle, interrupted/no_damaging_move,
interrupted/run_failed (RUN did not end the battle: it is still open and grind presses nothing more), the rules
engine's refusal of battles on an unused area, and the underlying result for anything unexpected (a move-learn
prompt, an evolution, a loss, a failed use_item or party_order) with nothing answered.
"""
from __future__ import annotations

from fractions import Fraction
from math import isqrt

from pipeline import paths
from pipeline.battle.preview import _kills, upper_pct
from pipeline.exec.result import goal_result
from pipeline.exec.status import CANNOT_ACT, StatusMixin, status_name
from pipeline.nuzlocke.candies import candies, exp_ceiling
from pipeline.nuzlocke.families import shedinja_species
from pipeline.nuzlocke.ledger import mon_key
from pipeline.nuzlocke.lookups import Extracted
from pipeline.state.storage import exp_for_level, level_from_exp

LOW_HP = 0.40
DANGER_HP = 0.30
HEALTHY_HP = 0.60
MAX_TURNS = 30
BATTLE_END = ("battle_won", "ran", "foe_fled", "caught")
RESULT_KEYS = ("status", "goal", "reason", "steps", "state_summary", "hint", "new_events")


def exp_gen(profile) -> int | None:
    """The exp formula's generation: the profile's mechanics gen, 3 for a vanilla layout, None when unknown (both
    formulas and every expansion bonus are then assumed). ``profile`` is a Profile or its profile.json dict."""
    get = profile.get if isinstance(profile, dict) else lambda k: getattr(profile, k, None)
    gen = (get("mechanics") or {}).get("gen")
    return int(gen) if gen is not None else 3 if get("layout") == "vanilla" else None


def exp_bonus(m, sp: dict, *, gen: int | None, items: dict | None, player_id: int | None, bag: dict | None) -> Fraction:
    """ApplyExperienceMultipliers' factors for party member ``m`` (expansion 1.9.3; Gen 3 has only the first two).
    ``sp``: its species record, ``items``: the extracted items {id: rec}, ``bag``: read_bag's result. A fact that cannot
    be read counts as present: this number guards the level cap."""
    items = items or {}
    b = Fraction(1)
    held = getattr(m, "held_item", None)
    if held is None or held in {int(k) for k, v in items.items() if v.get("hold_effect_name") == "LUCKY_EGG"} \
            or (held and not items):
        b *= Fraction(3, 2)                                     # Lucky Egg
    ot = getattr(m, "ot_id", None)
    if ot is None or player_id is None or ot != player_id:
        b *= Fraction(3, 2) if gen == 3 else Fraction(17, 10)   # traded; the foreign-language 1.7 (language not read)
    if gen == 3:
        return b
    if gen is None or gen >= 6:
        evos = sp.get("evolutions")
        if evos is None or any(str(e.get("method_name", "LEVEL")).startswith("LEVEL") and e.get("param", 0) <= m.level
                               for e in evos):
            b *= Fraction(4915, 4096)                           # B_UNEVOLVED_EXP_MULTIPLIER: past its evolution level
        if getattr(m, "friendship", None) is None or m.friendship >= 200:
            b *= Fraction(4915, 4096)                           # affection 4+ hearts (B_AFFECTION_MECHANICS not known off)
    for rec in (v for v in items.values() if v.get("name") == "Exp. Charm"):
        rows = (bag or {}).get(rec.get("pocket"))
        if not isinstance(rows, list) or any(r.get("id") == rec["id"] for r in rows):
            b *= Fraction(3, 2)                                 # Exp. Charm in the bag
            break
    return b


def exp_estimate(base_yield: int, foe_level: int, my_level: int, *, gen: int | None = None, shared: bool = False,
                 bonus: Fraction | float = 1, cap: int | None = None, exp_cap: dict | None = None) -> int:
    """An upper bound of the exp one KO gives one member (expansion 1.9.3 Cmd_getexp, at GEN_LATEST configs: no split
    between battlers; a trainer battle's x1.5, where the gen has it, is the caller's, through ``bonus``): yield x foe
    level / 5 with the Gen 5 level scaling (gen >= 5), or / 7 (gen 3); the larger of both when ``gen`` is None. ``shared``: a member that was never sent in and gains
    only through the Exp. Share gets half. ``bonus``: exp_bonus(). ``cap``/``exp_cap`` (profile mechanics.exp_cap):
    the soft cap divides by ``at_cap_divisor`` (before the scaling, as the logs show) only at a level that equals the
    cap and is one of ``proven_caps`` (the game's own cap is not read); under the cap B_LEVEL_CAP_EXP_UP is assumed on
    unless ``below_cap_boost`` is false."""
    ec = exp_cap or {}
    div = int(ec.get("at_cap_divisor") or 1) if cap is not None and my_level == cap and cap in (ec.get("proven_caps") or ()) else 1
    outs = []
    for scaled in ((True, False) if gen is None else (gen >= 5,)):
        exp = base_yield * foe_level // (5 if scaled else 7)
        if shared:
            exp = max(exp // 2, 1)
        exp = int(exp // div * Fraction(bonus))
        if scaled:   # sExperienceScalingFactors[i] = floor(i ** 2.5)
            exp = exp * isqrt((2 * foe_level + 10) ** 5) // isqrt((foe_level + my_level + 10) ** 5) + 1
        outs.append(exp)
    exp = max(outs)
    if cap is not None and my_level < cap and gen != 3 and ec.get("kind") != "none" and ec.get("below_cap_boost") is not False:
        exp += exp // (16, 8, 4, 2, 1)[min(cap - my_level, 4)]
    return exp


def one_shot(preview, mon) -> bool:
    """True when a foe move in the preview's ``theirs`` can KO ``mon`` at its HP (max roll or crit; the test of
    preview.switch_ins), or when the preview cannot tell (an error, a calc error on a move, a move of unknown damage): never guessed safe."""
    rows = preview.get("theirs") if isinstance(preview, dict) and "error" not in preview else None
    if not isinstance(rows, list):
        return True
    for r in rows:
        if "blocked" in r or "survives_at_1" in r:      # Sturdy / Focus Sash, every fact read: one hit leaves 1 HP
            continue
        if r.get("damage") == "unknown" or "error" in r:
            return True
        if _kills(r, "maxPct", mon.hp, mon.max_hp) or _kills(r, "critMaxPct", mon.hp, mon.max_hp):   # bound counts
            return True
    return False


class GrindMixin(StatusMixin):
    """Expects Executor's _state(), find_encounter, battle_turn, battle_preview, party_order, use_item, _item_table,
    _bag_qty and profile; exp_share / set_exp_share when present."""

    _species_cache: dict | None = None
    _shed_cache: frozenset | None = None

    def _species(self) -> dict:
        """extracted/species.json as stored (str keys), {} when absent; also read by PcMixin._read_pc."""
        if self._species_cache is None:
            self._species_cache = Extracted(paths.rom_dir(self.profile.rom_id) / "extracted")._load("species") or {}
        return self._species_cache

    def _mon_key(self, m) -> int | None:
        """Which owned Pokémon ``m`` is (ledger.mon_key: personality + species, so Ninjask and Shedinja differ). Every
        state read builds new objects: never match by ``is``, nor by personality alone. Also used by PcMixin."""
        if self._shed_cache is None:
            self._shed_cache = shedinja_species(self._species())
        return mon_key(getattr(m, "personality", None), getattr(m, "species", None), self._shed_cache)

    @staticmethod
    def _frac(m) -> float:
        return m.hp / m.max_hp if getattr(m, "max_hp", 0) else 1.0

    def _move_name(self, move_id: int) -> str | None:
        try:
            return self.battle.tables.move(move_id).name
        except Exception:  # noqa: BLE001
            return None

    def _move_category(self, move_id: int) -> int:
        return self.battle.tables.move(move_id).category       # 2: Status

    def _damaging_pp(self, m) -> list | None:
        """The PP left in each of ``m``'s damaging moves; None when the move data cannot be read."""
        try:
            return [pp for mid, pp in zip(m.moves, m.pp) if mid and self._move_category(mid) != 2]
        except Exception:  # noqa: BLE001 - the per-turn preview check still applies
            return None

    def _status_hint(self, m, name: str, lead_cannot_act: bool = False) -> str:
        how = (f"{self._status_cure(name)}, then call grind again; allow_status=True does not apply: grind never starts a "
               "battle with a lead that is asleep or frozen, since it cannot act" if lead_cannot_act else
               f"{self._status_cure(name)}, then call grind again; or call grind again with allow_status=True to train "
               "with the statuses the party has now (a status gained during that call still stops it)")
        return f"{m.nickname} is {self._status_facts(m, name)}: {how}"

    def _move_slot(self, lead, name: str | None) -> int | None:
        """The slot (0-3) of the lead's move called ``name``, by move id against the live party moves; None if unknown."""
        if not name:
            return None
        hits = [i for i, mid in enumerate(getattr(lead, "moves", None) or []) if mid and (self._move_name(mid) or "").casefold() == name.casefold()]
        return hits[0] if len(hits) == 1 else None

    def _is_trainer(self) -> bool:
        try:
            from pipeline.battle.screen import read_screen
            return bool(read_screen(self.client, self.profile).is_trainer)
        except Exception:  # noqa: BLE001 - not discoverable: the intro text check below still applies
            return False

    def _would_pass(self, listed, foe, cap: int | None, shared=frozenset(), player_id: int | None = None
                    ) -> tuple[bool | None, int | None, str | None]:
        """(any listed member would pass ``cap`` on this foe's KO, highest projected level, who: "name (Lv. n)");
        None when exp is unknown. ``shared``: mon keys never sent in (they gain only through the Exp. Share);
        ``player_id``: the state's."""
        sp = self._species()
        fr = sp.get(str(getattr(foe, "species", None))) or {}
        if "exp_yield" not in fr:
            return None, None, None
        mech = getattr(self.profile, "mechanics", None) or {}
        gen, items = exp_gen(self.profile), self._item_table()
        try:
            bag = self._read_bag()
        except Exception:  # noqa: BLE001 - unreadable: the Exp. Charm is assumed in it
            bag = None
        top, who = 0, None
        for m in listed:
            rate = (sp.get(str(m.species)) or {}).get("growth_rate")
            if rate is None:
                return None, None, None
            bonus = exp_bonus(m, sp.get(str(m.species)) or {}, gen=gen, items=items, player_id=player_id, bag=bag)
            gain = exp_estimate(fr["exp_yield"], foe.level, m.level, gen=gen, shared=self._mon_key(m) in shared,
                                bonus=bonus, cap=cap, exp_cap=mech.get("exp_cap"))
            lv = level_from_exp(m.exp + gain, rate) if hasattr(m, "exp") else m.level
            if lv > top:
                top, who = lv, f"{getattr(m, 'nickname', None)} (Lv. {m.level})"
        return (cap is not None and top > cap), top, who

    def _nearest_pc(self) -> str | None:
        """'the PC here' or '<town> (<n> steps)': heal_at_center's look-up, over the places' PCs; None when unknown."""
        try:
            s = self._state()
            pcs = {p["map"]: p for p in self._nav().places if p["kind"] == "pc"}
            if f"{s.map_group}.{s.map_num}" in pcs:
                return "this Pokémon Center"
            near = min(self._routes(list(pcs), s), key=lambda r: r["steps"])
            return f"{pcs[near['map']].get('town')}'s Pokémon Center ({near['steps']} steps)"
        except Exception:  # noqa: BLE001 - only a hint: no map data, not on the graph, no route
            return None

    def _capped_stop(self, cap: int, kind, share_on: bool) -> tuple[list, str] | None:
        """(names, hint) when a living member at the cap would gain exp in grind's battles, which ends them early at the
        cap: a party Exp. Share that will be on (``share_on``: method 3 runs, or it cannot be turned off), an Exp. Share
        of unknown kind, or a held one it holds. None with no share, or a party share method 4 turns off (it then gains
        only as the switch-in that saves a lead in danger), or when nobody alive is under the cap (nothing to deposit for)."""
        if kind == "none" or (kind == "party" and not share_on):
            return None
        party = [m for m in self._state().party if hasattr(m, "level") and getattr(m, "hp", 0) > 0 and not getattr(m, "is_egg", False)]
        item = ((getattr(self.profile, "mechanics", None) or {}).get("exp_share") or {}).get("item")
        held = kind == "held"
        capped = [m for m in party if m.level == cap and (not held or getattr(m, "held_item", None) in (None, item))]
        if not capped or not any(m.level < cap for m in party):
            return None
        names = [m.nickname for m in capped]
        it = "it" if len(names) == 1 else "them"
        pc = self._nearest_pc()
        hint = (f"{', '.join(names)} {'is' if it == 'it' else 'are'} at the level cap {cap} and would take exp in these "
                f"battles ({'holding' if held else 'through'} the Exp. Share), so grind would stop early at the cap "
                "(cap_limit). No battle started (candies were used as usual). Put " + it + " in the PC first: "
                + ", ".join(f'pc_deposit("{n}", box)' for n in names)
                + " into any box but the graveyard (`pc` lists them; `bench` is only for a Pokémon over the cap; "
                "pc_deposit walks to the nearest Pokémon Center itself"
                + (f": {pc}" if pc else "") + "). "
                + (f"Take the Exp. Share off first (take_item) and give it to one that stays (give_item), or it goes into "
                   "the PC too. " if held else "")
                + f"Then call grind again, and take {it} back before the gym: "
                + ", ".join(f'pc_withdraw(box, "{n}")' for n in names)
                + ". If grind then stops with target_can_be_one_shot (nobody left can take a hit for the weak ones), or to "
                "keep " + it + " in the party anyway, call grind with keep_capped=True (it stops before a KO takes "
                + it + " over the cap).")
        return names, hint

    @staticmethod
    def _candy_plan(m, rate: str, sizes: list, have: dict, target: int, cap: int | None) -> list:
        """The Exp. Candies for ``m``, counted before use: each time the largest that stays within the target's exp,
        else the smallest that still fits; never one that would take it over ``cap``."""
        hi = exp_ceiling(cap, rate)
        goal, exp, have, plan = exp_for_level(target, rate), m.exp, dict(have), []
        while exp < goal:
            fits = [(rec, amt) for rec, amt in sizes if have.get(rec["name"], 0) > 0 and exp + amt <= hi]
            if not fits:
                break
            under = [f for f in fits if exp + f[1] <= goal]
            rec, amt = under[-1] if under else fits[0]
            plan.append(rec)
            have[rec["name"]] -= 1
            exp += amt
        return plan

    def grind(self, target_level: int | None = None, cap: int | None = None, slots: list[int] | None = None,
              max_battles: int = 20, check=None, allow_status: bool = False, keep_capped: bool = False) -> dict:
        """``check(tool, args) -> refusal | None`` asks the rules engine (each candy as use_item, battles as grind_battles).
        ``allow_status``: the statuses the party has at the call do not stop it (a new one does; never a lead that cannot act).
        ``keep_capped``: battle with a member at the cap in the party (else interrupted/capped_in_party before battles)."""
        goal = {"type": "grind", "target_level": target_level, "slots": slots, "max_battles": max_battles,
                "allow_status": allow_status, "keep_capped": keep_capped}
        s = self._state()
        party = [m for m in s.party if hasattr(m, "level") and not getattr(m, "is_egg", False)]
        if slots is not None and not all(isinstance(i, int) and 1 <= i <= len(s.party) for i in slots):
            return goal_result("failed", goal, "bad_slots", 0, s, f"party slots count from 0: 0..{len(s.party) - 1}")
        if not isinstance(max_battles, int) or not 1 <= max_battles <= 100:
            return goal_result("failed", goal, "bad_max_battles", 0, s, "max_battles is 1..100")
        limit = cap if cap is not None else 100
        target = min(target_level if target_level is not None else limit, limit)
        if slots is not None:
            listed = [s.party[i - 1] for i in slots if s.party[i - 1] in party]      # an Egg is never trained
        else:
            listed = [m for m in party if getattr(m, "hp", 0) > 0 and m.level < target] or party
        if not listed:
            return goal_result("failed", goal, "no_party", 0, s, "no Pokémon to train")
        key = self._mon_key
        order0 = [key(m) for m in s.party]
        before = {key(m): m.level for m in listed}
        report = {key(m): {"slot": order0.index(key(m)) + 1, "name": m.nickname, "used": [],
                           "skipped": {}, "_exp": getattr(m, "exp", None)} for m in listed}
        state = {"battles": 0, "steps": 0, "allow_status": allow_status}
        status0 = {key(m): status_name(m) for m in s.party}     # allow_status lets these be
        events: list = []
        items_used: dict = {}
        item_events: list = []      # each candy's use_item item_event: logged as item_used, as a direct use_item is
        es_fn, set_fn = getattr(self, "exp_share", None), getattr(self, "set_exp_share", None)
        try:
            share = es_fn() if callable(es_fn) else None
        except Exception:  # noqa: BLE001 - unread: never guessed
            share = None
        share = share if isinstance(share, dict) else {}
        share0 = share.get("on") if share.get("kind") == "party" and callable(set_fn) else None   # None: unknown
        share_now = {"on": share0}

        def pers_now():
            return [key(m) for m in self._state().party]

        def listed_now():
            now = {key(m): m for m in self._state().party if hasattr(m, "personality")}
            return [now[key(m)] for m in listed if key(m) in now]

        def behind():
            return [m for m in listed_now() if m.level < target]

        def skip(method, why, who=None):
            for m in behind() if who is None else who:
                report[key(m)]["skipped"].setdefault(method, why)

        def used(method, who):
            for m in who:
                if method not in report[key(m)]["used"]:
                    report[key(m)]["used"].append(method)

        def set_share(on: bool) -> bool:
            try:
                r = set_fn(on)
            except Exception:  # noqa: BLE001
                return False
            if isinstance(r, dict) and r.get("status") == "done":
                share_now["on"] = on
                return True
            return False

        names0 = {key(m): getattr(m, "nickname", None) for m in s.party}

        def swaps(cur) -> list:
            """The party_order(a, b) swaps that put ``cur`` (mon keys) back in the order found."""
            cur, out = list(cur), []
            for i, p in enumerate(order0):
                if i < len(cur) and cur[i] != p and p in cur:
                    j = cur.index(p)
                    out.append((i + 1, j + 1))
                    cur[i], cur[j] = cur[j], cur[i]
            return out

        def share_read():
            try:
                return (es_fn() or {}).get("on")
            except Exception:  # noqa: BLE001 - unread: reported as unknown, never guessed
                return None

        def restore() -> dict:
            """Puts the order and the Exp. Share back (overworld only), then reports what it reads, never what it meant
            to do. Nothing is left pending for a later call: what is not restored is the player's, with the exact calls."""
            st = self._state()
            why = None
            if getattr(st, "mode", None) != "overworld":
                why = f"not in the overworld ({getattr(st, 'mode', None)}): once back in the overworld, make the calls in fix"
            else:
                for a, b in swaps(pers_now()):
                    r = self.party_order(a, b)
                    state["steps"] += r.get("steps", 0)
                    if r.get("status") != "done":
                        why = f"party_order failed ({r.get('reason')}): make the calls in fix"
                        break
                if share0 is not None and share_read() != share0 and not set_share(share0):
                    why = why or "set_exp_share failed: make the calls in fix"
            order1 = pers_now()
            share1 = share_read() if share0 is not None else None
            out = {"party_order": order1 == order0, "exp_share": share0 is None or share1 == share0}
            if not all(out.values()):
                fix = [f"party_order({a - 1}, {b - 1})" for a, b in swaps(order1)]   # the player counts from 0
                if not out["exp_share"]:
                    fix.append(f"set_exp_share({share0})")
                out.update(found={"party_order": [names0.get(k) for k in order0], "exp_share": share0},
                           now={"party_order": [names0.get(k) for k in order1], "exp_share": share1},
                           fix=fix, why=why or "read back after the stop")
            return out

        def finish(status, reason, hint=None, **extra):
            back = restore()
            st = self._state()
            now = {key(m): m for m in listed_now()}
            members = []
            for m in listed:
                rp = dict(report[key(m)])
                e0, eb, m1 = rp.pop("_exp"), rp.pop("_exp_b", None), now.get(key(m))
                e1 = getattr(m1, "exp", None)
                rp.update(before=before[key(m)], after=m1.level if m1 else before[key(m)],
                          gained_exp=e1 - e0 if isinstance(e0, int) and isinstance(e1, int) else None)
                if state["battles"] and isinstance(eb, int) and isinstance(e1, int):   # the battles' pace, candies apart
                    per = (e1 - eb) / state["battles"]
                    rate = (self._species().get(str(m1.species)) or {}).get("growth_rate")
                    rp["exp_per_battle"] = round(per, 1)
                    if rate and m1.level < target:
                        rp["battles_to_target"] = int(-(-(exp_for_level(target, rate) - e1) // per)) if per > 0 else None
                members.append(rp)
            out = goal_result(status, goal, reason, state["steps"], st, hint)
            out.update(battles=state["battles"], turns=state.get("turns", 0), switches=state.get("switches", 0),
                       target=target, cap=cap, members=members, restored=back,
                       exp_share={k: share.get(k) for k in ("have", "on", "kind")} if share else "unknown",
                       levels={"before": [r["before"] for r in members], "after": [r["after"] for r in members]})
            if items_used:
                out["items_used"] = dict(items_used)
            if events:
                out["new_events"] = list(events)
            if item_events:
                out["item_events"] = list(item_events)
            out["grind_event"] = {"type": "grind_session", "battles": state["battles"], "target": target, "cap": cap,
                                  "levels_before": list(out["levels"]["before"]), "levels_after": list(out["levels"]["after"]),
                                  "items_used": dict(items_used), "methods": {r["name"]: r["used"] for r in members},
                                  "turns": state.get("turns", 0), "switches": state.get("switches", 0),
                                  "exp_per_battle": {r["name"]: r.get("exp_per_battle") for r in members},
                                  "skipped": {r["name"]: r["skipped"] for r in members},
                                  "stopped": f"{status}/{reason}"}
            out.update(extra)
            return out

        def reached(now) -> str | None:
            low = min(m.level for m in now) if now else target
            if low >= target:
                return "target_reached"
            if not any("exp_yield" in v for v in self._species().values()) and low >= target - 1:
                return "near_target"
            return None

        def dead_by_rules():
            """The engine's stop for a party member dead by the rules whatever its HP reads (no engine: None, HP only)."""
            why = check("grind_party", {}) if check else None
            if why:
                head, _, rest = why.partition(":")
                return ("interrupted" if head.strip() == "fainted_member" else "failed", head.strip(), rest.strip() or why)
            return None

        stop = dead_by_rules()
        if stop:
            return finish(*stop)
        r0 = reached(listed)
        if r0:
            return finish("done", r0, f"the Pokémon to train are already Lv. {min(m.level for m in listed)} (target {target})")

        # -- 1, 2: candies, counted before use; no battle, anywhere ---------------------------------------
        def use(rec, m) -> dict | None:
            """One candy on ``m`` through use_item: None when used, {"skip": why} on a rules refusal, else its result."""
            slot = pers_now().index(key(m)) + 1
            why = check("use_item", {"item": rec["name"], "slot": slot}) if check else None
            if why:
                return {"skip": why.partition(":")[0].strip()}
            r = self.use_item(rec["name"], slot)
            state["steps"] += r.get("steps", 0)
            events.extend(r.get("new_events") or [])
            if isinstance(r.get("item_event"), dict):
                item_events.append(r["item_event"])
            if r.get("status") != "done":
                return r
            items_used[rec["name"]] = items_used.get(rec["name"], 0) + 1
            return None

        rare, sizes = candies((self._item_table() or {}).values())
        sp = self._species()
        for method, recs in (("exp_candy", sizes), ("rare_candy", [(rare, 0)] if rare else [])):
            if not behind():
                break
            if not recs:
                skip(method, "no_exp_candy_in_rom" if method == "exp_candy" else "no_rare_candy_in_rom")
                continue
            have = {rec["name"]: self._bag_qty(rec) for rec, _ in recs}
            if not any(have.values()):
                skip(method, "none_in_bag")
                continue
            for m in sorted(behind(), key=lambda x: x.level):
                if method == "exp_candy":
                    rate = (sp.get(str(m.species)) or {}).get("growth_rate")
                    if rate is None or not isinstance(getattr(m, "exp", None), int):
                        skip(method, "exp_unknown", [m])
                        continue
                    plan = self._candy_plan(m, rate, sizes, have, target, cap)
                else:
                    plan = [rare] * min(have[rare["name"]], target - m.level)
                if not plan:
                    skip(method, "would_pass_cap" if any(have.values()) else "none_in_bag", [m])
                for rec in plan:
                    r = use(rec, m)
                    if r is None:
                        have[rec["name"]] -= 1
                        used(method, [m])
                    elif "skip" in r:
                        skip(method, r["skip"], [m])
                        break
                    else:       # a move to learn, an evolution, a refusal by the game: the player's, as use_item gives it
                        return finish(r.get("status", "failed"), r.get("reason", "use_item_failed"), r.get("hint"),
                                      use_item=r.get("reason"), **{k: v for k, v in r.items() if k not in RESULT_KEYS})
        if not behind():
            return finish("done", "target_reached")

        # -- 3, 4: battles, on a used area only -----------------------------------------------------------
        for m in listed_now():
            report[key(m)]["_exp_b"] = getattr(m, "exp", None)
        why = check("grind_battles", {}) if check else None
        if why:
            head, _, rest = why.partition(":")
            return finish("failed", head.strip(), rest.strip() or why)

        def battles(method, pick, share_off, guard):
            """Battle until a stop: (status, reason, hint[, extra])."""
            while state["battles"] < max_battles:
                now = listed_now()
                reason = reached(now)
                if reason:
                    return ("done", reason, None)
                party_now = self._state().party
                if any(not hasattr(m, "hp") for m in party_now):      # a bad-checksum slot: never battle with a party it cannot read
                    return ("interrupted", "party_unreadable", "a party slot could not be read: check team, then call grind again")
                stop = dead_by_rules()      # before every pick of lead, target and switch-ins
                if stop:
                    return stop
                dead = [m for m in party_now if m.hp == 0 and not getattr(m, "is_egg", False)]
                if dead:   # the game sends out someone else, so party[0] would not be the lead; fainted means dead here
                    return ("interrupted", "fainted_member", f"{dead[0].nickname} has fainted: bury it, then call grind again")
                p = pick()
                if p is None:
                    return ("done", "no_share_lead", None)
                k = key(p)          # the lead as read now (its PP, status, HP), never an earlier snapshot
                lead = next(m for m in party_now if key(m) == k)
                fought = state.setdefault("fought", set()) | {k}
                for m in party_now:     # checked between battles: a status taken in one ends grind after that battle
                    b = status_name(m) if m.hp > 0 and key(m) in fought else None
                    if not b:
                        continue
                    stuck = key(m) == k and b in CANNOT_ACT
                    if stuck or not allow_status or status0.get(key(m)) != b:
                        return ("interrupted", "status", self._status_hint(m, b, stuck))
                low = [m for m in party_now if 0 < m.hp and self._frac(m) < LOW_HP and not getattr(m, "is_egg", False)]
                if low:
                    return ("interrupted", "low_hp", f"{low[0].nickname} is at {low[0].hp}/{low[0].max_hp}: heal (heal_at_center or use_item) and call grind again")
                pp = self._damaging_pp(lead)
                if pp == []:
                    return ("interrupted", "no_damaging_move", f"{lead.nickname} knows no damaging move")
                if pp is not None and not any(pp):
                    return ("interrupted", "no_pp", f"{lead.nickname} has no PP left in its damaging moves: heal at a "
                            "Pokémon Center (heal_at_center restores PP) or use an Ether, then call grind again")
                idx = pers_now().index(k)
                if idx:
                    po = self.party_order(1, idx + 1)
                    state["steps"] += po.get("steps", 0)
                    if po.get("status") != "done":
                        return (po.get("status", "failed"), po.get("reason", "party_order_failed"), po.get("hint"),
                                {"party_order": po.get("reason")})
                used(method, behind() if method == "exp_share" else [lead])
                r = self.find_encounter("land", purpose="grind")
                state["steps"] += r.get("steps", 0)
                if not (r["status"] == "done" and r["reason"] == "battle"):
                    if r["reason"] in ("not_in_overworld", "script_lock") and hasattr(self, "_await_battle"):
                        if self._await_battle(self._state()).mode == "battle":      # the battle intro locked the screen mid-walk
                            r = {"status": "done", "reason": "battle", "steps": 0}
                    if r["status"] == "done" and r["reason"] == "battle":
                        pass
                    elif r["reason"] == "step_budget":
                        continue
                    else:
                        return (r["status"], r["reason"], r.get("hint"), {"find_encounter": r["reason"]})
                out = self._grind_battle(cap, state, share_off=share_off, guard={key(m) for m in guard()})
                if out is not None:
                    return out
                state["battles"] += 1
            return ("done", "max_battles", f"{state['battles']} battles done, target {target} not reached")

        def trainee():
            return min(behind(), key=lambda m: m.level)

        def strongest():
            """Method 3's lead, read now: the strongest living member under the cap other than the one method 4 would
            put in front. A member at the cap (only with keep_capped) gains through the Exp. Share; the per-turn cap
            projection keeps it from passing the cap. None when nobody else is under the cap."""
            low = key(trainee())
            under = [m for m in self._state().party if getattr(m, "hp", 0) > 0 and not getattr(m, "is_egg", False)
                     and hasattr(m, "level") and (cap is None or m.level < cap) and key(m) != low]
            return max(under, key=lambda m: (m.level, m.hp)) if under else None

        def no_lead() -> str:
            at = [f"{m.nickname} (Lv. {m.level})" for m in self._state().party if getattr(m, "hp", 0) > 0
                  and not getattr(m, "is_egg", False) and hasattr(m, "level") and cap is not None and m.level >= cap]
            return (f"skipped: nobody but {trainee().nickname} is under the cap {cap} to lead with the Exp. Share on "
                    f"({', '.join(at) or 'nobody'} at the cap); method 4 (Exp. Share off, the member to train in front) "
                    "was used instead")
        kind = share.get("kind")
        if not keep_capped and cap is not None:
            stop = self._capped_stop(cap, kind, share0 is None or strongest() is not None)
            if stop:
                return finish("interrupted", "capped_in_party", stop[1], capped=stop[0])
        why3 =("exp_share_held" if kind == "held" else "no_exp_share" if kind == "none"
                else "exp_share_unknown" if share0 is None else no_lead() if strongest() is None else None)
        if why3 is None and not (share_now["on"] or set_share(True)):
            why3 = "exp_share_unknown"
        if why3:
            skip("exp_share", why3)
        else:
            out = battles("exp_share", strongest, False, list)
            if out[1] == "no_share_lead":       # the lead reached the cap: the rest go on by method 4
                skip("exp_share", no_lead())
            elif out[:2] == ("done", "cap_limit"):
                skip("exp_share", f"stopped: with the Exp. Share on, {out[2]}; method 4 (Exp. Share off, the member "
                     "to train in front) was used instead")
            else:
                return finish(*out[:3], **(out[3] if len(out) > 3 else {}))
        # method 4 wants the share off; when it cannot be known off, every living member stays in the cap projection
        share_off = kind == "none" or (share0 is not None and (not share_now["on"] or set_share(False)))
        if not share_off:
            skip("target_lead", "exp_share_unknown" if kind != "held" else "exp_share_held")
        out = battles("target_lead", trainee, share_off, behind)
        if out[1] == "target_can_be_one_shot":
            skip("target_lead", "target_can_be_one_shot")
        return finish(*out[:3], **(out[3] if len(out) > 3 else {}))

    def _grind_battle(self, cap, state, share_off: bool = False, guard=frozenset()):
        """Play one wild battle. None when it ended normally, else (status, reason, hint[, extra]). ``share_off``: only
        the battlers gain exp, so the cap projection covers them, not the whole party. No lead stays on the field while the
        preview says one foe hit (or crit) can KO it. ``guard``: mon keys (_mon_key) never switched in (the training targets);
        a guarded lead with nobody to take over ends target_can_be_one_shot, any other low_hp."""
        r = self.battle_turn({"advance": True})
        state["steps"] += r.get("steps", 0)
        hint = (r.get("hint") or "").lower()
        if "would like to battle" in hint or self._is_trainer():
            return ("interrupted", "trainer_battle", "a trainer battle started: grind stops (the battle is yours to play)")
        seen: set = set()
        for _ in range(MAX_TURNS):
            if r["status"] == "done" and r["reason"] in BATTLE_END:
                return None
            if r["status"] == "done" and r["reason"] == "battle_lost":
                return ("interrupted", "battle_lost", r.get("hint"), {"battle": r["reason"]})
            if not (r["status"] == "done" and r["reason"] == "turn"):
                return (r["status"] if r["status"] != "done" else "interrupted", r["reason"], r.get("hint"), {"last": r.get("reason")})
            st = self._state()
            foe = (getattr(st, "enemy_party", None) or [None])[0]
            if foe is None:
                r = self.battle_turn({"advance": True})
                continue
            active = getattr(getattr(self, "battle", None), "_active_personality", lambda: None)()   # gBattleMons[0]
            lead = next((m for m in st.party if getattr(m, "personality", None) == active),
                        next((m for m in st.party if getattr(m, "hp", 0) > 0 and not getattr(m, "is_egg", False)), st.party[0]))
            seen.add(self._mon_key(lead))
            state.setdefault("fought", set()).add(self._mon_key(lead))
            living = [m for m in st.party if hasattr(m, "level") and hasattr(m, "hp") and m.hp > 0 and not getattr(m, "is_egg", False)]
            # every living member can gain EXP (a switch changes who fights, a party Exp. Share feeds all): project over
            # all of them each turn, or only over this battle's battlers when the Exp. Share is known off
            pid = getattr(st, "player_id", None)
            over, top, who = self._would_pass([m for m in living if not share_off or self._mon_key(m) in seen], foe, cap,
                                         {self._mon_key(m) for m in living} - seen, pid)
            if over is not False:
                if over is None:
                    return self._run_away(state, "done", "cap_unknown", "cannot project the level cap (exp_yield/growth_rate missing)")
                return self._run_away(state, "done", "cap_limit", f"a KO would take {who} to Lv. {top}, over the cap {cap}")

            def can_take(m):
                return (self._mon_key(m) != self._mon_key(lead) and m in living and self._mon_key(m) not in guard and self._frac(m) >= HEALTHY_HP
                        # a statused member only with allow_status, and never one that cannot act
                        and (not (b := status_name(m)) or state.get("allow_status") and b not in CANNOT_ACT)
                        and (pp := self._damaging_pp(m)) != [] and (pp is None or any(pp))
                        and (not share_off or self._would_pass([m], foe, cap, player_id=pid)[0] is False))

            def switch_to(pv) -> int | None:
                """The strongest member to switch in: its switch_ins row has no warning and the foe's strongest
                hit leaves it at DANGER_HP or more. None when nobody is safe."""
                alts = []
                for row in (pv.get("switch_ins") if isinstance(pv, dict) else None) or []:
                    i = row.get("slot") if isinstance(row, dict) else None
                    if "warning" in row or "error" in row or not isinstance(i, int) or not 0 <= i < len(st.party):
                        continue
                    m = st.party[i]
                    hits = [r for r in row.get("theirs") or [] if "blocked" not in r]
                    if not can_take(m) or any(r.get("damage") == "unknown" for r in hits):
                        continue
                    worst = max([upper_pct(r, "maxPct") or 0 for r in hits], default=0) * m.max_hp / 100
                    hp = m.hp - ((row.get("entry") or {}).get("damage") or 0)     # its row's hp: after entry hazards
                    if (hp - worst) / m.max_hp >= DANGER_HP:
                        alts.append((m.level, i))
                return max(alts)[1] if alts else None
            pv = self.battle_preview()      # every lead, every turn: no lead stays in where one foe hit can KO it
            state["turns"] = state.get("turns", 0) + 1
            if one_shot(pv, lead):
                alt = switch_to(pv)
                if alt is None:
                    if self._mon_key(lead) in guard:
                        return self._run_away(state, "done", "target_can_be_one_shot",
                                              f"one foe hit can KO {lead.nickname} and nobody can take its place safely")
                    return self._run_away(state, "interrupted", "low_hp", f"{lead.nickname} is in danger (one foe hit can "
                                          "KO it) and nobody healthy can take over")
                r = self.battle_turn({"switch": alt})
                state["switches"] = state.get("switches", 0) + 1
                state["steps"] += r.get("steps", 0)
                continue
            rows = [m for m in (r.get("state_summary") or {}).get("mine") or [] if isinstance(m, dict) and not m.get("status")]
            moves = [(i, m) for i, m in enumerate(rows)       # damaging, with PP, not blocked, not of no effect
                     if "expected_pct" in m and m.get("pp", 1) > 0 and "blocked" not in m and (m.get("maxPct") or 0) > 0]
            if not moves:
                if rows and all(m.get("pp", 1) == 0 or "blocked" in m for m in rows) and any(m.get("pp", 1) == 0 for m in rows):
                    return self._run_away(state, "interrupted", "no_pp", f"{lead.nickname} has no PP left in a damaging "
                                          "move it can use: heal at a Pokémon Center (heal_at_center restores PP)")
                return self._run_away(state, "interrupted", "no_damaging_move", f"{lead.nickname} has no damaging move with PP")
            best = max(moves, key=lambda im: im[1]["expected_pct"])[1]
            slot = self._move_slot(lead, best.get("move"))
            if slot is None:
                return self._run_away(state, "interrupted", "move_unknown", f"cannot map {best.get('move')!r} to one of {lead.nickname}'s move slots by id")
            r = self.battle_turn({"move": slot})
            state["steps"] += r.get("steps", 0)
        return ("interrupted", "turn_limit", f"the battle went over {MAX_TURNS} turns")

    def _run_away(self, state, status, reason, cause):
        """Press RUN once. (status, reason) only when the battle really ended; a failed run (Can't escape!, Arena Trap,
        a prompt) is interrupted/run_failed: the battle is the agent's to play, grind presses nothing more."""
        rr = self.battle_turn({"run": True})
        state["steps"] += rr.get("steps", 0)
        if rr["status"] == "done" and rr["reason"] in BATTLE_END:
            return (status, reason, f"{cause}: ran")
        if rr["status"] == "done" and rr["reason"] == "battle_lost":
            return ("interrupted", "battle_lost", f"{cause}; tried to run: {rr.get('hint') or 'lost'}", {"battle": rr["reason"]})
        if rr["status"] == "done" and rr["reason"] == "outcome_unknown":      # ended, its text was missed
            return ("interrupted", "outcome_unknown", f"{cause}; tried to run: the battle ended, outcome unread",
                    {"last": rr["reason"]})
        if rr["reason"] in ("timeout", "bridge_error", "unknown_screen"):     # nobody knows if the battle is still on
            return ("interrupted", "run_failed", f"{cause}; tried to run: {rr.get('hint') or rr['reason']}. The battle "
                    "state is unknown: check get_state", {"last": rr.get("reason")})
        return ("interrupted", "run_failed", f"{cause}; tried to run: {rr.get('hint') or rr['reason']}. The battle is "
                "still open: play it yourself (battle_turn)", {"last": rr.get("reason")})
