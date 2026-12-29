"""RulesEngine: turns the run's rules into verdict events and refusals. Pure: it writes only through the
`emit` callable it is given (plus `set_status` when the run ends); its state is a fold over events.jsonl."""
from __future__ import annotations

import copy
import json
import re
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

from pipeline.battle.seats import PARTNER_SLOTS, partner_slots
from pipeline.exec.fishing import rod_key
from pipeline.nuzlocke.candies import candies, exp_ceiling
from pipeline.nuzlocke.families import families as build_families, shedinja_species
from pipeline.nuzlocke.ledger import EXEMPT_CATCH, UNUSABLE_GIFT, RunLedger, mon_key
from pipeline.nuzlocke.rules import (Rules, _champion_cap, _league_badges, badge_count, cap_lifted, league_bosses,
                                     league_entry, league_match, league_victory, level_cap, live_segments, segment_index,
                                     unbeaten_low)
from pipeline.rom.extract.encounters import real_tables
from pipeline.run import context
from pipeline.run.events import EventLog
from pipeline.state.storage import box_index

PLAY_TOOLS = ("walk_to", "step", "travel_to", "interact", "advance_dialog", "press_buttons", "choose",
              "battle_turn", "catch", "learn_move", "answer_prompt", "find_encounter", "heal_at_center",
              "party_order", "give_item", "take_item", "use_item", "use_repel", "set_exp_share", "set_running", "save_game", "fish",
              "pc_deposit", "pc_withdraw", "pc_move", "bury", "bench", "unbench", "nickname", "buy", "sell", "grind",
              "choose_party", "fly")
PC_TOOLS = ("pc_deposit", "pc_withdraw", "pc_move", "bury", "bench", "unbench")
# goals that walk the player (to a tile, a Center, a Mart, a PC): a wild battle they meet was met by a step
WALK_TOOLS = ("walk_to", "step", "travel_to", "heal_at_center", "buy", "sell", *PC_TOOLS)
UNREAD = "rule_check_failed: the party could not be read; nothing was pressed"
BOX_UNREAD = "rule_check_failed: that box slot could not be read; nothing was pressed"
# D-161: these go ahead on an unread state (the player decides), and their result names the checks that did not run
_ENCOUNTER_UNCHECKED = ("area encounter already used, encounter at risk (no Poké Balls, a hurt or dead lead, one "
                        "Pokémon alive), dead lead sent out first")
UNCHECKED = {"heal_at_center": "a dead Pokémon in the party would be revived by the nurse",
             "find_encounter": _ENCOUNTER_UNCHECKED, "fish": _ENCOUNTER_UNCHECKED,
             "grind_party": "a dead Pokémon in the party (dead by the rules whatever its HP reads)",
             "grind_battles": "area encounter already used (grind battles only on used areas)"}
BATTLE_TOOLS = ("battle_turn", "catch", "learn_move", "answer_prompt")
# "Atlas gained 0 Exp. Points!", also "gained a boosted 0 EXP. Points!" (STRINGID_PKMNGAINEDEXP); not "gained 10 Exp"
GAINED_NO_EXP = re.compile(r"^\s*(.+?) gained(?: an? \w+)?\s+0 exp\b", re.I | re.M)
CATCHABLE = ("counts", "shiny", "no_area", "exempt")
# battle layer outcome (pipeline/battle/actor.py _outcome) -> encounter_end outcome
OUTCOMES = {"caught": "caught", "foe_fled": "fled", "won": "fainted", "ran": "ran", "lost": "lost", "unknown": "unknown"}


def _load(path: Path):
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return None


def _mons(state) -> list:
    """The party's real Pokémon: a slot that failed its checksum is a dict and has no hp/level."""
    return [m for m in getattr(state, "party", None) or [] if hasattr(m, "hp") and hasattr(m, "personality")]


def party_whole(state) -> bool:
    """Every party slot read: an unreadable slot may be alive, so nothing that needs the whole party is decided without it."""
    return len(_mons(state)) == len(getattr(state, "party", None) or [])


