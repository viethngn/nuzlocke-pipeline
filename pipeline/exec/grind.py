"""grind: battles for experience on a used area, up to a target level (never above the level cap).

Loop: ``find_encounter("land", purpose="grind")``, then fight the wild battle with the best damaging move from the
battle preview. It never throws a ball. It switches only when the lead is in danger and a healthy member is waiting
(else it runs). Before the first attack of each battle the experience the foe would give every listed member
(Seaglass shares experience with the whole party) is estimated from the species' ``exp_yield`` (extracted/species.json)
and the growth-rate table: if any listed member would pass the level cap, it runs instead of fighting. Without an
``exp_yield`` it stops at target - 1.

Stops (status/reason): done/target_reached, done/cap_limit (the next KO would pass the cap: ran from it),
done/near_target (no exp data: stopped at target - 1), done/max_battles, interrupted/low_hp (a living member under 40% HP:
heal first), interrupted/fainted_member (bury it first), interrupted/party_unreadable, interrupted/trainer_battle,
interrupted/no_damaging_move, interrupted/run_failed (RUN did not end the battle: it is still open and grind presses
nothing more), and the underlying result for anything
unexpected (a move-learn prompt, an evolution, a loss) with nothing answered.
"""
from __future__ import annotations

from pipeline import paths
from pipeline.exec.result import goal_result
from pipeline.nuzlocke.lookups import Extracted

LOW_HP = 0.40
DANGER_HP = 0.30
HEALTHY_HP = 0.60
MAX_TURNS = 30
BATTLE_END = ("battle_won", "ran", "foe_fled", "caught")


def exp_estimate(base_yield: int, foe_level: int, my_level: int) -> int:
    """An upper estimate of the experience a wild foe gives one member: the larger of the Gen 3 formula and the
    Gen 5+ scaled one (expansion can use either)."""
    g3 = base_yield * foe_level // 7
    g5 = int(base_yield * foe_level / 5 * ((2 * foe_level + 10) / (foe_level + my_level + 10)) ** 2.5) + 1
    return max(g3, g5)


