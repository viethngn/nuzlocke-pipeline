"""grind: wild battles on a used area with the game's lead (the first party member that is not an Egg) and the one
move the player chose, up to a target level (never above the level cap). Out of PP it stops, never another move (D-292):
heal first, then grind again. It decides nothing for the player (D-175):
no reordering, switching, running, healing, items, and the Exp. Share is only read. Any danger (a foe hit or crit that
can KO the lead, an unknown damage, a KO over the cap, a blocked move, a trainer) hands the open battle back."""
from __future__ import annotations

from fractions import Fraction
from math import ceil, isqrt
from types import SimpleNamespace as NS

from pipeline import paths
from pipeline.emu.client import BridgeError, BridgeTimeout
from pipeline.battle.preview import upper_pct
from pipeline.battle.state import read_battlers
from pipeline.battle.texts import load_texts
from pipeline.exec.result import goal_result
from pipeline.exec.status import BAD_STATUS, StatusMixin, status_name
from pipeline.names import match_name
from pipeline.nuzlocke.families import shedinja_species
from pipeline.nuzlocke.ledger import mon_key
from pipeline.nuzlocke.lookups import Extracted
from pipeline.rom.profile import ProfileError
from pipeline.state.slots import is_number
from pipeline.state.storage import exp_for_level, level_from_exp

MAX_TURNS = 30
BATTLE_END = ("battle_won", "ran", "foe_fled", "caught")
RESULT_KEYS = ("status", "goal", "reason", "steps", "state_summary", "hint", "new_events")
YOURS = ": the battle is open, yours to play"
STAGE_NAMES = {"atk": "Attack", "def": "Defense", "spe": "Speed", "spa": "Sp. Atk", "spd": "Sp. Def", "acc": "accuracy",
               "eva": "evasion"}
CRIPPLED_STAGE = -4     # a lead stat stage at or below this hands the battle over (user ruling, note 340)


def _hp_now(pv, side: str) -> int | None:
    """The preview's live battle HP of ``side`` ("12/40" -> 12); None when unread."""
    v = str(((pv.get("hp") if isinstance(pv, dict) else None) or {}).get(side) or "").partition("/")[0]
    return int(v) if v.isdigit() else None


def _lock_text(nick: str, lock: dict) -> str:
    """move_lock's result in words."""
    if lock.get("skips_turn"):
        return f"{nick} is {lock['by']}: no move this turn"
    if "by" in lock:
        return f"{nick} is locked into {lock.get('forced') or 'one move'} by {lock['by']}"
    return f"{nick} cannot use " + ", ".join(f"{m} ({w})" for m, w in (lock.get("blocked") or {}).items())


def exp_gen(profile) -> int | None:
    """The exp formula's generation: the profile's mechanics exp_gen (a ROM whose exp configs are not its gen's), else its
    gen, 3 for a vanilla layout, None when unknown (both formulas and every expansion bonus are then assumed). ``profile`` is a Profile or its profile.json dict."""
    get = profile.get if isinstance(profile, dict) else lambda k: getattr(profile, k, None)
    mech = get("mechanics") or {}
    gen = mech.get("exp_gen", mech.get("gen"))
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
                 bonus: Fraction | float = 1, cap: int | None = None, exp_cap: dict | None = None,
                 setting: float | None = None) -> int:
    """An upper bound of the exp one KO gives one member (expansion 1.9.3 Cmd_getexp, at GEN_LATEST configs: no split
    between battlers; a trainer battle's x1.5, where the gen has it, is the caller's, through ``bonus``): yield x foe
    level / 5 with the Gen 5 level scaling (gen >= 5), or / 7 (gen 3); the larger of both when ``gen`` is None. ``shared``: a member that was never sent in and gains
    only through the Exp. Share gets half. ``bonus``: exp_bonus(). ``cap``/``exp_cap`` (profile mechanics.exp_cap):
    the soft cap divides by ``at_cap_divisor`` (before the scaling, as the logs show) only at a level that equals the
    cap and is one of ``proven_caps`` (the game's own cap is not read); under the cap B_LEVEL_CAP_EXP_UP is assumed on
    unless ``below_cap_boost`` is false. Its ``setting_max``: the highest factor of an exp setting the player can
    change; ``setting``: the factor read now (GameState.exp_setting), used instead unless it is None (unread)."""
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
    return ceil(exp * Fraction(str(setting if setting is not None else ec.get("setting_max") or 1)))


