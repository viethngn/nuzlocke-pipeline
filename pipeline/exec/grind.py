"""grind: train party members up to a target level (never above the level cap), by the owner's fixed order of methods.

1. Exp. Candies (if the ROM has them: in the extracted items an Exp. Candy has Rare Candy's field function and
   hold_param 1-5) and then 2. Rare Candies: no battle, anywhere. Counted before use from the exp tables: only what
   keeps the member at or under the cap (a Rare Candy only for a whole level up to the target), each one through
   ``use_item``.
3. Exp. Share on, the strongest member in front (a party Exp. Share only): the weak ones level without taking a hit.
   It ends once a KO would take the lead (or anyone) over the cap.
4. Exp. Share off, the lowest member to train in front. Each turn it is on the field the battle preview must show that
   no foe hit (or crit) can KO it; else it switches to a strong member whose ``switch_ins`` row has no warning, or runs.

Battles: ``find_encounter("land", purpose="grind")`` on a used area, the best damaging move from the preview, never a
ball. It switches when the lead is in danger only to a member whose ``switch_ins`` row has no warning and whom the
foe's strongest hit leaves at 30% HP or more (healthy, no status, damaging PP left), else it runs. Before each attack the
experience the foe would give is estimated from the species' ``exp_yield`` and the growth-rate table, over every
living member (only over the battlers when the Exp. Share is known off): if one would pass the cap, it runs. Without
an ``exp_yield`` it stops at target - 1. The party order and the Exp. Share are put back at the end (overworld only).

Stops (status/reason): done/target_reached, done/cap_limit (the next KO would pass the cap: ran from it),
done/near_target (no exp data: stopped at target - 1), done/max_battles, done/target_can_be_one_shot (nobody could
take the hit for it: ran), interrupted/status (a member that fought is poisoned, burned, asleep, frozen or paralyzed,
unless Poison Heal / Magic Guard make it harmless: checked between battles), interrupted/no_pp (the lead's damaging
moves are out of PP: before a battle, or it ran), interrupted/low_hp (a living member under 40% HP: heal first), interrupted/fainted_member
(0 HP, or dead by the rules engine's check whatever its HP: bury it first), interrupted/party_unreadable, interrupted/trainer_battle, interrupted/no_damaging_move,
interrupted/run_failed (RUN did not end the battle: it is still open and grind presses nothing more), the rules
engine's refusal of battles on an unused area, and the underlying result for anything unexpected (a move-learn
prompt, an evolution, a loss, a failed use_item or party_order) with nothing answered.
"""
from __future__ import annotations

from pipeline import paths
from pipeline.battle.state import decode_status
from pipeline.exec.result import goal_result
from pipeline.nuzlocke.candies import candies, exp_ceiling
from pipeline.nuzlocke.lookups import Extracted
from pipeline.state.storage import exp_for_level, level_from_exp

LOW_HP = 0.40
DANGER_HP = 0.30
HEALTHY_HP = 0.60
MAX_TURNS = 30
BATTLE_END = ("battle_won", "ran", "foe_fled", "caught")
RESULT_KEYS = ("status", "goal", "reason", "steps", "state_summary", "hint", "new_events")
# decode_status name -> (how the hint says it, the items.json cure word, drains HP)
BAD_STATUS = {"psn": ("poisoned", "poison", True), "tox": ("badly poisoned", "poison", True),
              "brn": ("burned", "burn", True), "frb": ("frostbitten", "freeze", True),
              "slp": ("asleep", "sleep", False), "frz": ("frozen", "freeze", False), "par": ("paralyzed", "paralysis", False)}


def exp_estimate(base_yield: int, foe_level: int, my_level: int) -> int:
    """An upper estimate of the experience a wild foe gives one member: the larger of the Gen 3 formula and the
    Gen 5+ scaled one (expansion can use either)."""
    g3 = base_yield * foe_level // 7
    g5 = int(base_yield * foe_level / 5 * ((2 * foe_level + 10) / (foe_level + my_level + 10)) ** 2.5) + 1
    return max(g3, g5)