class GrindMixin:
    """Expects Executor's _state(), find_encounter, battle_turn, battle_preview, profile."""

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
        from pipeline.state.storage import level_from_exp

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

    def grind(self, target_level: int | None = None, cap: int | None = None, slots: list[int] | None = None,
              max_battles: int = 20) -> dict:
        goal = {"type": "grind", "target_level": target_level, "slots": slots, "max_battles": max_battles}
        s = self._state()
        party = [m for m in s.party if hasattr(m, "level") and not getattr(m, "is_egg", False)]
        if slots is not None:
            if not all(isinstance(i, int) and 1 <= i <= len(s.party) for i in slots):
                return goal_result("failed", goal, "bad_slots", 0, s, f"slots are 1..{len(s.party)}")
            listed = [s.party[i - 1] for i in slots if hasattr(s.party[i - 1], "level")]
        else:
            listed = party
        if not listed:
            return goal_result("failed", goal, "no_party", 0, s, "no Pokémon to train")
        if not isinstance(max_battles, int) or not 1 <= max_battles <= 100:
            return goal_result("failed", goal, "bad_max_battles", 0, s, "max_battles is 1..100")
        limit = cap if cap is not None else 100
        target = min(target_level if target_level is not None else limit, limit)
        before = {m.personality: m.level for m in listed}
        state = {"battles": 0, "steps": 0}

        def listed_now():
            now = {m.personality: m for m in self._state().party if hasattr(m, "personality")}
            return [now[m.personality] for m in listed if m.personality in now]

        def finish(status, reason, hint=None, **extra):
            st = self._state()
            now = listed_now()
            levels_after = {m.personality: m.level for m in now}
            out = goal_result(status, goal, reason, state["steps"], st, hint)
            out.update(battles=state["battles"], target=target, cap=cap,
                       levels={"before": [before[m.personality] for m in listed],
                               "after": [levels_after.get(m.personality, before[m.personality]) for m in listed]})
            out["grind_event"] = {"type": "grind_session", "battles": state["battles"], "target": target, "cap": cap,
                                  "levels_before": list(out["levels"]["before"]), "levels_after": list(out["levels"]["after"]),
                                  "stopped": f"{status}/{reason}"}
            out.update(extra)
            return out

        def reached(now) -> str | None:
            top = max(m.level for m in now) if now else 0
            if top >= target:
                return "target_reached"
            if not any("exp_yield" in v for v in self._species().values()) and top >= target - 1:
                return "near_target"
            return None

        r0 = reached(listed)
        if r0:
            return finish("done", r0, f"a listed Pokémon is already Lv. {max(m.level for m in listed)} (target {target})")
        for _ in range(max_battles):
            now = listed_now()
            party_now = self._state().party
            if any(not hasattr(m, "hp") for m in party_now):      # a bad-checksum slot: never battle with a party it cannot read
                return finish("interrupted", "party_unreadable", "a party slot could not be read: check team, then call grind again")
            dead = [m for m in party_now if m.hp == 0 and not getattr(m, "is_egg", False)]
            if dead:   # the game sends out someone else, so party[0] would not be the lead; fainted means dead here
                return finish("interrupted", "fainted_member", f"{dead[0].nickname} has fainted: bury it, then call grind again")
            low = [m for m in party_now if hasattr(m, "hp") and 0 < m.hp and self._frac(m) < LOW_HP and not getattr(m, "is_egg", False)]
            if low:
                return finish("interrupted", "low_hp", f"{low[0].nickname} is at {low[0].hp}/{low[0].max_hp}: heal (heal_at_center or use_item) and call grind again")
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
                    return finish(r["status"], r["reason"], r.get("hint"), find_encounter=r["reason"])
            out = self._grind_battle(now, cap, state)
            if out is not None:
                return finish(*out[:2], out[2], **(out[3] if len(out) > 3 else {}))
            state["battles"] += 1
            reason = reached(listed_now())
            if reason:
                return finish("done", reason)
        return finish("done", "max_battles", f"{state['battles']} battles done, target {target} not reached")

    def _grind_battle(self, listed, cap, state):
        """Play one wild battle. None when it ended normally, else (status, reason, hint[, extra])."""
        r = self.battle_turn({"advance": True})
        state["steps"] += r.get("steps", 0)
        hint = (r.get("hint") or "").lower()
        if "would like to battle" in hint or self._is_trainer():
            return ("interrupted", "trainer_battle", "a trainer battle started: grind stops (the battle is yours to play)")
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
            # every living battler can gain EXP (a switch changes who fights), so project over the whole current party each turn
            over, top = self._would_pass([m for m in st.party if hasattr(m, "level") and hasattr(m, "hp") and m.hp > 0
                                          and not getattr(m, "is_egg", False)], foe, cap)
            if over is not False:
                if over is None:
                    return self._run_away(state, "done", "cap_unknown", "cannot project the level cap (exp_yield/growth_rate missing)")
                return self._run_away(state, "done", "cap_limit", f"a KO would take a party member to Lv. {top}, over the cap {cap}")
            active = getattr(getattr(self, "battle", None), "_active_personality", lambda: None)()   # gBattleMons[0]
            lead = next((m for m in st.party if getattr(m, "personality", None) == active), st.party[0])
            if self._frac(lead) < DANGER_HP:
                alt = next((i for i, m in enumerate(st.party) if m is not lead and hasattr(m, "hp") and m.hp > 0 and self._frac(m) >= HEALTHY_HP
                            and not getattr(m, "is_egg", False)), None)
                if alt is not None:
                    r = self.battle_turn({"switch": alt})
                    state["steps"] += r.get("steps", 0)
                    continue
                return self._run_away(state, "interrupted", "low_hp", f"{lead.nickname} is in danger and nobody healthy can take over")
            moves = [(i, m) for i, m in enumerate((r.get("state_summary") or {}).get("mine") or [])
                     if isinstance(m, dict) and "expected_pct" in m and m.get("pp", 1) > 0]
            if not moves:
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