def exp_species(foe, battlers: list, tables, team) -> set[int]:
    """The species whose exp yield a KO of ``foe`` can pay in the coming turn: the engine takes the battler's, so what it
    transformed into, and what it can still copy with Transform or Imposter. ``battlers``: state.read_battlers' (then
    any on the field can be copied); [] when unread (then any of ``team``)."""
    me = next((b for b in battlers[1::2] if b is not None and b.personality == foe.personality), None)
    out = {me.species_id if me else foe.species}
    if me and me.volatile.get("transformed"):        # it cannot transform twice
        return out
    abilities = [me.ability] if me else [tables.ability(a).name for a in tables.species(foe.species).abilities if a]
    moves = {*(getattr(foe, "moves", None) or ()), *(m["id"] for m in (me.moves if me else ()))} - {0}
    if "imposter" in (str(a).casefold() for a in abilities) or any(
            tables.move(m).effect_name == "EFFECT_TRANSFORM" for m in moves):
        out |= {b.species_id for b in battlers if b is not None} or {m.species for m in team}
    return out


def _landing(preview: dict) -> dict:
    """The preview's `delayed_hit` (a foe's Future Sight) when it lands at the end of this turn, else {}."""
    d = preview.get("delayed_hit") or {}
    return d if d.get("turns") == 1 else {}


def one_shot(preview, mon, move: str | None = None) -> bool:
    """True when a foe move in the preview's ``theirs`` (max roll or crit, at its upper bound) plus all else ``mon`` can
    lose this turn can KO it at its HP: our ``move``'s recoil or crash (its ``mine`` row), a confusion self-hit, the
    end-of-turn damage (a hit that leaves 1 HP then counts). Also True when the preview cannot tell: never guessed safe."""
    rows = preview.get("theirs") if isinstance(preview, dict) and "error" not in preview else None
    if not isinstance(rows, list):
        return True
    mine = next((r for r in preview.get("mine") or [] if r.get("move") == move), None) if move else {}
    conf = preview.get("confusion_self_hit") or {}
    if "error" in conf or mine is None or ("self_damage_on_miss_pct" in mine and mine["self_damage_on_miss_pct"] is None):
        return True
    if move and "blocked" not in mine and ("error" in mine or mine.get("damage") == "unknown" or mine.get("maxPct") is None):
        return True         # our own damage unknown: so is its recoil
    # a confused lead hits itself instead of using its move: the worse of the two, never both
    own = max(mine.get("self_damage_pct") or 0, mine.get("self_damage_on_miss_pct") or 0, conf.get("maxPct") or 0)
    eot = ((preview.get("end_of_turn") or {}).get("you") or {}).get("hp_after")
    extra = own * mon.max_hp / 100 + (max(0, mon.hp - eot) if isinstance(eot, (int, float)) else 0)
    late = _landing(preview)
    if late.get("damage") == "unknown":
        return True
    extra += max(upper_pct(late, "maxPct"), upper_pct(late, "critMaxPct")) * mon.max_hp / 100
    if extra >= mon.hp - 0.5:
        return True
    for r in rows:
        if "blocked" in r:
            continue
        if "survives_at_1" in r:       # Sturdy / Focus Sash, every fact read: one hit leaves 1 HP, then anything else KOs
            if extra > 0:
                return True
            continue
        if r.get("damage") == "unknown" or "error" in r:
            return True
        if max(upper_pct(r, "maxPct"), upper_pct(r, "critMaxPct")) * mon.max_hp / 100 + extra >= mon.hp - 0.5:   # bound counts
            return True
    return False