def one_shot(preview, mon) -> bool:
    """True when a foe move in the preview's ``theirs`` can KO ``mon`` at its HP (max roll or crit; the test of
    preview.switch_ins), or when the preview cannot tell (an error, a calc error on a move, a move of unknown damage): never guessed safe."""
    rows = preview.get("theirs") if isinstance(preview, dict) and "error" not in preview else None
    if not isinstance(rows, list):
        return True
    for r in rows:
        if "blocked" in r:
            continue
        if r.get("damage") == "unknown" or "error" in r:
            return True
        if max(r.get("maxPct") or 0, r.get("critMaxPct") or 0) * mon.max_hp / 100 >= mon.hp - 0.5:
            return True
    return False


class GrindMixin:
    """Expects Executor's _state(), find_encounter, battle_turn, battle_preview, party_order, use_item, _item_table,
    _bag_qty and profile; exp_share / set_exp_share when present."""

    _species_cache: dict | None = None

    def _species(self) -> dict:
        """extracted/species.json as stored (str keys), {} when absent; also read by PcMixin._read_pc."""
        if self._species_cache is None:
            self._species_cache = Extracted(paths.rom_dir(self.profile.rom_id) / "extracted")._load("species") or {}
        return self._species_cache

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

    def _ability(self, m) -> str | None:
        try:
            t = self.battle.tables
            ab = t.species(m.species).abilities[m.ability_slot]
            return t.ability(ab).name if ab else None
        except Exception:  # noqa: BLE001 - unread: never taken as harmless
            return None

    def _damaging_pp(self, m) -> list | None:
        """The PP left in each of ``m``'s damaging moves; None when the move data cannot be read."""
        try:
            return [pp for mid, pp in zip(m.moves, m.pp) if mid and self._move_category(mid) != 2]
        except Exception:  # noqa: BLE001 - the per-turn preview check still applies
            return None

    def _bad_status(self, m) -> str | None:
        """``m``'s status when it drains HP or stops it acting reliably, unless its ability makes it harmless
        (Poison Heal on poison; Magic Guard on poison, burn, frostbite). Other abilities are not modelled (Guts:
        the burn still drains)."""
        name = decode_status(getattr(m, "status", 0) or 0)["name"]
        if name not in BAD_STATUS:
            return None
        ab = "".join(c for c in (self._ability(m) or "").lower() if c.isalnum())
        if (ab == "poisonheal" and name in ("psn", "tox")) or (ab == "magicguard" and BAD_STATUS[name][2]):
            return None
        return name

    def _status_hint(self, m, name: str) -> str:
        said, cure, _ = BAD_STATUS[name]
        try:
            fits = [v for v in (self._item_table() or {}).values()
                    if cure in ((v.get("effect") or {}).get("cure") or []) and self._bag_qty(v) > 0]
        except Exception:  # noqa: BLE001 - an unread bag: the Center still works
            fits = []
        rec = min(fits, key=lambda v: len(v["effect"]["cure"]), default=None)     # the narrowest cure: Antidote before Full Heal
        how = f"use_item {rec['name']} (in the bag) or heal at a Pokémon Center" if rec else "heal at a Pokémon Center"
        return f"{m.nickname} is {said}: {how}, then call grind again"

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

    def _would_pass(self, listed, foe, cap: int | None) -> tuple[bool | None, int | None]:
        """(any listed member would pass ``cap`` on this foe's KO, highest projected level); None when exp is unknown."""
        sp = self._species()
        fr = sp.get(str(getattr(foe, "species", None))) or {}
        if "exp_yield" not in fr:
            return None, None
        top = 0
        for m in listed:
            rate = (sp.get(str(m.species)) or {}).get("growth_rate")
            if rate is None:
                return None, None
            gain = exp_estimate(fr["exp_yield"], foe.level, m.level)
            top = max(top, level_from_exp(m.exp + gain, rate)) if hasattr(m, "exp") else max(top, m.level)
        return (cap is not None and top > cap), top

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
              max_battles: int = 20, check=None) -> dict:
        """``check(tool, args) -> refusal | None`` asks the rules engine (each candy as use_item, battles as grind_battles)."""
        goal = {"type": "grind", "target_level": target_level, "slots": slots, "max_battles": max_battles}
        s = self._state()
        party = [m for m in s.party if hasattr(m, "level") and not getattr(m, "is_egg", False)]
        if slots is not None and not all(isinstance(i, int) and 1 <= i <= len(s.party) for i in slots):
            return goal_result("failed", goal, "bad_slots", 0, s, f"slots are 1..{len(s.party)}")
        if not isinstance(max_battles, int) or not 1 <= max_battles <= 100:
            return goal_result("failed", goal, "bad_max_battles", 0, s, "max_battles is 1..100")
        limit = cap if cap is not None else 100
        target = min(target_level if target_level is not None else limit, limit)
        if slots is not None:
            listed = [s.party[i - 1] for i in slots if hasattr(s.party[i - 1], "level")]
        else:
            listed = [m for m in party if getattr(m, "hp", 0) > 0 and m.level < target] or party
        if not listed:
            return goal_result("failed", goal, "no_party", 0, s, "no Pokémon to train")
        order0 = [getattr(m, "personality", None) for m in s.party]
        before = {m.personality: m.level for m in listed}
        report = {m.personality: {"slot": order0.index(m.personality) + 1, "name": m.nickname, "used": [],
                                  "skipped": {}, "_exp": getattr(m, "exp", None)} for m in listed}
        state = {"battles": 0, "steps": 0}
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
            return [getattr(m, "personality", None) for m in self._state().party]

        def listed_now():
            now = {m.personality: m for m in self._state().party if hasattr(m, "personality")}
            return [now[m.personality] for m in listed if m.personality in now]

        def behind():
            return [m for m in listed_now() if m.level < target]

        def skip(method, why, who=None):
            for m in behind() if who is None else who:
                report[m.personality]["skipped"].setdefault(method, why)

        def used(method, who):
            for m in who:
                if method not in report[m.personality]["used"]:
                    report[m.personality]["used"].append(method)

        def set_share(on: bool) -> bool:
            try:
                r = set_fn(on)
            except Exception:  # noqa: BLE001
                return False
            if isinstance(r, dict) and r.get("status") == "done":
                share_now["on"] = on
                return True
            return False

        def restore() -> dict:
            st = self._state()
            if getattr(st, "mode", None) != "overworld":
                return {"party_order": order0 == pers_now(), "exp_share": share_now["on"] == share0,
                        "why": f"not in the overworld ({getattr(st, 'mode', None)}): put them back yourself"}
            out = {"party_order": True, "exp_share": True}
            for i, p in enumerate(order0):
                cur = pers_now()
                if i < len(cur) and cur[i] != p and p in cur:
                    r = self.party_order(i + 1, cur.index(p) + 1)
                    state["steps"] += r.get("steps", 0)
                    if r.get("status") != "done":
                        out.update(party_order=False, why=f"party_order failed ({r.get('reason')}): put the order back yourself")
                        break
            if share_now["on"] != share0 and not set_share(share0):
                out["exp_share"] = False
            return out

        def finish(status, reason, hint=None, **extra):
            back = restore()
            st = self._state()
            now = {m.personality: m for m in listed_now()}
            members = []
            for m in listed:
                rp = dict(report[m.personality])
                e0, m1 = rp.pop("_exp"), now.get(m.personality)
                e1 = getattr(m1, "exp", None)
                rp.update(before=before[m.personality], after=m1.level if m1 else before[m.personality],
                          gained_exp=e1 - e0 if isinstance(e0, int) and isinstance(e1, int) else None)
                members.append(rp)
            out = goal_result(status, goal, reason, state["steps"], st, hint)
            out.update(battles=state["battles"], target=target, cap=cap, members=members, restored=back,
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
            slot = pers_now().index(m.personality) + 1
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
                lead = pick()
                fought = state.setdefault("fought", set()) | {lead.personality}
                sick = [(m, b) for m in party_now if m.hp > 0 and m.personality in fought and (b := self._bad_status(m))]
                if sick:      # checked between battles: a status taken in one ends grind after that battle
                    return ("interrupted", "status", self._status_hint(*sick[0]))
                low = [m for m in party_now if 0 < m.hp and self._frac(m) < LOW_HP and not getattr(m, "is_egg", False)]
                if low:
                    return ("interrupted", "low_hp", f"{low[0].nickname} is at {low[0].hp}/{low[0].max_hp}: heal (heal_at_center or use_item) and call grind again")
                pp = self._damaging_pp(lead)
                if pp == []:
                    return ("interrupted", "no_damaging_move", f"{lead.nickname} knows no damaging move")
                if pp is not None and not any(pp):
                    return ("interrupted", "no_pp", f"{lead.nickname} has no PP left in its damaging moves: heal at a "
                            "Pokémon Center (heal_at_center restores PP) or use an Ether, then call grind again")
                idx = pers_now().index(lead.personality)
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
                out = self._grind_battle(now, cap, state, share_off=share_off, guard={m.personality for m in guard()})
                if out is not None:
                    return out
                state["battles"] += 1
            return ("done", "max_battles", f"{state['battles']} battles done, target {target} not reached")

        living = [m for m in self._state().party if getattr(m, "hp", 0) > 0 and not getattr(m, "is_egg", False)]
        strong = max(living or listed, key=lambda m: (m.level, m.hp))
        kind = share.get("kind")
        why3 = ("exp_share_held" if kind == "held" else "no_exp_share" if kind == "none"
                else "exp_share_unknown" if share0 is None
                else "lead_at_cap" if cap is not None and strong.level >= cap else None)
        if why3 is None and not (share_now["on"] or set_share(True)):
            why3 = "exp_share_unknown"
        if why3:
            skip("exp_share", why3)
        else:
            out = battles("exp_share", lambda: strong, False, list)
            if out[:2] != ("done", "cap_limit"):
                return finish(*out[:3], **(out[3] if len(out) > 3 else {}))
            skip("exp_share", "lead_at_cap")      # the lead reached the cap first: the rest go on by method 4
        # method 4 wants the share off; when it cannot be known off, every living member stays in the cap projection
        share_off = kind == "none" or (share0 is not None and (not share_now["on"] or set_share(False)))
        if not share_off:
            skip("target_lead", "exp_share_unknown" if kind != "held" else "exp_share_held")
        out = battles("target_lead", lambda: min(behind(), key=lambda m: m.level), share_off, behind)
        if out[1] == "target_can_be_one_shot":
            skip("target_lead", "target_can_be_one_shot")
        return finish(*out[:3], **(out[3] if len(out) > 3 else {}))

    def _grind_battle(self, listed, cap, state, share_off: bool = False, guard=frozenset()):
        """Play one wild battle. None when it ended normally, else (status, reason, hint[, extra]). ``share_off``: only
        the battlers gain exp, so the cap projection covers them, not the whole party. ``guard``: personalities that
        never stay on the field while the preview says one foe hit (or crit) can KO them."""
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
            lead = next((m for m in st.party if getattr(m, "personality", None) == active), st.party[0])
            seen.add(lead.personality)
            state.setdefault("fought", set()).add(lead.personality)
            living = [m for m in st.party if hasattr(m, "level") and hasattr(m, "hp") and m.hp > 0 and not getattr(m, "is_egg", False)]
            # every living member can gain EXP (a switch changes who fights, a party Exp. Share feeds all): project over
            # all of them each turn, or only over this battle's battlers when the Exp. Share is known off
            over, top = self._would_pass([m for m in living if not share_off or m.personality in seen], foe, cap)
            if over is not False:
                if over is None:
                    return self._run_away(state, "done", "cap_unknown", "cannot project the level cap (exp_yield/growth_rate missing)")
                return self._run_away(state, "done", "cap_limit", f"a KO would take a party member to Lv. {top}, over the cap {cap}")

            def can_take(m):
                return (m is not lead and m in living and m.personality not in guard and self._frac(m) >= HEALTHY_HP
                        and not self._bad_status(m) and (pp := self._damaging_pp(m)) != [] and (pp is None or any(pp))
                        and (not share_off or self._would_pass([m], foe, cap)[0] is False))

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
                    worst = max([r.get("maxPct") or 0 for r in hits], default=0) * m.max_hp / 100
                    if (m.hp - worst) / m.max_hp >= DANGER_HP:
                        alts.append((m.level, i))
                return max(alts)[1] if alts else None
            if lead.personality in guard:
                pv = self.battle_preview()
                if one_shot(pv, lead):
                    alt = switch_to(pv)
                    if alt is None:
                        return self._run_away(state, "done", "target_can_be_one_shot",
                                              f"one foe hit can KO {lead.nickname} and nobody can take its place safely")
                    r = self.battle_turn({"switch": alt})
                    state["steps"] += r.get("steps", 0)
                    continue
            if self._frac(lead) < DANGER_HP:
                alt = switch_to(self.battle_preview()) if any(can_take(m) for m in st.party) else None
                if alt is not None:
                    r = self.battle_turn({"switch": alt})
                    state["steps"] += r.get("steps", 0)
                    continue
                return self._run_away(state, "interrupted", "low_hp", f"{lead.nickname} is in danger and nobody healthy can take over")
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