class RulesEngine:
    def __init__(self, run_dir, rules: Rules, extracted_dir):
        self.run_dir, self.rules, self.extracted_dir = Path(run_dir), rules, Path(extracted_dir)
        areas = real_tables(_load(self.extracted_dir / "areas.json")).get("areas") or []
        self.areas = {a["id"]: a for a in areas}
        self.map_area = {m: a["id"] for a in areas for m in a.get("maps") or []}
        bosses = _load(self.extracted_dir / "bosses.json") or {}
        self.segments, self.bosses = bosses.get("segments") or [], bosses.get("bosses") or []
        species = _load(self.extracted_dir / "species.json") or {}
        self.species = {int(k): v for k, v in species.items()}
        self.families = self._families()
        self.shed = shedinja_species(self.species)
        self._items = {int(k): v for k, v in (_load(self.extracted_dir / "items.json") or {}).items()}
        self._profile = _load(self.extracted_dir.parent / "profile.json") or {}   # the exp estimate's gen and exp_cap
        table = ((self._profile.get("mechanics") or {}).get("exp_candy") or {}).get("values")
        self._exp_candies = candies(self._items.values(), table)[1]
        # the ROM's in-game trades (extract step trades): a newcomer with an entry's fixed OT id is traded, not lent
        self.trades = (_load(self.extracted_dir / "trades.json") or {}).get("trades") or []
        self._traded: dict = {}        # mon key -> in_game_trade data, for the gift judged in this call
        self._ledger: RunLedger | None = None
        # level -> whether the game itself was read to stop EXP there (_exp_stop_seen); re-folded from the log's notes
        self._exp_stops: dict[int, bool] = {}
        self._tail_due = False         # the ledger was just folded from the log: judge_tail has its last battle to check
        self._whiteout_open = False
        self.pc_reader = None          # () -> read_storage's result; the PC rules read the boxes through it
        self.bag_reader = None         # () -> read_bag's result; count_from first_balls reads the Poké Balls pocket
        self.battle_kind_reader = None  # () -> "wild" | "trainer" | None, from the live battle (gBattleTypeFlags)
        self.surf_reader = None        # () -> True | False | None: surfing or underwater (None: not readable)
        self.exp_share_reader = None   # () -> Executor.exp_share(): {have, on, kind, source}
        self.active_reader = None      # () -> {seat: personality} of our battlers ("left"/"right"; None: a single battle)
        self.exp_species_reader = None  # (foes, team) -> per foe the species ids its KO can pay as (grind.exp_species)
        self.exp_news: tuple | None = None       # (tool, text) of the last "read just now" exp news; a new call clears it
        self._battle_method: str | None = None   # encounter method of the open battle, from the call that started it
        self._battle_surf_unconfirmed = False    # that method is land/water from a surf bit not yet confirmed on this ROM
        self._foe_from_events = False  # the open battle's foe came from its own events: the live state is another's
        self._badges_seen = None       # an unconfirmed badge read (sorted tuple), waiting for a second read to agree
        # tool -> checks skipped on an unread state in this call; after() reports them, the recorder clears it per call
        self.unchecked: dict[str, str] = {}
        # shortcut: kept in memory only, so an engine restarted between a partner battle's end and the party's
        # restore would not know them; fold them from partner events if that window ever shows up live
        self._partner_keys: set = set()    # keys of a partner's Pokémon seen in our party slots (never ours)
        self._after_partner_win = False    # a partner battle won with all of ours at 0 HP: no white-out from HP alone
        self._suspects: set = set()        # keys the game may have boxed as fallen, the party or the PC unread since
        self._forced_unusable = None       # an unusable gift a switch check let through (no other usable member); after ends the run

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
            events = EventLog(self.run_dir / "events.jsonl")._events()
            self._ledger = RunLedger.from_events(events, self.area_of, self.families, self.shed,
                                                 self.rules.shiny_clause)
            self._exp_stops = {d["level"]: d.get("stops") is True for e in events if e.get("type") == "rule_note"
                               and (d := e.get("data") or {}).get("note") == "exp_stops_at_cap" and "level" in d}
            if not self._ledger.run_over:
                status = (_load(self.run_dir / "run.json") or {}).get("status")
                if status in ("lost", "abandoned"):
                    self._ledger.run_over, self._ledger.run_status = True, status
            self._new_area_ids(self._ledger)
            self._tail_due = True       # a re-folded log may end in a battle its writer never judged
        return self._ledger

    def _new_area_ids(self, led: RunLedger) -> None:
        """An old log's area keys (written before slugs kept the gender signs) renamed to today's ids, once, so the
        rules, recap and area_info judge the same key (lookups.Extracted.old_ids)."""
        from pipeline.nuzlocke.lookups import Extracted
        old = {o: i for o, i in Extracted(self.extracted_dir).old_ids.items() if i in self.areas and o not in self.areas}

        def new(key):
            aid, sep, method = (key or "").partition(":")
            return old[aid] + sep + method if aid in old else key
        if old:
            led.areas_used = {new(k): v for k, v in led.areas_used.items()}
            for rec in led.party_mons.values():
                rec["area_key"] = new(rec.get("area_key"))

    def _badges_plausible(self, before, after) -> bool:
        """A rise in the badge count is believed only when it can't be a bad read (e.g. a stale save-block pointer,
        where 0xFF bytes read as every badge): two reads agree (this call's `before`, or the last call's `after`),
        or it is exactly the next badge, with badges 1..n all set and none lost since `before`. Gyms done in another
        order (a gap) or a jump of several badges wait one read, so a real badge is delayed, never refused."""
        def key(s):
            b = getattr(s, "badges", None)
            return None if b is None else (b if isinstance(b, int) else tuple(sorted(b)))
        kb, ka = key(before), key(after)
        seen, self._badges_seen = self._badges_seen, ka
        if ka == kb or ka == seen:
            return True
        if isinstance(ka, int):
            return False
        n = len(ka)
        return n == self.ledger.badges + 1 and ka == tuple(range(1, n + 1)) and \
            (not isinstance(kb, tuple) or set(kb) <= set(ka))

    def _badges(self, state) -> int | None:
        """The badge count every cap uses: the read, but never above the ledger (a rise counts once `after` confirmed it)."""
        return badge_count(state, self.ledger)

    def cap(self, badges: int | None, state=None) -> int | None:
        """The cap at a badge count; `state`: its owned badges (D-539) and the flags that pick a boss's team."""
        return level_cap(live_segments(self.segments, state, badges), self.rules, badges, self.bosses,
                         self.ledger.trainer_battles, self.ledger.trainer_begun, getattr(state, "badges", None))

    def state_cap(self, state) -> int | None:
        """`cap` at the state's guarded count."""
        return self.cap(self._badges(state), state)

    def _capped_boss_battle(self, state) -> bool:
        """The open trainer battle, or the last one if won (the badge can come a call later), is the boss of the segment
        whose cap is the current one (D-569, D-571)."""
        led, b = self.ledger, self._badges(state)
        battle = led.open_trainer or (led.trainer_begun[-1] if led.trainer_begun
                                      and led.trainer_begun[-1].get("outcome") == "won" else None)
        segs = live_segments(self.segments, state, b)
        i = unbeaten_low(segs, segment_index(segs, b, self.bosses, self.ledger.trainer_battles), b,
                         getattr(state, "badges", None)) if battle else None
        if i is None:
            return False
        ids = {segs[i].get("boss"), *(t["boss"] for t in segs[i].get("teams") or [])}
        return any(league_match(x, battle) == "verified" for x in self.bosses or [] if x.get("id") in ids)

    def _lifted(self) -> bool:
        return cap_lifted(self.segments, self.rules, None, self.bosses, self.ledger.trainer_begun)

    def cap_unread(self, badges: int | None) -> bool:
        """Caps are on but the cap cannot be told: not the league's lifted cap (D-339)."""
        return self.rules.level_cap_enabled and self.cap(badges) is None and not cap_lifted(
            self.segments, self.rules, badges, self.bosses, self.ledger.trainer_begun)

    def _ours(self, state) -> list:
        """`_mons(state)` without the partner's Pokémon: `seats.partner_slots`, those the run does
        not own. Their keys are remembered, so the party still in its battle arrangement after
        the battle ends (the format then reads None) is read the same way. Identity is the key, never the slot."""
        led, party = self.ledger, getattr(state, "party", None) or []
        self._partner_keys |= {led.key(party[i]) for i in partner_slots(
            getattr(state, "battle_format", None), party, led, getattr(state, "party_order", "team"))}
        return [m for m in _mons(state) if led.key(m) not in self._partner_keys and led.key(m) not in led.temporary]

    def _name(self, m) -> str:
        sp = self.species.get(getattr(m, "species", None), {})
        return getattr(m, "nickname", "") or sp.get("name") or str(getattr(m, "species", "?"))

    def reload(self) -> None:
        """Drop the cached ledger; it is re-folded from events.jsonl on next use."""
        self._ledger = None
        self._whiteout_open = False
        self._suspects = set()
        self._battle_method, self._battle_surf_unconfirmed = None, False
        self._foe_from_events = False
        self._forced_unusable = None

    def judge_tail(self, state, emit) -> None:
        """After a re-fold: the log's last battle_end whose judgement is missing (the process died, or `after` raised,
        between the battle_end and the rules' events) is judged now through `after`, as live: its encounter_end and
        catch, the deaths of its fainted, the white-out and run_end. A fainted Pokémon no longer in the readable party
        dies from its faint's data; what the log and the state cannot tell is logged as outcome_unknown."""
        led = self.ledger
        if not self._tail_due:
            return
        self._tail_due = False
        tail, rules = led.tail, self.rules

        def put(type_, data, **k) -> str:
            eid = emit(type_, data, state=state, **k)
            led.apply({"id": eid, "type": type_, "data": data})
            return eid

        if led.run_over:
            return
        if led.run_status == "won":
            self._sync_win_status(put, led.run_ended)
        victory = None if led.run_status == "won" else league_victory(self.segments, self.bosses, led.trainer_begun)
        if victory and (tail is None or victory[1].get("battle_end") != tail["end"].get("id")):
            self._finish_league(put, victory)       # a win before the tail: recorded first, then the tail is judged
            victory = None
        if tail is None:
            return

        lost = (tail["end"].get("data") or {}).get("outcome") == "lost"
        if lost and tail["whiteout"]:       # the white-out was written, the run_end was not
            if rules.whiteout == "run_ends":
                self._end_run(put, "white-out: battle lost")
            return

        def pending() -> list[dict]:        # the battle's faints of our own Pokémon with no death yet
            out = []
            for f in tail["faints"]:
                d = f.get("data") or {}
                k = mon_key(d.get("personality"), (d.get("target") or {}).get("species_id"), led.shed)
                if k in led.party_mons and k not in led.dead:
                    out.append(f)
            return out

        if not (tail["encounter"] or lost or pending()):
            self._finish_league(put, victory)
            return
        whole = state is not None and party_whole(state) and getattr(state, "mode", None) in ("overworld", "dialogue")
        if lost and rules.whiteout == "run_ends" and not whole:
            put("rule_note", {"note": "outcome_unknown", "unknown": ["deaths"], "battle_end": tail["end"].get("id"),
                              "why": "a logged lost battle was never judged and the party is not readable now: who "
                                     "died with it is unknown"})
        led.open_encounter = tail["encounter"]
        self.after("judge_tail", {}, {}, state if whole else None, state if whole else None,
                   tail["faints"] + [tail["end"]], emit)
        for f in pending():         # fainted in that battle, gone from the party read now: its faint names it
            d = f.get("data") or {}
            tg = d.get("target") or {}
            put("death", {"personality": d.get("personality"), "species": tg.get("species_id"),
                          "nickname": tg.get("nickname"), "level": tg.get("level"),
                          "cause": self._cause(d, lost and rules.whiteout == "run_ends"), "cause_event": f.get("id")},
                shot=True, milestone="death")

    # -- before a tool --------------------------------------------------------------------------
    def _judge_now(self, args, state, emit) -> dict | str:
        """A wild battle with no encounter verdict (its battle_start call failed, or the enemy was not loaded yet):
        judge it now from the current area, through the same path as a normal encounter, and log it. A refusal
        string when that cannot be done: the rules fail closed."""
        no = "rule_check_failed: no encounter verdict for this battle and "
        if emit is None:
            return no + "no way to log one; nothing was pressed"
        if state is None or getattr(state, "map_group", None) is None or getattr(state, "map_num", None) is None:
            return no + "the current area could not be read; nothing was pressed"
        if not getattr(state, "enemy_party", None):
            return no + "the wild Pokémon could not be read; nothing was pressed"

        led = self.ledger
        kind = led.battle_kind      # trainer or wild first: a trainer battle never touches the area
        if kind is None and self.battle_kind_reader is not None:
            try:
                kind = self.battle_kind_reader()
            except Exception:  # noqa: BLE001 - unreadable: unknown, refused below
                kind = None
        if kind == "trainer":
            return "rule_blocked: you cannot catch a trainer's Pokémon"
        if kind != "wild":
            return no + "whether this is a wild or a trainer battle could not be read; nothing was pressed"

        def put(type_, data, *, state=None, shot=False, milestone=None) -> str:
            eid = emit(type_, data, state=state, shot=shot, milestone=milestone)
            led.apply({"id": eid, "type": type_, "data": data})
            return eid
        # the method of the call that started this battle, when its battle_start was applied; else unknown (every slot)
        method = (self._battle_method if led.battle_open else None) or "unknown"
        self._judge_encounter("catch", args, {"kind": "wild"}, None, state, put, {}, method=method)
        return led.open_encounter or (no + "the encounter could not be judged; nothing was pressed")

    def check(self, tool: str, args: dict, state, emit=None) -> str | None:
        """`emit(type, data, **k) -> event id`: lets a check log the verdict it had to judge late (see _judge_now)."""
        led = self.ledger
        # grind_battles: grind asks before its battles (candies go anywhere); grind_party: before anything and each battle
        if tool not in PLAY_TOOLS + ("grind_battles", "grind_party"):
            return None
        if tool == "battle_turn":        # a switch that passed an earlier check but was never played is not this call's
            self._forced_unusable = None
        if led.run_over:
            return f"run_over: {led.run_over_message}"
        if tool in ("give_item", "use_item", "use_repel", "buy") and str(args.get("item", "")).lower() in self.rules.banned_items:
            return f"rule_blocked: {args.get('item')} is banned by this run's rules (banned_items)"
        if tool == "catch" and str(args.get("ball", "")).lower() in self.rules.banned_items:
            return f"rule_blocked: {args.get('ball')} is banned by this run's rules (banned_items)"
        if tool == "use_repel" and self.rules.repel_manipulation == "forbidden":
            return "rule_blocked: repel_manipulation is forbidden in this run's rules"
        if tool in PC_TOOLS + ("use_item", "give_item", "take_item"):
            # fail closed: an unread party (or a slot that failed its checksum) never lets a rule check pass
            slot, party = args.get("slot"), getattr(state, "party", None) or []
            if state is None or (tool not in ("pc_withdraw", "unbench", "pc_move")       # their slots are box slots
                                 and isinstance(slot, int) and not isinstance(slot, bool) and 1 <= slot <= len(party)
                                 and not hasattr(party[slot - 1], "personality")):
                return UNREAD
        action = args.get("action") if tool == "battle_turn" else None
        if isinstance(action, dict) and "orders" in action:
            return self._battle_orders_check(action["orders"], state)
        if isinstance(action, dict) and "item" in action:
            return self._partner_slot(action.get("target"), state) or self._battle_item_check(action, state)
        if isinstance(action, dict) and "switch" in action:
            # the slot is team order: read_state puts the in-battle party menu's battle order back, as the actor does
            return (self._partner_slot(action["switch"], state)     # first: a partner's is never "dead by the rules"
                    or self._switch_slot(action["switch"], state))
        if tool == "choose_party":
            return self._choose_party_check(args, state)
        if tool == "party_order":
            a, b = args.get("slot_a"), args.get("slot_b")
            incoming = b if a == 1 else a if b == 1 else None      # what the swap puts in the lead slot (args count from 1 here)
            then = "cannot lead; nothing was pressed: bury it (bury) first"
            why = self._dead_slot(incoming - 1, state, then) \
                if isinstance(incoming, int) and not isinstance(incoming, bool) else None
            party = getattr(state, "party", None) or []
            if not why and all(isinstance(x, int) and not isinstance(x, bool) and 1 <= x <= len(party) for x in (a, b)):
                new = list(party)
                new[a - 1], new[b - 1] = new[b - 1], new[a - 1]
                lead = self._lead(SimpleNamespace(party=new))      # behind an Egg, slot 1 is not the lead
                if hasattr(lead, "personality"):
                    why = self._dead_slot(next(i for i, m in enumerate(party) if m is lead), state, then)
            if why or incoming is not None:
                return why
        if tool == "use_item" and state is not None:
            slot, party = args.get("slot"), getattr(state, "party", None) or []
            if isinstance(slot, int) and 1 <= slot <= len(party):
                m = party[slot - 1]
                if why := self._item_target_refusal(m):
                    return why
                item, candy = str(args.get("item", "")), self._exp_candy(args.get("item"))
                exp = candy and candy[1]
                if (item.lower() == "rare candy" or candy) and not args.get("allow_over_cap"):
                    a = f"an {item}" if candy else "a Rare Candy"
                    cap = self.state_cap(state)
                    if self.cap_unread(self._badges(state)):
                        return (f"cap_unknown: the rules have level caps on but the current cap could not be read, so {a} "
                                "is not used; pass allow_over_cap=True to use it anyway (logged as a rule_note)")
                    held = cap is not None and self._game_holds(state, cap) and hasattr(m, "level") and (
                        (self._profile.get("mechanics") or {}).get("exp_cap") or {}).get("game_cap", {}).get("candies")
                    if held and m.level >= state.game_level_cap:
                        return (f"rule_blocked: {self._name(m)} (Lv. {m.level}) is at the game's own level cap "
                                f"({state.game_level_cap}), where the game itself refuses {a}")
                    if held:        # the game cuts a candy's exp at its cap: none can pass ours
                        cap = None
                    if cap is not None and candy and exp is None:
                        return (f"cap_unknown: this ROM's candy exp table is not known, so whether {a} stays under the "
                                "level cap is unknown and it is not used; pass allow_over_cap=True to use it anyway "
                                "(logged as a rule_note)")
                    if cap is not None and not candy and hasattr(m, "level") and m.level + 1 > cap:
                        return (f"rule_blocked: a Rare Candy would take {self._name(m)} (Lv. {m.level}) over the level cap "
                                f"{cap}; pass allow_over_cap=True to do it anyway (logged as a rule_note)")
                    if cap is not None and exp:
                        rate = (self.species.get(getattr(m, "species", None)) or {}).get("growth_rate")
                        if rate is None or not isinstance(getattr(m, "exp", None), int):
                            return (f"cap_unknown: {self._name(m)}'s growth rate or exp could not be read, so whether {a} "
                                    "stays under the level cap is unknown and it is not used; pass allow_over_cap=True to use "
                                    "it anyway (logged as a rule_note)")
                        room = exp_ceiling(cap, rate) - m.exp
                        if exp > room:
                            fit = [f"{room // n} {r['name']}" for r, n in self._exp_candies if n and room // n > 0]
                            return (f"rule_blocked: {a} (+{exp} exp) would take {self._name(m)} (Lv. {m.level}, {m.exp} exp) "
                                    f"over the level cap {cap} ({room} exp to spare); "
                                    + (f"still fits: {' or '.join(fit)}" if fit else "no Exp. Candy fits")
                                    + "; pass allow_over_cap=True to do it anyway (logged as a rule_note)")
        if tool in PC_TOOLS:
            return self._pc_check(tool, args, state)
        if tool == "nickname":
            return self._nickname_check(args, state)
        # take_item stays open: a fallen Pokémon's held item comes back before the burial
        if tool == "use_item" and self._lures(args.get("item")):     # a wild battle started on purpose
            args = {"method": self._method(tool, args), "confirm": args.get("confirm"), "item": args.get("item")}
            tool = "find_encounter"
        if tool == "give_item" and state is not None:
            slot, party = args.get("slot"), getattr(state, "party", None) or []
            if isinstance(slot, int) and 1 <= slot <= len(party):
                m = party[slot - 1]
                if led.key(m) in led.dead:
                    return f"rule_blocked: {self._name(m)} is dead; items are not given to a fallen Pokémon"
        if state is None and tool in UNCHECKED:
            self.unchecked[tool] = UNCHECKED[tool]      # neither refuse nor guess: the result says what was not checked
            return None
        if tool == "heal_at_center" and state is not None:
            # the nurse revives everyone in the party (tides-04: a dead Wingull came back 14/14)
            dead = [self._name(m) for m in self._ours(state) if self._is_dead(m)]   # a borrowed one is not buried
            if dead:
                return (f"rule_blocked: dead in the party: {', '.join(dead)}; the nurse would revive the dead, so nothing "
                        "was pressed. bury each first (bury walks to a Pokémon Center PC itself), then heal")
        if tool == "grind_party" and state is not None:
            # dead by the rules whatever the HP reads (a nurse or a scripted heal revives the fallen: tides-04)
            dead = [(i, m) for i, m in enumerate(state.party or []) if hasattr(m, "hp") and hasattr(m, "personality")
                    and not getattr(m, "is_egg", False) and self._is_dead(m)]
            if dead:
                i, m = dead[0]
                return (f"fainted_member: {self._name(m)} (slot {i}) is dead by the rules (HP {m.hp}/{m.max_hp}): "
                        f"bury it (slot {i}), then call grind again")
            for i, m in enumerate(state.party or []):     # D-177: it would fight or share the exp
                if hasattr(m, "hp") and hasattr(m, "personality") and (why := self._unusable(m, i)):
                    return f"{why}; deposit it (pc_deposit), then call grind again"
        if tool == "grind_battles" and self.rules.first_per_area and state is not None:
            if why := self._grind_unused([state.map_group, state.map_num], "land"):   # grind repeats find_encounter("land")
                return why
        # a battle started on purpose sends out a revived dead lead; a walk only warns (walk_encounter), as it cannot refuse
        if tool in ("find_encounter", "fish") and not args.get("walk") and self._dead_lead(state):
            m = self._lead(state)
            return (f"rule_blocked: the lead {self._name(m)} is dead by the rules (HP {m.hp}/{m.max_hp}, healed after it "
                    "fell) and the game would send it out first; nothing was pressed: bury it (bury), then look again")
        # D-209 2: a gift that fought at a battle's start is boxed before any battle started on purpose
        if ((tool in ("find_encounter", "fish") and not args.get("walk"))
                or (tool in ("walk_to", "travel_to", "step") and args.get("fight_trainers"))) and (why := self._fielded(state)):
            return f"rule_blocked: {why}"
        if tool == "answer_prompt" and str(args.get("answer", "")).lower() == "yes" and (why := self._yes_sends_gift(state)):
            return why
        if tool in ("find_encounter", "fish") and not args.get("walk") and (why := self._unusable(self._lead(state))):
            return (f"{why}, and as the lead the game would send it out first; nothing was pressed: deposit it "
                    "(pc_deposit) or put another in front (party_order), then look again")
        if tool in ("find_encounter", "fish") and self.rules.first_per_area and state is not None:
            map_ = [state.map_group, state.map_num]
            if tool == "find_encounter" and args.get("purpose") == "grind":
                return self._grind_unused(map_, self._method(tool, args))
            key = self.area_key(map_, self._method(tool, args))
            name = (self.areas.get(self.area_of(map_)) or {}).get("name") or key
            if exempt := self._exempt_map(map_):    # D-330: no area at stake, used or not; only the balls matter
                if args.get("walk") or args.get("confirm") or not self._no_balls():
                    return None
                return (f"encounter_at_risk: this map is exempt ({exempt}, rules.yaml exempt_maps): a battle here uses "
                        "no area, but there are no Poké Balls in the bag, so nothing can be caught. Nothing was pressed: "
                        "get Poké Balls first, or call again with confirm=True to go ahead")
            if key is not None and self._slot_used(map_, self._method(tool, args)):
                grind = ("Use find_encounter(method=\"rod\", purpose=\"grind\")" if tool == "fish"
                         else "Use find_encounter(purpose=\"grind\")" if args.get("item") else "Pass purpose=\"grind\"")
                return (f"rule_blocked: this area's encounter is already used ({name}); a wild battle here cannot "
                        f"be caught. {grind} to look for battles for experience")
            risk = [] if key is None or args.get("confirm") or self._no_table(map_, self._method(tool, args)) \
                else self._encounter_risk(state)
            if risk:
                return (f"encounter_at_risk: this is {name}'s one encounter: if it faints, flees or you run, the area "
                        f"is spent. At risk: {'; '.join(risk)}. Nothing was pressed: heal or get Poké Balls first, "
                        "or call again with confirm=True to go ahead")
        if tool == "catch":
            if led.battle_kind == "trainer":
                return "rule_blocked: you cannot catch a trainer's Pokémon"
            oe = led.open_encounter
            if oe is None:
                oe = self._judge_now(args, state, emit)
                if isinstance(oe, str):
                    return oe
            if oe.get("verdict") not in CATCHABLE:
                return f"rule_blocked: {oe.get('verdict')}: {oe.get('why')}"
        return None

    def _league_entry_warning(self, state) -> str | None:
        """level_cap.league "champion" (D-339): in an Elite Four room's overworld before any League battle, a warning
        naming who is over the Champion's cap. Never a refusal: the room's door may have locked behind the party."""
        led = self.ledger
        if getattr(state, "mode", None) != "overworld" or led.battle_open:
            return None
        entry = league_entry(live_segments(self.segments, state, self._badges(state)), self.rules, self.bosses)
        if entry is None or self._lifted():
            return None
        four, cap, nb = entry
        map_id = f"{getattr(state, 'map_group', None)}.{getattr(state, 'map_num', None)}"
        if cap is None or led.badges < nb or map_id not in {m for b in four for m in b.get("maps") or []}:
            return None
        if over := [f"{self._name(m)} (Lv. {m.level})" for m in _mons(state)
                    if type(getattr(m, "level", None)) is int and m.level > cap]:
            return (f"LEAGUE ENTRY OVER THE CAP: every party member must be at or below the Champion's level cap {cap} "
                    f"before the first Elite Four battle. Above it: {', '.join(over)}. Not refused; it will be logged "
                    "as a league_entry rule_note when the battle starts")
        return None

    def _note_league_entry(self, put, state) -> None:
        """The call that lifted the league cap: a rule_note when its first League battle's entry was over the cap, its
        party unread, or its trainer matched only by D-339's lead evidence. Logged, never a refusal."""
        league = league_bosses(self.segments, self.bosses)
        cap = _champion_cap(live_segments(self.segments, state, self._badges(state)))
        nb = _league_badges(self.segments, self.rules)    # as cap_lifted: a League boss match past the badges only
        battle = next(b for b in self.ledger.trainer_begun
                      if b["badges"] >= nb and any(league_match(x, b) for x in league))
        party = battle.get("party") or []
        levels = [m.get("level") if isinstance(m, dict) else None for m in party]
        unknown = [k for k, bad in (("party", not party or battle.get("late") or battle.get("party_unreadable")
                                     or any(type(v) is not int for v in levels)),
                                    ("trainer", all(league_match(x, battle) != "verified" for x in league))) if bad]
        over = [f"slot {i} (Lv. {v})" for i, v in enumerate(levels, 1) if type(v) is int and cap is not None and v > cap]
        if over or unknown:
            put("rule_note", {"note": "league_entry", "battle_start": battle.get("battle_start"), "cap": cap,
                              "over_cap": over, **({"unknown": unknown} if unknown else {})})

    def _lures(self, name) -> bool:
        """The item starts a wild battle where the player stands (Honey): the ROM's item data gives it a use on the field
        (type 2) and a description about wild Pokémon. The rods, the same by that, are `fish`'s."""
        n = str(name or "").lower()
        return "rod" not in n and any(
            v.get("field_use") == 2 and "wild" in (v.get("description") or "").lower()
            for v in self._items.values() if (v.get("name") or "").lower() == n)

    def _exp_candy(self, name) -> tuple | None:
        """(record, exp: None when this ROM's table is unknown) of the Exp. Candy called ``name``, else None."""
        return next((c for c in self._exp_candies if c[0].get("name", "").lower() == str(name or "").lower()), None)

    def _item_target_refusal(self, m) -> str | None:
        """Why no item is used on party Pokémon ``m`` (field use_item and battle_turn item alike), else None."""
        if self.ledger.key(m) in self.ledger.dead or getattr(m, "hp", 1) <= 0:
            return (f"rule_blocked: {self._name(m)} is dead (fainted means dead in a Nuzlocke); no item, a "
                    "Revive included, is used on it")
        if getattr(m, "is_egg", False):
            return "rule_blocked: items are not used on an egg"
        return None

    def _unusable(self, m, slot: int | None = None) -> str | None:
        """rule_blocked for a gift that came after its area's encounter was used (D-177): it is never fielded.
        `slot`: its party slot (from 0), named so that two of one name are told apart."""
        led = self.ledger
        if led.key(m) in led.exempt:
            return (f"rule_blocked: exempt_catch: {self._name(m)} was caught on an exempt map (rules.yaml exempt_maps): "
                    "it used no area and is never used; it stays boxed for good (D-330)")
        if not self.rules.static_and_gift_count or led.key(m) not in led.unusable:    # off: no gift uses an area
            return None
        key = (led.party_mons.get(led.key(m)) or {}).get("area_key") or ""
        area = (self.areas.get(key.split(":")[0]) or {}).get("name") or key or "its area"
        who = self._name(m) + (f" (party slot {slot})" if slot is not None else "")
        return f"rule_blocked: {who} arrived after {area}'s encounter was used: it is kept but never fielded (D-177)"

    def _fielded(self, state) -> str | None:
        """Why battles started on purpose wait: an unusable gift a battle sent out at its start (D-209) is still in the
        party; None when none is."""
        led = self.ledger
        names = [self._name(m) for m in getattr(state, "party", None) or []
                 if hasattr(m, "personality") and led.key(m) in led.fielded and self._unusable(m)]
        if not names:
            return None
        return (f"{', '.join(names)} (an unusable gift, D-177) was sent out at a battle's start (D-209): box it now with "
                "pc_deposit (walking to a PC is allowed); find_encounter, fish, grind and fights with trainers are "
                "refused until then")

    def _fielded_at_start(self, state, put) -> None:
        """D-209 1: an unusable gift (D-177) on the field at a battle's start fights on; a rule_note records it (the
        ledger's `fielded`). Who is on the field unread: the note says so and names no one, so nothing is refused."""
        gifts = [m for m in self._ours(state) if m.hp > 0 and not getattr(m, "is_egg", False) and self._unusable(m)]
        if not gifts:
            return
        try:
            on = self.active_reader() if self.active_reader is not None else None
        except Exception:  # noqa: BLE001 - unread: said so in the note
            on = None
        if not isinstance(on, dict):
            put("rule_note", {"note": "unusable_fielded", "unknown": ["on_field"],
                              "why": "an unusable gift is in the party and who is on the field could not be read"},
                state=state)
            return
        for m in gifts:
            if m.personality in on.values():
                put("rule_note", {"note": "unusable_fielded", "personality": m.personality, "species": m.species,
                                  "nickname": m.nickname,
                                  "why": "the game sent this unusable gift (D-177) out at the battle's start: it may "
                                         "fight this battle, then it is boxed (D-209)"}, state=state)

    def _yes_sends_gift(self, state) -> str | None:
        """D-209 3: "yes" at a wild battle's "Use next POKeMON?" opens the party menu, and with only unusable gifts of
        ours left alive, one would go out: a white-out (D-206); "no" tries to flee. One of the living on the field
        is no such prompt (a catch's nickname question); who is on the field unread is refused (no is safe)."""
        if self.ledger.battle_kind == "trainer" or not party_whole(state):
            return None
        living = [m for m in self._ours(state) if m.hp > 0 and not getattr(m, "is_egg", False) and not self._is_dead(m)]
        if not living or not all(self._unusable(m) for m in living):
            return None
        try:
            on = self.active_reader() if self.active_reader is not None else None
        except Exception:  # noqa: BLE001 - unread
            on = None
        if isinstance(on, dict) and any(m.personality in on.values() for m in living):
            return None
        return ("rule_blocked: only unusable gifts (D-177) of yours are left alive: yes sends one out, a white-out under "
                "the run's white-out rule (D-206, D-209); answer no to try to flee")

    def _dead_slot(self, slot, state, then: str) -> str | None:
        """rule_blocked when party index ``slot`` (0-based) holds a Pokémon dead by the rules, whatever its HP reads,
        or an unusable gift (D-177); UNREAD when the party or that slot cannot be read. A slot out of range passes:
        the tool says so itself."""
        party = getattr(state, "party", None)
        if state is None or party is None:
            return UNREAD
        if not isinstance(slot, int) or isinstance(slot, bool) or not 0 <= slot < len(party):
            return None
        m = party[slot]
        if not hasattr(m, "personality"):
            return UNREAD
        if self._is_dead(m):
            return f"rule_blocked: {self._name(m)} is dead by the rules (HP {m.hp}/{m.max_hp}) and {then}"
        return self._unusable(m, slot)

    def _switch_slot(self, slot, state, pos=None) -> str | None:
        """_dead_slot for a battle switch to an unusable gift (D-177). When the switching seat's (`pos`; None in a single
        battle) own Pokémon has fainted the switch is forced: it goes through unless a usable living Pokémon of ours is
        on the bench (the game demands one: a refusal would dead-lock the battle); `after` ends the run (D-206).
        With the seat's Pokémon alive it is voluntary and refused. Who is on the field unread: refused while any other
        living Pokémon of ours is in the party (an unusable one too)."""
        why = self._dead_slot(slot, state, "is never sent out; pick another slot (bury it after the battle)")
        m = state.party[slot] if why and why.endswith("(D-177)") else None
        if m is None:
            return why
        if not party_whole(state):
            return ("rule_check_failed: a party slot could not be read, so whether another Pokémon of ours could go in "
                    "instead of an unusable gift is unknown; nothing was pressed")
        living = [o for o in self._ours(state) if o is not m and o.hp > 0 and not getattr(o, "is_egg", False)
                  and not self._is_dead(o)]
        try:
            on = self.active_reader() if self.active_reader is not None else None
        except Exception:  # noqa: BLE001 - unread: who is on the field is unknown
            on = None
        seat = pos if getattr(state, "battle_format", None) in ("double", "partner") else None
        if not isinstance(on, dict):
            if living:
                return why
        elif any(o.personality == on.get(seat) for o in living):  # the seat's own Pokémon is alive: voluntary
            return why
        elif any(o.personality not in on.values() and not self._unusable(o) for o in living):
            return why                                            # a usable one waits on the bench
        self._forced_unusable = m
        return None

    def _battle_item_check(self, action: dict, state) -> str | None:
        """battle_turn({"item": name, "target": party slot 0-5}): the rules' battle item use, banned items, the target."""
        if not self.rules.battle_items:
            return "rule_blocked: this run's rules allow no items in battle (battle.items_allowed: false)"
        if str(action.get("item", "")).lower() in self.rules.banned_items:
            return f"rule_blocked: {action.get('item')} is banned by this run's rules (banned_items)"
        slot = action.get("target")
        if slot is None:
            return None                      # an item with no target (X items) or a missing one: the actor says which
        party = getattr(state, "party", None) or []
        if state is None or (isinstance(slot, int) and not isinstance(slot, bool) and 0 <= slot < len(party)
                             and not hasattr(party[slot], "personality")):
            return UNREAD
        if isinstance(slot, int) and not isinstance(slot, bool) and 0 <= slot < len(party):
            return self._item_target_refusal(party[slot])
        return None

    def _battle_orders_check(self, orders: list, state) -> str | None:
        """battle_turn({"orders": [...]}) in a double or partner battle: each order gets the singles item and switch
        checks (party slots 0-5, as in singles); the first refusal names its position. Malformed orders pass: the
        tool's own order checks refuse them."""
        for o in orders if isinstance(orders, list) else []:
            if not isinstance(o, dict):
                continue
            why = None
            if "item" in o:
                why = self._partner_slot(o.get("target"), state) or self._battle_item_check(o, state)
            elif "switch" in o:
                why = (self._partner_slot(o["switch"], state)
                       or self._switch_slot(o["switch"], state, o.get("pos")))
            if why:
                return f"{why} (order for {o.get('pos')})"
        return None

    def _partner_slot(self, slot, state) -> str | None:
        """rule_blocked when, in a partner battle, party index ``slot`` (0-based) holds a partner's Pokémon
        (`seats.partner_slots`): they are never ordered. Passes in any other format."""
        fmt, order = getattr(state, "battle_format", None), getattr(state, "party_order", "team")
        party = getattr(state, "party", None) or []
        if fmt != "partner" or not isinstance(slot, int) or isinstance(slot, bool) or not 0 <= slot < len(party):
            return None
        m = party[slot]
        if not hasattr(m, "personality"):
            return UNREAD if order == "menu" or slot in PARTNER_SLOTS else None
        if slot in partner_slots(fmt, party, self.ledger, order):
            return (f"rule_blocked: {self._name(m)} (slot {slot}) is your partner's Pokémon, not yours; it is never "
                    "sent out or given an item by you")
        return None

    def _choose_party_check(self, args, state) -> str | None:
        """choose_party(slots): ``slots`` are the tool's 1-based party slots (the MCP boundary converts the player's index,
        counted from 0, before this check and the executor); a Pokémon dead by the rules never fights."""
        slots = args.get("slots")
        for s in slots if isinstance(slots, list) else []:
            if isinstance(s, int) and not isinstance(s, bool):
                if why := self._dead_slot(s - 1, state, "cannot fight; nothing was pressed: pick another slot (bury it)"):
                    return why
        return None

    def _encounter_risk(self, state) -> list[str]:
        """Why taking an unused area's one encounter now is risky: a warning the player can confirm past, never a refusal."""
        led, why = self.ledger, []
        if self._no_balls():
            if self.rules.count_from == "first_balls" and not led.balls_received:
                return []          # never owned a ball: this encounter does not count, nothing is at stake
            why.append("no Poké Balls in the bag")
        lead = self._lead(state)
        if self._dead_lead(state):
            why.append(f"the lead {self._name(lead)} is dead by the rules (HP {lead.hp}/{lead.max_hp}, healed after it "
                       "fell) and the game sends it out first: bury it")
        elif lead is not None and self._unusable(lead):
            why.append(f"the lead {self._name(lead)} is an unusable gift (D-177) and the game sends it out first: deposit "
                       "it or put another in front")
        elif hasattr(lead, "hp") and getattr(lead, "max_hp", None) and lead.hp * 2 < lead.max_hp:
            why.append(f"the lead {self._name(lead)} is below half HP ({lead.hp}/{lead.max_hp})")
        living = [m for m in _mons(state) if m.hp > 0 and led.key(m) not in led.dead and not getattr(m, "is_egg", False)]
        if party_whole(state) and len(living) == 1 and self._spare_living(state):
            why.append("only one living Pokémon in the party")
        return why

    def _no_balls(self) -> bool:
        """The Balls pocket reads empty (an unread bag is not empty: no warning)."""
        try:
            return (self.bag_reader().get("Poké Balls") if self.bag_reader is not None else None) == []
        except Exception:  # noqa: BLE001 - unread bag: no ball warning
            return False

    def _exempt_map(self, map_) -> str | None:
        """The rules' exempt_maps reason for this map (D-330), else None."""
        return self.rules.exempt_maps.get(f"{map_[0]}.{map_[1]}") if map_ else None

    @staticmethod
    def _lead(state):
        """The Pokémon the game sends out first: the first non-Egg with HP above 0 (an unread slot is not guessed past)."""
        return next((m for m in getattr(state, "party", None) or []
                     if not hasattr(m, "hp") or (m.hp > 0 and not getattr(m, "is_egg", False))), None)

    def _dead_lead(self, state) -> bool:
        lead = self._lead(state)
        return hasattr(lead, "personality") and self._is_dead(lead)

    def walk_encounter(self, state, confirm: bool = False, method: str = "land") -> str | None:
        """A walk whose way crosses this map's encounter tiles (grass, cave floor; surfed water for "water"):
        find_encounter's own check, so its encounter_at_risk warning when the unused encounter is at risk; else a note
        when the area is unused and a wild battle would count; None when it is used, not counted yet (no Poké Ball
        received) or the rules keep no area encounter."""
        if state is None:
            return None
        why = self.check("find_encounter", {"method": method, "confirm": confirm, "walk": True}, state)
        if why is not None:          # rule_blocked: the area is already used; run_over: nothing left to warn about
            return why.replace("Nothing was pressed", "Stopped before the encounter tiles (grass, cave or water)") \
                if why.startswith("encounter_at_risk") else None
        map_ = [state.map_group, state.map_num]
        key = self.area_key(map_, method)
        if not self.rules.first_per_area or key is None or self._exempt_map(map_) or self._no_table(map_, method) or (
                self.rules.count_from == "first_balls" and self._balls_received(lambda *a, **k: None, state) is False):
            return None
        name = (self.areas.get(self.area_of(map_)) or {}).get("name") or key
        return f"{name}'s encounter is still unused: a wild battle on this way will count as its one chance"

    def _spare_living(self, state) -> bool:
        """A living Pokémon the run owns outside the party (the ledger, else the PC): travelling alone is then a choice.
        With none known (an unread PC included) it is not a reason: a warning nothing can fix only trains confirm=True."""
        from pipeline.nuzlocke.lookups import graveyard_index

        led = self.ledger
        party = {led.key(m) for m in _mons(state)}
        if any("via" in v and k not in party and k not in led.dead for k, v in led.party_mons.items()):
            return True
        st = self._pc_storage()
        if st is None:
            return False
        g = graveyard_index(self.rules, [b["name"] for b in st["boxes"]])
        return any(hasattr(x["mon"], "personality") and not self._is_dead(x["mon"]) and not getattr(x["mon"], "is_egg", False)
                   for i, b in enumerate(st["boxes"]) if i != g for x in b["mons"])

    # -- after a tool ---------------------------------------------------------------------------
    def after(self, tool, args, result, before, after, events, emit) -> dict:
        led = self.ledger
        res: dict = {}
        rules = self.rules
        st = after if after is not None else before
        ours_before = self._ours(before)        # first: learns the partner's keys a partner-battle `before` shows
        dead_before = set(led.dead)

        def put(type_, data, *, state=None, shot=False, milestone=None) -> str:
            eid = emit(type_, data, state=state if state is not None else st, shot=shot, milestone=milestone)
            led.apply({"id": eid, "type": type_, "data": data})
            return eid

        in_battle = lambda s: s is not None and getattr(s, "mode", None) == "battle"  # noqa: E731
        catch_open = led.catch_unread       # an unread catch from an earlier call: this call is its last to be named
        lifted = self._lifted()
        had_battle_end = False
        late_end = False        # a late battle_end found by a call that began out of battle: that battle ended before it
        for ev in events or []:
            t, d = ev.get("type"), ev.get("data") or {}
            if t == "battle_start":
                self._battle_method = self._method(tool, args)
                self._battle_surf_unconfirmed = (tool in WALK_TOOLS and self._battle_method in ("land", "water")
                                                 and self._surf_unconfirmed())
                self._foe_from_events = d.get("foe_from") == "events"
                led.apply(ev)       # first, as a re-fold of the file does: the encounter written below follows it
                self._on_battle_start(tool, args, d, before, after, put, res)
                self._fielded_at_start(after, put)
                continue
            if t == "battle_end":
                if not in_battle(after):    # in a battle, the live kind and foe are the next battle's, not this one's
                    self._judge_late(tool, args, before, after, put)     # last chance before the battle closes
                self._battle_method, self._battle_surf_unconfirmed = None, False
                self._foe_from_events = False
                had_battle_end = True
                late_end = bool(d.get("late")) and getattr(before, "mode", None) in ("overworld", "dialogue")
                spent = led.open_encounter
                self._on_battle_end(d, before, after, put, events)
                outcome = OUTCOMES.get(d.get("outcome"), "unknown")
                if spent and spent.get("uses_area") and outcome != "caught":
                    res["note"] = (f"{spent.get('area_name') or spent.get('area_key')}'s encounter is now spent "
                                   f"({outcome}): nothing more can be caught there")
            led.apply(ev)
        if not lifted and self._lifted():
            self._note_league_entry(put, after)
        self._judge_late(tool, args, before, after, put)

        lost_battle = any(e.get("type") == "battle_end" and (e.get("data") or {}).get("outcome") == "lost"
                          for e in events or [])

        def fell(m, faint=None) -> None:
            cause_event = led.faints.get(led.key(m))     # applied above: this call's faints and earlier ones
            put("death", {"personality": m.personality, "species": m.species, "nickname": m.nickname,
                          "level": m.level, "cause": self._cause(led.faint_data.get(led.key(m)) or faint, lost_battle),
                          "cause_event": cause_event,
                          **({"unknown": ["cause_event"]} if cause_event is None else {})},
                state=after, shot=True, milestone="death")

        # first, so no loan or gift is read from its place: a fallen member the game itself put in a box
        caught = any(e.get("type") == "battle_end" and (e.get("data") or {}).get("outcome") == "caught" for e in events or [])
        for m in self._taken_fallen(tool, ours_before, before, after, had_battle_end and not late_end, caught):
            fell(m, None if had_battle_end else {"battle_kind": None})      # on the field (poison): no battle killed it

        gift_warnings = []
        # a battle that ended in this call: only a Shedinja-type copy from an evolution can be new (a catch has its own path)
        shed_only = had_battle_end and not late_end
        # a battle that began in this call (the starter's scripted rescue): nothing is caught yet, its party is all owned
        began = not had_battle_end and any(e.get("type") == "battle_start" for e in events or [])
        # mode unknown: the title screen and intro still show the previous save's party (tides-02 e000003): never a gift
        if ((began or (not in_battle(after) and led.open_encounter is None))
                and getattr(after, "mode", None) != "unknown"
                and tool not in PC_TOOLS):          # a Pokémon taken out of a box is not a gift
            self._on_loan(before, after, events, put)       # first: a lent party is never a gift
            # a battle that ended in this call: a Pokémon named in it is its catch, never a gift
            # the party before unread (a bad slot, or a restart) and an owned member missing now: a lent party cannot
            # be told from a gift; it stays a gift (its area spent: fail closed) and says so
            owned_now = {led.key(m) for m in _mons(after)}
            unsure = (before is None or not party_whole(before)) and any(
                "via" in v and k not in led.dead and k not in led.boxed and k not in owned_now
                for k, v in led.party_mons.items())
            gift_warnings = self._on_gifts(after, put, only=self.shed if shed_only else None,
                                           events=() if had_battle_end else events, unsure=unsure)
        if led.catch_unread is not None and led.catch_unread is catch_open:
            # its judging call is over: a later newcomer of that species is no catch (logged: a re-fold closes it here)
            put("rule_note", {"note": "catch_unread_closed", "catch": led.catch_unread.get("id"),
                              "why": "no Pokémon was taken to be the unread catch in the call after it"}, state=after)
        if not in_battle(after):
            self._on_hatch(after, put)

        # deaths, white-out, run end
        party = self._ours(after)
        whole = party_whole(after)
        lent = _mons(after)
        if lost_battle and whole and lent and all(led.key(m) in led.temporary for m in lent):   # none of ours fought
            lost_battle = False
            put("rule_note", {"note": "lost_with_temporary_party",
                              "why": "a battle was lost while the party held only Pokémon a script lent: none of ours "
                                     "fought, so it is no white-out and the run goes on"}, state=after)
        # a battle that ended in this call: a mon that was at 0 HP when the call began may already be healed
        pool = party + (ours_before if had_battle_end else [])
        # a white-out warps to a Center and revives the party before the call returns (tides-03 e000502): this call's
        # faints are deaths whatever HP reads now, and under run_ends a lost battle killed everyone in the party
        fainted = {mon_key(d.get("personality"), (d.get("target") or {}).get("species_id"), led.shed)
                   for e in events or [] if e.get("type") == "faint" for d in [e.get("data") or {}]}
        # a game with its own Nuzlocke mode empties the lost party and puts a boxed (or made-up) Pokémon in it: that one
        # did not fight. None: the party that fought is unread (judge_tail's `before` is the state after the battle)
        was = None if before is None or tool == "judge_tail" else {led.key(m) for m in _mons(before)}

        def newcomer(k) -> bool:
            return k not in (was or ()) and (k in led.boxed or (was is not None and k not in led.party_mons))
        for m in pool:
            if (m.hp <= 0 or led.key(m) in fainted
                    or (lost_battle and rules.whiteout == "run_ends" and not newcomer(led.key(m)))) \
                    and led.key(m) not in led.dead and not getattr(m, "is_egg", False):
                cause_event = led.faints.get(led.key(m))     # applied above: this call's faints and earlier ones
                if cause_event is None and getattr(after, "mode", None) not in ("overworld", "dialogue") and not (
                        had_battle_end or lost_battle or led.run_over or (whole and not any(x.hp > 0 and not getattr(x, "is_egg", False) for x in party))):
                    continue          # the battle goes on and the "fainted!" page is still to come: the death follows the faint
                fell(m)
        partner = "partner" in (getattr(before, "battle_format", None), getattr(after, "battle_format", None))
        if partner and any(e.get("type") == "battle_end" and (e.get("data") or {}).get("outcome") == "won"
                           for e in events or []):
            self._after_partner_win = True
        alive = [m for m in party if m.hp > 0 and not getattr(m, "is_egg", False)]     # an Egg never holds off a white-out
        if alive:
            self._whiteout_open = False
            self._after_partner_win = False
        # beside a partner all of ours at 0 HP is no white-out: the partner may still win it (owner's ruling); a lost
        # battle_end decides, and after a win the restore brings the rest of ours back
        hold = partner or self._after_partner_win
        all_hp0 = bool(party) and not alive and whole and not hold
        if party and not alive and not whole and not hold:
            put("rule_note", {"note": "party_unreadable", "unknown": ["whiteout"],
                              "why": "every readable party slot is at 0 HP but a slot failed its checksum: no white-out "
                                     "is decided until a whole read"}, state=after)
        # every member that was in the party died in this call and the game itself took them all out of it: no 0 HP is
        # left to see, and one it took from a box may stand in their place
        now = {led.key(m) for m in _mons(after)}
        fought = {led.key(m) for m in ours_before if not getattr(m, "is_egg", False)}
        emptied = after is not None and whole and party_whole(before) and not hold and bool(fought - dead_before) \
            and fought <= led.dead.keys() and not fought & now
        if (all_hp0 or lost_battle or emptied) and not self._whiteout_open:
            self._whiteout_open = True
            why = "all party HP 0" if all_hp0 else "battle lost" if lost_battle else "every party member fell"
            put("whiteout", {"why": why}, state=after)
            if rules.whiteout == "run_ends" and not led.run_over:
                self._end_run(put, f"white-out: {why}")
        owned = {led.key(m) for m in party} | set(led.party_mons)
        if whole and owned and not led.run_over and all(p in led.dead for p in owned):
            self._end_run(put, "all party Pokémon dead")

        if had_battle_end and not led.run_over and led.run_status != "won":
            self._finish_league(put, league_victory(self.segments, self.bosses, led.trainer_begun))

        # badges
        # from the ledger, not `before`: a badge earned on a call whose badges were unread is caught up on the next read
        nb, na = badge_count(before), badge_count(after)   # the raw reads
        if na is not None and na > led.badges and not self._badges_plausible(before, after):
            na = led.badges        # unconfirmed: no badge event and no raised cap until a second read agrees
        else:
            self._badges_seen = None
        if na is not None and na > led.badges:
            for n in range(led.badges + 1, na + 1):
                put("badge", {"badge": n, "new_cap": self.cap(n, after),
                              **({"late": True} if nb is None or n <= nb else {})},
                    state=after, shot=True, milestone="badge")

        # level cap
        cap = self.state_cap(after)
        over = []
        warnings = []
        if cap is not None:
            over = [] if led.run_over else [self._name(m) for m in party if m.level > cap and not self._is_dead(m)]
            # wherever exp could be gained: in or around a battle, or a battle that ended in the call (a walk's);
            # a call with no battle in it would only repeat the last warning
            if tool in BATTLE_TOOLS or tool == "grind" or had_battle_end or in_battle(before) or in_battle(after):
                from pipeline.state.storage import exp_to_next

                def left(m) -> str:
                    rate = (self.species.get(m.species) or {}).get("growth_rate")
                    exp = getattr(m, "exp", None)
                    return f" ({exp_to_next(m.level, exp, rate)} exp to the next)" if rate and isinstance(exp, int) else ""

                # nothing to learn from play where the game's own cap is read
                seen = None if getattr(after, "game_level_cap", None) is not None else self._exp_stop_seen(
                    cap, before, after, events, had_battle_end or (result or {}).get("reason") == "turn")
                known = self._exp_stops.get(cap)
                if seen is not None and seen != known and known is not False:   # once read to gain there, never "stops" again
                    put("rule_note", {"note": "exp_stops_at_cap", "level": cap, "stops": seen}, state=after)   # a restart folds it back
                    self._exp_stops[cap] = seen
                    self.exp_news = (tool, f"read just now: this game stops exp at the cap ({cap}), so the warnings for "
                                           "Pokémon at it end") if seen else None
                    if seen:
                        gift_warnings.append(self.exp_news[1])
                warnings = [] if self._game_holds(after, cap) else [
                    f"{self._name(m)} is within one level of the cap ({cap}){left(m)}"
                    for m in party if m.level == cap - 1 and not self._is_dead(m)]
                # every call that ends in a battle (the one it starts in included) carries it, as long as a KO can
                # pass the cap; the battlers are not known here: every living member counts as if it fought
                passing = self.exp_cap_note(after, cap=cap) if in_battle(after) else None
                # `passing` says it once for all; and nothing to warn of where the game was read to stop EXP itself
                at_cap = [] if passing or self._exp_stops_at(after, cap) else [
                    m for m in party if m.level == cap and not self._is_dead(m)]
                share = bool(at_cap) and self._team_share()
                unsure = self._stop_unknown(after, cap)
                # grind's estimate is for a live wild foe; anywhere else there is none and it is left out
                foe = next(iter(self._as_paid((getattr(after, "enemy_party", None) or [])[:1], after)), None) \
                    if share and in_battle(after) and led.battle_kind == "wild" else None
                bag = self._bag() if foe is not None else None
                for m in at_cap:
                    w = f"{self._name(m)} is at the level cap ({cap}): it must not gain a level{left(m)}"
                    if share:
                        w += "; the Exp. Share is on" + (
                            " and it is not known yet whether this game stops exp at the cap: if not, it gains exp from "
                            "every battle" if unsure else ", so it still gains exp from every battle") \
                            + " (set_exp_share switches it off)"
                        # grind's bound; who was sent in is not known here, so as if ``m`` fought
                        if (upto := self._exp_up_to(m, foe, after, cap, bag)) is not None:
                            w += (f"; KO-ing or catching this foe would then give it up to {upto} exp" if unsure else
                                  f"; KO-ing or catching this foe is expected to give it up to {upto} exp")
                    elif unsure:
                        w += "; it is not known yet whether this game stops exp at the cap"
                    warnings.append(w)
                if passing:
                    risk = [r for r in passing["members"] if r["passes_cap"]]
                    warnings.append(
                        f"a KO{' or catch' if led.battle_kind == 'wild' else ''} next turn could take past the level cap ({cap}): "
                        + ", ".join(f"{r['name']} (Lv. {r['level']}, up to {r['gain_up_to']} exp)" for r in risk)
                        + ("; not known yet whether this game stops exp at the cap"
                           if unsure and any(r["level"] == cap for r in risk) else "") + " (details: battle_preview)")
        boss_exempt = bool(over) and self._capped_boss_battle(after)
        if over and not boss_exempt:   # soft: a warning on every action tool, never a refusal (D-571)
            do = "`bench` it until the cap rises" if rules.over_cap == "bench" else f"rule: {rules.over_cap}"
            warnings = [f"{self._name(m)} is over the level cap ({m.level} > {cap}): {do}"
                        for m in party if m.level > cap and not self._is_dead(m)] + warnings
        if self.exp_news and self.exp_news[0] != tool:     # read in an inner call, whose own rules block no one sees
            gift_warnings.append(self.exp_news[1])
        warnings += gift_warnings
        if why := self._league_entry_warning(after):
            warnings.append(why)
        warnings += [EXEMPT_CATCH.format(self._name(m)) for m in party if led.key(m) in led.exempt]
        if not led.battle_open and (why := self._fielded(after)):
            warnings.append(why)
        warnings += [f"{self._name(m)} is dead but shows {m.hp} HP (healed after it fell): it stays dead; bury it"
                     for m in party if m.hp > 0 and led.key(m) in led.dead]
        if after is not None and whole and tool not in PC_TOOLS and not in_battle(after):
            gone = [self._name(m) for m in ours_before if led.key(m) in led.dead and led.key(m) not in now]
            if gone:
                warnings.append(f"{', '.join(gone)}: dead and no longer in the party (a game with its own Nuzlocke mode "
                                "boxes the fallen itself; see `pc`): nothing to bury, never withdrawn; the party slots "
                                "after it moved up")
        if over and had_battle_end and not boss_exempt:
            put("rule_note", {"note": "over_cap", "over_cap": over, "cap": cap}, state=after)
        candy = self._exp_candy(args.get("item"))
        unknown_cap = self.cap_unread(self._badges(after)) and (str(args.get("item", "")).lower() == "rare candy"
                                                                   or bool(candy))
        unknown_exp = cap is not None and rules.level_cap_enabled and bool(candy) and candy[1] is None
        if tool == "use_item" and args.get("allow_over_cap") and (over or unknown_cap or unknown_exp) \
                and (result or {}).get("status") == "done":
            put("rule_note", {"note": "over_cap", "over_cap": over, "cap": cap, "via": str(args.get("item")),
                              **({"unknown": ["cap"]} if cap is None else {"unknown": ["candy_exp"]} if unknown_exp
                                 else {})}, state=after)
        if tool == "bench" and args.get("force") and (result or {}).get("status") == "done":
            ev = (result or {}).get("pc_event") or {}
            put("rule_note", {"note": "bench_forced", "personality": ev.get("personality"),
                              "species": ev.get("species"), "reason": args.get("reason"), "cap": cap}, state=after)
        for t, skipped in self.unchecked.items():
            put("rule_note", {"note": "checks_not_run", "tool": t, "unchecked": skipped,
                              "why": "the state before the call could not be read"}, state=after)
            warnings.append(f"checks_not_run: the state before {t} could not be read, so these rule checks did not run: "
                            f"{skipped}. Check with get_state (bury the dead) before you go on")
        self.unchecked = {}
        m, self._forced_unusable = self._forced_unusable, None
        sent = (result or {}).get("switched_in") or {}
        sent = {sent.get("personality")} if "personality" in sent else {v.get("personality") for v in sent.values()
                                                                        if isinstance(v, dict)}
        if m is not None and tool == "battle_turn" and m.personality in sent and not led.run_over:
            # a white-out under the run's rule (D-209 3); beside a partner a lost battle_end decides, as for HP 0
            if rules.whiteout == "run_ends" and not partner:
                self._end_run(put, "only unusable gifts were left: the game sent one out (D-177, D-206)")
            else:
                put("rule_note", {"note": "unusable_fielded_forced", "personality": m.personality, "name": self._name(m),
                                  "why": "no other living usable member: the game demanded a Pokémon, so this unusable "
                                         "gift (D-177) was sent out"
                                         + (" beside a partner: the battle's end decides" if partner
                                            else f"; the white-out rule is {rules.whiteout}")}, state=after)
        res.update({"over_cap": over, "cap": cap, "warnings": warnings})
        oe = led.open_encounter
        if oe:  # the encounter may have been written by an earlier call
            res.setdefault("verdict", oe.get("verdict"))
            res.setdefault("species", oe.get("species"))
            if oe.get("uses_area"):
                res["note"] = (f"this is {oe.get('area_name') or oe.get('area_key')}'s one encounter: catching is allowed "
                               "and this is its only chance; if it faints, flees or you run, the area is spent")
        return res

    def _soft_cap(self) -> bool:
        """The ROM is known to only cut the exp at its cap: a member there still gains."""
        return ((self._profile.get("mechanics") or {}).get("exp_cap") or {}).get("kind") == "soft"

    @staticmethod
    def _game_holds(state, cap: int) -> bool:
        """The game's own level cap is read and not above ``cap``: it cuts any gain there, so no EXP takes a member past it."""
        own = getattr(state, "game_level_cap", None)
        return own is not None and own <= cap

    def _exp_stops_at(self, state, cap: int) -> bool | None:
        """Whether the game stops EXP at level ``cap``: by its own cap when read, else as learned in play (None: unknown)."""
        if getattr(state, "game_level_cap", None) is not None:
            return self._game_holds(state, cap)
        return self._exp_stops.get(cap)

    def _stop_unknown(self, state, cap: int) -> bool:
        """Whether the game stops EXP at ``cap`` itself was neither read nor is known of the ROM."""
        return self._exp_stops_at(state, cap) is None and not self._soft_cap()

    def _exp_stop_seen(self, cap: int, before, after, events, settled: bool) -> bool | None:
        """Whether this call read the game itself stopping EXP at level ``cap``: True when a member at it before and
        after gained 0 by its own page, or took a KO that raised another member's EXP and not its own (without that
        rise the battle may give no EXP at all), or got none, alive, from a KO by which the Exp. Share raised a member
        that never fought in this battle; False when one's EXP rose; None when neither was read. ``settled``:
        the call ended past the KO's EXP. A cap that rose in the call, a name two members share, or a
        known soft cap (it only cuts EXP: a small gain may round to 0) is no evidence."""
        if before is None or after is None or self._soft_cap() or self.state_cap(before) != cap:
            return None
        was = {m.personality: m for m in self._ours(before)}
        pairs = [(was[m.personality], m) for m in self._ours(after) if m.personality in was]
        exp = {b.personality: (getattr(b, "exp", None), getattr(a, "exp", None)) for b, a in pairs}
        rose = {k for k, (x, y) in exp.items() if isinstance(x, int) and isinstance(y, int) and y > x}
        at = {}
        for b, a in pairs:
            if b.level == cap:
                if b.personality in rose:
                    return False
                if a.level == cap:
                    at.setdefault(self._name(b).casefold(), []).append(b.personality)
        names = [self._name(m).casefold() for m in getattr(after, "party", None) or [] if hasattr(m, "personality")]
        at = {n: ks[0] for n, ks in at.items() if names.count(n) == 1}
        turns = [e.get("data") or {} for e in events or [] if e.get("type") == "turn"]
        hits = [h for d in turns for h in d.get("hits") or []]
        ko = any(e.get("type") == "ko" for e in events or []) or any(
            h.get("side") == "you" and h.get("hp_after") == 0 and h.get("hp_before") for h in hits)
        kinds = [e.get("type") for e in events or []]
        second = "battle_end" in kinds and "battle_start" in kinds[kinds.index("battle_end"):]    # `fought` is the next battle's
        if ko and settled and not second and self.ledger.fought is not None:
            hit = {str(h.get("attacker") or "").casefold() for h in hits if h.get("side") == "you"}
            benched = any(a.personality in rose - self.ledger.fought and self._name(a).casefold() not in hit for _, a in pairs)
            stayed = any(b.level == a.level == cap and b.hp > 0 and a.hp > 0 and not getattr(a, "is_egg", False)
                         and isinstance(exp[a.personality][0], int) and exp[a.personality][0] == exp[a.personality][1]
                         for b, a in pairs)
            if benched and stayed and self._team_share():
                return True
        for d in turns:
            page = "\n".join([str(d.get("text") or ""), *map(str, d.get("lines") or [])])
            if any(n.casefold() in at for n in GAINED_NO_EXP.findall(page)):
                return True
            for h in d.get("hits") or []:
                k = at.get(str(h.get("attacker") or "").casefold()) if h.get("side") == "you" else None
                if k is not None and settled and rose and h.get("hp_after") == 0 and h.get("hp_before") \
                        and None not in exp[k] and exp[k][0] == exp[k][1]:
                    return True
        return None

    def _team_share(self) -> bool:
        """An Exp. Share for the whole party is read as on (unreadable: False)."""
        try:
            es = (self.exp_share_reader() if self.exp_share_reader else None) or {}
        except Exception:  # noqa: BLE001 - an unreadable Exp. Share is no evidence
            es = {}
        return es.get("kind") == "party" and es.get("on") is True

    def _bag(self):
        try:
            return self.bag_reader() if self.bag_reader is not None else None
        except Exception:  # noqa: BLE001 - unreadable: the Exp. Charm is assumed in it
            return None

    def _as_paid(self, foes: list, state) -> list:
        """Copies of the battle's ``foes``, each with the highest ``exp_yield`` its KO can pay (exp_species_reader: a
        transformed one, or one that can transform); left as they are when that is unread."""
        try:
            forms = self.exp_species_reader(foes, self._ours(state)) if self.exp_species_reader else None
        except Exception:  # noqa: BLE001 - the ROM tables unread: the party's species
            forms = None
        out = []
        for f, ids in zip(foes, forms or [()] * len(foes)):
            if known := [y for i in ids if (y := (self.species.get(i) or {}).get("exp_yield"))]:
                f = copy.copy(f)
                f.exp_yield = max(known)
            out.append(f)
        return out

    def _exp_up_to(self, m, foe, state, cap, bag, trainer: bool = False) -> int | None:
        """exp_estimate's upper bound for one KO of ``foe`` by member ``m``, every exp_bonus counted; None when the
        foe's exp yield or level is unknown. A battle not known to be wild is bounded as a trainer's: x1.5 unless the
        exp formula's gen is 7 or later (expansion B_TRAINER_EXP_MULTIPLIER: Gen 7 dropped it). No split between
        battlers is applied (expansion B_SPLIT_EXP at Gen 6+ splits none; older ones split it): an upper bound.
        ``trainer``: bound it as a trainer's whatever the ledger says."""
        from fractions import Fraction

        from pipeline.exec.grind import exp_bonus, exp_estimate, exp_gen

        fy = getattr(foe, "exp_yield", None) or (self.species.get(getattr(foe, "species", None)) or {}).get("exp_yield")
        if not fy or not isinstance(getattr(foe, "level", None), int):
            return None
        gen = exp_gen(self._profile)
        bonus = exp_bonus(m, self.species.get(m.species) or {}, gen=gen, items=self._items,
                          player_id=getattr(state, "player_id", None), bag=bag)
        if (trainer or self.ledger.battle_kind != "wild") and (gen is None or gen < 7):
            bonus *= Fraction(3, 2)
        return exp_estimate(fy, foe.level, m.level, gen=gen, bonus=bonus, cap=cap,
                            exp_cap=(self._profile.get("mechanics") or {}).get("exp_cap"),
                            setting=getattr(state, "exp_setting", None))

    def _passes_cap(self, m, gain: int, cap: int, state) -> tuple[int | None, bool]:
        """(exp to the next level or None when unread, whether ``gain`` exp takes ``m`` past ``cap``: no one where the
        game's own cap holds (_game_holds), nor one at a cap where the game was seen to stop EXP itself."""
        from pipeline.state.storage import exp_for_level, exp_to_next, level_from_exp

        rate = (self.species.get(getattr(m, "species", None)) or {}).get("growth_rate")
        if self._game_holds(state, cap) or (m.level == cap and self._exp_stops_at(state, cap)):
            return (exp_to_next(m.level, m.exp, rate) if rate and isinstance(getattr(m, "exp", None), int) else None), False
        if rate and isinstance(getattr(m, "exp", None), int):
            return exp_to_next(m.level, m.exp, rate), level_from_exp(m.exp + gain, rate) > cap
        if rate:      # exp unread: taken at the top of its level, one short of the next
            return None, level_from_exp(exp_for_level(m.level + 1, rate) - 1 + gain, rate) > cap
        return None, m.level >= cap - 1      # growth rate unknown too: a member at or one under the cap is taken to pass

    def boss_exp(self, state, foes: list, double: bool) -> dict | None:
        """{members, note}: the exp a boss's whole team (``foes``: species and level) can give each living party
        member at or under the cap, before the battle. Every member gets a row: any one can be sent in, the Exp.
        Share feeds all, and in a double battle both seats gain. ``gain_up_to`` sums _exp_up_to over every foe, as if
        that member took every KO: an upper bound. ``double`` only changes the note. None without a cap. Read-only:
        it picks no one."""
        cap = self.state_cap(state)
        if cap is None:
            return None
        bag = self._bag()
        rows, over_cap = [], []
        for m in self._ours(state):
            if getattr(m, "is_egg", False) or self._is_dead(m):
                continue
            if m.level > cap:          # gains no exp it may keep: named, never dropped silently
                over_cap.append({"name": self._name(m), "level": m.level, "cap": cap})
                continue
            gains = [self._exp_up_to(m, f, state, cap, bag, trainer=True) for f in foes]
            if None in gains:      # a foe's exp yield or level unknown: no partial sum that could read as safe
                rows.append({"name": self._name(m), "level": m.level, "cap": cap, "exp_to_next": None,
                             "gain_up_to": None, "passes_cap": None})
                continue
            to_next, passes = self._passes_cap(m, sum(gains), cap, state)
            rows.append({"name": self._name(m), "level": m.level, "cap": cap, "exp_to_next": to_next,
                         "gain_up_to": sum(gains), "passes_cap": passes})
        over = ", ".join(r["name"] for r in rows if r["passes_cap"])
        unknown = any(r["gain_up_to"] is None for r in rows)
        out = {"members": rows, "note": (
            f"gain_up_to is an upper bound: the exp of every foe of this boss as if that one Pokémon took every KO "
            f"(level cap {cap})" + (", and in this double battle both Pokémon on the field gain" if double else "")
            + (f". It can take past the cap (then it is benched): {over}" if over else
               "" if unknown else ". It takes no one past the cap")
            + (f". The game itself stops exp at Lv. {state.game_level_cap}: what is past that is lost"
               if self._game_holds(state, cap) and state.game_level_cap < 100 else "")
            + (". Not known yet: whether this game stops exp at the cap" if self._stop_unknown(state, cap) and any(
                r["level"] == cap and r["passes_cap"] for r in rows) else "")
            + (". The team's exp is not fully known (a foe's exp yield or level is unknown): gain_up_to and "
               "passes_cap are None" if unknown else "") + ".")}
        if over_cap:
            out["over_cap"] = over_cap
            out["note"] = out["note"][:-1] + (". Over the cap now, so not in members: "
                                              + ", ".join(f"{o['name']} (Lv {o['level']})" for o in over_cap) + ".")
        return out

    def exp_cap_note(self, state, battlers: list[int] | None = None, cap: int | None = None) -> dict | None:
        """{members, note} when one KO of a living foe in ``state``'s battle (wild or trainer) could take a living party
        member past the level cap, else None (also outside a battle, with no cap, or when no foe's exp yield is known).
        Information only: it refuses, switches and picks nothing. A catch gives exp exactly as a KO does (expansion
        1.9.3 at Gen 9; all 9 catches of tides-03/04 match exp_estimate). Who can gain: every living member while the
        Exp. Share is on or unread (as if it fought: the bound for one that was never sent in is half), else
        ``battlers`` (the personalities on the field: one in singles, both in doubles; None: every member; a foe's
        personality in it marks that foe as on the field).
        members: [{name, level, cap, exp_to_next, gain_up_to, from, passes_cap}] per member that gains ; with the share off,
        on an exp gen 6+ (no split), ``if_sent_in`` holds the same rows for the members not on the field: what each would gain if sent in). The bound
        covers one turn: ``gain_up_to`` is the largest _exp_up_to over the living foes (an upper bound, no
        double-battle split), and in a double or partner battle, or one whose format is unread, the sum of the two
        largest (a spread move or both of ours can KO two foes in one turn): of the foes on the field when ``battlers``
        names any (a two-trainer double holds both parties), else of every living one. ``from`` names that foe or those
        two. Read-only; the preview, `catch` and the warnings share it."""
        cap = self.state_cap(state) if cap is None else cap
        foes = [f for f in getattr(state, "enemy_party", None) or [] if not isinstance(f, dict) and (getattr(f, "hp", 1) or 0) > 0]
        if cap is None or getattr(state, "mode", None) != "battle" or not foes:
            return None
        foes = self._as_paid([f for f in foes if f.personality in (battlers or ())] or foes, state)
        try:
            es = (self.exp_share_reader() if self.exp_share_reader else None) or {}
        except Exception:  # noqa: BLE001 - unreadable: counted as on
            es = {}
        share_off = es.get("have") is False or (es.get("kind") == "party" and es.get("on") is False)
        bag = self._bag()
        two_kos = getattr(state, "battle_format", None) != "single"
        rows = []
        # shortcut: with the share off, a member sent out earlier in this battle and switched back is not tracked;
        # the note names that case
        for m in self._ours(state):
            if getattr(m, "is_egg", False) or self._is_dead(m) or m.level > cap:
                continue
            # share off: only those sent out gain; the others' rows say what they would gain if sent in
            benched = share_off and battlers is not None and m.personality not in battlers
            gains = sorted(((g, f) for f in foes if (g := self._exp_up_to(m, f, state, cap, bag)) is not None),
                           key=lambda gf: gf[0], reverse=True)[:2 if two_kos else 1]
            if not gains:
                continue
            gain = sum(g for g, _ in gains)
            to_next, passes = self._passes_cap(m, gain, cap, state)
            rows.append({"name": self._name(m), "level": m.level, "cap": cap, "exp_to_next": to_next,
                         "gain_up_to": gain,
                         "from": " and ".join((self.species.get(f.species) or {}).get("name") or str(f.species)
                                              for _, f in gains),
                         "passes_cap": passes, **({"if_sent_in": True} if benched else {})})
        from pipeline.exec.grind import exp_gen
        gen = exp_gen(self._profile)
        no_split = gen is not None and gen >= 6         # expansion B_SPLIT_EXP: Gen 6+ splits none, older gens split
        # a split gen's share for one sent in is unknown, so its if_sent_in rows are left out
        sent_in = [{k: v for k, v in r.items() if k != "if_sent_in"} for r in rows if r.get("if_sent_in") and no_split]
        rows = [r for r in rows if not r.get("if_sent_in")]
        if not any(r["passes_cap"] for r in rows):
            return None
        wild = self.ledger.battle_kind == "wild"
        risk = [r for r in rows if r["passes_cap"]]
        who = "; ".join(f"{r['name']} (Lv. {r['level']}, "
                        + (f"{r['exp_to_next']} exp to the next level" if r["exp_to_next"] is not None else "exp unread")
                        + f") can gain up to {r['gain_up_to']} exp from {r['from']}" for r in risk) \
            + f". One turn can take {'it' if len(risk) == 1 else 'each'} past the level cap ({cap}; then it is benched)"
        most = ((self._profile.get("mechanics") or {}).get("exp_cap") or {}).get("setting_max") \
            if getattr(state, "exp_setting", None) is None else None
        who += (". The numbers are upper bounds"
                + (": this ROM's exp formula is not recorded, so every possible bonus is counted and the real gain can be "
                   "far lower" if gen is None else "")
                + (f", with the game's own exp setting taken at its highest (x{most})" if most else "") + ".")
        if any(r["level"] == cap for r in risk) and self._stop_unknown(state, cap):
            who += " Not known yet: whether this game stops exp at the cap."
        return {"members": rows, **({"if_sent_in": sent_in} if sent_in else {}), "note": (
            ("a catch gives exp as a KO does, to" if wild else "a KO gives exp to")
            + " the Pokémon that fought the foe"
            + ("" if share_off else " and, with the Exp. Share on, up to half to the rest of the party")
            + f": {who} Your call" + (": catching is still allowed" if wild else "")
            + ". Switching it out now does not help: "
            + ("every Pokémon sent out against this foe gets the full amount (exp is not split), so sending more in"
               " lowers no one's gain" if no_split else
               "a Pokémon sent out against this foe keeps its share (exp is split between the Pokémon sent in"
               + (", if this ROM splits it" if gen is None else "") + ")")
            + ((" (one sent out earlier in this battle gains too and is not listed"
                + ("; `if_sent_in` gives what each other living member would gain if sent in" if sent_in else "") + ")"
                if battlers is not None else "")
               if share_off else
               "; the Exp. Share switches off only outside battle (set_exp_share before the next one)") + ".")}

    def _nickname_check(self, args, state) -> str | None:
        name = str(args.get("name") or "")
        if not name.strip():
            return "rule_blocked: the nickname is empty"
        if not self.rules.nicknames_unique:
            return None
        led = self.ledger
        taken = {n.casefold() for n in led.nicknames if n}
        taken |= {(v.get("nickname") or "").casefold() for v in led.party_mons.values()}          # includes the fallen
        taken |= {(getattr(m, "nickname", "") or "").strip().casefold() for m in getattr(state, "party", None) or []}
        st = self._pc_storage()
        if st is not None:
            for b in st["boxes"]:
                taken |= {(getattr(m["mon"], "nickname", "") or "").strip().casefold() for m in b["mons"]}
        taken.discard("")
        if name.strip().casefold() in taken:
            return (f"rule_blocked: {name!r} is already a nickname in this run (ledger, party, PC or the fallen): "
                    "nicknames are unique; pick another")
        return None

    # -- the PC ---------------------------------------------------------------------------------
    def _pc_storage(self):
        rd = self.pc_reader
        if rd is None:
            return None
        try:
            st = rd()
        except Exception:  # noqa: BLE001 - no emulator, or the PC is not discovered
            return None
        return st if isinstance(st, dict) and isinstance(st.get("boxes"), list) else None

    def boxed_mon(self, personality):
        """The Pokémon of that personality in a PC box; None when there is none or the PC is unread."""
        return next((x["mon"] for b in (self._pc_storage() or {"boxes": []})["boxes"] for x in b["mons"]
                     if getattr(x["mon"], "personality", None) == personality), None)

    def boxed_fallen(self) -> list:
        """The Pokémon at 0 HP in any PC box, Eggs left out; [] when the PC is unread."""
        return [x["mon"] for b in (self._pc_storage() or {"boxes": []})["boxes"] for x in b["mons"]
                if hasattr(x["mon"], "personality") and getattr(x["mon"], "hp", None) == 0
                and not getattr(x["mon"], "is_egg", False)]

    def _taken_fallen(self, tool, ours_before, before, after, ended, caught) -> list:
        """Members the game itself boxed because they fell. A box's HP is computed and can read 0 for a hurt living one,
        so it is evidence only for a member that left the party where the game boxes the fallen and the player cannot:
        as a battle ended in this call (`ended`), on a walk, or poisoned. While the party or the PC is unread they
        stay suspects for the next calls; one seen in the party, or found alive, is none any more."""
        from pipeline.exec.status import status_name
        led = self.ledger
        self._suspects -= {led.key(m) for m in _mons(before)}
        if tool in PC_TOOLS:
            return []
        whole = after is not None and party_whole(after)
        # a catch with a full party may swap a living member into a box: the party is then full again
        swap = caught and len(ours_before) == 6 and not (whole and len(after.party) < 6)
        self._suspects |= {led.key(m) for m in ours_before if (ended and not swap) or (not ended and (
            tool in WALK_TOOLS or status_name(m) in ("psn", "tox")))}
        if not whole or getattr(after, "mode", None) == "battle":
            return []
        gone, self._suspects = self._suspects - led.dead.keys() - {led.key(m) for m in _mons(after)}, set()
        if not gone:
            return []
        st = self._pc_storage()
        boxed = [x["mon"] for b in (st or {"boxes": []})["boxes"] for x in b["mons"]]
        if st is None or not all(hasattr(m, "personality") for m in boxed):
            self._suspects = gone - {led.key(m) for m in boxed if hasattr(m, "personality")}
        return [m for m in self.boxed_fallen() if led.key(m) in gone]

    def _is_dead(self, m) -> bool:
        hp = getattr(m, "hp", 1)          # a boxed Pokemon of an unknown species has HP None: not a death
        led, k = self.ledger, self.ledger.key(m)
        # a borrowed Pokémon that fainted is no death of ours, but it is never fielded again, healed or not
        return k in led.dead or (hp is not None and hp <= 0 and not getattr(m, "is_egg", False)) or (k in led.temporary and k in led.faints)

    def _pc_check(self, tool, args, state) -> str | None:
        """The PC's Nuzlocke rules, before any press. Anything the executor refuses on its own (bad slot, bad box,
        empty slot) passes through so it can say so."""
        from pipeline.nuzlocke.lookups import graveyard_index

        led, party = self.ledger, list(getattr(state, "party", None) or [])
        st = self._pc_storage()
        if st is None:
            return "rule_blocked: the PC cannot be read, so its rules (the graveyard, who is dead) cannot be checked"
        names = [b["name"] for b in st["boxes"]]
        g = graveyard_index(self.rules, names)
        gname = names[g] if g is not None else "the graveyard"

        def party_mon(slot):
            return party[slot - 1] if isinstance(slot, int) and not isinstance(slot, bool) and 1 <= slot <= len(party) \
                and hasattr(party[slot - 1], "personality") else None

        def box_mon(box, slot):
            b = box_index(st, box)
            if b is None or not isinstance(slot, int) or isinstance(slot, bool):
                return None, None
            for m in st["boxes"][b]["mons"]:
                if m["slot"] == slot - 1:
                    return b, m["mon"]
            return b, None

        def last_living(m):
            living = [x for x in party if hasattr(x, "personality") and x.hp > 0 and led.key(x) not in led.dead
                      and not getattr(x, "is_egg", False)]
            return len(living) == 1 and living[0] is m

        if tool in ("pc_deposit", "bury", "bench"):
            m = party_mon(args.get("slot"))
            if m is None:
                return None
            dead = self._is_dead(m)
            b = g if tool == "bury" else box_index(st, args.get("box")) if args.get("box") is not None else None
            if tool == "bury" and not dead:
                return f"rule_blocked: bury is for a dead Pokémon: {self._name(m)} is alive (use bench or pc_deposit)"
            if tool == "bench" and dead:
                return f"rule_blocked: {self._name(m)} is dead: a dead Pokémon is buried (bury), not benched"
            if tool == "pc_deposit" and b is not None:
                if dead and b != g:
                    return f"rule_blocked: {self._name(m)} is dead: the dead go in the graveyard box ({gname}); use bury"
                if not dead and b == g:
                    return f"rule_blocked: {gname} is the graveyard box and takes the dead only; {self._name(m)} is alive"
            if tool == "bench" and b is not None and b == g:
                return f"rule_blocked: {gname} is the graveyard box; bench into another box"
            if not dead and last_living(m):
                return (f"rule_blocked: {self._name(m)} is the last living Pokémon in the party and cannot be put in the "
                        "PC (an empty living party is a white-out)")
            if tool == "bench":
                cap = self.state_cap(state)
                over = cap is not None and m.level > cap
                if not over:
                    if not args.get("force"):
                        return (f"rule_blocked: bench is for a Pokémon over the level cap: {self._name(m)} is Lv. {m.level}"
                                + (f", the cap is {cap}" if cap is not None else ", and the cap could not be read"
                                   if self.cap_unread(self._badges(state)) else ", and the level cap is lifted for the "
                                   "rest of the league" if self.rules.level_cap_enabled else
                                   ", and this run has no level cap")
                                + "; pass force=True with a reason to bench it anyway (logged as a rule_note)")
                    if not str(args.get("reason") or "").strip():
                        return "rule_blocked: bench with force=True needs a reason (it is logged as a rule_note)"
            return None
        if tool in ("pc_withdraw", "unbench"):
            b, m = box_mon(args.get("box"), args.get("box_slot"))
            if m is None:
                return None
            if not hasattr(m, "personality"):
                return BOX_UNREAD
            if b == g:
                return f"rule_blocked: nothing leaves the graveyard box ({gname}): {self._name(m)} stays buried"
            if self._is_dead(m):
                return f"rule_blocked: {self._name(m)} is dead; a fallen Pokémon is not withdrawn"
            if why := self._unusable(m):
                return why
            cap = self.state_cap(state)
            stays = "stays benched" if tool == "unbench" else "stays in the box"
            # an unread cap blocks unbench only: a failed badge read must not block withdrawing an ordinary Pokémon
            if tool == "unbench" and self.cap_unread(self._badges(state)):
                return ("cap_unknown: the rules have level caps on but the current cap could not be read: "
                        f"{self._name(m)} stays benched")
            if cap is not None and m.level is None:
                return (f"cap_unknown: {self._name(m)}'s level could not be worked out (no species record): "
                        f"it {stays}")
            if cap is not None and m.level > cap:
                return (f"rule_blocked: {self._name(m)} is Lv. {m.level}, still over the level cap {cap}: it {stays} "
                        "until the cap rises")
            return None
        # pc_move
        fb, m = box_mon(args.get("from_box"), args.get("from_slot"))
        tb = box_index(st, args.get("to_box"))
        if m is None or tb is None:
            return None
        if not hasattr(m, "personality"):
            return BOX_UNREAD
        if fb == g:
            return f"rule_blocked: nothing leaves the graveyard box ({gname}): {self._name(m)} stays buried"
        dead = self._is_dead(m)
        if tb == g and not dead:
            return f"rule_blocked: {gname} is the graveyard box and takes the dead only; {self._name(m)} is alive"
        if dead and tb != g:
            return f"rule_blocked: {self._name(m)} is dead: the dead go in the graveyard box ({gname})"
        return None

    # -- helpers --------------------------------------------------------------------------------
    def _end_run(self, put, why: str) -> None:
        if self.ledger.run_status == "won":     # post-game: the win stands and play goes on; the loss is only noted
            put("rule_note", {"note": "post_game_loss", "why": why})
            return
        put("run_end", {"status": "lost", "why": why})
        try:
            context.set_status(self.run_dir, "lost", datetime.now().isoformat(timespec="seconds"))
        except Exception as e:  # noqa: BLE001 - run_end is logged; run.json can be fixed, the rest of after() must run
            put("rule_note", {"note": "set_status_failed", "error": f"{type(e).__name__}: {e}"})

    def _finish_league(self, put, victory: tuple[dict, dict, bool] | None) -> None:
        """Record the win once (run_end won, run.json won). It locks nothing: post-game play goes on."""
        if victory is None:
            return
        meta = _load(self.run_dir / "run.json") or {}
        if meta.get("status") in ("lost", "abandoned"):
            return
        boss, battle, verified = victory
        ended = meta.get("ended") or context.now()
        put("run_end", {"status": "won", "why": "Champion defeated", "boss": boss["id"],
                        "battle_end": battle.get("battle_end"), "ended": ended,
                        **({} if verified else {"unknown": ["trainer"]})})
        self._sync_win_status(put, ended)

    def _sync_win_status(self, put, ended: str | None) -> None:
        try:
            meta = context.load_run_json(self.run_dir)
            if meta.get("status") not in ("lost", "abandoned") and (meta.get("status") != "won" or not meta.get("ended")):
                context.set_status(self.run_dir, "won", ended or context.now())
        except Exception as e:  # noqa: BLE001 - run_end is canonical; a later refold can retry the metadata write
            put("rule_note", {"note": "set_status_failed", "error": f"{type(e).__name__}: {e}"})

    def _cause(self, faint: dict | None, lost: bool) -> dict:
        """What killed it, from evidence only: the faint's hit names the attacker (species, personality, position) and
        the move, the battle names "wild" or the trainer; the rest is listed unknown, never the foe party's lead.
        `opponent` (a species id) is set only when a foe's hit is known. Old deaths carry {"opponent": id} alone."""
        f = faint or {}
        hit = f.get("hit") if isinstance(f.get("hit"), dict) else {}
        att = f.get("attacker") if isinstance(f.get("attacker"), dict) else {}
        lb = self.ledger.last_battle
        # a faint the recorder wrote carries its own battle (its kind and trainer, None included): the latest battle
        # may be a later one (a grind's deaths are written after the next battle's start); only older faints fall back
        own_battle = "battle_kind" in f
        c: dict = {"battle": f.get("battle_kind") if own_battle else lb.get("kind"),
                   "trainer": f.get("trainer") if own_battle else lb.get("trainer")}
        # its own move, recoil, a self-KO: whatever field the faint marks it with
        own = any(x.get(k) for x in (f, hit) for k in ("self", "self_inflicted")) or hit.get("source") in ("self", "confusion")
        side = hit.get("side")
        if own:
            c["self"] = True
            if hit.get("source") == "confusion":
                c["self_kind"] = "confusion"    # it hurt itself in its confusion: no move, and none is missing
        elif att or hit.get("attacker"):
            c["attacker"] = {"species_id": att.get("species_id"), "species": att.get("species"),
                             "personality": att.get("personality"), "name": hit.get("attacker") or att.get("nickname"),
                             "side": side, "pos": hit.get("attacker_pos") or att.get("pos")}
            if side != "you" and att.get("species_id") is not None:     # an ally's hit is no opponent
                c["opponent"] = att["species_id"]
        move = hit.get("move") or f.get("move")
        if move:
            c["move"] = move
        if lost:
            c["lost_battle"] = True             # a white-out under run_ends: the lost battle killed it
        no_foe = own or "opponent" in c or side == "you" and "attacker" in c
        c["unknown"] = ([] if no_foe else ["opponent"]) + ([] if move or c.get("self_kind") else ["move"]) + (
            [] if c["battle"] else ["battle"]) + (["trainer"] if c["battle"] == "trainer" and not c["trainer"] else [])
        return c

    def _on_battle_start(self, tool, args, d, before, after, put, res) -> None:
        led = self.ledger
        for m in _mons(after):
            if led.key(m) in led.dead and m.hp > 0:
                put("rule_note", {"note": "dead_pokemon_used", "personality": m.personality,
                                  "species": m.species}, state=after)
        oe = led.open_encounter
        if d.get("foe_from") == "events":
            foe = ((d.get("opponent") or [{}])[0] or {}).get("personality")
        else:
            src = after if getattr(after, "enemy_party", None) else before
            foe = getattr((list(getattr(src, "enemy_party", None) or []) or [None])[0], "personality", None)
        # _judge_now judged this battle before its late start: its encounter has this foe (an old log's open encounter
        # with no battle_start link and another foe must not keep this battle unjudged)
        if oe is not None and oe.get("battle_start") is None and foe is not None and oe.get("personality") == foe:
            return
        self._judge_encounter(tool, args, d, before, after, put, res)

    def _judge_late(self, tool, args, before, after, put) -> None:
        """An open battle with no encounter yet (its kind or its foe was unread at battle_start) is judged at the first
        call that reads both, up to its battle_end. A kind that stays unread never uses the area (catch fails closed)."""
        led = self.ledger
        if self._foe_from_events:       # the live foe and kind are a later battle's: never this one's judgement
            return
        if not led.battle_open or led.open_encounter is not None or led.battle_kind not in (None, "wild") \
                or getattr(after, "map_group", None) is None or getattr(after, "map_num", None) is None:
            return
        kind = led.battle_kind
        if kind is None and self.battle_kind_reader is not None:
            try:
                kind = self.battle_kind_reader()      # gBattleTypeFlags keeps this battle's value until the next one
            except Exception:  # noqa: BLE001 - unreadable: stays unjudged
                kind = None
        if kind == "wild":
            self._judge_encounter(tool, args, {"kind": "wild"}, before, after, put, {}, method=self._battle_method or "unknown")

    def _slot_used(self, map_, method: str) -> bool:
        """Whether the ledger has used the encounter slot `method` on `map_` (its area, or its own map)."""
        used_keys, key, area = self.ledger.areas_used, self.area_key(map_, method), self.area_of(map_)
        used = key is not None and key in used_keys
        if self.rules.separate_fishing_surf and area is not None:
            # an unknown method may be any slot: it is judged against every slot, and once used it blocks every slot
            used = used or f"{area}:unknown" in used_keys or (
                method == "unknown" and any(k.startswith(f"{area}:") for k in used_keys))
        return used

    def _no_table(self, map_, method: str) -> bool:
        """No wild table for `method` on `map_` (or a map in no area, when the areas data loaded: missing data is not
        "no table"): no wild battle can start that way, so no encounter is at stake. A method this does not know
        (or "unknown") is not "no table": False."""
        if method not in ("land", "water", "rock_smash", "rod"):
            return False
        area = self.areas.get(self.area_of(map_)) or {}
        return (area == {} and bool(self.areas)) or ("by_map" in area and not any(
            t == method or (method == "rod" and t.endswith("_rod"))
            for t in area["by_map"].get(f"{map_[0]}.{map_[1]}") or []))

    def _grind_unused(self, map_, method: str) -> str | None:
        """rule_blocked when the encounter slot `method` on `map_` is still unused: a battle for experience there
        would spend it (grind_battles and find_encounter(purpose="grind") alike). A map with no wild table for the
        method (_no_table) has nothing to spend: None."""
        if self._no_table(map_, method):
            return None
        key = self.area_key(map_, method)
        if key is None or self._slot_used(map_, method):
            return None
        name = (self.areas.get(self.area_of(map_)) or {}).get("name") or key
        return (f"rule_blocked: this area's encounter is still unused ({name}): use it first (find_encounter, then catch "
                "or fail it); grinding here would waste it")

    def _method(self, tool, args) -> str:
        """The encounter method the tool that started a battle tells; a battle met while walking is land, or water
        when surfing or underwater (`surf_reader`; unknown when it cannot be read)."""
        if tool == "interact":
            return "static"
        if tool in ("fish", "find_encounter", "grind"):     # the tool says how it found the battle (grind: land)
            method = str(args.get("rod") or args.get("method") or "land").lower().replace(" ", "_")
            return "rod" if rod_key(method) else method         # every rod name the fish tool takes
        if tool in WALK_TOOLS or tool == "use_item" and self._lures(args.get("item")):
            try:
                surfing = self.surf_reader() if self.surf_reader is not None else None
            except Exception:  # noqa: BLE001 - unreadable: the method stays unknown
                surfing = None
            return "unknown" if surfing is None else ("water" if surfing else "land")
        return "rod" if "rod" in str(args.get("item", args.get("name", ""))).lower() else "unknown"

    def _surf_unconfirmed(self) -> bool:
        """The profile's layouts.PlayerAvatar.surf_bit_confirmed is false; read again while it is, since the walk tools
        confirm it at runtime (FieldMixin._confirm_surf_bit). A profile without the flag is not unconfirmed."""
        lay = lambda: ((self._profile.get("layouts") or {}).get("PlayerAvatar") or {})  # noqa: E731
        if lay().get("surf_bit_confirmed") is False:
            self._profile = _load(self.extracted_dir.parent / "profile.json") or self._profile
        return lay().get("surf_bit_confirmed") is False

    def _judge_encounter(self, tool, args, d, before, after, put, res, method=None) -> None:
        led = self.ledger
        src = after if getattr(after, "enemy_party", None) else before
        # a slot that failed its checksum (the foe's party mid-write as the battle opens) is a dict: no foe read yet
        enemy = [m for m in getattr(src, "enemy_party", None) or [] if hasattr(m, "species")]
        if d.get("foe_from") == "events":   # a battle that began and ended inside the call: its own foe, shiny unread
            enemy = [SimpleNamespace(shiny=None, **o) for o in d.get("opponent") or [] if isinstance(o, dict)]
        if d.get("kind") != "wild" or not enemy:     # an unread kind is never guessed: _judge_late reads it later
            return
        e = enemy[0]
        map_ = [after.map_group, after.map_num] if after is not None else None
        area = self.area_of(map_)
        method = method or self._method(tool, args)
        method_read = None
        if method in ("land", "water") and self._battle_surf_unconfirmed and self.rules.separate_fishing_surf:
            # land vs water from an unconfirmed surf bit may be wrong: an unknown method blocks every slot of the area
            method_read, method = method, "unknown"
        fam = self.families.get(e.species, e.species)
        key = self.area_key(map_, method)
        used = self._slot_used(map_, method)
        balls = self._balls_received(put, after) if self.rules.count_from == "first_balls" else True
        exempt = self._exempt_map(map_)
        verdict, why, uses = self._verdict(area, used, fam, e.shiny, method, balls, exempt)
        data = {"area_id": area, "area_name": (self.areas.get(area) or {}).get("name"), "area_key": key,
                "method": method, "species": e.species, "species_name": self.species.get(e.species, {}).get("name"),
                "family": fam, "level": e.level, "shiny": None if e.shiny is None else bool(e.shiny),
                "personality": e.personality, "verdict": verdict, "why": why, "uses_area": uses,
                "battle_start": led.open_start, **({"exempt": exempt} if verdict == "exempt" else {})}
        if e.shiny is None:
            data["unknown"] = ["shiny"]
        if (method_read or method) in ("land", "water") and self._battle_surf_unconfirmed:
            data["surf_bit_unconfirmed"] = True     # land or water was read from a surf bit not yet confirmed here
        if method_read:
            data["method_read"] = method_read
        if balls is None:      # fail closed: an unread bag never spares the area
            data.update(why=why + "; whether Poké Balls were received could not be read, so it is judged as if they were",
                        unknown=[*data.get("unknown", []), "balls"])
        put("encounter", data, state=after)
        res["verdict"] = verdict

    def _balls_received(self, put, state) -> bool | None:
        """Whether the run has ever owned a Poké Ball: the ledger's fact, else the Balls pocket now (non-empty logs
        `balls_received`, so the fact outlives the balls and a re-fold). None = the pocket could not be read."""
        if self.ledger.balls_received:
            return True
        try:
            balls = self.bag_reader().get("Poké Balls") if self.bag_reader is not None else None
        except Exception:  # noqa: BLE001 - bridge error or undiscovered bag: unknown
            balls = None
        if not isinstance(balls, list):
            return None
        if balls:
            put("balls_received", {"balls": [{"name": b.get("name"), "qty": b.get("qty")} for b in balls]}, state=state)
        return bool(balls)

    def _verdict(self, area, used, fam, shiny, method, balls=True, exempt=None) -> tuple[str, str, bool]:
        r, led = self.rules, self.ledger
        if shiny and r.shiny_clause:
            return "shiny", "shiny clause: always catchable, does not use the area", False
        if balls is False:
            return "not_counted", "no Poké Balls received yet: the encounter does not count and the area stays unused", False
        if exempt:
            return "exempt", f"{exempt} (rules.yaml exempt_maps): uses no area; the catch is benched for good", False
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

    def _on_battle_end(self, d, before, after, put, events=()) -> None:
        led = self.ledger
        oe = led.open_encounter
        outcome = OUTCOMES.get(d.get("outcome"), "unknown")   # an unmapped outcome is never guessed
        if outcome == "caught" and (oe or {}).get("verdict") not in CATCHABLE:
            # only the `catch` tool refuses; a ball thrown through press_buttons is logged as against the rules
            src = before if getattr(before, "enemy_party", None) else after
            foe = (getattr(src, "enemy_party", None) or [None])[0]
            put("rule_note", {"note": "illegal_catch", "verdict": oe["verdict"] if oe else "unjudged",
                              "encounter": oe["id"] if oe else None,
                              "species": oe["species"] if oe else getattr(foe, "species", None),
                              "personality": oe.get("personality") if oe else getattr(foe, "personality", None)},
                state=after)
        if not oe:
            return
        put("encounter_end", {"encounter": oe["id"], "outcome": outcome}, state=after)
        if outcome == "caught":
            # evidence for the cast: a full party sends the catch to the PC. None = the party was not fully readable
            pers = oe.get("personality")
            slots = getattr(after, "party", None) if after is not None else None
            readable = slots is not None and all(hasattr(m, "personality") for m in slots)
            in_party = (pers in {m.personality for m in slots}) if readable and pers is not None else None
            # the naming keyboard closes the battle: its nickname event is already in the log, before this catch;
            # a battle closed by a later call finds the name the ledger folded from that call's nickname event (a PC
            # catch, D-564), then on the party Pokémon
            name = next(((e.get("data") or {}).get("name") for e in events if e.get("type") == "nickname"
                         and pers is not None and (e.get("data") or {}).get("personality") == pers), None) \
                or (led.party_mons.get(led.key(oe)) or {}).get("nickname") \
                or self._party_nickname(after, pers, oe["species"])
            put("catch", {"encounter": oe["id"], "species": oe["species"], "family": oe["family"],
                          "personality": pers, "nickname": name, "level": oe["level"], "in_party": in_party,
                          **({"exempt": oe["exempt"]} if oe.get("exempt") else {})},
                state=after, shot=True, milestone="catch")
            if name is None and pers is not None and self.rules.nicknames_required:
                put("rule_note", {"note": "nickname_missing", "personality": pers, "species": oe["species"],
                                  "why": "nicknames are required: name it with `nickname` (answer yes to the prompt first)"},
                    state=after)

    def _party_nickname(self, state, pers, species) -> str | None:
        """The nickname of the party Pokémon with personality `pers`; None when it only carries its species name."""
        mon = next((m for m in _mons(state) if pers is not None and m.personality == pers), None)
        nick = (getattr(mon, "nickname", "") or "").strip()
        sp = str((self.species.get(species) or {}).get("name") or "")
        return nick if nick and nick.casefold() != sp.casefold() else None

    def _on_gifts(self, after, put, only=None, events=(), unsure=False) -> list[str]:
        """A party Pokémon the ledger does not own yet (no catch, no gift) is a gift, the first time it is seen. So is
        a Pokémon named in this call (a `nickname` event) that the ledger does not own and that is not in the party:
        a gift sent to the PC (a catch has its battle, a PC tool moves owned Pokémon only: the caller rules both out).
        Returns a warning per unusable gift (D-177) that landed in the party."""
        warnings: list[str] = []
        if after is None:
            return warnings
        led = self.ledger
        owned = {k for k, v in led.party_mons.items() if "via" in v}     # a nickname event alone does not own a mon
        starter = not owned
        map_ = [after.map_group, after.map_num]
        area = self.area_of(map_)
        key = None if area is None else self.area_key(map_, "static")

        def verdict(shiny) -> tuple[bool, str]:
            nonlocal starter
            if starter:
                starter = False
                return False, "starter"
            if shiny and self.rules.shiny_clause:
                return False, "shiny clause: always usable, does not use the area"
            if not self.rules.static_and_gift_count:
                return False, "static_and_gift_count is off"
            if area is None:
                return False, "no area"
            if self._slot_used(map_, "static"):
                return False, "area already used"
            if self.rules.count_from == "first_balls" and self._balls_received(put, after) is False:
                return False, "no Poké Balls received yet: the gift does not use the area"
            return True, "gift uses the area's encounter"     # an unread bag (None) fails closed: the gift uses the area

        def gift(data: dict, shiny) -> None:
            counts, why = verdict(shiny)
            unusable = why == "area already used"     # D-177: kept and named, never fielded
            put("gift", {"area_id": area, "area_key": key, **data, "counts": counts, "why": why,
                         **({"usable": False} if unusable else {})}, state=after)
            if unusable and data.get("where") != "box":
                put("rule_note", {"note": "unusable_in_party", "personality": data["personality"],
                                  "species": data["species"],
                                  "why": "it arrived after its area's encounter was used (D-177): it is never fielded; "
                                         "deposit it in the PC (pc_deposit)"}, state=after)
                sp = (self.species.get(data["species"]) or {}).get("name") or str(data["species"])
                warnings.append(UNUSABLE_GIFT.format(data.get("nickname") or sp))

        for m in self._ours(after):
            if led.key(m) in owned or (only is not None and m.species not in only):
                continue
            egg = bool(getattr(m, "is_egg", False))
            if not egg and self._is_unread_catch(led.catch_unread, m.species, m.level):
                put("rule_note", {"note": "catch_seen_in_party", "catch": led.catch_unread.get("id"),
                                  "personality": m.personality, "species": m.species,
                                  "name": self._party_nickname(after, m.personality, m.species),   # None: species name
                                  "unknown": ["identity"],
                                  "why": "the latest catch's personality was unread and this Pokémon of its species and "
                                         "level joined the party right after it: taken to be that catch, not a gift"},
                    state=after)
                owned.add(led.key(m))
                self._nickname_note(after, m, put)
                continue
            gift({"species": m.species, "family": self.families.get(m.species, m.species),
                  "personality": m.personality, "nickname": m.nickname, "level": m.level, **({"egg": True} if egg else {}),
                  **({"unknown": ["loan_or_gift"]} if unsure else {}),
                  **({"in_game_trade": t} if (t := self._traded.get(led.key(m))) else {})}, getattr(m, "shiny", None))
            if not egg:                 # an Egg cannot be named: its hatch asks
                self._nickname_note(after, m, put)
        party = {m.personality for m in _mons(after)}
        for ev in events:
            d = ev.get("data") or {}
            if ev.get("type") != "nickname" or d.get("personality") is None or d.get("personality") in party \
                    or led.key(d) in owned or not (d.get("where") == "box" or party_whole(after)):
                continue
            uc = led.catch_unread
            if self._is_unread_catch(uc, d.get("species"), d.get("level")):
                put("rule_note", {"note": "catch_named_in_box", "catch": uc.get("id"), "personality": d["personality"],
                                  "species": d.get("species"), "name": d.get("name"), "unknown": ["identity"],
                                  "why": "the latest catch's personality was unread and nothing since accounts for it: "
                                         "this Pokémon named in the box is taken to be that catch, not a gift"},
                    state=after)
                owned.add(led.key(d))
                continue
            boxed = self.boxed_mon(d["personality"])
            level = d["level"] if d.get("level") is not None else getattr(boxed, "level", None)
            gift({"species": d.get("species"), "family": self.families.get(d.get("species"), d.get("species")),
                  "personality": d["personality"], "nickname": d.get("name"), "level": level,
                  **({} if level is not None else {"unknown": ["level"]}), "where": "box"}, getattr(boxed, "shiny", None))
            owned.add(led.key(d))
        return warnings

    @staticmethod
    def _is_unread_catch(uc, species, level) -> bool:
        """A Pokémon the run does not own may be the latest catch whose personality was unread: same species and,
        when both are known, same level (the ledger keeps the catch open for the next judging call only)."""
        return uc is not None and uc.get("species") in (None, species) and (
            uc.get("level") is None or level is None or uc.get("level") == level)

    def _on_loan(self, before, after, events, put) -> None:
        """Owned party members gone from a whole party with no PC tool (the caller rules it out), no faint and no death,
        and Pokémon the run does not own in their place: a script lent a party (a tutorial with another character's
        Pokémon). The newcomers are a temporary party (`rule_note temporary_party`), never gifts and never ours, now or
        after the owned members come back. Cost (owner's ruling): a script that takes a Pokémon for good and gives
        another is logged as a loan too, so the note says why."""
        led = self.ledger
        self._traded = {}
        if not (party_whole(before) and party_whole(after)) or any(e.get("type") == "faint" for e in events or []):
            return
        owned = {k for k, v in led.party_mons.items() if "via" in v}
        now = {led.key(m) for m in _mons(after)}
        gone = [m for m in self._ours(before) if led.key(m) in owned and led.key(m) not in now]
        new = [m for m in self._ours(after) if led.key(m) not in owned]
        if not gone or not new or any(m.hp <= 0 or led.key(m) in led.dead for m in gone):
            return
        if len(gone) == len(new) == 1 and any(
                (t["species"], t["ot_id"], t["requested_species"]) == (new[0].species, getattr(new[0], "ot_id", None),
                                                                        gone[0].species) for t in self.trades):
            # an in-game trade (D-202 item 6): the gift rules judge the newcomer
            self._traded[led.key(new[0])] = {"ot_id": new[0].ot_id, "gave": {"personality": gone[0].personality,
                                                                            "species": gone[0].species}}
            return
        put("rule_note", {"note": "temporary_party",
                          "added": [{"personality": m.personality, "species": m.species, "level": m.level} for m in new],
                          "removed": [{"personality": m.personality, "species": m.species} for m in gone],
                          "why": "judged a loan: owned party members left the party with no PC tool, no faint and no "
                                 "death, and Pokémon the run does not own took their place; they are never gifts, "
                                 "never ours and spend no area"}, state=after)

    def _nickname_note(self, after, m, put) -> None:
        """A `nickname_missing` rule_note for a gift or a hatchling that carries only its species name; the ledger keeps
        it open until a `nickname` event names that Pokémon."""
        if self.rules.nicknames_required and self._party_nickname(after, m.personality, m.species) is None:
            put("rule_note", {"note": "nickname_missing", "personality": m.personality, "species": m.species,
                              "why": "nicknames are required: answer yes to the game's nickname question, then `nickname`; "
                                     "if the game asks nothing, a Name Rater renames it"},
                state=after)

    def _on_hatch(self, after, put) -> None:
        """An Egg the ledger holds (a gift received as an Egg) that reads as no Egg now has hatched: a `hatch` event
        (same personality, so the same key; its gift and area record stay as received), then the nickname rule."""
        led = self.ledger
        for m in self._ours(after):
            rec = led.party_mons.get(led.key(m)) or {}
            if rec.get("egg") and getattr(m, "is_egg", None) is False:
                put("hatch", {"personality": m.personality, "species": m.species, "level": m.level,
                              "nickname": m.nickname, "area_key": rec.get("area_key")}, state=after, shot=True)
                self._nickname_note(after, m, put)