def danger_hint(preview, mon, move: str | None) -> str:
    """Why ``one_shot`` stopped, named only from the keys the preview really gives: our row's self-damage or crash,
    a confusion self-hit (only while confused), the end-of-turn loss, the foe rows that can KO or whose damage is
    unknown. Never a recoil the row does not carry."""
    rows = preview.get("theirs") if isinstance(preview, dict) and "error" not in preview else None
    who = f"{mon.nickname} at {mon.hp}/{mon.max_hp} HP"
    if not isinstance(rows, list):
        return f"the preview cannot tell what {mon.nickname} can lose this turn"
    mine = next((r for r in preview.get("mine") or [] if r.get("move") == move), None) if move else {}
    conf = preview.get("confusion_self_hit") or {}
    eot = ((preview.get("end_of_turn") or {}).get("you") or {}).get("hp_after")
    own, unread, end = [], [], None     # own: the danger check takes the larger of these (one turn has one of them)
    if mine is not None:
        if mine.get("self_damage_pct"):
            own.append(f"{move}'s self-damage ({mine.get('self_damage_why') or str(mine['self_damage_pct']) + '%'})")
        if "self_damage_on_miss_pct" in mine:
            if mine["self_damage_on_miss_pct"] is None:
                unread.append(f"{move}'s crash damage on a miss")
            else:
                own.append(f"{move}'s crash on a miss (up to {mine['self_damage_on_miss_pct']}%)")
        if move and "blocked" not in mine and ("error" in mine or mine.get("damage") == "unknown" or mine.get("maxPct") is None):
            unread.append(f"{move}'s own damage, so any recoil")
    if "error" in conf:
        unread.append("a confusion self-hit's damage")
    elif conf.get("maxPct"):
        own.append(f"a confusion self-hit (up to {conf['maxPct']}%)")
    if isinstance(eot, (int, float)) and eot < mon.hp:
        end = f"the end-of-turn damage ({mon.hp - eot} HP)"
    if late := _landing(preview):
        if late.get("damage") == "unknown":
            unread.append(f"the damage of the foe's {late['move']} that lands this turn")
        else:
            end = " and ".join(filter(None, (end, f"the foe's {late['move']} that lands this turn")))
    # what is known, alone: the unknown own parts dropped, so a row is named only when it KOs on known numbers
    known = {**preview, "confusion_self_hit": {} if "error" in conf else conf,
             "delayed_hit": {} if late.get("damage") == "unknown" else late}
    kmove = move if mine is not None and not any(u.startswith(f"{move}'s") for u in unread) else None
    if kmove is None:
        own = [o for o in own if not o.startswith(f"{move}'s")]
    live = [r for r in rows if "blocked" not in r]
    unknown = [str(r.get("move")) for r in live if r.get("damage") == "unknown" or "error" in r]
    losses = " and ".join(x for x in (" or ".join(own), end) if x)
    alone = bool(losses) and one_shot({**known, "theirs": []}, mon, kmove)    # our own losses kill without a foe hit
    ko = [str(r.get("move")) for r in live if str(r.get("move")) not in unknown and one_shot({**known, "theirs": [r]}, mon, kmove)]
    out = [f"the preview has no row for {move}"] if mine is None else []
    if unread:
        out.append(f"the preview cannot tell {' or '.join(unread)}")
    if alone:
        out.append(f"{losses} alone can KO {who}")
    elif ko:
        out.append(f"the foe's {', '.join(ko)} can KO {who} (a hit or a crit at the preview's upper bound"
                   + (f", with {losses}" if losses else "") + ")")
    if unknown:
        out.append(f"the preview cannot tell the damage of the foe's {', '.join(unknown)}")
    return "; ".join(out) or f"the preview cannot tell what {mon.nickname} can lose this turn"


class GrindMixin(StatusMixin):
    """Expects Executor's _state(), find_encounter, battle_turn, battle_preview, _item_table, _bag_qty, profile, exp_share."""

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

    def _move_name(self, move_id: int) -> str | None:
        try:
            return self.battle.tables.move(move_id).name
        except Exception:  # noqa: BLE001
            return None

    def _move_category(self, move_id: int) -> int:
        return self.battle.tables.move(move_id).category       # 2: Status

    def _damaging(self, move_id: int) -> bool:
        try:
            return self._move_category(move_id) != 2
        except Exception:  # noqa: BLE001 - category unread: the preview still guards each turn
            return True

    def _pp_hint(self, nick: str, name, slot: int) -> str:
        """The no_pp stop between battles: heal, or a PP item named only from the bag (items.json effect.pp)."""
        try:
            have = [v["name"] for v in (self._item_table() or {}).values() if (v.get("effect") or {}).get("pp") and self._bag_qty(v) > 0]
        except Exception:  # noqa: BLE001 - an unread bag: the Center still works
            have = []
        item = " or " + " / ".join(f'use_item("{h}", slot="{nick}", move={slot})' for h in have) if have else ""
        return f"{nick}'s {name} has no PP left: heal at a Pokémon Center{item}, then call grind again"

    def _status_hint(self, m, name: str) -> str:
        return f"{m.nickname} is {self._status_facts(m, name)}: {self._status_cure(name)}, then call grind again"

    def _move_slot(self, lead, name: str | None) -> int | None:
        """The slot (0-3) of the lead's move called ``name``, by move id against the live party moves; None if unknown."""
        if not name:
            return None
        hits = [i for i, mid in enumerate(getattr(lead, "moves", None) or []) if mid and match_name(name, [self._move_name(mid)])]
        return hits[0] if len(hits) == 1 else None

    @staticmethod
    def _part(tool, args, r, preview=None) -> dict | None:
        """Hand one inner call to the run's recorder now, logged as that tool's own call would be (``preview``: the one
        the move was chosen on): each battle is in the log when it ends, never only when grind returns. Returns the
        rules block (None without a recorder)."""
        from pipeline.run.recorder import PART

        if (part := PART.get()) is not None:
            return part(tool, args, r, preview)
        return None

    def _is_trainer(self) -> bool:
        try:
            from pipeline.battle.screen import read_screen
            return bool(read_screen(self.client, self.profile).is_trainer)
        except Exception:  # noqa: BLE001 - not discoverable: the intro text check below still applies
            return False

    def _would_pass(self, listed, foe, cap: int | None, shared=frozenset(), player_id: int | None = None,
                    exp_setting: float | None = None) -> tuple[bool | None, int | None, str | None]:
        """(any listed member would pass ``cap`` on this foe's KO, highest projected level, who: "name (Lv. n)");
        None when exp is unknown. ``foe`` counts as whatever exp_species says it can be. ``shared``: mon keys never sent in (they gain only through the Exp. Share);
        ``player_id``, ``exp_setting``: the state's."""
        sp = self._species()
        forms = {getattr(foe, "species", None)}
        try:
            forms = exp_species(foe, read_battlers(self.client, self.profile, self.battle.tables), self.battle.tables, listed)
        except Exception:  # noqa: BLE001 - the ROM tables unread: the party's species
            pass
        yields = [(sp.get(str(f)) or {}).get("exp_yield") for f in forms]
        if None in yields:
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
            gain = exp_estimate(max(yields), foe.level, m.level, gen=gen, shared=self._mon_key(m) in shared,
                                bonus=bonus, cap=cap, exp_cap=mech.get("exp_cap"), setting=exp_setting)
            lv = level_from_exp(m.exp + gain, rate) if hasattr(m, "exp") else m.level
            if lv > top:
                top, who = lv, f"{getattr(m, 'nickname', None)} (Lv. {m.level})"
        return (cap is not None and top > cap), top, who

    def grind(self, move: int | str, target_level: int | None = None, cap: int | None = None, max_battles: int = 20, check=None) -> dict:
        """``move``: the lead's move slot (0-3) or its name; at 0 PP grind stops (no_pp), never using another move. ``check(tool, args) -> refusal | None``
        asks the rules engine (grind_party and grind_battles, before every battle). A bridge error returns the server's
        error result plus the events of the battles already played (a faint among them is never lost)."""
        events: list = []
        try:
            return self._grind(move, target_level, cap, max_battles, check, events)
        except (ProfileError, BridgeError, BridgeTimeout, OSError) as e:     # what mcp_server._guard catches
            return {"error": str(e) or type(e).__name__, "new_events": events}

    def _grind(self, move, target_level, cap, max_battles, check, events: list) -> dict:
        goal = {"type": "grind", "move": move, "target_level": target_level, "max_battles": max_battles}
        s, key = self._state(), self._mon_key
        unreadable = "a party slot could not be read: check team, then call grind again"
        if any(not hasattr(m, "hp") for m in s.party):      # a bad-checksum slot: never battle with a party it cannot read
            return goal_result("interrupted", goal, "party_unreadable", 0, s, unreadable)
        lead0 = next((m for m in s.party if not getattr(m, "is_egg", False)), None)
        if lead0 is None:
            return goal_result("failed", goal, "no_party", 0, s, "no Pokémon to train")
        slot = self._move_slot(lead0, move) if isinstance(move, str) else move
        if slot is None and is_number(move):
            slot = int(move)        # a slot sent as text
        mid = lead0.moves[slot] if type(slot) is int and 0 <= slot < len(lead0.moves) else 0
        try:
            status_move = bool(mid) and self._move_category(mid) == 2
        except Exception:  # noqa: BLE001 - category unread: the preview's row still guards each turn
            status_move = False
        if not mid or status_move:
            known = ", ".join(f"{i}: {self._move_name(m)}" for i, m in enumerate(lead0.moves) if m and self._damaging(m))
            return goal_result("failed", goal, "bad_move", 0, s, f"move is one of {lead0.nickname}'s damaging moves, by slot (from 0) or name ({known})"
                               if known else f"{lead0.nickname} knows no damaging move: grind needs one")
        if not isinstance(max_battles, int) or not 1 <= max_battles <= 100:
            return goal_result("failed", goal, "bad_max_battles", 0, s, "max_battles is 1..100")
        target = min(x for x in (target_level, cap, 100) if x is not None)
        name, k, status0 = self._move_name(mid), key(lead0), {key(m): status_name(m) for m in s.party}
        try:
            share = self.exp_share() if callable(getattr(self, "exp_share", None)) else None
        except Exception:  # noqa: BLE001 - unread: never guessed
            share = None
        share = share if isinstance(share, dict) else {}
        share_off = share.get("kind") == "none" or share.get("on") is False
        n, budget = {"battles": 0, "turns": 0, "steps": 0, "events": events}, 0   # events: every call's new_events, in order

        def finish(status, reason, hint=None, **extra):
            st = self._state()
            m1 = next((m for m in st.party if hasattr(m, "level") and key(m) == k), lead0)
            e0, e1 = getattr(lead0, "exp", None), getattr(m1, "exp", None)
            gained = e1 - e0 if isinstance(e0, int) and isinstance(e1, int) else None
            info = {"name": lead0.nickname, "before": lead0.level, "after": m1.level, "gained_exp": gained}
            if n["battles"] and gained is not None:
                per, rate = gained / n["battles"], (self._species().get(str(m1.species)) or {}).get("growth_rate")
                info["exp_per_battle"] = round(per, 1)
                if rate and m1.level < target:
                    info["battles_to_target"] = int(-(-(exp_for_level(target, rate) - e1) // per)) if per > 0 else None
            out = goal_result(status, goal, reason, n["steps"], st, hint)
            out.update(battles=n["battles"], turns=n["turns"], target=target, cap=cap, lead=info, new_events=n["events"],
                       exp_share={x: share.get(x) for x in ("have", "on", "kind")} if share else "unknown")
            out["grind_event"] = {"type": "grind_session", "battles": n["battles"], "target": target, "cap": cap, "lead": lead0.nickname,
                                  "levels_before": [lead0.level], "levels_after": [m1.level], "stopped": f"{status}/{reason}"}
            return out | extra

        while True:
            party = self._state().party
            if any(not hasattr(m, "hp") for m in party):
                return finish("interrupted", "party_unreadable", unreadable)
            for tool in ("grind_party", "grind_battles"):   # dead by the rules whatever its HP; battles on a used area only
                why = check(tool, {}) if check else None
                if why:
                    head = why.partition(":")[0].strip()
                    return finish("interrupted" if head == "fainted_member" else "failed", head, why.partition(":")[2].strip() or why)
            dead = [m for m in party if m.hp == 0 and not getattr(m, "is_egg", False)]
            if dead:
                return finish("interrupted", "fainted_member", f"{dead[0].nickname} has fainted: bury it, then call grind again")
            here = {key(m) for m in party}
            if gone := [m.nickname for m in s.party if key(m) not in here]:    # a game that boxes the fallen itself
                return finish("interrupted", "fainted_member", f"{', '.join(gone)} left the party in the last battle (a game with "
                              "its own Nuzlocke mode boxes the fallen itself; see `pc`): nothing to bury; check `team`, then call grind again")
            lead = next((m for m in party if key(m) == k), lead0)
            if lead.level >= target:
                if not n["battles"] and cap is not None and lead.level >= cap:
                    return finish("failed", "at_cap", f"{lead.nickname} is Lv. {lead.level}, at or over the level cap {cap}: grind never "
                                  "goes past the cap, so no battle was played")
                return finish("done", "target_reached", None if n["battles"] else
                              f"{lead.nickname} is already Lv. {lead.level}, at or over the target {target}: no battle was played")
            if n["battles"] >= max_battles:
                return finish("done", "max_battles", f"{n['battles']} battles done, target {target} not reached")
            for m in party:     # a statused lead never fights (user ruling, note 340); another member: only a new status stops
                b = status_name(m) if m.hp > 0 else None
                if b and (key(m) == k or status0.get(key(m)) != b):
                    return finish("interrupted", "status", self._status_hint(m, b))
            if not lead.pp[slot]:     # never another move: an empty move means heal first (user ruling, D-292)
                return finish("interrupted", "no_pp", self._pp_hint(lead.nickname, name, slot))
            r = self.find_encounter("land", purpose="grind")
            n["steps"] += r.get("steps", 0)
            n["events"] += r.get("new_events") or []
            began = (r["status"] == "done" and r["reason"] == "battle") or (   # the battle intro locked the screen mid-walk
                r["reason"] in ("not_in_overworld", "script_lock") and hasattr(self, "_await_battle")
                and self._await_battle(self._state()).mode == "battle")
            self._part("find_encounter", {"method": "land", "purpose": "grind"}, r)
            if r["reason"] == "step_budget":     # grass but no land table never finds a battle: not forever
                budget += 1
                if budget < 3:
                    continue
                return finish("interrupted", "step_budget", f"{budget} searches in a row found no battle here: grind elsewhere")
            budget = 0
            if not began:
                hint = r.get("hint")
                if r["reason"] == "no_encounter_tiles":    # find_encounter's hint may name an unused area: grind never battles there
                    hint = ("no land encounter tiles on this map: grind stays on this map and battles only on a "
                            "used area's land tiles (an area counts for land when recap's areas_used names it with no method or with (land))")
                return finish(r["status"], r["reason"], hint, find_encounter=r["reason"])
            out = self._grind_battle(k, slot, name, cap, share_off, n)
            if out is not None:
                return finish(*out[:3], **out[3])

    def _grind_battle(self, k, slot: int, name, cap, share_off: bool, n: dict):
        """One wild battle with the lead (mon key ``k``) and move ``slot``: None when it ended (counted in n["battles"]), else
        (status, reason, hint, extra), the battle left as it is. ``share_off``: only the lead is in the cap projection."""
        act, seen = {"advance": True}, None
        bide_from = None        # the foe's HP on the first turn Bide was seen (after that turn's hits, which are not stored)
        r = self.battle_turn(act)
        for turn in range(MAX_TURNS + 1):
            n["steps"] += r.get("steps", 0)
            n["events"] += r.get("new_events") or []
            self._part("battle_turn", {"action": act}, r, seen)
            if r["status"] == "done" and r["reason"] in BATTLE_END:
                n["battles"] += 1
                return None
            if not (r["status"] == "done" and r["reason"] == "turn"):
                if any(isinstance(e, dict) and e.get("type") == "battle_end" and e.get("outcome") == "won" for e in r.get("new_events") or []):
                    n["battles"] += 1       # won, then a learn prompt or an evolution: still a battle fought
                if r["reason"] == "evolution":      # outside the battle the state reads mode unknown: name the prompt (note 353)
                    who = r.get("mon") or "a party Pokémon"
                    to = f" into {r['to']}" if r.get("to") else ""
                    r = {**r, "hint": f"the evolution prompt is on screen ({who} is evolving{to}): answer it with "
                         'battle_turn({"evolution": "allow"}) or battle_turn({"evolution": "cancel"}), then call grind again'}
                return (r["status"], r["reason"], r.get("hint"), {x: v for x, v in r.items() if x not in RESULT_KEYS})
            st, pv = self._state(), self.battle_preview()
            back = {"preview": pv}
            if turn == 0 and (load_texts(self.profile.rom_id).any(("trainer_intro", "challenged_by"), r.get("hint") or "")
                              or self._is_trainer()):
                return ("interrupted", "trainer_battle", "a trainer battle started" + YOURS, back)
            if turn == 0 and getattr((getattr(st, "enemy_party", None) or [None])[0], "shiny", False):
                return ("interrupted", "shiny", "the foe is shiny: the shiny clause lets you catch it, even here" + YOURS, back)
            if turn == 0 and getattr(st, "battle_format", None) == "double":
                return ("interrupted", "double_battle", "a wild double battle started (grind fights single battles only)" + YOURS, back)
            if turn == MAX_TURNS:
                return ("interrupted", "turn_limit", f"the battle went over {MAX_TURNS} turns" + YOURS, back)
            n["turns"] += 1
            lead = next((m for m in st.party if self._mon_key(m) == k), None) or next(m for m in st.party if not getattr(m, "is_egg", False))
            live = _hp_now(pv, "you")
            # the battle's own HP (gBattleMons, as the preview reads it): the party copy can lag mid-battle; the lower wins
            now = NS(nickname=lead.nickname, hp=min(lead.hp, live) if live is not None else lead.hp, max_hp=lead.max_hp)
            vol = {s: ((((pv.get("conditions") if isinstance(pv, dict) else None) or {}).get(s) or {}).get("volatiles") or {})
                   for s in ("you", "foe")}
            foe_hp = _hp_now(pv, "foe")
            if "bide" in vol["foe"]:    # storing: what it took since it began comes back doubled (gBideDmg itself is unread)
                bide_from = bide_from if bide_from is not None else foe_hp     # stop only once damage is actually stored
                if foe_hp is None or bide_from is None or foe_hp < bide_from:
                    took = f"{bide_from - foe_hp} HP" if foe_hp is not None and bide_from is not None else "an unread amount"
                    return ("interrupted", "bide_stored", f"the foe is storing energy with Bide and has taken {took} "
                            f"since it began: it returns twice the damage stored to {lead.nickname}" + YOURS, back)
            else:
                bide_from = None
            # a Bide row is a bound of 2x what it could store, never this turn's hit while nothing is stored (note 351)
            # shortcut: a foe slower than us that stored nothing could still take this turn's hit and unleash it; read gBideDmg if that bites.
            seen_pv = {**pv, "theirs": [x for x in pv["theirs"] if str(x.get("move") or "").casefold() != "bide"]} \
                if isinstance(pv, dict) and isinstance(pv.get("theirs"), list) else pv
            rows = {x.get("move"): x for x in pv.get("mine") or [] if isinstance(x, dict)} if isinstance(pv, dict) else {}
            if one_shot(seen_pv, now, name):
                return ("interrupted", "danger", danger_hint(seen_pv, now, name) + YOURS, back)
            stat = str(((pv.get("status") if isinstance(pv, dict) else None) or {}).get("you") or "").split(" ")[0].lower()
            b = stat if stat in BAD_STATUS else status_name(lead)
            if b:
                return ("interrupted", "status", f"{lead.nickname} is {self._status_facts(lead, b)}" + YOURS, back)
            run = (pv.get("run") if isinstance(pv, dict) else None) or {}
            if run.get("blocked") and not str(run["blocked"]).startswith("the game's first battle"):
                return ("interrupted", "trapped", f"{lead.nickname} cannot escape: {run['blocked']}" + YOURS, back)
            if lock := (pv.get("lock") if isinstance(pv, dict) else None):    # move_lock(): Encore, Taunt, Disable, rampage ...
                return ("interrupted", "move_locked", _lock_text(lead.nickname, lock) + YOURS, back)
            low = {x: v for x, v in (((pv.get("boosts") if isinstance(pv, dict) else None) or {}).get("you") or {}).items()
                   if v <= CRIPPLED_STAGE}
            if low:
                return ("interrupted", "stat_drop", f"{lead.nickname}'s " + ", ".join(f"{STAGE_NAMES.get(x, x)} {v:+d}" for x, v in low.items())
                        + f" (at or below {CRIPPLED_STAGE})" + YOURS, back)
            if "perish" in vol["you"]:
                return ("interrupted", "perish_count", f"{lead.nickname} has a Perish Song count ({vol['you']['perish']}): it faints when "
                        "the count ends unless it switches out" + YOURS, back)
            if vol["foe"].get("destiny_bond"):
                return ("interrupted", "destiny_bond", f"the foe has Destiny Bond up: a KO now takes {lead.nickname} with it" + YOURS, back)
            game_cap = getattr(st, "game_level_cap", None)
            if cap is not None and not (game_cap is not None and game_cap <= cap):     # the game itself stops exp there
                living = [m for m in st.party if hasattr(m, "level") and m.hp > 0 and not getattr(m, "is_egg", False)]
                over, top, who = self._would_pass([lead] if share_off else living, (getattr(st, "enemy_party", None) or [None])[0],
                                                  cap, {self._mon_key(m) for m in living} - {k}, getattr(st, "player_id", None),
                                                  getattr(st, "exp_setting", None))
                if over is None:
                    return ("interrupted", "cap_unknown", "cannot project the level cap (exp_yield/growth_rate missing)" + YOURS, back)
                if over:
                    return ("interrupted", "cap_limit", f"a KO would take {who} to Lv. {top}, over the cap {cap}" + YOURS, back)
            row = rows.get(name) or {}
            if row.get("pp") == 0 or not row:   # gBattleMons' live PP (the party copy is stale mid-battle): never Struggle
                return ("interrupted", "no_pp", (f"{lead.nickname}'s {name} has no PP left (grind never uses another move or Struggle)" if row else
                        f"the preview has no row for {lead.nickname}'s {name}: its PP is unread") + YOURS, back)
            if "no_effect" in row:
                return ("interrupted", "no_effect", f"{name} has no effect on this foe ({row['no_effect']})" + YOURS, back)
            if "blocked" in row or "fails" in row:
                return ("interrupted", "move_blocked", f"{lead.nickname}'s {name} cannot be used now ({row.get('blocked') or row.get('fails')})" + YOURS, back)
            act, seen = {"move": slot}, pv
            r = self.battle_turn(act)
